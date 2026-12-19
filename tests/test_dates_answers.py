"""Expiry dates and answers from files, with a fake model."""
from datetime import date

import pytest

from backend.answers.answers import MAX_PASSAGES, Answerer, quote_is_real, split_passages
from backend.database import db
from backend.reminders.dates import DateFinder, find_dates, labelled_date, machine_readable_expiry
from backend.watcher.file_watcher import FileWatcher
from conftest import FakeEngine, fake_vectors
from test_watcher import put, tree

TODAY = date(2026, 6, 1)
POLICY = "Harbor Mutual car insurance policy for a blue hatchback. Period of cover: 2 July 2026 to 1 July 2031. Excess 250."
PASSPORT = ("PASSPORT\nP<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F3104150ZE184226B<<<<<10\n")


@pytest.fixture(autouse=True)
def vectors(monkeypatch):
    monkeypatch.setattr("backend.answers.answers.embed_texts", fake_vectors)
    monkeypatch.setattr("backend.answers.answers.embed_text", lambda t: fake_vectors([t])[0])


@pytest.mark.parametrize("text,day_first,expected", [
    ("2027-03-04", False, "2027-03-04"), ("4 March 2027", False, "2027-03-04"), ("March 4th, 2027", False, "2027-03-04"),
    ("04-Mar-2027", False, "2027-03-04"), ("03/04/2027", False, "2027-03-04"), ("03/04/2027", True, "2027-04-03"),
    ("25/03/2027", False, "2027-03-25"), ("04.03.2027", False, "2027-03-04"), ("valid to February 2028", False, "2028-02-29")])
def test_find_dates(text, day_first, expected):
    assert [d[0].isoformat() for d in find_dates(text, day_first)] == [expected]


@pytest.mark.parametrize("text", ["31/02/2027", "version 1.2.2027.4 of 99/99/2027", "12345/06/20278", "may 2 people 2027"])
def test_not_dates(text):
    assert find_dates(text) == []


def test_one_clear_date_settles_the_order_for_the_document():
    assert [d[0].isoformat() for d in find_dates("From 25/03/2027 to 04/05/2028")] == ["2027-03-25", "2028-05-04"]


def test_passport_expiry_needs_a_valid_check_digit():
    assert machine_readable_expiry(PASSPORT) == date(2031, 4, 15)
    assert machine_readable_expiry(PASSPORT.replace("3104150", "3104158")) is None


def test_labelled_dates():
    assert labelled_date("Date of issue 01 May 2021. Date of expiry 30 April 2031", TODAY) == ("expires", date(2031, 4, 30))
    assert labelled_date("Conference on 3 May 2031", TODAY) is None
    assert labelled_date("Expired 3 May 2020", TODAY) is None


class TestDateFinder:
    def test_model_picks_from_the_list(self):
        engine = FakeEngine()
        engine.answer = {"kind": "expires", "number": 2}
        assert DateFinder(engine).find("policy.pdf", POLICY, today=TODAY) == ("expires", date(2031, 7, 1))

    @pytest.mark.parametrize("reply", [{"kind": "none", "number": 1}, {"kind": "expires", "number": 9}, "junk", {}])
    def test_no_reminder(self, reply):
        engine = FakeEngine()
        engine.answer = reply
        assert DateFinder(engine).find("policy.pdf", POLICY, today=TODAY) is None

    def test_model_is_not_asked_without_a_future_date_or_for_sensitive_files(self):
        engine = FakeEngine()
        assert DateFinder(engine).find("a.txt", "Written on 3 May 2019.", today=TODAY) is None
        assert DateFinder(engine).find("p.jpg", PASSPORT, sensitive=True, today=TODAY) == ("expires", date(2031, 4, 15))
        assert engine.calls == []


def replies(folder="Insurance", **other):
    """Answer each kind of request by what its prompt contains."""
    def answer(prompt):
        if "The owner's question:" in prompt:
            return other.get("ask", {"source": 0, "quote": "", "answer": ""})
        if "\nDates:\n" in prompt:
            return other.get("date", {"kind": "none", "number": 0})
        return FakeEngine.reply(folder)
    return answer


class TestReminders:
    def test_sorted_file_gets_a_date_and_notices(self, env):
        watcher, watch, out = env
        watcher.engine.answer = replies(date={"kind": "expires", "number": 1})
        watcher._process_file(put(watch, "my policy.txt", POLICY))
        [row] = db.get_reminders()
        assert (row["kind"], row["date"], row["filename"]) == ("expires", "2031-07-01", "my policy.txt")
        days = lambda *d: [n["days"] for n in watcher.due_notices(date(*d))]
        assert days(2031, 1, 1) == [] and days(2031, 6, 1) == [30] and days(2031, 6, 2) == []
        assert days(2031, 6, 20) == [11] and days(2031, 7, 1) == [0] and days(2031, 7, 1) == [] and days(2031, 7, 2) == []
        watcher.set_reminder(row["id"], "renews", "2032-01-05")
        assert [n["days"] for n in watcher.due_notices(date(2032, 1, 5))] == [0]
        with pytest.raises(ValueError):
            watcher.set_reminder(row["id"], "renews", "soon")
        watcher.undo_files([row["id"]])
        assert db.get_reminders() == []

    def test_passport_is_not_named_in_the_notice(self, env):
        watcher, watch, out = env
        watcher._process_file(put(watch, "anna.txt", PASSPORT))
        assert tree(out) == {"Sensitive": ["anna.txt"]}
        assert [n["name"] for n in watcher.due_notices(date(2031, 4, 10))] == ["A sensitive file"]
        assert watcher.engine.calls == []

    def test_survives_the_preview(self, env):
        watcher, watch, out = env
        watcher.engine.answer = replies(date={"kind": "expires", "number": 1})
        path = put(watch, "my policy.txt", POLICY)
        watcher.start_preview()
        watcher._preview_thread.join()
        assert db.get_reminders() == []
        watcher.apply_preview([{"path": path, "folder": "Insurance"}])
        assert len(db.get_reminders()) == 1 and db.has_passages(db.get_file(1)["file_hash"])

    def test_off(self, env):
        watcher, watch, out = env
        watcher.config["reminders"] = False
        watcher.engine.answer = replies(date={"kind": "expires", "number": 1})
        watcher._process_file(put(watch, "my policy.txt", POLICY))
        assert db.get_reminders() == [] and watcher.due_notices() == []


def test_split_passages():
    text = " ".join(f"Sentence number {i} says something." for i in range(400))
    pieces = split_passages(text)
    assert all(len(p) <= 900 for p in pieces) and len(pieces) <= MAX_PASSAGES
    for i in range(400):
        assert any(f"number {i} says" in p for p in pieces)
    assert split_passages("") == [] and split_passages("x" * 5000)


def test_quotes():
    assert quote_is_real("cover:  2 JULY", "Period of cover: 2 July 2026")
    assert not quote_is_real("2 August", "Period of cover: 2 July 2026") and not quote_is_real("", "text")


class TestAnswers:
    def sort(self, env, **kw):
        watcher, watch, out = env
        watcher.engine.answer = replies(**kw)
        watcher._process_file(put(watch, "my policy.txt", POLICY))
        watcher._process_file(put(watch, "soup.txt", "Lentil soup recipe. Simmer lentils with onion and cumin for forty minutes."))
        return watcher

    def test_answer_with_proof(self, env):
        watcher = self.sort(env, ask={"source": 1, "quote": "Period of cover: 2 July 2026 to 1 July 2031", "answer": "It ends on 1 July 2031."})
        result = watcher.answerer.ask("When does my car insurance end?")
        assert result["answer"] == "It ends on 1 July 2031." and result["file_id"] == 1

    def test_wrong_passage_number_is_corrected(self, env):
        watcher = self.sort(env, ask={"source": 2, "quote": "Excess 250", "answer": "The excess is 250."})
        assert watcher.answerer.ask("car insurance excess or lentil soup onion?")["file_id"] == 1

    @pytest.mark.parametrize("reply", [
        {"source": 1, "quote": "Cover ends in August 2040", "answer": "August 2040"}, {"source": 0, "quote": "", "answer": "Maybe"}, "junk"])
    def test_unproven_answers_are_not_shown(self, env, reply):
        assert self.sort(env, ask=reply).answerer.ask("When does my car insurance end?")["answer"] is None

    def test_invented_figures_are_replaced_by_the_quotation(self, env):
        watcher = self.sort(env, ask={"source": 1, "quote": "Excess 250", "answer": "The excess is 999."})
        assert watcher.answerer.ask("What is my insurance excess?")["answer"] == "Excess 250"

    def test_no_files_needs_no_model(self, env):
        assert env[0].answerer.ask("When?")["answer"] is None and env[0].engine.calls == []

    def test_sensitive_text_is_never_kept(self, env):
        watcher = self.sort(env)
        watcher._process_file(put(env[1], "hr.txt", "Employee badge notes. SSN: 536-22-1845."))
        watcher.change_folder(1, "Sensitive")
        assert all("536" not in p["text"] and "Harbor" not in p["text"]
                   for p in Answerer.find("employee badge car insurance harbor", 50))
        with db.connect() as conn:
            assert [r[0] for r in conn.execute("SELECT DISTINCT f.filename FROM passages p JOIN files f USING(file_hash)")] == ["soup.txt"]
            assert conn.execute("SELECT count(*) FROM passage_words WHERE passage_words MATCH 'harbor'").fetchone()[0] == 0

    def test_sent_to_sensitive_by_the_user_in_the_preview(self, env):
        watcher, watch, out = env
        watcher.engine.answer = replies()
        path = put(watch, "my policy.txt", POLICY)
        watcher.start_preview()
        watcher._preview_thread.join()
        watcher.apply_preview([{"path": path, "folder": "Sensitive"}])
        assert not db.has_passages(db.get_file(1)["file_hash"]) and db.get_file(1)["embedding"] is None

    def test_undone_files_stop_answering(self, env):
        watcher = self.sort(env)
        watcher.undo_files([1])
        assert all(p["file_id"] != 1 for p in Answerer.find("car insurance cover", 50))
        db.clean_passages()
        assert not db.has_passages(db.get_file(1)["file_hash"]) and db.has_passages(db.get_file(2)["file_hash"])

    def test_turning_it_off_deletes_the_text(self, env):
        watcher = self.sort(env)
        watcher.update_settings({"answer_questions": False})
        assert not db.has_passages(db.get_file(1)["file_hash"])
