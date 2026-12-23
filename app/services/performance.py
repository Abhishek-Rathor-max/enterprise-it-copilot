"""Request-scoped timers and bounded, process-local response caching."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from threading import Lock
from time import monotonic

active_stage = ContextVar("active_stage", default="other")
timings = ContextVar("timings", default=None)


@contextmanager
def measure(stage):
    samples = timings.get()
    if samples is None:
        yield
        return
    token = active_stage.set(stage)
    start = monotonic()
    try:
        yield
    finally:
        active_stage.reset(token)
        samples.append((stage, round((monotonic() - start) * 1000, 3)))


def provider_event(label, start):
    """Internal labels only. Never pass exception text, URLs or response payloads."""
    samples = timings.get()
    if samples is not None:
        samples.append((f"gemini.{active_stage.get()}.{label}", round((monotonic()-start)*1000, 3)))


class AnswerCache:
    def __init__(self, capacity=128, ttl=300, clock=monotonic):
        self.entries = OrderedDict()
        self.lock = Lock()
        self.version = 0
        self.capacity, self.ttl, self.clock = capacity, ttl, clock

    def lookup(self, question):
        key = sha256(question.encode()).digest()
        with self.lock:
            ticket = (self.version, key)
            entry = self.entries.pop(key, None)
            if entry and entry[0] > self.clock():
                self.entries[key] = entry
                return ticket, entry[1]
            return ticket, None

    def store(self, ticket, reply):
        if (reply["source_used"] != "private_kb" or not reply["citations"]
                or not reply["answer"].strip()):
            return
        version, key = ticket
        with self.lock:
            if version != self.version:
                return  # A document changed while the answer was being generated.
            self.entries[key] = (self.clock() + self.ttl, {
                **reply, "trace": ["Exact cache hit → previously validated company answer"]})
            self.entries.move_to_end(key)
            if len(self.entries) > self.capacity:
                self.entries.popitem(last=False)

    def invalidate(self):
        with self.lock:
            self.version += 1
            self.entries.clear()
