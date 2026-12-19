"""Pipeline, preview, undo and crash safety, with a fake model."""
import json
import os
import shutil
import sqlite3
import threading
import time

import pytest
from PIL import Image

from backend.ai.engine import EngineError
from backend.config.settings import load_settings
from backend.database import db
from backend.watcher.file_watcher import _should_skip
from conftest import FakeEngine

RESUME = "Asha Sharma resume. asha@example.com 555-867-5309. Work experience: engineer."


def put(folder, name, content="some words about quarterly business"):
    path = folder / name
    path.write_text(content)
    return str(path)


def tree(out):
    return {d.name: sorted(os.listdir(d)) for d in out.iterdir() if d.is_dir()} if out.exists() else {}


def wait_until(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("name,skipped", [
    ("a.crdownload", True), ("photo.jpg.part", True), ("a.tmp", True), (".com.brave.Browser.x", True),
    (".DS_Store", True), ("~$report.docx", True), ("report.pdf", False), ("photo.jpg", False)])
def test_should_skip(name, skipped):
    assert _should_skip("/tmp/" + name) is skipped


class TestSorting:
    def test_model_chooses_the_folder(self, env):
        watcher, watch, out = env
        watcher.engine.answer = FakeEngine.reply("Insurance")
        watcher._process_file(put(watch, "policy.txt", "sum insured and premium"))
        assert tree(out) == {"Insurance": ["policy.txt"]}
        assert db.get_files()[0]["reason"] == "because"

    @pytest.mark.parametrize("name,folder", [
        ("a.mp4", "Videos"), ("a.mp3", "Audio"), ("a.zip", "Archives"), ("a.dmg", "Installers")])
    def test_media_needs_no_model(self, env, name, folder):
        watcher, watch, out = env
        watcher._process_file(put(watch, name))
        assert tree(out) == {folder: [name]} and not watcher.engine.calls

    def test_photo_and_screenshot(self, env):
        watcher, watch, out = env
        Image.new("RGB", (800, 600), (9, 9, 9)).save(watch / "p.jpg")
        Image.new("RGB", (800, 600), (9, 9, 8)).save(watch / "Screenshot 1.png")
        for name in ("p.jpg", "Screenshot 1.png"):
            watcher._process_file(str(watch / name))
        assert tree(out) == {"Photos": ["p.jpg"], "Screenshots": ["Screenshot 1.png"]}

    def test_image_with_text_goes_to_the_model(self, env, monkeypatch):
        watcher, watch, out = env
        monkeypatch.setattr(watcher.ocr_extractor, "extract_text", lambda p: "Store receipt, total 42.00, thank you for shopping")
        watcher.engine.answer = FakeEngine.reply("Receipts")
        Image.new("RGB", (800, 600)).save(watch / "IMG_1.jpg")
        watcher._process_file(str(watch / "IMG_1.jpg"))
        assert tree(out) == {"Receipts": ["IMG_1.jpg"]}

    def test_resume_with_contact_details_is_sorted_normally(self, env):
        watcher, watch, out = env
        watcher.engine.answer = FakeEngine.reply("Resumes")
        watcher._process_file(put(watch, "cv.txt", RESUME))
        assert tree(out) == {"Resumes": ["cv.txt"]}
        assert json.loads(db.get_files()[0]["sensitive_types"]) == ["email", "phone"]

    def test_resume_with_ssn_is_sensitive_and_never_reaches_the_model(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "cv.txt", RESUME + " SSN 123-45-6789"))
        assert tree(out) == {"Sensitive": ["cv.txt"]} and not watcher.engine.calls
        assert db.get_embedding_matrix()[0] == []

    def test_sensitive_file_with_email_only_is_not_sensitive(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "contact.txt", "john.doe@example.com 555-867-5309"))
        assert tree(out) == {"Reports": ["contact.txt"]}

    def test_model_can_flag_sensitive(self, env):
        watcher, watch, out = env
        watcher.engine.answer = FakeEngine.reply("Identity", sensitive=True)
        watcher._process_file(put(watch, "id.txt"))
        assert tree(out) == {"Sensitive": ["id.txt"]}

    @pytest.mark.parametrize("answer", [
        EngineError("timeout"), "garbage", FakeEngine.reply("X", unsure=True), FakeEngine.reply("../..")])
    def test_failed_or_unsure_model_leaves_the_file(self, env, answer):
        watcher, watch, out = env
        watcher.engine.answer = answer
        path = put(watch, "a.txt")
        watcher._process_file(path)
        assert os.path.exists(path) and tree(out) == {}
        assert watcher.status()["review"] == 1

    def test_damaged_document_goes_to_review(self, env):
        watcher, watch, out = env
        path = put(watch, "broken.pdf", "not a pdf")
        watcher._process_file(path)
        assert os.path.exists(path) and watcher.status()["review"] == 1

    def test_waits_for_the_model_then_sorts(self, env):
        watcher, watch, out = env
        watcher.engine.ready = False
        path = put(watch, "a.txt")
        watcher._process_file(path)
        assert os.path.exists(path) and watcher.status()["waiting"] == 1
        watcher.engine.ready = True
        watcher._start_watching()
        watcher.retry_pending()
        assert wait_until(lambda: tree(out) == {"Reports": ["a.txt"]})
        assert watcher.status()["waiting"] == 0

    def test_empty_file_is_left_alone(self, env):
        watcher, watch, out = env
        path = put(watch, "empty.txt", "")
        os.utime(path, (1, 1))
        watcher._process_file(path)
        assert os.path.exists(path) and tree(out) == {}

    def test_symlink_is_left_alone(self, env, tmp_path):
        watcher, watch, out = env
        target = put(tmp_path, "real.txt")
        (watch / "link.txt").symlink_to(target)
        watcher._process_file(str(watch / "link.txt"))
        assert tree(out) == {} and os.path.exists(target)

    def test_live_watching(self, env):
        watcher, watch, out = env
        watcher._start_watching()
        put(watch, "new.txt")
        (watch / "dl.part").write_text("finished download text")
        os.rename(watch / "dl.part", watch / "dl.txt")
        assert wait_until(lambda: tree(out) == {"Reports": ["dl.txt", "new.txt"]})


class TestDuplicates:
    def test_duplicate_skips_ocr_and_model(self, env, monkeypatch):
        watcher, watch, out = env
        watcher._process_file(put(watch, "a.txt", "same"))
        calls = len(watcher.engine.calls)
        monkeypatch.setattr(watcher, "_read", lambda *a: pytest.fail("should not be read"))
        watcher._process_file(put(watch, "b.txt", "same"))
        assert tree(out) == {"Reports": ["a.txt"], "Duplicates": ["b.txt"]}
        assert len(watcher.engine.calls) == calls

    def test_not_a_duplicate_once_the_original_is_gone(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "a.txt", "same"))
        os.remove(out / "Reports" / "a.txt")
        watcher._process_file(put(watch, "b.txt", "same"))
        assert tree(out) == {"Reports": ["b.txt"]} and len(watcher.engine.calls) == 1

    def test_identical_files_together(self, env):
        watcher, watch, out = env
        paths = [put(watch, f"{i}.txt", "same") for i in range(5)]
        threads = [threading.Thread(target=watcher._process_file, args=(p,)) for p in paths]
        [t.start() for t in threads], [t.join() for t in threads]
        assert len(tree(out)["Reports"]) == 1 and len(tree(out)["Duplicates"]) == 4


class TestSafety:
    def test_same_name_never_overwrites(self, env, tmp_path):
        watcher, watch, out = env
        organizer = watcher.file_organizer
        sources = []
        for i in range(8):
            (tmp_path / f"s{i}").mkdir()
            sources.append(put(tmp_path / f"s{i}", "same.txt", f"content {i}"))
        record = {"extension": ".txt", "file_size": 1, "file_hash": "h", "is_duplicate": 0,
                  "is_sensitive": 0, "sensitive_types": "[]"}
        threads = [threading.Thread(target=organizer.sort, args=(s, "X", record)) for s in sources]
        [t.start() for t in threads], [t.join() for t in threads]
        assert {(out / "X" / n).read_text() for n in tree(out)["X"]} == {f"content {i}" for i in range(8)}

    @pytest.mark.parametrize("folder", ["", "..", "a/b", "/etc"])
    def test_bad_folder_is_refused(self, env, folder):
        watcher, watch, _ = env
        path = put(watch, "a.txt")
        with pytest.raises(ValueError):
            watcher.file_organizer.sort(path, folder, {})
        assert os.path.exists(path)

    def test_symlinked_folder_is_refused(self, env, tmp_path):
        watcher, watch, out = env
        out.mkdir()
        (tmp_path / "elsewhere").mkdir()
        (out / "Evil").symlink_to(tmp_path / "elsewhere")
        with pytest.raises(ValueError):
            watcher.file_organizer.sort(put(watch, "a.txt"), "Evil", {})

    def test_crash_after_move_is_repaired(self, env, monkeypatch):
        watcher, watch, out = env
        with monkeypatch.context() as m:
            m.setattr(db, "finish_sort", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("power loss")))
            analysis = watcher.analyse(put(watch, "a.txt"))
            with pytest.raises(sqlite3.OperationalError):
                watcher.apply(analysis)
        assert db.get_files() == [] and tree(out) == {"Reports": ["a.txt"]}
        watcher.file_organizer.reconcile()
        row = db.get_files()[0]
        assert row["category"] == "Reports" and not db.pending_moves()
        assert watcher.undo_files([row["id"]])["restored"] == 1

    def test_crash_during_copy_keeps_the_original(self, env):
        watcher, watch, out = env
        src, dest = put(watch, "a.txt"), str(out / "X" / "a.txt")
        os.makedirs(out / "X")
        db.begin_move("b", "sort", src, dest, record={"filename": "a.txt"})
        open(dest + ".omnisort-partial", "w").write("half")
        watcher.file_organizer.reconcile()
        assert os.path.exists(src) and tree(out) == {"X": []} and db.get_files() == []

    def test_move_to_another_disk(self, env, monkeypatch):
        watcher, watch, out = env
        path = put(watch, "a.txt", "content")
        real, first = os.stat, {"x": True}  # Only the first check of the source sees another disk.

        monkeypatch.setattr("backend.organizer.file_organizer.os.stat",
                            lambda p, **k: real("/dev") if str(p) == path and first.pop("x", False) else real(p, **k))
        watcher.file_organizer._move(0, path, str(watch / "b.txt"))
        assert os.listdir(watch) == ["b.txt"]


class TestPreviewAndUndo:
    def preview(self, watcher):
        watcher.start_preview()
        watcher._preview_thread.join(30)
        return {os.path.basename(r["path"]): r for r in db.get_pending(["preview"])}

    def test_preview_changes_nothing_and_unticked_files_stay(self, env):
        watcher, watch, out = env
        for name in ("a.txt", "b.txt", "c.txt"):
            put(watch, name, "text of " + name[0] * 5)
        put(watch, "copy.txt", "text of aaaaa")
        items = self.preview(watcher)
        assert len(os.listdir(watch)) == 4 and tree(out) == {}
        assert items["copy.txt"]["folder"] == "Duplicates"

        result = watcher.apply_preview([
            {"path": str(watch / "a.txt")}, {"path": str(watch / "b.txt"), "folder": "My Choice"}])
        assert result["moved"] == 2 and not result["failed"]
        assert tree(out) == {"Reports": ["a.txt"], "My Choice": ["b.txt"]}
        # The choice is remembered, and the files left out are not picked up later.
        assert db.get_corrections()[0]["folder"] == "My Choice"
        put(watch, "later.txt", "arrived later")
        assert wait_until(lambda: "later.txt" in tree(out)["Reports"])
        assert sorted(os.listdir(watch)) == ["c.txt", "copy.txt"]

        assert watcher.undo_files(db.batch_file_ids(result["batch_id"]))["restored"] == 2
        assert sorted(os.listdir(watch)) == ["a.txt", "b.txt", "c.txt", "copy.txt"]
        assert tree(out) == {"Reports": ["later.txt"]}

    def test_changed_file_is_not_moved(self, env):
        watcher, watch, out = env
        path = put(watch, "a.txt")
        self.preview(watcher)
        put(watch, "a.txt", "entirely different now")
        result = watcher.apply_preview([{"path": path}])
        assert result["moved"] == 0 and len(result["failed"]) == 1 and os.path.exists(path)

    def test_undo_keeps_a_new_file_with_the_old_name(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "a.txt", "old"))
        put(watch, "a.txt", "new")
        watcher.undo_files([db.get_files()[0]["id"]])
        assert (watch / "a.txt").read_text() == "new" and (watch / "a_1.txt").read_text() == "old"

    def test_undone_file_is_not_sorted_again(self, env):
        watcher, watch, out = env
        path = put(watch, "a.txt")
        watcher._process_file(path)
        watcher.undo_files([db.get_files()[0]["id"]])
        watcher._process_file(path)
        assert os.path.exists(path) and watcher.undo_files([1])["restored"] == 0
        assert db.get_stats()["total"] == 0

    def test_change_folder_and_review(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "a.txt"))
        watcher.change_folder(1, "Taxes")
        assert tree(out) == {"Taxes": ["a.txt"]}
        watcher.engine.answer = EngineError("x")
        path = put(watch, "b.txt", "other")
        watcher._process_file(path)
        watcher.resolve(path, "taxes")
        assert tree(out) == {"Taxes": ["a.txt", "b.txt"]} and watcher.status()["review"] == 0

    def test_new_watch_folder_does_not_move_existing_files(self, env, tmp_path):
        watcher, watch, out = env
        extra = tmp_path / "extra"
        extra.mkdir()
        put(extra, "old.txt")
        watcher.update_settings({"watch_folders": [str(watch), str(extra)]})
        put(extra, "new.txt", "fresh")
        assert wait_until(lambda: tree(out) == {"Reports": ["new.txt"]})
        assert os.listdir(extra) == ["old.txt"]


def test_missed_file_is_found_later(env, monkeypatch):
    watcher, watch, out = env
    monkeypatch.setattr("backend.watcher.file_watcher.RESCAN_SECONDS", 0.2)
    monkeypatch.setattr(watcher, "on_created", lambda event: None)  # The file event is lost.
    monkeypatch.setattr(watcher, "on_moved", lambda event: None)
    watcher._start_watching()
    time.sleep(0.3)
    (watch / "late.txt").write_text("quarterly report")
    deadline = time.time() + 15
    while (watch / "late.txt").exists() and time.time() < deadline:
        time.sleep(0.05)
    assert (out / "Reports" / "late.txt").exists()


def test_version_1_database_is_upgraded(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.execute("""CREATE TABLE files (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL,
            original_path TEXT NOT NULL, destination_path TEXT, extension TEXT, category TEXT, file_size INTEGER,
            file_hash TEXT, is_duplicate INTEGER DEFAULT 0, is_sensitive INTEGER DEFAULT 0, sensitive_types TEXT,
            embedding TEXT, processed_at TEXT DEFAULT (datetime('now')))""")
        conn.execute("INSERT INTO files (filename, original_path, category, embedding) VALUES ('a','/a','Legal','[0.5, 1.0]')")
        conn.execute("INSERT INTO files (filename, original_path, embedding) VALUES ('b','/b','broken')")
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()
    rows, matrix = db.get_embedding_matrix()
    assert len(rows) == 1 and matrix.tolist() == [[0.5, 1.0]]
    assert db.get_stats()["total"] == 2


def test_old_rules_become_instructions(tmp_path):
    os.makedirs(tmp_path / "data")
    (tmp_path / "data" / "settings.yaml").write_text('custom_rules:\n  - folder: Bank\n    keywords: ["HDFC", "SBI"]\n')
    assert load_settings()["instructions"] == ['Use the folder "Bank" for files about: HDFC, SBI.']


def test_damaged_settings_fall_back_to_defaults(tmp_path):
    os.makedirs(tmp_path / "data")
    (tmp_path / "data" / "settings.yaml").write_text("a: [unclosed")
    assert load_settings()["setup_complete"] is False
