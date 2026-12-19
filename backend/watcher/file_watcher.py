# Core orchestrator. Watches folders and runs every new file through two separate steps:
#   analyse()  reads the file and decides where it belongs, changing nothing on disk
#   apply()    moves it
# The first-run preview uses analyse() alone and waits for the user's approval.

import fcntl
import json
import os
import stat
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from backend.answers.answers import Answerer
from backend.ai.engine import EngineError, ModelUnavailable, OllamaEngine
from backend.classifier.file_namer import FileNamer, clean_stem
from backend.classifier.folder_chooser import FolderChooser, clean_folder_name
from backend.classifier.image_classifier import ImageClassifier
from backend.classifier.llm_classifier import LLMClassifier
from backend.config.settings import data_dir, load_settings, save_settings
from backend.database import db
from backend.duplicate_detection.duplicate_detector import DuplicateDetector
from backend.embeddings.embedding import embed_text
from backend.events import events
from backend.logger.logger import Logger
from backend.metrics.metrics import metrics
from backend.ocr.ocr_extractor import OCRExtractor
from backend.organizer.file_organizer import PARTIAL_SUFFIX, FileOrganizer
from backend.policy_engine.policy_engine import PolicyEngine
from backend.processor.doc_process import DocxProcessor
from backend.processor.pdf_process import PDFProcessor
from backend.processor.text_process import TextProcessor
from backend.reminders.dates import KINDS, DateFinder, day_comes_first
from backend.sensitive_detection.sensitive import CONTACT_TYPES, SensitiveDetector
from backend.vault.vault import Vault, VaultError

SUPPORTED_EXTENSIONS = {
    "image":        {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp"},
    "pdf":          {".pdf"},
    "document":     {".docx", ".doc", ".rtf"},
    "presentation": {".pptx"},
    "spreadsheet":  {".xlsx"},
    "text":         {".txt", ".csv", ".tsv", ".md", ".html", ".htm", ".epub", ".json", ".xml", ".yaml", ".yml",
                     ".py", ".ipynb", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".rb", ".sh",
                     ".sql", ".css", ".tex", ".srt", ".ics", ".eml", ".log", ".env", ".pem", ".key"},
    "video":        {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm"},
    "audio":        {".mp3", ".wav", ".aac", ".flac", ".m4a", ".ogg", ".aiff"},
    "archive":      {".zip", ".rar", ".tar", ".gz", ".7z", ".bz2", ".xz", ".tgz"},
    "installer":    {".dmg", ".pkg", ".iso", ".exe", ".msi", ".deb", ".apk"},
    "font":         {".ttf", ".otf", ".woff", ".woff2"},
}
MEDIA_FOLDERS = {"video": "Videos", "audio": "Audio", "archive": "Archives",
                 "installer": "Installers", "font": "Fonts"}

SENSITIVE_NAMES = {"ssn": "Social Security number", "pan": "PAN", "aadhaar": "Aadhaar number", "iban": "IBAN",
                   "visa": "travel visa", "pin_or_password": "PIN or password",
                   "secret_key": "private key or token", "national_id": "national ID"}

# Browser and copy temporaries are never complete files.
SKIP_SUFFIXES = {".crdownload", ".part", ".tmp", ".download", ".!ut", ".partial", ".opdownload",
                 PARTIAL_SUFFIX}
SF_DATALESS = 0x40000000    # macOS flag for iCloud files that are not downloaded
MIN_IMAGE_TEXT = 40         # Fewer characters than this are treated as a plain photo
QUIET_SECONDS = 3
RESCAN_SECONDS = 600
# Days before a date at which to notify. A bill needs less warning than a passport.
NOTICE_DAYS = {"expires": (60, 14, 1), "renews": (30, 7, 1), "payment due": (7, 1)}

_lock_fd = None


def _acquire_lock():
    """Allow one running instance per data folder."""
    global _lock_fd
    _lock_fd = open(os.path.join(data_dir(), "omnisort.lock"), "w")
    try:
        fcntl.flock(_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        _lock_fd.close()
        _lock_fd = None
        return False


def _should_skip(file_path):
    """Temporary downloads, hidden files and Office lock files."""
    name = os.path.basename(file_path)
    return (os.path.splitext(name)[1].lower() in SKIP_SUFFIXES
            or name.startswith((".", "~$")) or name == "Icon\r")


def _regular_file(file_path):
    """Stat result for a real, locally present file; None for links, folders and iCloud stubs."""
    try:
        info = os.lstat(file_path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_flags", 0) & SF_DATALESS:
        return None
    return info


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher):
        self.on_created = watcher.on_created
        self.on_moved = watcher.on_moved


class FileWatcher:
    """Owns the pipeline, the folder observer, the preview job and all user actions."""

    def __init__(self, settings=None, engine=None, vault=None):
        self.logger = Logger()
        db.init_db()
        self.ocr_extractor = None
        self.engine = engine or OllamaEngine(on_change=self._model_changed)
        self.vault = vault or Vault(on_change=lambda: events.publish({"type": "status"}))
        self.answerer = Answerer(self.engine)
        self.date_finder = DateFinder(self.engine, day_comes_first())
        self._submitted = set()
        self._lock = threading.Lock()
        self._settings_lock = threading.RLock()
        # A fixed set of locks: identical files always share one, and memory does not grow.
        self._hash_locks = [threading.Lock() for _ in range(64)]
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="sort")
        self._observer = None
        self._stopping = threading.Event()
        self._preview = {"active": False, "done": 0, "total": 0}
        self._preview_stop = threading.Event()
        self._preview_thread = None

        self.image_classifier = ImageClassifier()
        self.docx_processor = DocxProcessor()
        self.text_processor = TextProcessor()
        self.sensitive_detector = SensitiveDetector()
        self.duplicate_detector = DuplicateDetector()
        self.configure(settings or load_settings())
        self.file_organizer.reconcile()

    def configure(self, settings):
        """Build the parts that depend on settings."""
        self.config = settings
        self.watch_folders = [os.path.abspath(os.path.expanduser(f)) for f in settings["watch_folders"]]
        self.timeout = settings["file_ready_timeout"]
        self.engine.set_model(settings["model"])
        self.ocr_extractor = self.ocr_extractor or OCRExtractor(settings["tesseract_path"] or None)
        self.pdf_processor = PDFProcessor(self.ocr_extractor, settings["ocr_max_pages"])
        self.policy_engine = PolicyEngine(settings["sensitive_route_types"])
        self.file_organizer = FileOrganizer(settings["output_folder"], self.logger, self.vault)
        self.folder_chooser = FolderChooser(
            LLMClassifier(self.engine), self.file_organizer.output_folder, settings["instructions"])
        self.file_namer = FileNamer(self.engine)

    # ── lifecycle ────────────────────────────────────────────────────────────

    @property
    def running(self):
        return self._observer is not None

    def start(self):
        if not _acquire_lock():
            raise RuntimeError("Another OmniSort instance is already running.")
        # An unfinished preview from an earlier run is out of date.
        db.clear_pending("preview")
        db.clean_passages(self.config["answer_questions"])
        if self.vault.enabled:  # Finish encrypting if that was interrupted.
            threading.Thread(target=self._protect_all, args=(True,), daemon=True).start()
        if self.config["setup_complete"] and not self.config["paused"]:
            self._start_watching()

    def stop(self):
        self._stopping.set()
        self._preview_stop.set()
        self._stop_watching()
        self._executor.shutdown(wait=True, cancel_futures=True)
        if self._preview_thread:
            self._preview_thread.join(timeout=30)
        self.vault.lock()
        self.engine.stop()
        self.logger.log("Stopped")

    def _start_watching(self):
        if self._observer:
            return
        observer = Observer()
        handler = _Handler(self)
        for folder in self.watch_folders:
            try:
                # Listing the folder also triggers the macOS permission prompt.
                os.listdir(folder)
                observer.schedule(handler, folder, recursive=False)
                self.logger.log(f"Watching {folder}")
            except OSError as e:
                self.logger.error(f"Cannot watch {folder}: {e}")
                events.publish({"type": "error", "filename": folder, "error": "Cannot open this folder"})
        observer.start()
        self._observer = observer
        self._rescan_stop = threading.Event()
        threading.Thread(target=self._rescan, args=(self._rescan_stop,), daemon=True).start()

    def _rescan(self, stop):
        """
        Pick up files that arrived while the app was closed or paused. Repeats now and then, because
        a file can be missed if the Mac sleeps while it is being checked. Only lists the folders.
        """
        while True:
            self._scan_existing()
            if stop.wait(RESCAN_SECONDS):
                return

    def _stop_watching(self):
        observer, self._observer = self._observer, None
        if observer:
            self._rescan_stop.set()
            observer.stop()
            observer.join(timeout=5)

    def set_paused(self, paused):
        with self._settings_lock:
            self.config = {**self.config, **{"paused": paused}}
            save_settings({"paused": paused})
            if paused:
                self._stop_watching()
            elif self.config["setup_complete"]:
                self._start_watching()
        events.publish({"type": "status"})

    def update_settings(self, changes):
        """Save and apply settings. Existing files in newly added folders are left alone."""
        with self._settings_lock:
            before = set(self.watch_folders)
            self._stop_watching()
            self.configure(save_settings(changes))
            if changes.get("answer_questions") is False:
                db.clean_passages(keep_any=False)
            if self.config["setup_complete"]:
                added = [f for f in self.watch_folders if f not in before]
                self._ignore_existing(added)
                if not self.config["paused"]:
                    self._start_watching()
        events.publish({"type": "status"})

    def _model_changed(self):
        events.publish({"type": "model", **self.engine.status()})

    # ── finding files ────────────────────────────────────────────────────────

    def _list_files(self, folders):
        for folder in folders:
            try:
                names = sorted(os.listdir(folder))
            except OSError as e:
                self.logger.error(f"Cannot read {folder}: {e}")
                continue
            for name in names:
                path = os.path.join(folder, name)
                if not _should_skip(path) and not self.file_organizer.contains(path) and _regular_file(path):
                    yield path

    def _scan_existing(self):
        parked = {r["path"]: r for r in db.get_pending(("review", "waiting_ai"))}
        model_ready = self.engine.model_ready()
        for path in self._list_files(self.watch_folders):
            if self._stopping.is_set() or not self.running:
                return
            row = parked.get(path)
            # Do not spend OCR and model time again on files already parked and unchanged.
            if row and os.path.getmtime(path) * 1e9 - row["analysis"].get("mtime_ns", 0) < 1e6 \
                    and (row["state"] == "review" or not model_ready):
                continue
            self._submit(path)

    def _ignore_existing(self, folders, keep=()):
        keep = set(keep)
        db.ignore_files([(p, os.lstat(p).st_ino) for p in self._list_files(folders) if p not in keep])

    def on_created(self, event):
        if not event.is_directory:
            self._submit(event.src_path)

    def on_moved(self, event):
        # AirDrop and browsers write a temporary file, then rename it to the final name.
        if not event.is_directory and os.path.dirname(os.path.abspath(event.dest_path)) in self.watch_folders:
            self._submit(event.dest_path)

    def _submit(self, path):
        """Queue a path once, however many file events arrive for it."""
        path = os.path.abspath(path)
        if _should_skip(path) or self.file_organizer.contains(path):
            return
        with self._lock:
            if path in self._submitted:
                return
            self._submitted.add(path)
        try:
            self._executor.submit(self._run, path)
        except RuntimeError:  # Shutting down.
            with self._lock:
                self._submitted.discard(path)

    def _run(self, path):
        try:
            if self.running:
                self._process_file(path)
        except Exception as e:
            self.logger.error(f"Unexpected error for {os.path.basename(path)}: {e}")
        finally:
            with self._lock:
                self._submitted.discard(path)

    def _wait_for_file_ready(self, path):
        """True once the file has content and has stopped changing."""
        deadline, last = time.monotonic() + self.timeout, None
        while not self._stopping.is_set():
            info = _regular_file(path)
            if info is None:
                return False
            # Untouched for a while: no need to wait and compare.
            if info.st_size and abs(time.time() - info.st_mtime) > QUIET_SECONDS:
                return True
            current = (info.st_size, info.st_mtime_ns)
            if current == last and info.st_size:
                return True
            if time.monotonic() > deadline or (
                    not info.st_size and time.time() - info.st_mtime > self.timeout):
                return False
            last = current
            time.sleep(0.5)
        return False

    @staticmethod
    def _get_type(ext):
        return next((kind for kind, exts in SUPPORTED_EXTENSIONS.items() if ext in exts), "other")

    # ── step 1: analyse ──────────────────────────────────────────────────────

    def _read(self, path, file_type):
        """(text, title). Raises ValueError when the file is damaged or locked."""
        if file_type == "pdf":
            return self.pdf_processor.process(path)
        if file_type in ("document", "presentation", "spreadsheet"):
            return self.docx_processor.process(path)
        if file_type == "text":
            return self.text_processor.process(path)
        return "", ""

    def analyse(self, path, file_hash=None):
        """
        Decide where a file belongs without touching it. Returns a dict whose `state` is
        ready, waiting_ai or review. Cheap checks come first so most work can be skipped.
        """
        info = os.stat(path)
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        file_type = self._get_type(ext)
        result = {
            "path": path, "filename": name, "extension": ext, "file_type": file_type,
            "file_size": info.st_size, "mtime_ns": info.st_mtime_ns, "state": "ready",
            "folder": None, "reason": "", "sensitive_types": [], "is_sensitive": False,
            "is_duplicate": False, "embedding": None, "new_name": None, "reminder": None,
            "file_hash": file_hash or self.duplicate_detector.calculate_file_hash(path),
        }

        # Same content as an earlier file: reuse that decision, with no OCR or model.
        earlier, is_duplicate = self.duplicate_detector.find(result["file_hash"])
        if earlier:
            types = self._types(earlier["sensitive_types"])
            sensitive = bool(earlier["is_sensitive"])
            folder = "Sensitive" if sensitive else "Duplicates" if is_duplicate else earlier["category"]
            result.update(folder=folder, sensitive_types=types, is_sensitive=sensitive,
                          is_duplicate=is_duplicate, embedding=earlier["embedding"],
                          reason=f"Same content as {earlier['filename']}" if is_duplicate
                          else "Sorted the same way as before")
            return result

        # The filename alone can reveal enough to skip reading the file.
        found = self.sensitive_detector.detect_in_filename(name)
        if self.policy_engine.is_sensitive(found):
            return self._mark_sensitive(result, found)

        if file_type in MEDIA_FOLDERS:
            result.update(folder=MEDIA_FOLDERS[file_type], reason=f"{file_type.capitalize()} file")
            return result

        if file_type == "image":
            kind = self.image_classifier.predict(path)
            try:
                text, title = self.ocr_extractor.extract_text(path), ""
            except Exception as e:
                metrics.record_ocr_failure()
                self.logger.warn(f"Could not read text in {name}: {e}")
                text, title = "", ""
        else:
            kind = None
            try:
                text, title = self._read(path, file_type)
            except ValueError as e:
                self.logger.warn(f"{name}: {e}")
                result.update(state="review", reason="The file could not be read. It may be damaged or locked.")
                return result

        for key, count in self.sensitive_detector.detect_sensitive_info(f"{title or ''}\n{text}").items():
            found[key] = found.get(key, 0) + count
        result["sensitive_types"] = sorted(found)
        if self.policy_engine.is_sensitive(found):
            self._find_date(result, text, sensitive=True)
            return self._mark_sensitive(result, found)

        # Embedded once here; used for similar files, corrections and search.
        vector = embed_text(" ".join(p for p in (name, title, " ".join(text[:4000].split())) if p))
        result["embedding"] = db.pack_embedding(vector)

        if kind and (kind == "Screenshots" or len(text) < MIN_IMAGE_TEXT):
            result.update(folder=kind, reason="Screenshot" if kind == "Screenshots" else "Photo")
            return result

        started = time.perf_counter()
        try:
            answer = self.folder_chooser.choose(name, file_type, title, text, vector)
        except ModelUnavailable:
            result.update(state="waiting_ai", reason="Waiting for the AI model")
            return result
        except EngineError as e:
            self.logger.error(f"AI failed for {name}: {e}")
            result.update(state="review", reason="The AI could not decide. Choose a folder or try again.")
            return result
        elapsed = (time.perf_counter() - started) * 1000
        metrics.record_classification(elapsed)
        if answer["source"] == "model":
            metrics.record_llm_call(elapsed)

        result.update(folder=answer["folder"], reason=answer["reason"])
        if answer["sensitive"]:
            if self.policy_engine.is_sensitive({"ai_flagged"}):
                self._find_date(result, text, sensitive=True)
                return self._mark_sensitive(result, {**found, "ai_flagged": 1}, answer["reason"])
            # The user turned AI flags off, and the model named no topic.
            result.update(state="review", folder=None)
        elif answer["unsure"] or not answer["folder"]:
            result["state"] = "review"
        elif self.config["rename_unclear"]:
            result["new_name"] = self.file_namer.suggest(name, title, text)
        self._find_date(result, text)
        if self.config["answer_questions"]:
            self.answerer.index(result["file_hash"], result["new_name"] or name, text)
        return result

    def _find_date(self, result, text, sensitive=False):
        if self.config["reminders"]:
            found = self.date_finder.find(result["filename"], text, sensitive)
            result["reminder"] = (found[0], found[1].isoformat()) if found else None

    @staticmethod
    def _types(value):
        try:
            return json.loads(value or "[]")
        except ValueError:
            return []

    @staticmethod
    def _mark_sensitive(result, found, reason=None):
        # The text of a sensitive file is not kept in any form, so no embedding either.
        result.update(folder="Sensitive", is_sensitive=True, sensitive_types=sorted(found), embedding=None,
                      reason=reason or "Found: " + ", ".join(
                          SENSITIVE_NAMES.get(k, k.replace("_", " ")) for k in sorted(found)
                          if k not in CONTACT_TYPES))
        return result

    # ── step 2: apply ────────────────────────────────────────────────────────

    def apply(self, analysis, folder=None, batch_id=None, name=None):
        """Move an analysed file. `folder` and `name` override the proposal."""
        path = analysis["path"]
        info = _regular_file(path)
        if info is None:
            raise FileNotFoundError("The file is no longer there")
        if (info.st_size, info.st_mtime_ns) != (analysis["file_size"], analysis["mtime_ns"]):
            raise ValueError("The file changed since it was checked")
        folder = folder or analysis["folder"]
        is_duplicate = analysis["is_duplicate"] and folder in ("Duplicates", "Sensitive")
        # A name made from the content of a sensitive file could reveal what is in it.
        if name is None and folder not in ("Duplicates", "Sensitive"):
            name = analysis.get("new_name")
        file_id, dest = self.file_organizer.sort(path, folder, {
            "extension": analysis["extension"], "file_size": analysis["file_size"],
            "file_hash": analysis["file_hash"], "is_duplicate": int(is_duplicate),
            "is_sensitive": int(folder == "Sensitive"),
            "sensitive_types": json.dumps(analysis["sensitive_types"]),
            "embedding": analysis.get("embedding"), "reason": analysis["reason"],
            "reminder": None if is_duplicate else analysis.get("reminder"),
        }, batch_id, name)
        metrics.record_file_processed(is_duplicate=is_duplicate)
        self.logger.log(f"Sorted: {analysis['filename']} → {folder}")
        events.publish({"type": "file_processed", "id": file_id, "filename": analysis["filename"],
                        "category": folder, "reason": analysis["reason"],
                        "is_duplicate": int(is_duplicate), "is_sensitive": int(folder == "Sensitive")})
        return file_id, dest

    def _process_file(self, path):
        """Analyse and move one live file, or park it if a decision is not possible yet."""
        path = os.path.abspath(path)
        info = _regular_file(path)
        if info is None or db.is_ignored(path, info.st_ino) or not self._wait_for_file_ready(path):
            return
        try:
            file_hash = self.duplicate_detector.calculate_file_hash(path)
            with self._hash_lock(file_hash):
                if _regular_file(path) is None:
                    return
                analysis = self.analyse(path, file_hash)
                if self._stopping.is_set():
                    return
                if analysis["state"] == "ready":
                    self.apply(analysis)
                else:
                    self._park(analysis)
        except Exception as e:
            self.logger.error(f"Error processing {os.path.basename(path)}: {e}")
            events.publish({"type": "error", "filename": os.path.basename(path), "error": str(e)})
            if _regular_file(path):
                self._park({"path": path, "filename": os.path.basename(path), "state": "review", "folder": None,
                            "reason": f"Could not be sorted: {e}", "file_hash": None, "embedding": None})

    def _hash_lock(self, file_hash):
        return self._hash_locks[int(file_hash[:8], 16) % len(self._hash_locks)]

    def _park(self, analysis, state=None):
        data = {k: v for k, v in analysis.items() if k != "embedding"}
        db.put_pending(analysis["path"], state or analysis["state"], analysis["folder"], analysis["reason"],
                       analysis["file_hash"], data, analysis["embedding"])
        events.publish({"type": "pending", "filename": analysis["filename"], "state": state or analysis["state"]})

    # ── preview ──────────────────────────────────────────────────────────────

    def preview_status(self):
        return dict(self._preview)

    def start_preview(self):
        """Analyse every file now in the watched folders, moving nothing."""
        with self._lock:
            if self._preview["active"]:
                return
            self._preview = {"active": True, "done": 0, "total": 0}
        self._preview_stop.clear()
        db.clear_pending("preview")
        self._preview_thread = threading.Thread(target=self._run_preview, daemon=True)
        self._preview_thread.start()

    def stop_preview(self):
        self._preview_stop.set()

    def _run_preview(self):
        seen = {}
        try:
            paths = list(self._list_files(self.watch_folders))
            self._preview["total"] = len(paths)
            for path in paths:
                if self._preview_stop.is_set():
                    break
                try:
                    if os.path.getsize(path):
                        analysis = self.analyse(path)
                        first = seen.setdefault(analysis["file_hash"], analysis["filename"])
                        if first != analysis["filename"] and not analysis["is_duplicate"] \
                                and analysis["state"] == "ready":
                            analysis.update(is_duplicate=True, reason=f"Same content as {first}")
                            if not analysis["is_sensitive"]:
                                analysis["folder"] = "Duplicates"
                        self._park(analysis, "preview")
                except Exception as e:
                    self.logger.error(f"Preview failed for {os.path.basename(path)}: {e}")
                self._preview["done"] += 1
                events.publish({"type": "preview", **self._preview})
        finally:
            self._preview["active"] = False
            events.publish({"type": "preview", **self._preview})

    def apply_preview(self, choices):
        """
        Move the approved files, leave all others alone from now on, and start watching.
        `choices` is a list of {"path", "folder", "name"}. Without a name, the suggestion is used.
        """
        self._preview_stop.set()
        if self._preview_thread:
            self._preview_thread.join(timeout=180)
        batch_id = f"preview-{uuid.uuid4().hex}"
        moved, failed = 0, []
        waiting = []
        for choice in choices:
            row = db.get_pending_one(choice["path"])
            if not row or row["state"] != "preview":
                continue
            analysis = {**row["analysis"], "embedding": row["embedding"]}
            if analysis["state"] == "waiting_ai" and not choice.get("folder"):
                waiting.append(analysis)
                continue
            try:
                folder = self._user_folder(choice.get("folder") or analysis["folder"])
                name = self._user_name(choice["name"], row["path"]) if choice.get("name") else None
                # Someone may have replaced the file while the preview was open.
                if self.duplicate_detector.calculate_file_hash(row["path"]) != analysis["file_hash"]:
                    raise ValueError("The file changed since the preview")
                self.apply(analysis, folder, batch_id, name)
                self._learn(analysis, folder)
                moved += 1
            except (OSError, ValueError) as e:
                failed.append({"filename": analysis["filename"], "error": str(e)})
        for analysis in waiting:
            self._park(analysis, "waiting_ai")
        with self._settings_lock:
            self._stop_watching()
            self._ignore_existing(self.watch_folders, keep=[a["path"] for a in waiting])
            db.clear_pending("preview")
            db.clean_passages()
            self.config = {**self.config, "setup_complete": True}
            save_settings({"setup_complete": True})
            if not self.config["paused"]:
                self._start_watching()
        events.publish({"type": "status"})
        return {"moved": moved, "failed": failed, "batch_id": batch_id}

    # ── user decisions ───────────────────────────────────────────────────────

    def _user_folder(self, name):
        cleaned = clean_folder_name(name or "")
        if not cleaned:
            raise ValueError("Choose a valid folder name")
        existing = {f[0].lower(): f[0] for f in self.folder_chooser.folders()}
        fixed = {"sensitive": "Sensitive", "duplicates": "Duplicates"}
        return fixed.get(cleaned.lower()) or existing.get(cleaned.lower()) or cleaned

    @staticmethod
    def _user_name(name, path):
        """The user's name for a file. The extension always stays the same."""
        old = os.path.basename(path)
        if name == old:
            return old
        extension = os.path.splitext(old)[1]
        stem = clean_stem(name, extension)
        if not stem:
            raise ValueError("Choose a valid file name")
        return stem + extension

    @staticmethod
    def _learn(analysis, folder):
        """Remember a choice that differs from the proposal."""
        if folder != analysis.get("folder") and folder not in ("Sensitive", "Duplicates"):
            db.upsert_folder(folder)
            if analysis.get("embedding"):
                db.add_correction(analysis["filename"], folder, analysis["embedding"])

    def resolve(self, path, folder):
        """Sort a file that was waiting or needed review into the user's chosen folder."""
        row = db.get_pending_one(path)
        if not row or row["state"] == "preview":
            raise LookupError("This file is not waiting for a decision")
        folder = self._user_folder(folder)
        analysis = {**row["analysis"], "embedding": row["embedding"]}
        if not analysis.get("file_hash"):
            info = os.stat(path)
            analysis.update(file_size=info.st_size, mtime_ns=info.st_mtime_ns, sensitive_types=[],
                            extension=os.path.splitext(path)[1].lower(), is_duplicate=False,
                            file_hash=self.duplicate_detector.calculate_file_hash(path))
        file_id, _ = self.apply(analysis, folder)
        self._learn({**analysis, "folder": None}, folder)
        return file_id

    def dismiss(self, path):
        """Leave a waiting file where it is, permanently."""
        info = _regular_file(path)
        if info and db.get_pending_one(path):
            db.ignore_files([(path, info.st_ino)])
        db.delete_pending(path)
        events.publish({"type": "status"})

    def parked_files(self):
        """Files waiting for the model or the user, leaving out any that have gone."""
        rows = db.get_pending(("review", "waiting_ai"))
        for row in rows:
            if not os.path.lexists(row["path"]):
                db.delete_pending(row["path"])
        return [r for r in rows if os.path.lexists(r["path"])]

    def retry_pending(self, states=("waiting_ai", "review")):
        """Try parked files again, for example once the model has been downloaded."""
        for row in db.get_pending(states):
            if _regular_file(row["path"]) is None:
                db.delete_pending(row["path"])
            elif self.running:
                self._submit(row["path"])

    def change_folder(self, file_id, folder):
        """Move a sorted file to another folder and learn from it."""
        row = db.get_file(file_id)
        folder = self._user_folder(folder)
        self.file_organizer.refile(file_id, folder, is_sensitive=folder == "Sensitive")
        self._learn({"filename": row["filename"], "folder": row["category"],
                     "embedding": row["embedding"]}, folder)
        events.publish({"type": "status"})

    def rename(self, file_id, name):
        """Give a sorted file another name."""
        row = db.get_file(file_id)
        self.file_organizer.rename(file_id, self._user_name(name, row["original_path"]))
        events.publish({"type": "status"})

    # ── dates ────────────────────────────────────────────────────────────────

    def set_reminder(self, file_id, kind, day):
        if kind not in KINDS:
            raise ValueError("Unknown kind of date")
        if not db.get_file(file_id):
            raise LookupError("File not found")
        db.set_reminder(file_id, kind, date.fromisoformat(day).isoformat())

    def due_notices(self, today=None):
        """Dates that have come close since the last call. Each stage is reported once."""
        if not self.config["reminders"]:
            return []
        today, result = today or date.today(), []
        for row in db.get_reminders():
            days = (date.fromisoformat(row["date"]) - today).days
            stage = min((n for n in NOTICE_DAYS[row["kind"]] if 0 <= days <= n), default=None)
            if stage is not None and (row["notified"] is None or stage < row["notified"]):
                db.mark_notified(row["id"], stage)
                # Notifications can appear on a locked screen.
                name = "A sensitive file" if row["is_sensitive"] else row["filename"]
                result.append({"id": row["id"], "name": name, "kind": row["kind"], "date": row["date"], "days": days})
        return result

    # ── encryption of the Sensitive folder ───────────────────────────────────

    def finish_encryption_setup(self, confirmation):
        self.vault.finish_setup(confirmation)
        threading.Thread(target=self._protect_all, args=(True,), daemon=True).start()

    def _protect_all(self, encrypt):
        """Encrypt or decrypt every file in Sensitive. Returns the problems."""
        problems = []
        for file_id in db.get_protectable(encrypted=not encrypt):
            if self._stopping.is_set():
                break
            try:
                self.file_organizer.protect(file_id, encrypt)
            except LookupError:
                pass
            except FileNotFoundError:
                pass    # Deleted or moved in Finder; nothing left to protect.
            except (OSError, ValueError) as e:
                name = (db.get_file(file_id) or {}).get("filename", "?")
                problems.append(f"{name}: {e}")
                self.logger.error(f"Could not {'encrypt' if encrypt else 'decrypt'} {name}: {e}")
                events.publish({"type": "error", "filename": name, "error": str(e)})
        events.publish({"type": "status"})
        return problems

    def turn_off_encryption(self):
        """Decrypt everything first. If any file fails, encryption stays on and the key is kept."""
        self.vault.unlock("decrypt your Sensitive folder")
        with self.file_organizer.lock:  # No new file may be encrypted in between.
            problems = self._protect_all(False)
            if problems:
                raise VaultError(f"Encryption is still on. {problems[0]}")
            self.vault.remove()

    def open_path(self, file_id):
        """A path to open in another app. For an encrypted file, a temporary read-only copy."""
        row = db.get_file(file_id)
        if not row or not row["destination_path"] or not os.path.isfile(row["destination_path"]):
            raise FileNotFoundError("The file was moved or deleted outside OmniSort")
        if not row["encrypted"]:
            return row["destination_path"]
        return self.vault.view(file_id, row["destination_path"], row["filename"])

    def undo_files(self, file_ids):
        restored, failed = 0, []
        for file_id in file_ids:
            try:
                self.file_organizer.undo(file_id)
                restored += 1
            except (OSError, LookupError, ValueError) as e:
                row = db.get_file(file_id) or {}
                failed.append({"filename": row.get("filename", "?"), "error": str(e)})
        events.publish({"type": "status"})
        return {"restored": restored, "failed": failed}

    def start_model_download(self):
        self.engine.start_download(on_ready=lambda: self.retry_pending(("waiting_ai",)))

    def status(self):
        counts = db.pending_counts()
        return {
            "setup_complete": self.config["setup_complete"], "paused": self.config["paused"],
            "watching": self.running, "watch_folders": self.watch_folders,
            "output_folder": self.file_organizer.output_folder, "model": self.engine.status(),
            "ocr_available": self.ocr_extractor.available, "preview": self.preview_status(),
            "vault": self.vault.status(), "answer_questions": self.config["answer_questions"],
            "waiting": counts.get("waiting_ai", 0), "review": counts.get("review", 0),
        }
