"""Local watched/progress mirror.

Watched ticks and resume points have to render instantly while scrolling, so
they are never fetched per item. The service keeps a small SQLite-backed
snapshot of the Trakt state and this module reads it. With no Trakt account
configured every function is a no-op, which is why the UI can call annotate()
unconditionally.
"""
from .. import cache, kodi, settings

WATCHED_KEY = "trakt|watched"
PLAYBACK_KEY = "trakt|playback"
TTL = 24 * 3600


def enabled():
    return bool(settings.get("trakt.access_token"))


def _watched_map():
    """{"movie:tmdb:123": playcount, "episode:tmdb:99:1:2": playcount}"""
    return cache.get(WATCHED_KEY) or {}


def _playback_map():
    """{"movie:tmdb:123": {"progress": percentage}}"""
    return cache.get(PLAYBACK_KEY) or {}


def store(watched=None, playback=None):
    if watched is not None:
        cache.set(WATCHED_KEY, watched, TTL)
    if playback is not None:
        cache.set(PLAYBACK_KEY, playback, TTL)


def state_key(item_type, ids, season=None, episode=None):
    # An Israeli programme pressed in the VOD screens has no id of any kind -
    # not one of the 2,810 catalogue entries carries a TMDB or IMDb one - so
    # its own address is the identity, and Trakt is never asked about it.
    # Kept whole rather than split on colons, because it is a URL and full of
    # them; nothing parses this key, it is only ever compared.
    if item_type == "vod":
        return "vod:%s" % ((ids or {}).get("vod") or "")
    tmdb_id = (ids or {}).get("tmdb")
    imdb_id = (ids or {}).get("imdb")
    base = "%s:tmdb:%s" % (item_type, tmdb_id) if tmdb_id else "%s:imdb:%s" % (item_type, imdb_id)
    if item_type == "episode" and season is not None:
        return "%s:%s:%s" % (base, season, episode)
    return base


def key_for(item):
    """The resume key for one item, or "" when it has no identity to use.

    One reading of this, because two of them drift. `annotate` had it inline
    and anything else that wanted to find an item's own resume point had to
    reproduce the dispatch - which is how a Trakt-connected box came to lose
    the release a film had been playing from: the row was built by Trakt and
    the local file, which still remembered it, was never looked at.
    """
    item_type = item.get("type")
    if item_type == "episode":
        return state_key("episode", _show_ids(item),
                         item.get("season"), item.get("episode"))
    if item_type in ("movie", "show"):
        return state_key(item_type, item.get("ids"))
    if item_type == "vod" and (item.get("ids") or {}).get("vod"):
        # An Israeli programme, keyed on its own address. Trakt has no
        # opinion about it and never will, so only the local half can
        # answer - but it is the half that matters, because without it a
        # half-watched programme drew in Continue Watching and then started
        # from the beginning, which is the row saying it knows where you got
        # to and then not using it.
        return state_key("vod", item.get("ids"))
    return ""


def annotate(entries):
    """Fill playcount and resume on a list of items, in place.

    Resume comes from Trakt where Trakt has an entry, and from the local
    bookmark where it does not - including when Trakt is not connected at
    all, which used to mean every film started from the beginning.
    """
    if not entries:
        return entries
    from .. import bookmarks
    from ..watched import all_entries as watched_locally

    trakt_on = enabled()
    watched = _watched_map() if trakt_on else {}
    playback = _playback_map() if trakt_on else {}
    local = bookmarks.all_entries()
    finished = watched_locally()
    if not watched and not playback and not local and not finished:
        return entries
    for item in entries:
        key = key_for(item)
        if not key:
            continue
        if watched.get(key):
            item["playcount"] = int(watched[key])
        elif key in finished:
            # The local half, which is the only half on a box with no Trakt
            # account. Trakt still wins where it answers: it knows every box
            # and this file knows one.
            item["playcount"] = 1
        resume = playback.get(key)
        if resume:
            progress = resume.get("progress")
            duration = float(item.get("duration") or 0)
            if progress is not None and duration > 0:
                progress = max(0.0, min(100.0, float(progress)))
                item["resume"] = {"position": duration * progress / 100.0,
                                  "total": duration}
            elif "position" in resume:  # legacy/local second-based snapshot
                item["resume"] = resume
        elif key in local:
            mark = local[key]
            item["resume"] = {"position": float(mark.get("position") or 0),
                              "total": float(mark.get("total") or 0)}
    return entries


def _show_ids(item):
    """The series an episode belongs to, whichever way the list carries it.

    Resume points are keyed on the show - playback only ever knows the
    series ids - and episode lists carry them two ways: `show_ids` from
    Trakt, `tmdb_show` from TMDB's own episode lists. Reading only the first
    meant an episode listed from TMDB could never find its place.
    """
    extra = item.get("extra") or {}
    if extra.get("show_ids"):
        return extra["show_ids"]
    if extra.get("tmdb_show"):
        return {"tmdb": extra["tmdb_show"]}
    return item.get("ids")


def mark_watched(params):
    """Context-menu action. Updates the mirror first so the UI reacts at once."""
    item_type = params.get("type", "movie")
    ids = {"tmdb": params.get("tmdb")}
    season = params.get("season")
    episode = params.get("episode")
    key = state_key(item_type, ids, season, episode)

    watched = _watched_map()
    watched[key] = 0 if watched.get(key) else 1
    store(watched=watched)
    if watched[key]:
        # Watched means finished, and a finished thing has no place to resume.
        from .. import bookmarks
        bookmarks.clear(key)

    if not enabled():
        return
    try:
        from . import trakt
        trakt.set_watched(item_type, ids, season, episode, bool(watched[key]))
    except Exception:
        kodi.log_exception("failed to sync watched state to Trakt")


def invalidate():
    cache.delete(WATCHED_KEY)
    cache.delete(PLAYBACK_KEY)
