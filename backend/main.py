# Entry point. Runs the file watcher and the local API in one process.
# Prints "OMNISORT_READY <port>" once the API accepts connections.

import os
import signal
import socket
import sys
import threading

import uvicorn

from backend.api.api import create_app
from backend.watcher.file_watcher import FileWatcher


class _Server(uvicorn.Server):
    """Announces the port after startup, so the desktop app does not have to guess."""

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            print(f"OMNISORT_READY {sockets[0].getsockname()[1]}", flush=True)


def _exit_with_parent(server):
    # The desktop app holds our stdin open. End of input means it quit or crashed.
    while sys.stdin.buffer.read(1024):
        pass
    server.should_exit = True


def main():
    try:
        os.nice(10)  # Give way to whatever the user is doing. The AI engine inherits this.
    except OSError:
        pass

    watcher = FileWatcher()
    try:
        watcher.start()
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 3

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((os.environ.get("OMNISORT_HOST", "127.0.0.1"), int(os.environ.get("OMNISORT_PORT", "8000"))))
    server = _Server(uvicorn.Config(create_app(watcher), log_level="warning", timeout_graceful_shutdown=2))
    if os.environ.get("OMNISORT_EXIT_WITH_PARENT"):
        threading.Thread(target=_exit_with_parent, args=(server,), daemon=True).start()
    try:
        server.run(sockets=[sock])
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        watcher.stop()
    return 0


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
