# Moves files. Every move is journaled in the database first, never overwrites anything,
# and can be undone. An interrupted move is repaired at the next start.

import hashlib
import json
import os
import shutil
import threading
import uuid

from backend.database import db
from backend.vault.vault import SUFFIX

PARTIAL_SUFFIX = ".omnisort-partial"


class FileOrganizer:
    """Sorts, refiles and restores files."""

    def __init__(self, output_folder=None, logger=None, vault=None):
        self.output_folder = os.path.abspath(os.path.expanduser(output_folder or "~/Downloads/OmniSort"))
        self.logger = logger
        self.vault = vault
        # Choosing a free name and moving must be one step, or two files with the same name
        # could overwrite each other.
        self.lock = threading.RLock()

    def contains(self, path):
        """True if path is inside the output folder."""
        path = os.path.abspath(path)
        return path == self.output_folder or path.startswith(self.output_folder + os.sep)

    def sort(self, src, folder, record, batch_id=None, name=None):
        """Move a new file into its folder, under `name` if given. Returns (file_id, destination)."""
        with self.lock:
            name = name or os.path.basename(src)
            self._check_name(name)
            encrypt = self._encrypts(folder)
            dest = self._destination(folder, name + SUFFIX if encrypt else name)
            record = {**record, "encrypted": int(encrypt), "original_path": src, "destination_path": dest, "category": folder,
                      "filename": name}
            move_id = db.begin_move(batch_id or f"auto-{uuid.uuid4().hex}", "sort", src, dest, record=record)
            self._move(move_id, src, dest, self.vault.encrypt if encrypt else None)
            return db.finish_sort(move_id, record), dest

    def refile(self, file_id, folder, is_sensitive=False):
        """Move an already sorted file to a different folder."""
        with self.lock:
            row = self._sorted_file(file_id)
            src, was = row["destination_path"], bool(row["encrypted"])
            encrypt = self._encrypts(folder)
            change = None if was == encrypt else self.vault.encrypt if encrypt else self.vault.decrypt
            name = os.path.basename(src)
            if change:
                name = name + SUFFIX if encrypt else name.removesuffix(SUFFIX)
            dest = self._destination(folder, name, current=src)
            if dest != src:
                record = {"folder": folder, "is_sensitive": bool(is_sensitive), "encrypted": encrypt,
                          "changes": bool(change), "file_hash": None if was else row["file_hash"]}
                move_id = db.begin_move(f"refile-{uuid.uuid4().hex}", "refile", src, dest, file_id, record)
                self._move(move_id, src, dest, change)
                db.finish_refile(move_id, file_id, dest, folder, is_sensitive, encrypt)
                self._remove_if_empty(os.path.dirname(src))
            return dest

    def rename(self, file_id, name):
        """Rename a sorted file inside its folder. A taken name gets a number added."""
        with self.lock:
            self._check_name(name)
            row = self._sorted_file(file_id)
            src = row["destination_path"]
            suffix = SUFFIX if row["encrypted"] else ""
            if os.path.basename(src) == name + suffix:
                return src
            dest = self._unique_path(os.path.dirname(src), name + suffix)
            move_id = db.begin_move(f"rename-{uuid.uuid4().hex}", "rename", src, dest, file_id, {"suffix": suffix})
            self._move(move_id, src, dest)
            db.finish_rename(move_id, file_id, dest, os.path.basename(dest).removesuffix(suffix))
            return dest

    def protect(self, file_id, encrypt):
        """Encrypt or decrypt a file in Sensitive without moving it to another folder."""
        with self.lock:
            row = self._sorted_file(file_id)
            if bool(row["encrypted"]) == encrypt:
                return
            src = row["destination_path"]
            name = os.path.basename(src)
            dest = self._unique_path(os.path.dirname(src), name + SUFFIX if encrypt else name.removesuffix(SUFFIX))
            move_id = db.begin_move(f"protect-{uuid.uuid4().hex}", "protect", src, dest, file_id, {
                "encrypted": encrypt, "changes": True, "file_hash": row["file_hash"] if encrypt else None})
            self._move(move_id, src, dest, self.vault.encrypt if encrypt else self.vault.decrypt)
            db.finish_protect(move_id, file_id, dest, encrypt)

    def undo(self, file_id):
        """Put a file back where it came from. A taken name gets a number added."""
        with self.lock:
            row = self._sorted_file(file_id)
            src, original = row["destination_path"], row["original_path"]
            os.makedirs(os.path.dirname(original), exist_ok=True)
            dest = self._unique_path(os.path.dirname(original), os.path.basename(original))
            # Listed first, so the watcher does not sort the restored file again.
            db.ignore_files([(dest, os.stat(src).st_ino)])
            def restore(encrypted, partial):
                self.vault.decrypt(encrypted, partial)
                db.ignore_files([(dest, os.stat(partial).st_ino)])  # A new file, so a new inode.

            change = restore if row["encrypted"] else None
            move_id = db.begin_move(f"undo-{uuid.uuid4().hex}", "undo", src, dest, file_id, {"changes": bool(change)})
            try:
                self._move(move_id, src, dest, change)
            except (OSError, ValueError):
                db.unignore(dest)
                raise
            db.ignore_files([(dest, os.stat(dest).st_ino)])
            db.finish_undo(move_id, file_id, dest)
            self._remove_if_empty(os.path.dirname(src))
            return dest

    def reconcile(self):
        """Finish or cancel moves that were interrupted by a crash or power loss."""
        with self.lock:
            for move in db.pending_moves():
                src, dest = move["src"], move["dest"]
                record = json.loads(move["record"]) if move["record"] else {}
                partial = dest + PARTIAL_SUFFIX
                if os.path.lexists(partial):
                    if os.path.lexists(src):
                        os.remove(partial)      # Unfinished copy; the original is intact.
                    elif not os.path.lexists(dest):
                        os.rename(partial, dest)
                if self._only_source_left_to_remove(record, src, dest):
                    os.remove(src)
                if os.path.lexists(src) or not os.path.lexists(dest):
                    db.set_move_status(move["id"], "failed")
                    continue
                if move["kind"] == "sort":
                    db.finish_sort(move["id"], record)
                elif move["kind"] == "refile":
                    db.finish_refile(move["id"], move["file_id"], dest, record["folder"], record["is_sensitive"],
                                     record.get("encrypted", False))
                elif move["kind"] == "rename":
                    db.finish_rename(move["id"], move["file_id"], dest,
                                     os.path.basename(dest).removesuffix(record.get("suffix", "")))
                elif move["kind"] == "protect":
                    db.finish_protect(move["id"], move["file_id"], dest, record["encrypted"])
                else:
                    db.ignore_files([(dest, os.stat(dest).st_ino)])
                    db.finish_undo(move["id"], move["file_id"], dest)
                if self.logger:
                    self.logger.warn(f"Repaired an interrupted move: {os.path.basename(dest)}")

    # ── helpers ──────────────────────────────────────────────────────────────

    def _encrypts(self, folder):
        return folder == "Sensitive" and self.vault is not None and self.vault.enabled

    @staticmethod
    def _only_source_left_to_remove(record, src, dest):
        """
        Encrypting and decrypting write a checked copy under its final name, then remove the source.
        True if a crash came between the two. A source with other content is a different file.
        """
        if not (record.get("changes") or record.get("encrypted")) or not (os.path.isfile(src) and os.path.isfile(dest)):
            return False
        if not record.get("file_hash"):
            return src.endswith(SUFFIX)
        with open(src, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == record["file_hash"]

    @staticmethod
    def _check_name(name):
        if not name or name in (".", "..") or os.path.basename(name) != name or "\0" in name:
            raise ValueError("Invalid file name")

    @staticmethod
    def _sorted_file(file_id):
        row = db.get_file(file_id)
        if not row or (row["status"] or "sorted") != "sorted":
            raise LookupError("This file is not in the sorted list")
        if not row["destination_path"] or not os.path.isfile(row["destination_path"]):
            raise FileNotFoundError("The file was moved or deleted outside OmniSort")
        return row

    def _destination(self, folder, filename, current=None):
        if not folder or folder in (".", "..") or os.path.basename(folder) != folder:
            raise ValueError("Invalid folder name")
        target = os.path.join(self.output_folder, folder)
        os.makedirs(target, exist_ok=True)
        # A symlink here could lead outside the output folder.
        if not self.contains(os.path.realpath(target)) and \
                os.path.realpath(target) != os.path.join(os.path.realpath(self.output_folder), folder):
            raise ValueError("The folder points outside the output folder")
        if current and os.path.realpath(os.path.dirname(current)) == os.path.realpath(target):
            return current
        return self._unique_path(target, filename)

    @staticmethod
    def _unique_path(folder, filename):
        dest = os.path.join(folder, filename)
        name, ext = os.path.splitext(filename)
        counter = 1
        while os.path.lexists(dest):
            dest = os.path.join(folder, f"{name}_{counter}{ext}")
            counter += 1
        return dest

    def _move(self, move_id, src, dest, change=None):
        """Rename, or copy when the disk differs. `change(src, partial)` encrypts or decrypts instead."""
        partial = dest + PARTIAL_SUFFIX
        try:
            if change:
                change(src, partial)
                os.rename(partial, dest)
                os.remove(src)
            elif os.stat(src).st_dev == os.stat(os.path.dirname(dest)).st_dev:
                os.rename(src, dest)
            else:
                # Different disk: copy under a temporary name, flush, then remove the original.
                shutil.copy2(src, partial)
                with open(partial, "rb") as f:
                    os.fsync(f.fileno())
                if os.path.getsize(partial) != os.path.getsize(src):
                    raise OSError("The copy is incomplete")
                os.rename(partial, dest)
                os.remove(src)
        except (OSError, ValueError):
            if not os.path.lexists(dest):
                db.set_move_status(move_id, "failed")
                if os.path.lexists(partial):
                    os.remove(partial)
            raise

    def _remove_if_empty(self, folder):
        # rmdir refuses to delete a folder that still has anything in it.
        if folder != self.output_folder and self.contains(folder):
            try:
                os.rmdir(folder)
            except OSError:
                pass
