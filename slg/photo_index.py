"""Read the atomically replaced LSNOE inventory once per worker and revision."""
import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings


@lru_cache(maxsize=1)
def _load(path, revision):
    return frozenset(json.loads(path.read_text(encoding="utf-8")))


def available_photos():
    if not settings.LSNOE_PHOTO_INDEX:
        return None
    path = Path(settings.LSNOE_PHOTO_INDEX)
    try:
        stat = path.stat()
        return _load(path, (stat.st_ino, stat.st_mtime_ns))
    except (OSError, ValueError):
        # Never probe guessed URLs when the configured inventory is unavailable.
        return frozenset()
