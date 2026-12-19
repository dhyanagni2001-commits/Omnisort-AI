// Runs the Python backend as a child process and talks to it over localhost.
// The secret token stays in this process and is never given to the window.

const { spawn } = require("child_process");
const crypto = require("crypto");
const { EventEmitter } = require("events");
const fs = require("fs");
const path = require("path");

const START_TIMEOUT_MS = 90000;
const MAX_RESTARTS = 4;

class Backend extends EventEmitter {
  constructor(packaged) {
    super();
    this.packaged = packaged;
    this.token = crypto.randomBytes(32).toString("hex");
    this.port = null;
    this.stopping = false;
    this.restarts = 0;
    this.state = "starting";
  }

  command() {
    if (this.packaged) {
      const dir = path.join(process.resourcesPath, "backend");
      return { file: path.join(dir, "omnisort-backend"), args: [], cwd: dir };
    }
    const root = path.join(__dirname, "..");
    const venv = path.join(root, ".venv", "bin", "python");
    return { file: fs.existsSync(venv) ? venv : "python3", args: ["-m", "backend.main"], cwd: root };
  }

  setState(state, detail) {
    this.state = state;
    this.emit("state", { state, detail });
  }

  start() {
    const { file, args, cwd } = this.command();
    let output = "";
    let lastError = "";
    const child = spawn(file, args, {
      cwd,
      // The backend exits when this pipe closes, so it cannot outlive a crashed app.
      stdio: ["pipe", "pipe", "pipe"],
      env: {
        ...process.env,
        OMNISORT_PORT: "0",
        OMNISORT_TOKEN: this.token,
        OMNISORT_EXIT_WITH_PARENT: "1",
        PYTHONUNBUFFERED: "1",
      },
    });
    this.child = child;
    child.stdin.on("error", () => {});
    const timer = setTimeout(() => child.kill("SIGKILL"), START_TIMEOUT_MS);

    child.stdout.on("data", (data) => {
      if (this.port) return;
      output += data;
      const ready = output.match(/OMNISORT_READY (\d+)\n/);
      if (ready) {
        clearTimeout(timer);
        this.port = Number(ready[1]);
        this.readyAt = Date.now();
        this.connectEvents();
        this.setState("ready");
      }
    });
    child.stderr.on("data", (data) => {
      lastError = String(data).slice(-400);
      if (!this.packaged) process.stderr.write(data);
    });
    child.on("error", (error) => { lastError = error.message; });
    child.on("close", (code) => {
      clearTimeout(timer);
      this.port = null;
      if (this.stopping) return;
      if (code === 3) return this.setState("failed", "OmniSort is already running.");
      // A long healthy run clears the count, so only repeated crashes give up.
      if (this.readyAt && Date.now() - this.readyAt > 600000) this.restarts = 0;
      if (this.restarts >= MAX_RESTARTS) return this.setState("failed", lastError || "The sorter stopped working.");
      this.restarts += 1;
      this.setState("starting");
      setTimeout(() => { if (!this.stopping) this.start(); }, 1000 * 2 ** this.restarts);
    });
  }

  connectEvents() {
    const socket = new WebSocket(`ws://127.0.0.1:${this.port}/ws`, { headers: { "X-OmniSort-Token": this.token } });
    this.socket = socket;
    socket.onmessage = (message) => this.emit("event", JSON.parse(message.data));
    socket.onclose = () => {
      if (!this.stopping && this.port && this.socket === socket) setTimeout(() => this.port && this.connectEvents(), 2000);
    };
    socket.onerror = () => {};
  }

  async request(method, route, body) {
    if (!this.port) throw new Error("OmniSort is still starting");
    const response = await fetch(`http://127.0.0.1:${this.port}${route}`, {
      method,
      headers: { "X-OmniSort-Token": this.token, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join(", ") : data.detail;
      throw new Error(detail || `Request failed (${response.status})`);
    }
    return data;
  }

  // Closing stdin asks for a clean exit, which also stops the AI engine.
  stop() {
    this.stopping = true;
    return new Promise((resolve) => {
      const child = this.child;
      if (!child || child.exitCode !== null || child.signalCode !== null) return resolve();
      const timer = setTimeout(() => child.kill("SIGTERM"), 15000);
      const hard = setTimeout(() => child.kill("SIGKILL"), 25000);
      child.once("close", () => { clearTimeout(timer); clearTimeout(hard); resolve(); });
      child.stdin.end();
    });
  }
}

module.exports = { Backend };
