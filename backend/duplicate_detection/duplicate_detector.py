# Content-based duplicate detection using SHA-256, independent of filenames.

import hashlib
import os

from backend.database import db


class DuplicateDetector:
    """Hashes file content and looks for the same content among sorted files."""

    def calculate_file_hash(self, file_path):
        with open(file_path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def find(self, file_hash):
        """
        Return (record, is_duplicate). `record` is an earlier file with the same content,
        whose folder can be reused. It only counts as a duplicate while that file still exists.
        """
        rows = db.find_by_hash(file_hash)
        for row in rows:
            if not row["is_duplicate"] and row["destination_path"] and os.path.exists(row["destination_path"]):
                return row, True
        originals = [r for r in rows if not r["is_duplicate"]]
        return (originals[-1] if originals else None), False
