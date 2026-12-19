# Text embeddings with fastembed (ONNX, CPU only). Used for search, for finding similar
# files and corrections, and for spotting folder names that mean the same thing.
# The model is bundled with the app and released from memory when idle.

import os
import threading

import numpy as np

from backend.config.settings import resource_path

MODEL_NAME = "BAAI/bge-small-en-v1.5"
IDLE_SECONDS = 120

_model = None
_lock = threading.Lock()
_timer = None


def _model_folder():
    for path in (resource_path("embedding"), resource_path("build/embedding")):
        if os.path.exists(os.path.join(path, "model_optimized.onnx")):
            return path
    return None


def _get_model():
    # Deferred import keeps startup fast. Caller holds _lock.
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        folder = _model_folder()
        options = {"specific_model_path": folder} if folder else {}
        _model = TextEmbedding(MODEL_NAME, threads=2, **options)
    return _model


def _release():
    global _model
    with _lock:
        _model = None


def _restart_timer():
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_SECONDS, _release)
    _timer.daemon = True
    _timer.start()


def embed_texts(texts):
    """Unit-length float32 vectors, one row per text, or None if the model is unavailable."""
    if not texts:
        return None
    try:
        with _lock:
            vectors = np.array(list(_get_model().embed([t[:2000] for t in texts])), dtype=np.float32)
            _restart_timer()
    except Exception:
        return None
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


def embed_text(text):
    """Vector for one text, or None for empty text or an unavailable model."""
    if not text or not text.strip():
        return None
    vectors = embed_texts([text])
    return None if vectors is None else vectors[0]


def similarities(vector, matrix):
    """Cosine similarity of one vector against every row of a matrix."""
    if vector is None or matrix is None or not len(matrix) or matrix.shape[1] != len(vector):
        return np.zeros(0 if matrix is None else len(matrix), dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(vector) or 1)
    return (matrix @ vector) / np.where(norms == 0, 1, norms)
