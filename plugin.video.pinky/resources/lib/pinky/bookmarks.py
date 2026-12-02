# -*- coding: utf-8 -*-
"""Where a film or an episode was stopped, kept on the device.

Resume used to come from Trakt alone, so without a Trakt account every film
started from the beginning however far into it somebody had got - and Trakt
cannot even be signed into on a remote without a registered application.

A JSON file in the profile rather than the SQLite cache, on purpose. The
cache evicts old entries once it reaches its size cap - 25 MB on the
low-memory profile - and "clear cache" wipes it, which is the first thing
anyone tries when something misbehaves. Neither should cost somebody their
place in a film.

Two processes use it: the service writes (the player lives there) and the
plugin reads (every listing it draws). So each keeps what it last read and
re-reads only when the file's modification time or size has moved.
"""
import io
import json
import os
import threading
import time

from . import kodi

FILENAME = "bookmarks.json"
LIMIT = 200             # plenty for one household; the oldest go first

_lock = threading.Lock()
_seen = {"stamp": None, "data": {}}


def path():
    return os.path.join(kodi.profile_path(), FILENAME)


def all_entries():
    """{state_key: {"position": s, "total": s, "at": epoch}}; {} when none."""
    with _lock:
        return dict(_read())


def save(key, position, total, release="", route="", item=None):
    """Remember `position` seconds into something `total` seconds long.

    **And what it was playing from.** A resume point that is only a number of
    seconds is not resumable: pressing Continue Watching searched every
    provider again and opened the picker, so carrying on with a film meant
    choosing a release a second time and hoping it was the one that had been
    playing. The release name is what `play._follow` already matches the next
    episode against, and the subtitle route beside it is what stops a film
    watched with a translation resuming in English.

    Both are plain strings and neither is a credential - a debrid link is
    minted per playback and never written down, which is the house rule at
    `play.py` and is exactly why the *name* is stored instead of the link.
    """
    if not key or not position or float(position) <= 0:
        return
    with _lock:
        data = dict(_read())
        data[key] = {"position": round(float(position), 1),
                     "total": round(float(total or 0), 1),
                     "at": int(time.time())}
        if release:
            data[key]["release"] = release[:200]
        if route:
            data[key]["route"] = route
        # An Israeli programme cannot be rebuilt from TMDB - the catalogue
        # carries no id and TMDB has never heard of most of it - so what the
        # screen was showing is kept here beside the place. Only for those:
        # everything else is looked up, and storing a copy of it would be a
        # second source of truth for a poster that can change.
        if item:
            data[key]["item"] = item
        if len(data) > LIMIT:
            oldest = sorted(data, key=lambda k: data[k].get("at", 0))
            for stale in oldest[:len(data) - LIMIT]:
                data.pop(stale, None)
        _write(data)


def merge(entries):
    """Take resume points from a backup, keeping the newer of two places."""
    with _lock:
        data = dict(_read())
        changed = False
        for key, entry in entries.items():
            if not isinstance(entry, dict) or not entry.get("position"):
                continue
            if data.get(key, {}).get("at", 0) >= entry.get("at", 0):
                continue
            data[key] = {"position": float(entry["position"]),
                         "total": float(entry.get("total") or 0),
                         "at": int(entry.get("at") or 0)}
            changed = True
        if changed:
            _write(data)


def clear(key):
    """Forget a place, once something has been finished."""
    with _lock:
        data = dict(_read())
        if data.pop(key, None) is not None:
            _write(data)


def _stamp(target):
    info = os.stat(target)
    return (info.st_mtime, info.st_size)


def _read():
    target = path()
    try:
        stamp = _stamp(target)
    except OSError:
        _seen.update(stamp=None, data={})
        return _seen["data"]
    if stamp != _seen["stamp"]:
        try:
            with io.open(target, encoding="utf-8") as handle:
                loaded = json.load(handle)
            data = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            # A half-written file from a box switched off at the wall. Losing
            # the resume points is a nuisance; refusing to start is not an
            # option.
            kodi.log("resume points were unreadable, starting afresh")
            data = {}
        _seen.update(stamp=stamp, data=data)
    return _seen["data"]


def _write(data):
    target = path()
    temporary = target + ".tmp"
    try:
        with io.open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(",", ":"))
        # Replaced, not rewritten in place, so a reader never meets half a
        # file. Windows refuses the replace while a reader holds the file
        # open; that is logged and the next save tries again.
        os.replace(temporary, target)
    except OSError:
        kodi.log_exception("could not save a resume point")
        return
    try:
        _seen.update(stamp=_stamp(target), data=data)
    except OSError:
        _seen.update(stamp=None, data=data)
