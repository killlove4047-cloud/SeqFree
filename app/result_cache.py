"""Read-only result cache. No change to analysis data or on-disk format."""
from collections import OrderedDict
import json
import os
import sys
import threading

MAX_BYTES = 128 * 1024**2
MAX_FILE = 64 * 1024**2
MAX_ENTRIES = 8
_lock = threading.RLock()
_entries = OrderedDict()
_bytes = 0
_load_locks = [threading.Lock() for _ in range(16)]

def _weight(value):
    # Conservative: count shared objects each time; stop once oversized.
    stack = [value]
    total = 0
    while stack:
        x = stack.pop()
        total += sys.getsizeof(x)
        if total > MAX_BYTES:
            return total
        if isinstance(x, dict):
            stack.extend(x.keys()); stack.extend(x.values())
        elif isinstance(x, (list, tuple)):
            stack.extend(x)
    return total

def get(key):
    with _lock:
        entry = _entries.get(key)
        if entry is not None:
            _entries.move_to_end(key)
            return entry[0]
    return None

def put(key, value):
    global _bytes
    size = _weight(value)
    if size > MAX_BYTES:
        return
    with _lock:
        # Drop older versions of the same file; mode-specific entries can reload.
        for old in list(_entries):
            if old[:2] == key[:2]:
                _bytes -= _entries.pop(old)[1]
        while _entries and (_bytes + size > MAX_BYTES or len(_entries) >= MAX_ENTRIES):
            _bytes -= _entries.popitem(last=False)[1][1]
        _entries[key] = (value, size)
        _bytes += size

def clear_under(directory):
    global _bytes
    root = os.path.normcase(os.path.abspath(directory)) + os.sep
    with _lock:
        for key in list(_entries):
            if os.path.normcase(key[1]).startswith(root):
                _bytes -= _entries.pop(key)[1]

def _signature(path):
    st = os.stat(path)
    return ('json', os.path.abspath(path), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)

def load_json(path):
    key = _signature(path)
    if key[2] > MAX_FILE:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    with _load_locks[hash(key[1]) % len(_load_locks)]:
        key = _signature(path)
        cached = get(key)
        if cached is not None:
            return cached
        with open(path, encoding='utf-8') as fh:
            value = json.load(fh)
        try:
            if key[2] <= MAX_FILE and key == _signature(path):
                put(key, value)
        except OSError:
            pass
        return value
