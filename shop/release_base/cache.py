"""Small in-process cache for product pages."""
import time

_entries = {}


def get(key):
    hit = _entries.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    return None


def put(key, value, ttl_s, max_entries):
    if len(_entries) >= max_entries:
        _entries.pop(next(iter(_entries)))
    _entries[key] = (time.monotonic() + ttl_s, value)
