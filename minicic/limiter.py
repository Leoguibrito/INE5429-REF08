"""Single-process, bounded sliding window. Unknown credentials allocate no state."""
from collections import deque
from math import ceil
from threading import Lock
from time import monotonic

class RateLimiter:
    def __init__(self, limit=60, window=60.0, clock=monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._events = {}
        self._lock = Lock()

    def check(self, actor_id):
        with self._lock:
            now = self.clock()
            events = self._events.setdefault(actor_id, deque())
            while events and events[0] <= now - self.window:
                events.popleft()
            if len(events) >= self.limit:
                return max(1, ceil(events[0] + self.window - now))
            events.append(now)
            return 0
