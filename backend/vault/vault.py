# Encryption for the Sensitive folder.
#
# Files are encrypted in the open "age" format (https://age-encryption.org) to a public key, so new
# files can be protected at any time without asking for anything. Reading them needs the private
# key, which is kept in two places only:
#   - on this Mac, locked by the Secure Enclave behind Touch ID or the Mac password
#   - as the recovery key the user saves. It works with any age tool, even without OmniSort.

import hashlib
import json
import os
import shutil
import subprocess
import threading

import pyrage

from backend.config.settings import data_dir, resource_path

SUFFIX = ".age"
UNLOCK_SECONDS = 300


class VaultLocked(ValueError):
    """The private key is needed and the vault is locked."""


class VaultError(ValueError):
    pass


class SecureEnclave:
    """Runs the small Swift tool that talks to the Secure Enclave."""

    def __init__(self):
        self.tool = next((p for p in (resource_path("keyhelper"), resource_path("build/keyhelper"))
                          if os.path.isfile(p) and os.access(p, os.X_OK)), None)
        self._available = None

    def available(self):
        if self._available is None:
            try:
                self._available = bool(self.tool) and subprocess.run(
                    [self.tool, "available"], capture_output=True, timeout=20).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                return False
        return self._available

    def _run(self, *args, data):
        try:
            done = subprocess.run([self.tool, *args], input=data, capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired, TypeError) as e:
            raise VaultError("The Mac's key store did not answer") from e
        if done.returncode == 2:
            raise VaultError("Cancelled")
        if done.returncode == 3:
            raise VaultError("The key does not work on this Mac. Use your recovery key.")
        if done.returncode:
            raise VaultError("Could not unlock: " + done.stderr.decode("utf-8", "replace").strip()[:200])
        return done.stdout

    def seal(self, secret):
        return json.loads(self._run("seal", data=secret.encode()))

    def open(self, sealed, reason):
        return self._run("open", reason, data=json.dumps(sealed).encode()).decode()


class _HashWriter:
    def __init__(self):
        self.hash = hashlib.sha256()

    def write(self, data):
        self.hash.update(data)
        return len(data)

    def flush(self):
        pass


def _file_hash(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _sync(path):
    with open(path, "rb") as f:
        os.fsync(f.fileno())


class Vault:
    """Off until the user sets it up. After that, locked or unlocked."""

    def __init__(self, keeper=None, on_change=None):
        self.keeper = keeper or SecureEnclave()
        self._on_change = on_change or (lambda: None)
        self._lock = threading.RLock()
        self._identity = None
        self._new_identity = None
        self._timer = None
        self._path = os.path.join(data_dir(), "vault.json")
        self.view_folder = os.path.join(data_dir(), "unlocked")
        self._clear_views()
        try:
            with open(self._path, encoding="utf-8") as f:
                self._saved = json.load(f)
        except FileNotFoundError:
            self._saved = None

    # ── state ────────────────────────────────────────────────────────────────

    @property
    def enabled(self):
        return self._saved is not None

    @property
    def unlocked(self):
        return self._identity is not None

    def status(self):
        return {"available": self.keeper.available(), "enabled": self.enabled, "unlocked": self.unlocked}

    # ── set-up ───────────────────────────────────────────────────────────────

    def begin_setup(self):
        """Make a new key and return it as the recovery key. Nothing is encrypted yet."""
        if self.enabled:
            raise VaultError("Encryption is already on")
        if not self.keeper.available():
            raise VaultError("This Mac cannot protect the key")
        self._new_identity = pyrage.x25519.Identity.generate()
        return str(self._new_identity)

    def finish_setup(self, confirmation):
        """Turn encryption on, once the user has shown that they saved the recovery key."""
        with self._lock:
            if self._new_identity is None:
                raise VaultError("Start again")
            if confirmation.strip().upper() != str(self._new_identity)[-6:]:
                raise VaultError("These are not the last 6 characters of the recovery key")
            self._install(self._new_identity)
            self._new_identity = None

    def recover(self, key):
        """Unlock with the recovery key, and lock it to this Mac again."""
        try:
            identity = pyrage.x25519.Identity.from_str("".join(key.split()).upper())
        except pyrage.IdentityError as e:
            raise VaultError("This is not a recovery key") from e
        with self._lock:
            if self.enabled and str(identity.to_public()) != self._saved["recipient"]:
                raise VaultError("This recovery key belongs to a different vault")
            self._install(identity)

    def _install(self, identity):
        sealed = self.keeper.seal(str(identity))
        # Prove that unlocking works before any file depends on it.
        if self.keeper.open(sealed, "check that Touch ID can open your sensitive files") != str(identity):
            raise VaultError("The key could not be read back")
        saved = {"version": 1, "recipient": str(identity.to_public()), "sealed": sealed}
        temp = self._path + ".tmp"
        with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(saved, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self._path)
        self._saved = saved
        self._set_identity(identity)

    def remove(self):
        """Forget the key. The caller must have decrypted every file first."""
        with self._lock:
            self.lock()
            # Kept under another name in case an encrypted file turns up later, for example in a backup.
            os.replace(self._path, self._path + ".old")
            self._saved = None
        self._on_change()

    # ── locking ──────────────────────────────────────────────────────────────

    def unlock(self, reason="open your sensitive files"):
        with self._lock:
            if not self.enabled:
                raise VaultError("Encryption is off")
            if not self.unlocked:
                self._set_identity(pyrage.x25519.Identity.from_str(self.keeper.open(self._saved["sealed"], reason)))

    def _set_identity(self, identity):
        self._identity = identity
        self._restart_timer()
        self._on_change()

    def _restart_timer(self):
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(UNLOCK_SECONDS, self.lock)
        self._timer.daemon = True
        self._timer.start()

    def lock(self):
        with self._lock:
            was_open, self._identity = self.unlocked, None
            if self._timer:
                self._timer.cancel()
            self._clear_views()
        if was_open:
            self._on_change()

    def _clear_views(self):
        shutil.rmtree(self.view_folder, ignore_errors=True)

    # ── files ────────────────────────────────────────────────────────────────

    def encrypt(self, src, dest):
        """Write an encrypted copy of src and prove that it can be read back. src is not touched."""
        if not self.enabled:
            raise VaultError("Encryption is off")
        # The vault's private key is usually locked, so the copy is checked through a second key
        # that exists only inside this call.
        check = pyrage.x25519.Identity.generate()
        vault = pyrage.x25519.Recipient.from_str(self._saved["recipient"])
        before = _file_hash(src)
        pyrage.encrypt_file(src, dest, [vault, check.to_public()])
        result = _HashWriter()
        with open(dest, "rb") as f:
            pyrage.decrypt_io(f, result, [check])
        if not before == result.hash.hexdigest() == _file_hash(src):
            raise OSError("The encrypted copy does not match the file")
        shutil.copystat(src, dest)
        os.chmod(dest, 0o600)
        _sync(dest)

    def decrypt(self, src, dest):
        with self._lock:
            identity = self._identity
            if identity is None:
                raise VaultLocked("Unlock the Sensitive folder first")
            self._restart_timer()
        # Private from the first byte; decrypting into an existing file keeps its permissions.
        os.close(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
        try:
            pyrage.decrypt_file(src, dest, [identity])
            shutil.copystat(src, dest)
            _sync(dest)
        except pyrage.DecryptError as e:
            os.remove(dest)
            raise OSError("The encrypted file is damaged or belongs to another key") from e
        except OSError:
            os.remove(dest)
            raise

    def view(self, file_id, src, filename):
        """A temporary read-only copy to look at. Deleted when the vault locks."""
        with self._lock:
            folder = os.path.join(self.view_folder, str(int(file_id)))
            path = os.path.join(folder, filename)
            if not os.path.exists(path):
                os.makedirs(folder, mode=0o700, exist_ok=True)
                self.decrypt(src, path + ".part")
                os.chmod(path + ".part", 0o400)
                os.replace(path + ".part", path)
            return path
