# Local REST and WebSocket API used by the desktop app.
# Only this computer can connect, and the app passes a secret token that changes every launch.

import hmac
import os
from typing import Annotated

import numpy as np
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.ai.engine import EngineError, ModelUnavailable
from backend.database import db
from backend.embeddings.embedding import embed_text, similarities
from backend.events import events
from backend.metrics.metrics import metrics

TOKEN_HEADER = "x-omnisort-token"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def _host_name(value):
    """Host without its port."""
    value = (value or "").split("://")[-1].split("/")[0]
    return value.rsplit(":", 1)[0] if ":" in value and not value.endswith("]") else value


def _allowed(headers):
    # A website can aim requests at localhost. Checking Host stops DNS rebinding, and checking
    # Origin stops cross-site calls, even when no token is set during development.
    if _host_name(headers.get("host")) not in LOCAL_HOSTS:
        return False
    if headers.get("origin") is not None and _host_name(headers["origin"]) not in LOCAL_HOSTS:
        return False
    token = os.environ.get("OMNISORT_TOKEN", "")
    return not token or hmac.compare_digest(headers.get(TOKEN_HEADER, "").encode(), token.encode())


class PreviewChoice(BaseModel):
    path: str
    folder: str | None = None
    name: str | None = Field(default=None, max_length=255)


class PreviewApply(BaseModel):
    items: list[PreviewChoice]


class PathFolder(BaseModel):
    path: str
    folder: str


class PathOnly(BaseModel):
    path: str


class FolderOnly(BaseModel):
    folder: str


class NameOnly(BaseModel):
    name: str = Field(max_length=255)


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=400)


class Reminder(BaseModel):
    kind: str
    date: str = Field(max_length=10)


class Secret(BaseModel):
    value: str = Field(max_length=200)


class UndoRequest(BaseModel):
    file_ids: list[int] = []
    batch_id: str | None = None


class SettingsUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    watch_folders: list[str] | None = None
    output_folder: str | None = None
    instructions: list[Annotated[str, Field(max_length=300)]] | None = Field(default=None, max_length=30)
    sensitive_route_types: list[str] | None = None
    rename_unclear: bool | None = None
    reminders: bool | None = None
    answer_questions: bool | None = None
    model: str | None = None


def create_app(watcher):
    app = FastAPI(title="OmniSort", version="2.0.0")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not _allowed(request.headers):
            return JSONResponse({"detail": "Not allowed"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(LookupError)
    async def not_found(request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(OSError)
    async def file_problem(request, error):
        return JSONResponse({"detail": error.strerror or str(error)}, status_code=409)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/status")
    def status():
        return watcher.status()

    @app.get("/api/stats")
    def stats():
        return db.get_stats()

    @app.get("/api/metrics")
    def get_metrics():
        return metrics.snapshot()

    @app.get("/api/files")
    def files(limit: int = 50, offset: int = 0, folder: str | None = None):
        return db.get_files(limit=limit, offset=offset, folder=folder)

    @app.get("/api/folders")
    def folders():
        return [{"name": n, "description": d} for n, d in watcher.folder_chooser.folders()]

    @app.get("/api/search")
    def search(q: str, limit: int = 10):
        """Files ranked by meaning. Sensitive files are stored without an embedding."""
        vector = embed_text(q)
        rows, matrix = db.get_embedding_matrix()
        if vector is None or not rows:
            return []
        scores = similarities(vector, matrix)
        order = np.argsort(-scores)[:max(1, min(limit, 100))]
        # Every file has some similarity to any query, so drop those well below the best match.
        order = [i for i in order if scores[i] >= max(0.5, scores[order[0]] - 0.15)]
        found = db.get_files_by_ids([rows[i]["id"] for i in order])
        return [{**found[rows[i]["id"]], "score": round(float(scores[i]), 4)}
                for i in order if rows[i]["id"] in found]

    @app.post("/api/ask")
    def ask(body: Question):
        """Answer from the text of sorted files. Sensitive files are never used."""
        if not watcher.config["answer_questions"]:
            raise ValueError("Answering questions is turned off in Settings")
        try:
            result = watcher.answerer.ask(body.question)
        except ModelUnavailable:
            raise ValueError("Download the AI model first") from None
        except EngineError:
            raise ValueError("The AI did not answer. Try again.") from None
        return {**result, "file": db.get_files_by_ids([result["file_id"]]).get(result["file_id"])}

    # ── settings and model ───────────────────────────────────────────────────

    @app.get("/api/settings")
    def get_settings():
        return watcher.config

    @app.put("/api/settings")
    def put_settings(body: SettingsUpdate):
        changes = body.model_dump(exclude_none=True)
        output = os.path.realpath(os.path.expanduser(
            changes.get("output_folder") or watcher.config["output_folder"]))
        for folder in changes.get("watch_folders", []):
            real = os.path.realpath(os.path.expanduser(folder))
            if not os.path.isdir(real):
                raise ValueError(f"Folder not found: {folder}")
            if real == output or real.startswith(output + os.sep):
                raise ValueError("A watched folder cannot be inside the sorted folder")
        watcher.update_settings(changes)
        return watcher.config

    @app.post("/api/model/download")
    def download_model():
        watcher.start_model_download()
        return watcher.engine.status()

    @app.post("/api/model/cancel")
    def cancel_model():
        watcher.engine.cancel_download()
        return {"ok": True}

    @app.post("/api/pause")
    def pause():
        watcher.set_paused(True)
        return watcher.status()

    @app.post("/api/resume")
    def resume():
        watcher.set_paused(False)
        return watcher.status()

    # ── preview ──────────────────────────────────────────────────────────────

    def describe(row):
        a = row["analysis"]
        return {"path": row["path"], "filename": a["filename"], "folder": row["folder"],
                "new_name": a.get("new_name"),
                "reason": row["reason"], "state": a["state"], "file_size": a.get("file_size"),
                "is_sensitive": a.get("is_sensitive", False), "is_duplicate": a.get("is_duplicate", False)}

    @app.post("/api/preview/start")
    def preview_start():
        watcher.start_preview()
        return watcher.preview_status()

    @app.post("/api/preview/stop")
    def preview_stop():
        watcher.stop_preview()
        return watcher.preview_status()

    @app.get("/api/preview")
    def preview():
        return {**watcher.preview_status(), "items": [describe(r) for r in db.get_pending(["preview"])]}

    @app.post("/api/preview/apply")
    def preview_apply(body: PreviewApply):
        return watcher.apply_preview([i.model_dump() for i in body.items])

    # ── review, corrections and undo ─────────────────────────────────────────

    @app.get("/api/review")
    def review():
        return [{**describe(r), "state": r["state"]} for r in watcher.parked_files()]

    @app.post("/api/review/resolve")
    def review_resolve(body: PathFolder):
        return {"id": watcher.resolve(body.path, body.folder)}

    @app.post("/api/review/dismiss")
    def review_dismiss(body: PathOnly):
        watcher.dismiss(body.path)
        return {"ok": True}

    @app.post("/api/review/retry")
    def review_retry():
        watcher.retry_pending()
        return {"ok": True}

    @app.post("/api/files/{file_id}/folder")
    def change_folder(file_id: int, body: FolderOnly):
        if not db.get_file(file_id):
            raise HTTPException(404, "File not found")
        watcher.change_folder(file_id, body.folder)
        return {"ok": True}

    @app.post("/api/files/{file_id}/name")
    def rename(file_id: int, body: NameOnly):
        if not db.get_file(file_id):
            raise HTTPException(404, "File not found")
        watcher.rename(file_id, body.name)
        return {"ok": True}

    @app.post("/api/files/{file_id}/open")
    def open_path(file_id: int):
        return {"path": watcher.open_path(file_id)}

    # ── dates ────────────────────────────────────────────────────────────────

    @app.get("/api/reminders")
    def reminders():
        return db.get_reminders()

    @app.post("/api/reminders/check")
    def check_reminders():
        return watcher.due_notices()

    @app.post("/api/files/{file_id}/reminder")
    def set_reminder(file_id: int, body: Reminder):
        watcher.set_reminder(file_id, body.kind, body.date)
        return {"ok": True}

    @app.post("/api/files/{file_id}/reminder/remove")
    def remove_reminder(file_id: int):
        db.delete_reminder(file_id)
        return {"ok": True}

    # ── encryption ───────────────────────────────────────────────────────────

    @app.post("/api/vault/begin")
    def vault_begin():
        return {"recovery_key": watcher.vault.begin_setup()}

    @app.post("/api/vault/finish")
    def vault_finish(body: Secret):
        watcher.finish_encryption_setup(body.value)
        return watcher.vault.status()

    @app.post("/api/vault/unlock")
    def vault_unlock():
        watcher.vault.unlock()
        return watcher.vault.status()

    @app.post("/api/vault/lock")
    def vault_lock():
        watcher.vault.lock()
        return watcher.vault.status()

    @app.post("/api/vault/recover")
    def vault_recover(body: Secret):
        watcher.vault.recover(body.value)
        return watcher.vault.status()

    @app.post("/api/vault/off")
    def vault_off():
        watcher.turn_off_encryption()
        return watcher.vault.status()

    @app.get("/api/batches")
    def batches():
        return db.get_batches()

    @app.post("/api/undo")
    def undo(body: UndoRequest):
        ids = list(body.file_ids) + (db.batch_file_ids(body.batch_id) if body.batch_id else [])
        return watcher.undo_files(ids)

    # ── live events ──────────────────────────────────────────────────────────

    @app.websocket("/ws")
    async def live(websocket: WebSocket):
        if not _allowed(websocket.headers):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        queue = events.subscribe()
        try:
            while True:
                await websocket.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            events.unsubscribe(queue)

    return app
