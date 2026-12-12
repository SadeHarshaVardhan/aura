"""Tiny JSON-file-backed storage used by AURA (Phase 1).

JsonDatabase handles a collection of records (a JSON list of dicts, each
with a generated "id"). JsonSettings handles a single JSON object (e.g.
settings.json). Both write safely: data is written to a temp file first,
then swapped into place with os.replace, so a crash mid-write never
corrupts the real file.

Raspberry Pi notes:
  - The data is flushed to the SD card (fsync) before the swap, so an
    unplugged Pi doesn't leave an empty or half-written file behind.
  - A lock makes every read-modify-write step atomic, because Flask runs
    several request threads at once.
"""

import json
import os
import tempfile
import threading
import uuid

_LOCK = threading.RLock()


def _atomic_write(filepath, data):
    folder = os.path.dirname(filepath) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=folder, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())          # make sure it is really on the SD card
        os.replace(tmp_path, filepath)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


class JsonDatabase:
    """A collection of dict records stored as a JSON list, keyed by id."""

    def __init__(self, filepath):
        self.filepath = filepath
        with _LOCK:
            if not os.path.exists(self.filepath):
                _atomic_write(self.filepath, [])

    def _load(self):
        with open(self.filepath, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, data):
        _atomic_write(self.filepath, data)

    def all(self):
        with _LOCK:
            return self._load()

    def get(self, item_id):
        with _LOCK:
            for item in self._load():
                if item.get("id") == item_id:
                    return item
        return None

    def add(self, item):
        with _LOCK:
            data = self._load()
            record = dict(item)
            record["id"] = str(uuid.uuid4())
            data.append(record)
            self._save(data)
            return record

    def update(self, item_id, fields):
        with _LOCK:
            data = self._load()
            for item in data:
                if item.get("id") == item_id:
                    item.update(fields)
                    self._save(data)
                    return item
        return None

    def delete(self, item_id):
        with _LOCK:
            data = self._load()
            remaining = [item for item in data if item.get("id") != item_id]
            if len(remaining) == len(data):
                return False
            self._save(remaining)
            return True

    def delete_where(self, predicate):
        """Delete all records matching predicate(record). Returns count removed."""
        with _LOCK:
            data = self._load()
            remaining = [item for item in data if not predicate(item)]
            removed = len(data) - len(remaining)
            if removed:
                self._save(remaining)
            return removed

    def count(self):
        with _LOCK:
            return len(self._load())


class JsonSettings:
    """A single dict stored as a JSON object, e.g. settings.json."""

    def __init__(self, filepath, defaults=None):
        self.filepath = filepath
        self.defaults = defaults or {}
        with _LOCK:
            if not os.path.exists(self.filepath):
                _atomic_write(self.filepath, dict(self.defaults))

    def _load(self):
        with open(self.filepath, "r", encoding="utf-8") as f:
            return json.load(f)

    def get_all(self):
        with _LOCK:
            data = dict(self.defaults)
            data.update(self._load())
            return data

    def update(self, fields):
        with _LOCK:
            data = self.get_all()
            data.update(fields)
            _atomic_write(self.filepath, data)
            return data
