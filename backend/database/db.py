# SQLite data layer — all database interaction lives here.
# Each function opens its own short-lived connection; WAL mode lets the API read while
# the workers write.

import json
import os
import sqlite3
from contextlib import contextmanager

import numpy as np

from backend.config.settings import data_dir

# Set by tests or OMNISORT_DB_PATH; otherwise the database sits in the data folder.
DB_PATH = None

# Everything except the embedding, which is large and only needed for search.
FILE_COLUMNS = (
    "id, filename, original_path, destination_path, extension, category, file_size, file_hash, "
    "is_duplicate, is_sensitive, sensitive_types, reason, status, processed_at, encrypted"
)


def db_path():
    return os.path.abspath(
        DB_PATH or os.environ.get("OMNISORT_DB_PATH") or os.path.join(data_dir(), "omnisort.db"))


def get_connection():
    """Open a SQLite connection whose rows behave like dicts."""
    path = db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def connect():
    """Connection that commits on success, rolls back on error, and always closes."""
    conn = get_connection()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def pack_embedding(vector):
    """Float32 bytes: 1.5 KB per file instead of roughly 8 KB of JSON text."""
    return np.asarray(vector, dtype=np.float32).tobytes() if vector is not None and len(vector) else None


def unpack_embedding(blob):
    return np.frombuffer(blob, dtype=np.float32) if blob else None


def init_db():
    """Create tables and upgrade databases made by version 1. Safe to call repeatedly."""
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS files (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                filename         TEXT NOT NULL,
                original_path    TEXT NOT NULL,
                destination_path TEXT,
                extension        TEXT,
                category         TEXT,
                file_size        INTEGER,
                file_hash        TEXT,
                is_duplicate     INTEGER DEFAULT 0,
                is_sensitive     INTEGER DEFAULT 0,
                sensitive_types  TEXT,
                embedding        BLOB,
                reason           TEXT,
                status           TEXT DEFAULT 'sorted',
                processed_at     TEXT DEFAULT (datetime('now'))
            );
            -- Journal of moves. A row is written before the file is touched.
            CREATE TABLE IF NOT EXISTS moves (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id   TEXT NOT NULL,
                file_id    INTEGER,
                kind       TEXT NOT NULL,
                src        TEXT NOT NULL,
                dest       TEXT NOT NULL,
                status     TEXT NOT NULL,
                record     TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS folders (
                name        TEXT PRIMARY KEY COLLATE NOCASE,
                description TEXT,
                embedding   BLOB
            );
            CREATE TABLE IF NOT EXISTS corrections (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                filename   TEXT NOT NULL,
                folder     TEXT NOT NULL,
                embedding  BLOB,
                created_at TEXT DEFAULT (datetime('now'))
            );
            -- Files that are still in place: previewed, waiting for the model, or needing review.
            CREATE TABLE IF NOT EXISTS pending (
                path       TEXT PRIMARY KEY,
                state      TEXT NOT NULL,
                folder     TEXT,
                reason     TEXT,
                file_hash  TEXT,
                analysis   TEXT NOT NULL,
                embedding  BLOB,
                updated_at TEXT DEFAULT (datetime('now'))
            );
            -- Files the user chose to leave alone. The inode tells them from a new file
            -- that later gets the same name.
            CREATE TABLE IF NOT EXISTS ignored (
                path  TEXT PRIMARY KEY,
                inode INTEGER NOT NULL
            );
            -- Text used to answer questions, by content, so it survives moves and renames.
            CREATE TABLE IF NOT EXISTS passages (
                id        INTEGER PRIMARY KEY,
                file_hash TEXT NOT NULL,
                position  INTEGER NOT NULL,
                text      TEXT NOT NULL,
                embedding BLOB
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS passage_words
                USING fts5(text, content='passages', content_rowid='id', tokenize='porter unicode61');
            CREATE TRIGGER IF NOT EXISTS passage_added AFTER INSERT ON passages BEGIN
                INSERT INTO passage_words(rowid, text) VALUES (new.id, new.text);
            END;
            CREATE TRIGGER IF NOT EXISTS passage_removed AFTER DELETE ON passages BEGIN
                INSERT INTO passage_words(passage_words, rowid, text) VALUES ('delete', old.id, old.text);
            END;
            CREATE TABLE IF NOT EXISTS reminders (
                file_id  INTEGER PRIMARY KEY,
                kind     TEXT NOT NULL,
                date     TEXT NOT NULL,
                notified INTEGER
            );
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(files)")}
        for name, kind in (("embedding", "BLOB"), ("reason", "TEXT"), ("status", "TEXT DEFAULT 'sorted'"),
                           ("encrypted", "INTEGER DEFAULT 0")):
            if name not in columns:
                conn.execute(f"ALTER TABLE files ADD COLUMN {name} {kind}")
        conn.executescript("""
            CREATE INDEX IF NOT EXISTS idx_files_hash ON files(file_hash);
            CREATE INDEX IF NOT EXISTS idx_files_time ON files(processed_at);
            CREATE INDEX IF NOT EXISTS idx_moves_file ON moves(file_id);
            CREATE INDEX IF NOT EXISTS idx_pending_hash ON pending(file_hash);
            CREATE INDEX IF NOT EXISTS idx_passages_hash ON passages(file_hash);
        """)
        _convert_json_embeddings(conn)


def _convert_json_embeddings(conn):
    # Version 1 stored vectors as JSON text.
    for row in conn.execute("SELECT id, embedding FROM files WHERE typeof(embedding)='text'").fetchall():
        try:
            blob = pack_embedding(json.loads(row["embedding"]))
        except (ValueError, TypeError):
            blob = None
        conn.execute("UPDATE files SET embedding=? WHERE id=?", (blob, row["id"]))


# ── files ────────────────────────────────────────────────────────────────────

def insert_file(record, conn=None):
    """Insert one sorted file and return its id."""
    def run(c):
        return c.execute("""
            INSERT INTO files (filename, original_path, destination_path, extension, category,
                file_size, file_hash, is_duplicate, is_sensitive, sensitive_types, embedding, reason, encrypted)
            VALUES (:filename, :original_path, :destination_path, :extension, :category,
                :file_size, :file_hash, :is_duplicate, :is_sensitive, :sensitive_types, :embedding, :reason, :encrypted)
        """, {"embedding": None, "reason": None, "encrypted": 0, **record}).lastrowid
    if conn is not None:
        return run(conn)
    with connect() as c:
        return run(c)


def get_files(limit=50, offset=0, folder=None):
    """Paginated history, newest first, without embeddings. `folder` shows one folder's files."""
    where, args = "", []
    if folder:
        where, args = "WHERE category=? COLLATE NOCASE AND COALESCE(status,'sorted')='sorted'", [folder]
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {FILE_COLUMNS} FROM files {where} ORDER BY processed_at DESC, id DESC LIMIT ? OFFSET ?",
            (*args, max(1, min(int(limit), 500)), max(0, int(offset)))).fetchall()
    return [dict(r) for r in rows]


def get_file(file_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    return dict(row) if row else None


def find_by_hash(file_hash):
    """Sorted files with identical content, oldest first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM files WHERE file_hash=? AND COALESCE(status,'sorted')='sorted' ORDER BY id",
            (file_hash,)).fetchall()
    return [dict(r) for r in rows]


def get_embedding_matrix():
    """(ids, folders, matrix) for every sorted, non-sensitive file that has an embedding."""
    with connect() as conn:
        rows = conn.execute("""
            SELECT id, category, is_sensitive, is_duplicate, embedding FROM files
            WHERE embedding IS NOT NULL AND COALESCE(status,'sorted')='sorted'
        """).fetchall()
    rows = [r for r in rows if len(r["embedding"]) == len(rows[0]["embedding"])]
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    matrix = np.frombuffer(b"".join(r["embedding"] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    return [dict(id=r["id"], folder=r["category"], is_sensitive=r["is_sensitive"],
                 is_duplicate=r["is_duplicate"]) for r in rows], matrix


def get_files_by_ids(ids):
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with connect() as conn:
        rows = conn.execute(f"SELECT {FILE_COLUMNS} FROM files WHERE id IN ({marks})", list(ids)).fetchall()
    return {r["id"]: dict(r) for r in rows}


def get_stats():
    """Aggregate counts for the dashboard. Undone files are not counted."""
    with connect() as conn:
        where = "COALESCE(status,'sorted')='sorted'"
        row = conn.execute(f"""
            SELECT COUNT(*) total, COALESCE(SUM(is_duplicate),0) duplicates,
                   COALESCE(SUM(is_sensitive),0) sensitive FROM files WHERE {where}""").fetchone()
        by_category = conn.execute(
            f"SELECT category, COUNT(*) count FROM files WHERE {where} GROUP BY category ORDER BY count DESC"
        ).fetchall()
    return {**dict(row), "by_category": {r["category"]: r["count"] for r in by_category}}


# ── moves ────────────────────────────────────────────────────────────────────

def begin_move(batch_id, kind, src, dest, file_id=None, record=None):
    """Write the intent to move before touching the file."""
    if record is not None:
        record = {k: v for k, v in record.items() if k != "embedding"}
    with connect() as conn:
        return conn.execute(
            "INSERT INTO moves (batch_id, file_id, kind, src, dest, status, record) VALUES (?,?,?,?,?,'pending',?)",
            (batch_id, file_id, kind, src, dest, json.dumps(record) if record else None)).lastrowid


def finish_sort(move_id, record):
    """Record a sorted file and close its journal entry in one transaction."""
    if record.get("is_sensitive"):  # Nothing from the content of a sensitive file is kept.
        record = {**record, "embedding": None}
    with connect() as conn:
        if record.get("is_sensitive"):
            conn.execute("DELETE FROM passages WHERE file_hash=?", (record["file_hash"],))
        file_id = insert_file(record, conn)
        conn.execute("UPDATE moves SET status='done', file_id=?, record=NULL WHERE id=?", (file_id, move_id))
        conn.execute("DELETE FROM pending WHERE path=?", (record["original_path"],))
        if record.get("reminder"):
            conn.execute("INSERT OR REPLACE INTO reminders (file_id, kind, date) VALUES (?,?,?)",
                         (file_id, *record["reminder"]))
    return file_id


def finish_refile(move_id, file_id, dest, folder, is_sensitive, encrypted=False):
    with connect() as conn:
        conn.execute("""UPDATE files SET destination_path=?, category=?, is_sensitive=?, is_duplicate=0,
                        status='sorted', encrypted=? WHERE id=?""",
                     (dest, folder, int(is_sensitive), int(encrypted), file_id))
        if is_sensitive:    # Nothing from the content of a sensitive file is kept.
            conn.execute("DELETE FROM passages WHERE file_hash=(SELECT file_hash FROM files WHERE id=?)", (file_id,))
            conn.execute("UPDATE files SET embedding=NULL WHERE id=?", (file_id,))
        conn.execute("UPDATE moves SET status='done' WHERE id=?", (move_id,))


def finish_protect(move_id, file_id, dest, encrypted):
    """The file was encrypted or decrypted without leaving its folder."""
    with connect() as conn:
        conn.execute("UPDATE files SET destination_path=?, encrypted=? WHERE id=?", (dest, int(encrypted), file_id))
        conn.execute("UPDATE moves SET status='done' WHERE id=?", (move_id,))


def finish_rename(move_id, file_id, dest, filename):
    with connect() as conn:
        conn.execute("UPDATE files SET destination_path=?, filename=? WHERE id=?", (dest, filename, file_id))
        conn.execute("UPDATE moves SET status='done' WHERE id=?", (move_id,))


def finish_undo(move_id, file_id, dest):
    with connect() as conn:
        conn.execute("UPDATE files SET status='undone', encrypted=0, destination_path=?, filename=? WHERE id=?",
                     (dest, os.path.basename(dest), file_id))
        conn.execute("UPDATE moves SET status='done' WHERE id=?", (move_id,))


def set_move_status(move_id, status):
    with connect() as conn:
        conn.execute("UPDATE moves SET status=? WHERE id=?", (status, move_id))


def pending_moves():
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM moves WHERE status='pending' ORDER BY id")]


def get_batches(limit=20):
    """Recent preview batches that still contain files to undo."""
    with connect() as conn:
        rows = conn.execute("""
            SELECT m.batch_id, COUNT(*) count, MAX(m.created_at) created_at
            FROM moves m JOIN files f ON f.id = m.file_id
            WHERE m.kind='sort' AND m.status='done' AND f.status='sorted' AND m.batch_id LIKE 'preview-%'
            GROUP BY m.batch_id ORDER BY created_at DESC LIMIT ?""", (limit,)).fetchall()
    return [dict(r) for r in rows]


def batch_file_ids(batch_id):
    with connect() as conn:
        rows = conn.execute("""
            SELECT f.id FROM moves m JOIN files f ON f.id=m.file_id
            WHERE m.batch_id=? AND m.kind='sort' AND m.status='done' AND f.status='sorted'
            ORDER BY m.id DESC""", (batch_id,)).fetchall()
    return [r["id"] for r in rows]


def get_protectable(encrypted):
    """Ids of files in Sensitive that are, or are not, encrypted."""
    with connect() as conn:
        return [r["id"] for r in conn.execute(
            "SELECT id FROM files WHERE COALESCE(status,'sorted')='sorted' AND COALESCE(encrypted,0)=? "
            "AND (? OR category='Sensitive')", (int(encrypted), int(encrypted)))]


# ── passages ─────────────────────────────────────────────────────────────────

# Only files that are still sorted, readable and not a second copy can give answers.
_ANSWERING = """JOIN files f ON f.id = (SELECT MIN(id) FROM files WHERE file_hash = p.file_hash
                AND COALESCE(status,'sorted')='sorted' AND is_sensitive=0 AND is_duplicate=0)"""


def has_passages(file_hash):
    with connect() as conn:
        return conn.execute("SELECT 1 FROM passages WHERE file_hash=? LIMIT 1", (file_hash,)).fetchone() is not None


def put_passages(file_hash, pieces):
    with connect() as conn:
        conn.execute("DELETE FROM passages WHERE file_hash=?", (file_hash,))
        conn.executemany("INSERT INTO passages (file_hash, position, text, embedding) VALUES (?,?,?,?)",
                         [(file_hash, *p) for p in pieces])


def get_passage_matrix():
    with connect() as conn:
        rows = conn.execute(f"SELECT p.id, p.embedding FROM passages p {_ANSWERING} "
                            "WHERE p.embedding IS NOT NULL").fetchall()
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    matrix = np.frombuffer(b"".join(r["embedding"] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    return [r["id"] for r in rows], matrix


def search_passages(words, limit):
    """Passage ids that share words with the question, best first."""
    if not words:
        return []
    query = " OR ".join('"' + w.replace('"', "") + '"' for w in words[:20])
    with connect() as conn:
        return [r["id"] for r in conn.execute(
            f"SELECT p.id FROM passage_words w JOIN passages p ON p.id=w.rowid {_ANSWERING} "
            "WHERE passage_words MATCH ? ORDER BY bm25(passage_words) LIMIT ?", (query, limit))]


def get_passages(ids):
    """Passages with their files, in the order of `ids`."""
    marks = ",".join("?" * len(ids))
    with connect() as conn:
        rows = {r["id"]: dict(r) for r in conn.execute(
            f"SELECT p.id, p.text, f.id file_id, f.filename, f.category FROM passages p {_ANSWERING} "
            f"WHERE p.id IN ({marks})", list(ids))}
    return [rows[i] for i in ids if i in rows]


def clean_passages(keep_any=True):
    """Drop text of files that were never sorted or are gone from the list; all of it if not keep_any."""
    with connect() as conn:
        conn.execute("DELETE FROM passages WHERE ? = 0 OR file_hash NOT IN ("
                     "SELECT file_hash FROM files WHERE file_hash IS NOT NULL AND is_sensitive=0 "
                     "AND COALESCE(status,'sorted')='sorted' "
                     "UNION SELECT file_hash FROM pending WHERE file_hash IS NOT NULL)", (int(keep_any),))


# ── reminders ────────────────────────────────────────────────────────────────

def get_reminders():
    """Dates of files that are still sorted, soonest first."""
    with connect() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT r.file_id id, r.kind, r.date, r.notified, f.filename, f.category, f.is_sensitive,
                   f.destination_path, f.encrypted
            FROM reminders r JOIN files f ON f.id=r.file_id
            WHERE COALESCE(f.status,'sorted')='sorted' ORDER BY r.date, f.filename""")]


def set_reminder(file_id, kind, day):
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO reminders (file_id, kind, date) VALUES (?,?,?)", (file_id, kind, day))


def mark_notified(file_id, days):
    with connect() as conn:
        conn.execute("UPDATE reminders SET notified=? WHERE file_id=?", (days, file_id))


def delete_reminder(file_id):
    with connect() as conn:
        conn.execute("DELETE FROM reminders WHERE file_id=?", (file_id,))


# ── folders and corrections ──────────────────────────────────────────────────

def upsert_folder(name, description="", embedding=None):
    with connect() as conn:
        conn.execute("""INSERT INTO folders (name, description, embedding) VALUES (?,?,?)
                        ON CONFLICT(name) DO NOTHING""", (name, description, pack_embedding(embedding)))


def get_folders():
    with connect() as conn:
        rows = conn.execute("SELECT name, description, embedding FROM folders ORDER BY name").fetchall()
        used = {r[0].lower() for r in conn.execute(
            "SELECT DISTINCT category FROM files WHERE COALESCE(status,'sorted')='sorted' AND category IS NOT NULL "
            "UNION SELECT DISTINCT folder FROM pending WHERE folder IS NOT NULL")}
    return [dict(r, in_use=r["name"].lower() in used) for r in rows]


def delete_folder(name):
    with connect() as conn:
        conn.execute("DELETE FROM folders WHERE name=?", (name,))


def add_correction(filename, folder, embedding):
    with connect() as conn:
        conn.execute("INSERT INTO corrections (filename, folder, embedding) VALUES (?,?,?)",
                     (filename, folder, embedding))


def get_corrections(limit=500):
    with connect() as conn:
        rows = conn.execute(
            "SELECT filename, folder, embedding FROM corrections ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# ── pending and ignored files ────────────────────────────────────────────────

def put_pending(path, state, folder, reason, file_hash, analysis, embedding=None):
    with connect() as conn:
        conn.execute("""INSERT OR REPLACE INTO pending
            (path, state, folder, reason, file_hash, analysis, embedding) VALUES (?,?,?,?,?,?,?)""",
            (path, state, folder, reason, file_hash, json.dumps(analysis), embedding))


def get_pending(states=None):
    with connect() as conn:
        if states:
            marks = ",".join("?" * len(states))
            rows = conn.execute(
                f"SELECT * FROM pending WHERE state IN ({marks}) ORDER BY folder, path", list(states)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM pending ORDER BY path").fetchall()
    return [dict(r, analysis=json.loads(r["analysis"])) for r in rows]


def get_pending_one(path):
    with connect() as conn:
        row = conn.execute("SELECT * FROM pending WHERE path=?", (path,)).fetchone()
    return dict(row, analysis=json.loads(row["analysis"])) if row else None


def pending_counts():
    with connect() as conn:
        return {r["state"]: r["n"] for r in conn.execute(
            "SELECT state, COUNT(*) n FROM pending GROUP BY state")}


def delete_pending(path):
    with connect() as conn:
        conn.execute("DELETE FROM pending WHERE path=?", (path,))


def clear_pending(state):
    with connect() as conn:
        conn.execute("DELETE FROM pending WHERE state=?", (state,))


def ignore_files(entries):
    """entries: iterable of (path, inode)."""
    with connect() as conn:
        conn.executemany("INSERT OR REPLACE INTO ignored (path, inode) VALUES (?,?)", list(entries))


def is_ignored(path, inode):
    with connect() as conn:
        row = conn.execute("SELECT inode FROM ignored WHERE path=?", (path,)).fetchone()
    return row is not None and row["inode"] == inode


def unignore(path):
    with connect() as conn:
        conn.execute("DELETE FROM ignored WHERE path=?", (path,))
