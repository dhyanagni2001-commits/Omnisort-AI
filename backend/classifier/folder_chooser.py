# Turns model output into a safe folder choice, and avoids calling the model when
# near-identical files have already been sorted.

import os
import re
import threading
import unicodedata

import numpy as np

from backend.database import db
from backend.embeddings.embedding import embed_texts, similarities

# Folders with a fixed meaning. The model may not create or choose the first two.
RESERVED = {"sensitive", "duplicates"}
MEDIA_FOLDERS = {"Photos", "Screenshots", "Videos", "Audio", "Archives", "Installers", "Fonts"}
VAGUE = {"documents", "document", "files", "file", "other", "misc", "miscellaneous", "general",
         "unknown", "unsorted", "uncategorized", "pdf", "pdfs", "text", "untitled", "folder", "new folder"}

# Names that cameras, scanners and browsers give. They say nothing about the subject.
_EMPTY_NAME_WORDS = {"scan", "scanned", "img", "image", "file", "doc", "document", "untitled", "new", "copy",
                     "download", "page", "final", "draft", "the", "bin", "dat", "data", "tmp", "pdf", "attachment"}
_PHOTO_NAMES = {"images", "image", "pictures", "picture", "photo", "photograph", "photographs"}

REUSE_SIMILARITY = 0.95     # How alike files must be to copy their folder without the model
REUSE_COUNT = 3
EXAMPLE_SIMILARITY = 0.70   # How alike a past correction must be to show it to the model
SAME_NAME_SIMILARITY = 0.87
RELATED_SIMILARITY = 0.75   # Below this, two folder names are about different things
MAX_FOLDERS_SHOWN = 60


def clean_folder_name(name):
    """One safe path component, or None if nothing usable is left."""
    name = unicodedata.normalize("NFC", str(name))
    name = "".join(c if c.isprintable() else " " for c in name)
    name = re.sub(r'[/\\:*?"<>|]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .'`-_")
    name = name[:40].strip(" .'`-_")
    return name if re.search(r"\w", name) else None


def _key(name):
    """Compare names without case, punctuation or a plural ending."""
    words = re.sub(r"[^\w ]+", " ", name.lower().replace("&", " and ")).split()
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]
    return " ".join(w for w in words if w != "and")


def _initials(name):
    return "".join(w[0] for w in re.findall(r"\w+", name.lower()) if w not in ("and", "of", "the"))


def name_is_meaningful(filename):
    """False for names like scan_0042.pdf or x1.bin."""
    words = re.findall(r"[^\W\d_]{3,}", os.path.splitext(filename)[0].lower())
    return any(w not in _EMPTY_NAME_WORDS for w in words)


class FolderChooser:
    """Picks a destination folder for one file."""

    def __init__(self, classifier, output_folder, instructions=()):
        self.classifier = classifier
        self.output_folder = output_folder
        self.instructions = list(instructions)
        # One request at a time: lower memory, and each file sees folders created by the last.
        self._lock = threading.Lock()

    def choose(self, filename, file_type, title, text, embedding):
        """Return {"folder", "reason", "sensitive", "unsure", "source"}."""
        if not text.strip() and not (title or "").strip() and not name_is_meaningful(filename):
            return {"folder": None, "reason": "No readable text, and the name does not say what it is",
                    "sensitive": False, "unsure": True, "source": "none"}
        with self._lock:
            # Instructions and corrections may say otherwise, so reuse applies only without them.
            corrections = self._similar_corrections(embedding)
            if not corrections and text.strip():
                folder = self._reuse(embedding)
                if folder:
                    return {"folder": folder, "reason": "Very similar to files already in this folder",
                            "sensitive": False, "unsure": False, "source": "similar"}

            folders = self.folders()
            answer = self.classifier.classify(
                filename, file_type, title, text,
                folders=self._most_relevant(folders, embedding),
                instructions=self.instructions, examples=corrections)

            name = clean_folder_name(answer["folder"])
            # Small models sometimes drop a file into whatever folder exists. If that folder is
            # unrelated to the name they would have given, trust the name. Owner guidance may
            # pair unrelated names on purpose, so it switches this check off.
            ideal = clean_folder_name(answer["ideal"])
            if ideal and self._named_by_owner(ideal):
                name = ideal
            if name and ideal and name != ideal and not corrections and not self.instructions:
                vectors = embed_texts([name, ideal])
                if vectors is not None and float(vectors[0] @ vectors[1]) < RELATED_SIMILARITY:
                    name = ideal
            if name and name.lower() == "sensitive":
                answer["sensitive"] = True
            if answer["sensitive"]:
                return {**answer, "folder": "Sensitive", "source": "model"}
            if name and file_type == "image" and name.lower() in _PHOTO_NAMES:
                name = "Photos"
            if not name or name.lower() in RESERVED | VAGUE:
                return {**answer, "folder": None, "unsure": True, "source": "model"}
            # Media folders describe file types, so a document in one is a guess.
            if name in MEDIA_FOLDERS and file_type != "image":
                return {**answer, "folder": None, "unsure": True, "source": "model"}
            if answer["unsure"]:
                return {**answer, "folder": name, "source": "model"}
            return {**answer, "folder": self.register(name, answer["reason"], folders), "source": "model"}

    def _named_by_owner(self, name):
        return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", i, re.IGNORECASE) for i in self.instructions)

    # ── folders ──────────────────────────────────────────────────────────────

    def folders(self):
        """[(name, description)] for folders in use, including ones the user made in Finder."""
        on_disk = {}
        try:
            with os.scandir(self.output_folder) as entries:
                on_disk = {e.name.lower(): e.name for e in entries
                           if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")}
        except OSError:
            pass
        result = {}
        for row in db.get_folders():
            if row["in_use"] or row["name"].lower() in on_disk:
                result[row["name"].lower()] = (row["name"], row["description"] or "")
            else:
                db.delete_folder(row["name"])
        for key, name in on_disk.items():
            result.setdefault(key, (name, ""))
        return [v for k, v in sorted(result.items()) if k not in RESERVED]

    def register(self, name, description="", folders=None):
        """Return an existing folder with the same meaning, or record a new one."""
        folders = self.folders() if folders is None else folders
        names = [f[0] for f in folders]
        if self._named_by_owner(name):  # "Put recipes in Cooking" must not end up in Recipes.
            match = next((n for n in names if n.lower() == name.lower()), None)
        else:
            match = self._same_folder(name, names)
        if match:
            db.upsert_folder(match)
            return match
        db.upsert_folder(name, description)
        return name

    @staticmethod
    def _same_folder(name, existing):
        for other in existing:
            if other.lower() == name.lower() or _key(other) == _key(name):
                return other
        for other in existing:
            # "ML" and "Machine Learning"
            for short, long in ((name, other), (other, name)):
                if short.isalpha() and 2 <= len(short) <= 5 and short.isupper() and " " in long \
                        and _initials(long) == short.lower():
                    return other
        if existing:
            vectors = embed_texts([name, *existing])
            if vectors is not None:
                scores = similarities(vectors[0], vectors[1:])
                best = int(np.argmax(scores))
                if scores[best] >= SAME_NAME_SIMILARITY:
                    return existing[best]
        return None

    @staticmethod
    def _most_relevant(folders, embedding):
        if len(folders) <= MAX_FOLDERS_SHOWN or embedding is None:
            return folders[:MAX_FOLDERS_SHOWN]
        vectors = embed_texts([f"{name}. {description}" for name, description in folders])
        if vectors is None:
            return folders[:MAX_FOLDERS_SHOWN]
        order = np.argsort(-similarities(embedding, vectors))[:MAX_FOLDERS_SHOWN]
        return [folders[i] for i in sorted(order)]

    # ── memory of earlier files ──────────────────────────────────────────────

    @staticmethod
    def _similar_corrections(embedding, count=4):
        if embedding is None:
            return []
        rows = [r for r in db.get_corrections() if r["embedding"] and
                len(r["embedding"]) == len(embedding) * 4]
        if not rows:
            return []
        matrix = np.stack([db.unpack_embedding(r["embedding"]) for r in rows])
        scores = similarities(embedding, matrix)
        order = [i for i in np.argsort(-scores)[:count] if scores[i] >= EXAMPLE_SIMILARITY]
        return [(rows[i]["filename"], rows[i]["folder"]) for i in order]

    def _reuse(self, embedding):
        if embedding is None or self.instructions:
            return None
        rows, matrix = db.get_embedding_matrix()
        if len(rows) < REUSE_COUNT:
            return None
        scores = similarities(embedding, matrix)
        close = [rows[i] for i in np.argsort(-scores)[:REUSE_COUNT] if scores[i] >= REUSE_SIMILARITY]
        usable = [r for r in close if not r["is_sensitive"] and not r["is_duplicate"]
                  and r["folder"] not in MEDIA_FOLDERS]
        names = {r["folder"] for r in usable}
        return names.pop() if len(usable) == REUSE_COUNT and len(names) == 1 else None
