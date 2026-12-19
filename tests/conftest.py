"""Shared fixtures. Every test gets its own data folder and never loads a real model."""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.ai.engine import ModelUnavailable


class FakeEngine:
    """Stands in for Ollama. `answer` may be a dict, an exception, or a function of the prompt."""

    def __init__(self, folder="Reports"):
        self.answer = self.reply(folder)
        self.calls, self.ready = [], True
        self.model = "fake:1b"

    @staticmethod
    def reply(folder, **extra):
        return {"subject": "because", "ideal_folder": folder, "existing_folder": "none",
                "sensitive": False, "unsure": False, **extra}

    def chat(self, messages, schema, timeout=120, temperature=0, max_tokens=160):
        if not self.ready:
            raise ModelUnavailable("not downloaded")
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        answer = self.answer(prompt) if callable(self.answer) else self.answer
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    def set_model(self, model):
        pass

    def model_ready(self):
        return self.ready

    def status(self):
        return {"state": "ready" if self.ready else "not_downloaded"}

    def stop(self):
        pass


def fake_vectors(texts):
    """Bag-of-words vectors: equal texts match exactly, unrelated ones do not."""
    import zlib
    if not texts:
        return None
    out = np.zeros((len(texts), 384), dtype=np.float32)
    for row, text in zip(out, texts):
        for word in text.lower().split():
            row[zlib.crc32(word.encode()) % 384] += 1
        row /= np.linalg.norm(row) or 1
    return out


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNISORT_DATA_DIR", str(tmp_path / "data"))
    for name in ("OMNISORT_TOKEN", "OMNISORT_DB_PATH", "OMNISORT_WATCH_FOLDER", "OMNISORT_OUTPUT_FOLDER",
                 "OMNISORT_MODEL", "OMNISORT_OLLAMA_URL", "OMNISORT_MODELS_DIR"):
        monkeypatch.delenv(name, raising=False)
    one = lambda t: fake_vectors([t])[0] if t and t.strip() else None
    monkeypatch.setattr("backend.classifier.folder_chooser.embed_texts", fake_vectors)
    monkeypatch.setattr("backend.watcher.file_watcher.embed_text", one)
    monkeypatch.setattr("backend.api.api.embed_text", one)


@pytest.fixture
def env(tmp_path):
    """(watcher, watch_dir, out_dir) with a fake engine. The observer is not started."""
    from backend.config.settings import save_settings
    from backend.watcher.file_watcher import FileWatcher
    watch, out = tmp_path / "watch", tmp_path / "out"
    watch.mkdir()
    settings = save_settings({"watch_folders": [str(watch)], "output_folder": str(out), "setup_complete": True})
    watcher = FileWatcher(settings, FakeEngine())
    yield watcher, watch, out
    watcher._stop_watching()
    watcher._executor.shutdown(wait=True)
