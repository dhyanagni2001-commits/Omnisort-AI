"""Clear names for files with unclear ones, with a fake model."""
import os

import pytest

from backend.ai.engine import EngineError
from backend.classifier.file_namer import FileNamer, clean_stem, drop_unsupported, has_clear_name
from backend.database import db
from conftest import FakeEngine
from test_watcher import put, tree

BILL = "Northwind Energy. Your electric bill for March 2026. Account 99887766. Total due 84.10 by 14 April."


def answers(watcher, name, folder="Utilities"):
    """The fake model gives `name` to naming requests and `folder` to sorting requests."""
    watcher.engine.answer = lambda prompt: (
        name if isinstance(name, Exception) else {"name": name}) if prompt.endswith("Name this file.") \
        else FakeEngine.reply(folder)


@pytest.mark.parametrize("name,clear", [
    ("scan_0042.pdf", False), ("IMG_2211.heic", False), ("Document (3).docx", False), ("9f8a6c1e77b2.pdf", False),
    ("CamScanner 12-03-2025.pdf", False), ("WhatsApp Image 2025-01-01.jpg", False), ("a.pdf", False),
    ("3f2504e0-4f89-41d3-9a0c-0305e82c3301.pdf", False), ("lecture3.pdf", True), ("Tax Return 2024.pdf", True),
    ("facade.pdf", True), ("保险单.pdf", True), ("résumé.pdf", True)])
def test_clear_names(name, clear):
    assert has_clear_name(name) is clear


@pytest.mark.parametrize("raw,expected", [
    ("Electric Bill.pdf", "Electric Bill"), ("../../etc/passwd", "etc passwd"), ("a/b:c", "a b c"), (" . ", None),
    (".hidden", "hidden"), ("Award For First Place In The", "Award For First Place"), ("word " * 30, "word word word word word word word word word word word word")])
def test_clean_stem(raw, expected):
    assert clean_stem(raw, ".pdf") == expected


def test_invented_dates_and_long_numbers_are_dropped():
    assert drop_unsupported("Electric Bill March 2026", BILL) == "Electric Bill March 2026"
    assert drop_unsupported("Electric Bill June 2019 99887766", BILL) == "Electric Bill"


@pytest.mark.parametrize("reply", ["not json", {"other": 1}, {"name": "scan 12"}, {"name": "///"}, EngineError("x")])
def test_bad_answers_keep_the_name(reply):
    engine = FakeEngine()
    engine.answer = reply
    assert FileNamer(engine).suggest("scan_1.pdf", "", BILL) is None


class TestPipeline:
    def test_renamed_then_undone(self, env):
        watcher, watch, out = env
        answers(watcher, "Electric Bill Northwind Energy March 2026")
        path = put(watch, "scan_0042.txt", BILL)
        watcher._process_file(path)
        assert tree(out) == {"Utilities": ["Electric Bill Northwind Energy March 2026.txt"]}
        row = db.get_files()[0]
        assert row["filename"] == "Electric Bill Northwind Energy March 2026.txt" and row["original_path"] == path
        watcher.undo_files([row["id"]])
        assert os.listdir(watch) == ["scan_0042.txt"]
        assert db.get_files()[0]["filename"] == "scan_0042.txt"

    def test_clear_name_asks_nothing_extra(self, env):
        watcher, watch, out = env
        answers(watcher, "Something Else")
        watcher._process_file(put(watch, "power company letter.txt", BILL))
        assert tree(out) == {"Utilities": ["power company letter.txt"]} and len(watcher.engine.calls) == 1

    def test_setting_off(self, env):
        watcher, watch, out = env
        watcher.config["rename_unclear"] = False
        answers(watcher, "Electric Bill")
        watcher._process_file(put(watch, "scan_1.txt", BILL))
        assert tree(out) == {"Utilities": ["scan_1.txt"]}

    def test_failed_naming_still_sorts(self, env):
        watcher, watch, out = env
        answers(watcher, EngineError("x"))
        watcher._process_file(put(watch, "scan_1.txt", BILL))
        assert tree(out) == {"Utilities": ["scan_1.txt"]}

    def test_sensitive_and_duplicate_files_keep_their_names(self, env):
        watcher, watch, out = env
        answers(watcher, "Electric Bill")
        watcher._process_file(put(watch, "scan_1.txt", BILL))
        watcher._process_file(put(watch, "scan_2.txt", BILL))
        watcher._process_file(put(watch, "scan_3.txt", "Employee SSN: 536-22-1845 and some more words to read here"))
        assert tree(out) == {"Utilities": ["Electric Bill.txt"], "Duplicates": ["scan_2.txt"],
                             "Sensitive": ["scan_3.txt"]}

    def test_same_suggestion_never_overwrites(self, env):
        watcher, watch, out = env
        answers(watcher, "Electric Bill")
        for n in (1, 2):
            watcher._process_file(put(watch, f"scan_{n}.txt", f"{BILL} Page {n}"))
        assert tree(out) == {"Utilities": ["Electric Bill.txt", "Electric Bill_1.txt"]}

    @pytest.mark.parametrize("folder,name,expected", [
        ("Utilities", None, "Electric Bill.txt"), ("Utilities", "scan_1.txt", "scan_1.txt"),
        ("Utilities", "../Power.exe", "Power.exe.txt"), ("Sensitive", None, "scan_1.txt")])
    def test_preview_choices(self, env, folder, name, expected):
        watcher, watch, out = env
        answers(watcher, "Electric Bill")
        path = put(watch, "scan_1.txt", BILL)
        watcher.start_preview()
        watcher._preview_thread.join()
        assert os.listdir(watch) == ["scan_1.txt"]
        watcher.apply_preview([{"path": path, "folder": folder, "name": name}])
        assert tree(out) == {folder: [expected]}

    def test_rename_by_the_user(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "power letter.txt", BILL))
        watcher.rename(1, "Power")
        assert tree(out) == {"Reports": ["Power.txt"]} and db.get_file(1)["filename"] == "Power.txt"
        with pytest.raises(ValueError):
            watcher.rename(1, "///")

    def test_interrupted_rename_is_repaired(self, env, monkeypatch):
        watcher, watch, out = env
        watcher._process_file(put(watch, "power letter.txt", BILL))
        with monkeypatch.context() as m:
            m.setattr(db, "finish_rename", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
            with pytest.raises(KeyboardInterrupt):
                watcher.rename(1, "Power")
        watcher.file_organizer.reconcile()
        assert db.get_file(1)["destination_path"] == str(out / "Reports" / "Power.txt")
        assert not db.pending_moves()
