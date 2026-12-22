"""Encryption of the Sensitive folder, with a stand-in for the Secure Enclave."""
import os
import subprocess
import time

import pyrage
import pytest

from backend.api.api import create_app
from backend.database import db
from backend.vault.vault import Vault, VaultError, VaultLocked
from fastapi.testclient import TestClient
from test_watcher import put, tree, wait_until

SECRET = "Employee record. SSN: 536-22-1845. Second line."


class FakeEnclave:
    cancelled = False

    def available(self):
        return True

    def seal(self, secret):
        return {"box": secret[::-1]}

    def open(self, sealed, reason):
        if self.cancelled:
            raise VaultError("Cancelled")
        return sealed["box"][::-1]


@pytest.fixture
def vaulted(env):
    watcher, watch, out = env
    watcher.vault.keeper = FakeEnclave()
    key = watcher.vault.begin_setup()
    watcher.finish_encryption_setup(key[-6:])
    return watcher, watch, out, key


def only_row():
    return db.get_files()[0]


def test_setup_needs_the_recovery_key(env):
    vault = env[0].vault
    vault.keeper = FakeEnclave()
    vault.begin_setup()
    with pytest.raises(VaultError):
        vault.finish_setup("WRONG1")
    assert not vault.enabled


def test_setup_stops_if_unlocking_does_not_work(env):
    vault = env[0].vault
    vault.keeper = FakeEnclave()
    key = vault.begin_setup()
    vault.keeper.cancelled = True
    with pytest.raises(VaultError):
        vault.finish_setup(key[-6:])
    assert not vault.enabled and not Vault(FakeEnclave()).enabled


def test_new_file_is_encrypted_while_locked(vaulted):
    watcher, watch, out, key = vaulted
    watcher.vault.lock()
    watcher._process_file(put(watch, "record.txt", SECRET))
    assert tree(out) == {"Sensitive": ["record.txt.age"]} and not os.listdir(watch)
    data = (out / "Sensitive" / "record.txt.age").read_bytes()
    assert b"536-22" not in data
    # Standard age format: the recovery key alone is enough.
    assert pyrage.decrypt(data, [pyrage.x25519.Identity.from_str(key)]).decode() == SECRET
    assert only_row()["filename"] == "record.txt" and only_row()["encrypted"] == 1
    # Other files are not encrypted.
    watcher._process_file(put(watch, "plain.txt"))
    assert tree(out)["Reports"] == ["plain.txt"]


def test_existing_files_are_encrypted_and_turned_back(env):
    watcher, watch, out = env
    watcher._process_file(put(watch, "record.txt", SECRET))
    watcher.vault.keeper = FakeEnclave()
    watcher.finish_encryption_setup(watcher.vault.begin_setup()[-6:])
    assert wait_until(lambda: tree(out) == {"Sensitive": ["record.txt.age"]} and only_row()["encrypted"])
    watcher.vault.lock()
    watcher.turn_off_encryption()
    assert tree(out) == {"Sensitive": ["record.txt"]} and not watcher.vault.enabled
    assert (out / "Sensitive" / "record.txt").read_text() == SECRET


def test_turning_off_keeps_the_key_if_a_file_fails(vaulted):
    watcher, watch, out, _ = vaulted
    watcher._process_file(put(watch, "record.txt", SECRET))
    (out / "Sensitive" / "record.txt.age").write_bytes(b"damaged")
    with pytest.raises(VaultError):
        watcher.turn_off_encryption()
    assert watcher.vault.enabled and tree(out) == {"Sensitive": ["record.txt.age"]}


def test_locked_files_cannot_be_read_or_taken_out(vaulted):
    watcher, watch, out, _ = vaulted
    watcher._process_file(put(watch, "record.txt", SECRET))
    watcher.vault.lock()
    for action in (lambda: watcher.open_path(1), lambda: watcher.change_folder(1, "Work")):
        with pytest.raises(VaultLocked):
            action()
    assert watcher.undo_files([1])["restored"] == 0
    assert tree(out)["Sensitive"] == ["record.txt.age"] and not os.listdir(watch)


def test_undo_and_change_folder_decrypt(vaulted):
    watcher, watch, out, _ = vaulted
    path = put(watch, "record.txt", SECRET)
    inode_before = os.stat(path).st_ino
    watcher._process_file(path)
    assert watcher.undo_files([1])["restored"] == 1
    assert open(path).read() == SECRET and os.stat(path).st_ino != inode_before
    watcher._process_file(path)     # Put back by the user, so not sorted again.
    assert os.path.exists(path)

    watcher._process_file(put(watch, "other.txt", SECRET + " More."))
    watcher.change_folder(2, "Work")
    assert tree(out)["Work"] == ["other.txt"] and not db.get_file(2)["encrypted"]
    watcher.change_folder(2, "Sensitive")
    assert tree(out)["Sensitive"] == ["other.txt.age"] and db.get_file(2)["encrypted"]
    watcher.rename(2, "Better")
    assert tree(out)["Sensitive"] == ["Better.txt.age"] and db.get_file(2)["filename"] == "Better.txt"


def test_view_is_read_only_and_removed_on_lock(vaulted):
    watcher, watch, out, _ = vaulted
    watcher._process_file(put(watch, "record.txt", SECRET))
    path = watcher.open_path(1)
    assert open(path).read() == SECRET and os.stat(path).st_mode & 0o777 == 0o400
    watcher.vault.lock()
    assert not os.path.exists(path)


def test_locks_by_itself(env, monkeypatch):
    monkeypatch.setattr("backend.vault.vault.UNLOCK_SECONDS", 0.1)
    vault = env[0].vault
    vault.keeper = FakeEnclave()
    vault.finish_setup(vault.begin_setup()[-6:])
    assert wait_until(lambda: not vault.unlocked, 5)


def test_recovery_key(vaulted):
    watcher, *_, key = vaulted
    vault = Vault(FakeEnclave())
    assert vault.enabled and not vault.unlocked
    for wrong in ("nonsense", str(pyrage.x25519.Identity.generate())):
        with pytest.raises(VaultError):
            vault.recover(wrong)
    vault.recover(f" {key.lower()}\n")
    assert vault.unlocked


def test_bad_copy_never_replaces_the_file(vaulted, monkeypatch):
    watcher, watch, out, _ = vaulted
    real = pyrage.encrypt_file

    def broken(src, dest, recipients):
        real(src, dest, recipients)
        with open(dest, "r+b") as f:
            f.truncate(os.path.getsize(dest) - 5)
    monkeypatch.setattr(pyrage, "encrypt_file", broken)
    path = put(watch, "record.txt", SECRET)
    watcher._process_file(path)
    assert open(path).read() == SECRET and tree(out)["Sensitive"] == []
    assert db.get_pending_one(path)["state"] == "review" and not db.pending_moves()


@pytest.mark.parametrize("action", ["sort", "undo"])
def test_crash_before_the_source_is_removed(vaulted, monkeypatch, action):
    watcher, watch, out, _ = vaulted
    path = put(watch, "record.txt", SECRET)
    if action == "undo":
        watcher._process_file(path)
    with monkeypatch.context() as m:
        m.setattr("backend.organizer.file_organizer.os.remove", lambda p: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            watcher._process_file(path) if action == "sort" else watcher.undo_files([1])
    watcher.file_organizer.reconcile()
    assert not db.pending_moves()
    if action == "sort":
        assert not os.listdir(watch) and tree(out) == {"Sensitive": ["record.txt.age"]} and only_row()["encrypted"]
    else:
        assert open(path).read() == SECRET and not os.path.exists(out / "Sensitive" / "record.txt.age")


def test_duplicate_of_an_encrypted_file(vaulted):
    watcher, watch, out, _ = vaulted
    watcher._process_file(put(watch, "a.txt", SECRET))
    watcher._process_file(put(watch, "b.txt", SECRET))
    assert tree(out) == {"Sensitive": ["a.txt.age", "b.txt.age"]}


def test_api(vaulted, monkeypatch):
    watcher, watch, *_ = vaulted
    monkeypatch.setenv("OMNISORT_TOKEN", "secret")
    watcher._process_file(put(watch, "record.txt", SECRET))
    with TestClient(create_app(watcher), base_url="http://127.0.0.1", headers={"X-OmniSort-Token": "secret"}) as c:
        assert c.post("/api/vault/lock").json()["unlocked"] is False
        assert c.post("/api/files/1/open").status_code == 400
        assert c.post("/api/vault/unlock").json()["unlocked"] is True
        assert open(c.post("/api/files/1/open").json()["path"]).read() == SECRET
        assert c.post("/api/vault/begin").status_code == 400


def test_real_tool_seals_but_will_not_open_without_a_person():
    """Uses the actual Secure Enclave where there is one. Opening would show a Touch ID prompt."""
    tool = os.path.join(os.path.dirname(__file__), "../build/keyhelper")
    if not os.path.exists(tool) or subprocess.run([tool, "available"], capture_output=True).returncode:
        pytest.skip("no Secure Enclave or tool not built")
    done = subprocess.run([tool, "seal"], input=b"secret", capture_output=True)
    if b"-25308" in done.stderr:
        pytest.skip("macOS does not allow this key to be used while the screen is locked")
    sealed = done.stdout
    assert b"key" in sealed and b"secret" not in sealed
    assert subprocess.run([tool, "open"], input=b"{}", capture_output=True).returncode == 1
