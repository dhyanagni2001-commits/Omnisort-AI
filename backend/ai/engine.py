# Runs the bundled Ollama engine as a private child process, only while it is needed.
# Set OMNISORT_OLLAMA_URL to use an Ollama server that is already running instead.

import http.client
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse

from backend.config.settings import data_dir, resource_path

IDLE_SECONDS = 60
# 4-bit versions that run on llama.cpp. The plain "qwen3.5:4b" tag runs on MLX instead, where memory
# grew to 19 GB over a long batch with no gain in accuracy. These stay under 5 GB and 3 GB.
LARGE_MODEL, SMALL_MODEL = "qwen3.5:4b-q4_K_M", "qwen3.5:2b-q4_K_M"
MODEL_SIZES_GB = {LARGE_MODEL: 3.3, SMALL_MODEL: 1.9}
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "host.docker.internal"}


class EngineError(Exception):
    """The engine could not complete a request."""


class ModelUnavailable(EngineError):
    """The engine or the model is not installed yet, so the file has to wait."""


def recommended_model():
    """The 4B model needs about 5 GB while active, so use 2B on computers under 16 GB."""
    try:
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError):
        return SMALL_MODEL
    return LARGE_MODEL if memory >= 15.5 * 1024 ** 3 else SMALL_MODEL


def check_model_name(name):
    """Ollama can also run models on its servers. Those would send file text away."""
    if not name or "cloud" in name.lower() or "/" in name:
        raise ValueError(f"Not a local model: {name}")
    return name


class OllamaEngine:
    """Starts, stops and talks to Ollama, and downloads the model."""

    def __init__(self, model="auto", on_change=None, idle_seconds=IDLE_SECONDS):
        self.set_model(model)
        self.idle_seconds = idle_seconds
        self.on_change = on_change or (lambda: None)
        self._external = os.environ.get("OMNISORT_OLLAMA_URL", "").rstrip("/")
        if self._external and urllib.parse.urlsplit(self._external).hostname not in _LOCAL_HOSTS:
            raise ValueError("OMNISORT_OLLAMA_URL must point to this computer")
        self.models_dir = os.environ.get("OMNISORT_MODELS_DIR") or os.path.join(data_dir(), "models")
        self._pid_file = os.path.join(data_dir(), "engine.pid")
        self._lock = threading.RLock()
        self._process = None
        self._port = None
        self._users = 0
        self._timer = None
        self._download = {"active": False, "percent": 0, "error": None, "status": ""}
        self._cancel = threading.Event()
        self._download_conn = None
        self._stop_leftover()

    def set_model(self, model):
        self.model = check_model_name(recommended_model() if model in (None, "", "auto") else model)

    # ── process ──────────────────────────────────────────────────────────────

    def binary(self):
        candidates = [
            os.environ.get("OMNISORT_OLLAMA_BIN"),
            resource_path("ollama", "ollama"),
            resource_path("build", "engine", "ollama"),
            shutil.which("ollama"),
        ]
        return next((c for c in candidates if c and os.access(c, os.X_OK) and os.path.isfile(c)), None)

    def _stop_leftover(self):
        # If the app was force-quit, its engine may still be running. Only stop our own binary.
        try:
            with open(self._pid_file) as f:
                pid = int(f.read())
            command = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                                     capture_output=True, text=True, timeout=5).stdout
            binary = self.binary()
            if binary and command.startswith(binary) and "serve" in command:
                os.kill(pid, 15)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        try:
            os.remove(self._pid_file)
        except OSError:
            pass

    def _ensure_running(self):
        if self._external:
            return
        with self._lock:
            if self._process and self._process.poll() is None:
                return
            binary = self.binary()
            if not binary:
                raise ModelUnavailable("The AI engine is missing")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self._port = s.getsockname()[1]
            os.makedirs(self.models_dir, exist_ok=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith("OLLAMA_")}
            env.update({
                "OLLAMA_HOST": f"127.0.0.1:{self._port}",
                "OLLAMA_MODELS": self.models_dir,
                "OLLAMA_NO_CLOUD": "1",
                "OLLAMA_NUM_PARALLEL": "1",
                "OLLAMA_MAX_LOADED_MODELS": "1",
                "OLLAMA_CONTEXT_LENGTH": "4096",
                "OLLAMA_FLASH_ATTENTION": "1",
                "OLLAMA_NOHISTORY": "1",
            })
            log_path = os.path.join(data_dir(), "logs", "engine.log")
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            # A fresh log each start keeps it small.
            with open(log_path, "wb") as log:
                self._process = subprocess.Popen(
                    [binary, "serve"], env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            with open(self._pid_file, "w") as f:
                f.write(str(self._process.pid))
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if self._process.poll() is not None:
                    break
                try:
                    self._request("GET", "/api/version", timeout=1)
                    return
                except (EngineError, OSError):
                    time.sleep(0.1)
            self.stop()
            raise EngineError("The AI engine did not start")

    def stop(self):
        with self._lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            process, self._process = self._process, None
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(5)
            if process:
                try:
                    os.remove(self._pid_file)
                except OSError:
                    pass

    def _enter(self):
        with self._lock:
            self._users += 1
            if self._timer:
                self._timer.cancel()
                self._timer = None

    def _leave(self):
        with self._lock:
            self._users -= 1
            if self._users == 0 and not self._external:
                self._timer = threading.Timer(self.idle_seconds, self._stop_if_idle)
                self._timer.daemon = True
                self._timer.start()

    def _stop_if_idle(self):
        with self._lock:
            if self._users == 0:
                self.stop()

    # ── HTTP ─────────────────────────────────────────────────────────────────

    def _connection(self, timeout):
        if self._external:
            url = urllib.parse.urlsplit(self._external)
            return http.client.HTTPConnection(url.hostname, url.port or 11434, timeout=timeout)
        return http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)

    def _request(self, method, path, body=None, timeout=120):
        conn = self._connection(timeout)
        try:
            conn.request(method, path, json.dumps(body) if body is not None else None,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            raw = response.read()
            if response.status == 404 and path == "/api/chat":
                raise ModelUnavailable("The AI model is not downloaded")
            if response.status >= 400:
                raise EngineError(f"Engine returned {response.status}: {raw[:200].decode('utf-8', 'replace')}")
            return json.loads(raw)
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise EngineError(str(e) or type(e).__name__) from e
        finally:
            conn.close()

    def chat(self, messages, schema, timeout=120, temperature=0, max_tokens=160):
        """One schema-constrained reply. Raises ModelUnavailable or EngineError."""
        if not self.model_ready():
            raise ModelUnavailable("The AI model is not downloaded")
        self._enter()
        try:
            self._ensure_running()
            reply = self._request("POST", "/api/chat", {
                "model": self.model,
                "messages": messages,
                "format": schema,
                "stream": False,
                "think": False,
                "keep_alive": f"{int(self.idle_seconds)}s",
                "options": {"temperature": temperature, "num_ctx": 4096, "num_predict": max_tokens},
            }, timeout)
            return reply["message"]["content"]
        except KeyError as e:
            raise EngineError("The engine sent an unexpected reply") from e
        finally:
            self._leave()

    # ── model download ───────────────────────────────────────────────────────

    def model_ready(self):
        if self._external:
            try:
                names = [m["name"] for m in self._request("GET", "/api/tags", timeout=3)["models"]]
                return self.model in names
            except (EngineError, KeyError):
                return False
        # The manifest is written last, so its presence means the download finished.
        name, _, tag = self.model.partition(":")
        return os.path.isfile(os.path.join(
            self.models_dir, "manifests", "registry.ollama.ai", "library", name, tag or "latest"))

    def status(self):
        if self._download["active"]:
            state = "downloading"
        elif self.model_ready():
            state = "ready"
        elif not self._external and not self.binary():
            state = "engine_missing"
        else:
            state = "not_downloaded"
        return {
            "state": state, "model": self.model, "recommended": recommended_model(),
            "size_gb": MODEL_SIZES_GB.get(self.model), "percent": self._download["percent"],
            "detail": self._download["status"], "error": self._download["error"],
            "running": bool(self._process and self._process.poll() is None),
        }

    def start_download(self, on_ready=None):
        """Download in the background. A repeated call resumes a partial download."""
        with self._lock:
            if self._download["active"] or self.model_ready():
                return
            free = shutil.disk_usage(data_dir()).free / 1e9
            needed = MODEL_SIZES_GB.get(self.model, 4) + 1
            if free < needed:
                self._download.update(error=f"Not enough disk space. {needed:.0f} GB is needed.")
                self.on_change()
                return
            self._cancel.clear()
            self._download = {"active": True, "percent": 0, "error": None, "status": "Starting"}
        threading.Thread(target=self._pull, args=(on_ready,), daemon=True).start()
        self.on_change()

    def cancel_download(self):
        self._cancel.set()

    def _pull(self, on_ready):
        self._enter()
        error = None
        sizes = {}
        conn = None
        try:
            self._ensure_running()
            conn = self._connection(60)
            conn.request("POST", "/api/pull", json.dumps({"model": self.model}),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            while not self._cancel.is_set():
                line = response.readline()
                if not line:
                    break
                event = json.loads(line)
                if event.get("error"):
                    raise EngineError(event["error"])
                if event.get("total"):
                    sizes[event.get("digest")] = (event.get("completed", 0), event["total"])
                expected = max(sum(t for _, t in sizes.values()),
                               MODEL_SIZES_GB.get(self.model, 0) * 0.9e9, 1)
                percent = min(99, int(100 * sum(c for c, _ in sizes.values()) / expected))
                if percent != self._download["percent"]:
                    self._download.update(percent=percent, status="Downloading")
                    self.on_change()
            if not self._cancel.is_set() and not self.model_ready():
                error = "The download stopped early. Try again to continue."
        except (EngineError, OSError, ValueError, http.client.HTTPException) as e:
            error = f"Download failed: {e}. Try again to continue."
        finally:
            if conn:
                conn.close()
            self._leave()
            self._download = {"active": False, "percent": 0, "error": error, "status": ""}
            self.on_change()
        if on_ready and self.model_ready():
            on_ready()
