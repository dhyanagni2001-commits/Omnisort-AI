# Passes events from worker threads to connected dashboard clients without polling.

import asyncio
import threading


class EventBus:
    """Each subscriber gets its own queue, so one client cannot take another's events."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers = {}

    def subscribe(self):
        queue = asyncio.Queue(maxsize=500)
        with self._lock:
            self._subscribers[queue] = asyncio.get_running_loop()
        return queue

    def unsubscribe(self, queue):
        with self._lock:
            self._subscribers.pop(queue, None)

    def publish(self, event):
        with self._lock:
            targets = list(self._subscribers.items())
        for queue, loop in targets:
            try:
                loop.call_soon_threadsafe(self._put, queue, event)
            except RuntimeError:
                self.unsubscribe(queue)  # The client's loop has closed.

    @staticmethod
    def _put(queue, event):
        if queue.full():
            queue.get_nowait()  # Drop the oldest; clients reload full state anyway.
        queue.put_nowait(event)


events = EventBus()
