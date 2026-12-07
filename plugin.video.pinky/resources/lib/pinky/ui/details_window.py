"""The details screen.

Without this the add-on was click-and-it-plays: no plot, no cast, no episode
list, no way to pick a source before committing. That is the difference between
a scraper and something that feels like a streaming app.

For a movie it shows the information and the actions. For a show it also lists
the seasons, and then the episodes of the season chosen, in the same window
rather than pushing another screen onto the stack.
"""
import xbmcgui

from .. import kodi, router
from ..meta import items as meta_items, trakt_state
from . import listing

ACTION_PREVIOUS_MENU = 10
ACTION_NAV_BACK = 92
ACTION_CONTEXT_MENU = 117

# Any of these can change which episode is highlighted, and the buttons say
# which one they will act on, so the label is rebuilt after each.
MOVE_ACTIONS = (1, 2, 3, 4, 6, 7, 104, 105, 107)

LIST_CONTENT = 5300
BUTTON_PLAY = 9100
# One button, two jobs, because which one is useful depends on what is on
# screen: the trailer for a film or a season list, the next episode once the
# episodes are showing. A trailer is the least interesting thing on a screen
# that has reached episode nine of season three.
BUTTON_ALT = 9102
BUTTON_WATCHLIST = 9103
BUTTON_DOWNLOAD = 9104


class DetailsWindow(xbmcgui.WindowXML):
    def __init__(self, *args, **kwargs):
        super(DetailsWindow, self).__init__()
        self.item = {}
        self.entries = []          # seasons, then episodes once one is chosen
        self.season = None
        # The episode the second button offers, worked out when the list is
        # filled rather than on every cursor move: with a finished season on
        # screen, finding it means a TMDB call per remaining season.
        self.next_episode = None
        self.played = False
        self.ready = False
        # Whether the name-to-TMDB lookup has been tried, so a title TMDB
        # does not know costs one search and not one per redraw.
        self._named_lookup = False
        # (season, episode) to open on, when something sent the viewer here
        # to look at one in particular - Continue Watching offering the
        # series an episode belongs to. Landing at the top of season one
        # after that is the add-on losing their place a second time.
        self.land_on = None

    def onInit(self):
        if self.ready:
            return
        self.ready = True
        self._paint()
        if self.item.get("type") == "show":
            if self.land_on and self._land():
                return
            self._load_seasons()
        self.setFocusId(BUTTON_PLAY)

    def onAction(self, action):
        code = action.getId()
        if code in MOVE_ACTIONS:
            # After the move, so it reads the position the viewer has landed
            # on rather than the one they left.
            self._update_action_label()
        if code == ACTION_CONTEXT_MENU:
            # With an episode highlighted the menu key still picks a source
            # for *that* episode, which is the only way to reach it. On a
            # film there is no episode and nothing to pick - the Play button
            # already opens the picker from the same position - so the key
            # does the thing the screen was missing instead.
            episode = self._selected_episode()
            # The picker searches torrents by TMDB id, which a broadcaster
            # entry has none of - its one copy is the broadcaster's, and
            # Play already opens it.
            if episode and episode.get("type") == "episode":
                self._choose_source(episode)
            else:
                self._describe()
            return
        if code not in (ACTION_PREVIOUS_MENU, ACTION_NAV_BACK):
            return
        # Back steps out of the episode list before it leaves the window.
        if self.season is not None:
            self.season = None
            self._load_seasons()
            self.setFocusId(LIST_CONTENT)
            return
        self._cleanup()
        self.close()

    def onClick(self, control_id):
        if control_id == BUTTON_PLAY:
            # The highlighted episode, because the label names it. There used
            # to be two buttons - Play took the next unwatched episode and
            # "Choose a source" took the highlighted one - and with autoplay
            # gone they did the same thing from the same position. One button
            # has to act on what it says, and what it says is what is under
            # the cursor; `_choose_source` still falls back to the next
            # unwatched episode when nothing is highlighted, which is the
            # case on the season list and the one Play existed for.
            self._choose_source()
        elif control_id == BUTTON_ALT:
            if self.season is not None:
                # Through the picker, like Play, because autoplay is gone and
                # every other route to a stream on this screen opens it.
                if self.next_episode is not None:
                    self._choose_source(self.next_episode)
                return
            trailer = (self.item.get("extra") or {}).get("trailer")
            if trailer:
                kodi.play_media(trailer)
        elif control_id == BUTTON_DOWNLOAD:
            self._download()
        elif control_id == BUTTON_WATCHLIST:
            self._add_to_watchlist()
        elif control_id == LIST_CONTENT:
            self._open_selected()

    # -- painting ----------------------------------------------------------

    def _paint(self):
        art = self.item.get("art") or {}
        self.setProperty("pinky.detail.title", self.item.get("title") or "")
        self.setProperty("pinky.detail.plot", self.item.get("plot") or "")
        self.setProperty("pinky.detail.poster", art.get("poster", ""))
        # Only a real backdrop goes behind the window. The poster is a
        # portrait image and stretching it across 1920x1080 looks worse than
        # the plain background, which is the conclusion the home window
        # reached and wrote down; this one was still doing the opposite.
        self.setProperty("pinky.detail.fanart", art.get("fanart") or "")
        self.setProperty("pinky.detail.meta", _meta_line(self.item))
        self.setProperty("pinky.detail.cast", _cast_line(self.item))
        self.setProperty("pinky.detail.listheading", "")
        # Both button labels, here as well as on every move: a film never
        # fills the list, so `_fill` never runs and the second button would
        # have no label to be visible by.
        self._update_action_label()

    def _update_action_label(self):
        """Name the episode Play will act on, on the button itself.

        The alternative is what was there before: a button that acts on
        something the viewer cannot see, and finds out about by pressing it.
        With the episode in the label there is nothing to guess - and when the
        list is showing seasons, or a film, the label is just the plain one.

        It is on Play because "Choose a source" is gone. Autoplay was removed,
        so Play opened the picker too and the two buttons did the same thing
        from the same list position - the second was a second way to press the
        first. The episode indicator was the part worth keeping.
        """
        entry = self._selected_episode()
        label = kodi.localize(32390)
        if entry is not None:
            label = "%s   %dx%02d" % (label, int(entry.get("season") or 0),
                                      int(entry.get("episode") or 0))
        self.setProperty("pinky.detail.playlabel", label)
        self.setProperty("pinky.detail.altlabel", self._alt_label())
        self._describe_what_is_highlighted(entry)

    def _describe_what_is_highlighted(self, entry):
        """Show the highlighted episode's own synopsis, not the show's.

        The window painted the series description once and never changed it,
        so moving down a season of twelve episodes left the same paragraph
        about the show on screen for every one of them - and the one thing
        somebody is scrolling an episode list to find out is what *this*
        episode is about. An episode TMDB has no overview for keeps the
        show's rather than blanking the panel, because a blank panel reads as
        a window that has broken rather than as a gap in somebody's database.
        """
        plot = (self.item.get("plot") or "").strip()
        meta = _meta_line(self.item)
        if entry is not None:
            own = (entry.get("plot") or "").strip()
            if own:
                plot = own
                meta = _row_subtitle(entry) or meta
        self.setProperty("pinky.detail.plot", plot)
        self.setProperty("pinky.detail.meta", meta)

    def _alt_label(self):
        """What the second button offers here, or "" to leave it off screen.

        It is the label that decides: the skin shows the button only when
        this is set, so a film with no trailer and a finished season both
        leave one fewer control on the row rather than a dead one.
        """
        if self.season is not None:
            entry = self.next_episode
            if entry is None:
                return ""
            return "%s   %dx%02d" % (kodi.localize(32624),
                                     int(entry.get("season") or 0),
                                     int(entry.get("episode") or 0))
        return (kodi.localize(32253)
                if (self.item.get("extra") or {}).get("trailer") else "")

    def _fill(self, entries, heading):
        self.entries = entries or []
        self.next_episode = (self._next_unwatched()
                             if self.season is not None else None)
        self.setProperty("pinky.detail.listheading", heading if entries else "")
        self._update_action_label()
        try:
            control = self.getControl(LIST_CONTENT)
            control.reset()
            for entry in self.entries:
                li = listing.make_list_item(entry, label=_row_label(entry))
                li.setLabel2(_row_subtitle(entry))
                control.addItem(li)
        except Exception:
            kodi.log_exception("could not fill the details list")

    # -- shows -------------------------------------------------------------

    def _tmdb_id(self):
        """The show's TMDB id, looked up by name when the item has none.

        An item from the anime rows comes from AniList or Kitsu and carries
        no tmdb id, and everything this window does is keyed on one - so it
        returned None, `_load_seasons` returned early without a word, the
        episode list stayed empty, and Play said "nothing left to watch"
        about a series with a thousand episodes. Silently, which is why it
        survived: nothing in the window and nothing in the log said the id
        was missing rather than the seasons.

        Looked up once per window and written back onto the item, so the
        seasons, the episodes and the source search that follow all see it.
        """
        ids = self.item.setdefault("ids", {})
        found = ids.get("tmdb")
        if found:
            return found
        if self._named_lookup:
            return None
        self._named_lookup = True

        from ..meta import tmdb
        title = self.item.get("title") or ""
        if not title:
            return None
        kind = "movie" if self.item.get("type") == "movie" else "tv"
        try:
            found = tmdb.find_by_name(
                title, kind, self.item.get("year") or 0,
                alternatives=(self.item.get("original_title") or "",))
        except Exception:
            kodi.log_exception("could not look %s up on TMDB" % title)
            return None
        if not found:
            kodi.log("%r has no TMDB entry, so it has no seasons to list"
                     % title, kodi.LOG_INFO)
            return None
        kodi.log("%r carried no TMDB id; matched it to %s by name and year"
                 % (title, found))
        ids["tmdb"] = found
        return found

    def _land(self):
        """Open inside the wanted season with the cursor on that episode.

        True when it worked. A season or an episode the show does not have -
        a number from a bookmark written before a show was re-cut, or a
        special - falls back to the plain season list rather than to an empty
        one, because a window that opens on nothing reads as broken.
        """
        season, episode = self.land_on
        self.land_on = None
        try:
            self._load_episodes(season)
        except Exception:
            kodi.log_exception("could not open season %d" % season)
            return False
        if not self.entries:
            return False
        if episode:
            for position, entry in enumerate(self.entries):
                if int(entry.get("episode") or 0) == episode:
                    try:
                        control = self.getControl(LIST_CONTENT)
                        control.selectItem(position)
                        self.setFocusId(LIST_CONTENT)
                    except Exception:
                        kodi.log_exception("could not put the cursor on "
                                           "%dx%02d" % (season, episode))
                    self._update_action_label()
                    break
        return True

    def _load_seasons(self):
        from ..meta import tmdb

        tmdb_id = self._tmdb_id()
        if not tmdb_id:
            return
        seasons = trakt_state.annotate(tmdb.seasons(tmdb_id) or [])
        self._fill(seasons, kodi.localize(32391))

    def _load_episodes(self, season_number):
        from .. import settings
        from ..meta import tmdb
        from .handlers import _has_aired

        episodes = tmdb.episodes(self._tmdb_id(), season_number) or []
        if not settings.get_bool("ui.show_unaired"):
            episodes = [e for e in episodes if _has_aired(e)]
        episodes = self._with_broadcaster_extras(episodes, season_number)
        self.season = season_number
        self._fill(trakt_state.annotate(episodes),
                   kodi.localize(32392, season_number))

    def _with_broadcaster_extras(self, episodes, season_number):
        """Episodes the broadcaster has aired that TMDB has not catalogued.

        **For Israeli television TMDB lags the broadcaster, sometimes by
        weeks.** On 7 December 2026 Kan's own page for קופה ראשית's sixth
        season held twelve episodes - "פרק 12 - הדייט של אמנון" among them -
        and TMDB knew eleven. Every screen that lists episodes is built from
        TMDB, so the newest episode of the programme could not be found at
        all: not in the season list, not by Play, not by the next-episode
        card. The broadcaster is the authority on what it has broadcast, and
        here it is simply asked.

        They are added as VOD entries, which is what they are. They play from
        the broadcaster's own page and need no TMDB entry - and they could
        not play any other way, because `play.play` stops when TMDB hands it
        an episode with no title.

        Costs two page fetches on opening a season, and only for a programme
        whose own language is Hebrew *and* which is in the VOD catalogue, so
        nothing else on the screen pays for it.
        """
        if (self.item.get("original_language") or "") != "he":
            return episodes
        try:
            from .. import play
            from ..vod import extractors

            known = set(int(e.get("episode") or 0) for e in episodes)
            for broadcaster in play._vod_alternatives(self.item):
                module = broadcaster.get("module")
                if not module:
                    continue
                mode = broadcaster.get("mode") or ""
                listed = extractors.episodes(module, broadcaster["ref"], mode)
                listed = play._only_this_season(module, mode,
                                                broadcaster["ref"], listed,
                                                season_number) or []
                extra_entries = []
                for entry in listed:
                    number = int(entry.get("episode") or 0)
                    ref = ((entry.get("extra") or {}).get("ref")
                           or (entry.get("ids") or {}).get("vod") or "")
                    if not number or number in known or not ref:
                        continue
                    known.add(number)
                    extra_entries.append(meta_items.new_item(
                        "vod",
                        ids={"vod": ref},
                        title=entry.get("title") or "",
                        plot=entry.get("plot") or "",
                        season=season_number,
                        episode=number,
                        art=dict(entry.get("art") or {}),
                        extra={"url": router.url_for("play_vod",
                                                     module=module, ref=ref,
                                                     mode=mode),
                               "module": module, "ref": ref, "mode": mode},
                    ))
                if extra_entries:
                    kodi.log("%s has %d episode(s) of season %d that TMDB "
                             "does not list yet"
                             % (module, len(extra_entries), season_number))
                    episodes = list(episodes) + extra_entries
                    break
        except Exception:
            kodi.log_exception("could not ask the broadcaster for the rest "
                               "of season %d" % season_number)
        return episodes

    def _open_selected(self):
        try:
            position = self.getControl(LIST_CONTENT).getSelectedPosition()
        except Exception:
            return
        if not (0 <= position < len(self.entries)):
            return
        entry = self.entries[position]

        if entry.get("type") == "season":
            self._load_episodes(int(entry.get("season") or 0))
        elif entry.get("type") == "episode":
            self._play(entry)

    # -- playback ----------------------------------------------------------

    def _selected_episode(self):
        """The episode the viewer is looking at, when they are looking at one.

        Only while the list is showing episodes. On the season list there is
        a selection too, and it is a season, which is not something a source
        can be chosen for.
        """
        if self.season is None:
            return None
        try:
            position = self.getControl(LIST_CONTENT).getSelectedPosition()
        except Exception:
            return None
        if not (0 <= position < len(self.entries)):
            return None
        entry = self.entries[position]
        return entry if _is_episode(entry) else None

    def _describe(self):
        """The whole plot, and then the buttons.

        The plot on screen is a 210px textbox that autoscrolls, so anything
        longer than a few lines is read a sentence at a time or not at all.
        The menu key now opens it in full - and leaves the cursor on the row
        of buttons afterwards, because wanting to read about a film and then
        do something about it is one gesture, not two.

        It used to open the source picker, which is already what the Play
        button does from the same position.
        """
        plot = (self.item.get("plot") or "").strip()
        if plot:
            xbmcgui.Dialog().textviewer(
                self.item.get("title") or kodi.localize(32623), plot)
        self.setFocusId(BUTTON_PLAY)

    def _choose_source(self, entry=None):
        """Open the picker for one episode, or for whatever Play would start.

        A film has one thing to choose a source for and a show has forty, so
        on a series this has to mean a particular episode - and the episode
        list's cursor cannot say which. Reaching this button from episode nine
        means pressing up nine times, and every one of those presses walks the
        selection up with it, so the list is back on episode one by the time
        the button has focus. That is the whole of "it always picks the first
        episode", and no amount of reading the cursor better can fix it: the
        cursor really is on episode one.

        So it asks. `entry` is passed by the context menu, which fires while
        the episode itself is under the cursor and therefore does know.
        """
        if entry is None:
            entry = self._selected_episode()
        if entry is None and self.season is not None:
            entry = self._ask_which_episode()
            if entry is None:
                return
        if entry is not None:
            self._play(entry, force_picker=True)
            return
        self._play_best(force_picker=True)

    def _ask_which_episode(self):
        """Which episode the picker is for. An entry, or None if cancelled.

        Opens on whatever the list is showing, so the common case - move down
        to an episode, come back up, press the button - still lands on it.
        """
        episodes = [entry for entry in self.entries
                    if entry.get("type") == "episode"]
        if len(episodes) < 2:
            return episodes[0] if episodes else None
        try:
            preselect = self.getControl(LIST_CONTENT).getSelectedPosition()
        except Exception:
            preselect = 0
        choice = kodi.select([_row_label(entry) for entry in episodes],
                             kodi.localize(32250),
                             preselect=preselect if 0 <= preselect < len(episodes) else 0)
        return episodes[choice] if 0 <= choice < len(episodes) else None

    def _play_best(self, force_picker=False):
        if self.item.get("type") == "show":
            # Playing a show means playing the next unwatched episode.
            entry = self._next_unwatched()
            if entry is None:
                kodi.notify(kodi.localize(32393))
                return
            self._play(entry, force_picker)
            return
        self._play(self.item, force_picker)

    def _next_unwatched(self):
        """The episode Play should start on a show.

        The window opens showing seasons, and Play is the control that has
        focus, so looking only at what is on screen meant Play always failed
        the first time it was pressed: the list held seasons and this went
        hunting for episodes. The viewer had to drill into a season first,
        which is exactly what pressing Play is supposed to save them.

        So if no episode is on screen, walk the seasons in order and take the
        first unwatched episode. Specials sort last, because "play the next
        episode" never means season zero.
        """
        found = _first_unwatched(self.entries)
        if found is not None:
            return found

        for number in self._season_numbers():
            found = _first_unwatched(self._episodes_in(number))
            if found is not None:
                return found
        return None

    def _season_numbers(self):
        """Season numbers in the order a viewer works through them."""
        numbers = []
        for entry in self.entries:
            if entry.get("type") != "season":
                continue
            number = int(entry.get("season") or 0)
            if number not in numbers:
                numbers.append(number)
        if not numbers:
            return []
        # Season 0 is extras and specials, so it goes to the back.
        return sorted(numbers, key=lambda n: (n == 0, n))

    def _episodes_in(self, season_number):
        """Episodes of one season, without disturbing what is on screen."""
        from .. import settings
        from ..meta import tmdb
        from .handlers import _has_aired

        try:
            episodes = tmdb.episodes(self._tmdb_id(), season_number) or []
        except Exception:
            kodi.log_exception("could not read season %s" % season_number)
            return []
        if not settings.get_bool("ui.show_unaired"):
            episodes = [e for e in episodes if _has_aired(e)]
        return trakt_state.annotate(episodes)

    def _play(self, entry, force_picker=False):
        url, _is_folder = listing.target_url(entry)
        if not url:
            return

        if force_picker:
            ids = entry.get("ids") or {}
            extra = entry.get("extra") or {}
            url = router.url_for(
                "sources",
                tmdb=extra.get("tmdb_show") or ids.get("tmdb"),
                imdb=ids.get("imdb"), type=entry.get("type"),
                season=entry.get("season"), episode=entry.get("episode"))
            self._cleanup()
            self.close()
            kodi.run_builtin("RunPlugin(%s)" % url)
            return

        self.played = True
        self._cleanup()
        self.close()
        kodi.play_media(url, entry)

    def _download(self):
        """Keep a copy on the device. Acts on whatever the cursor is on.

        The same principle as Play: the button does the thing to the item
        being looked at. An episode highlighted is that episode; a season
        highlighted is the whole season, after saying how many episodes that
        is; a film is the film.

        One item goes through the source picker, because a download commits
        several gigabytes of a small disk and the sizes are on those rows. A
        season cannot - fourteen pickers is not a feature - so the service
        takes the best cached source for each, one at a time.
        """
        if self.item.get("type") == "movie":
            self._queue_one("movie")
            return

        # **The cursor is where it starts, not where it ends.** The button
        # used to act on the highlighted thing and nothing else, so keeping a
        # whole show meant walking into every season in turn and pressing it
        # there - six trips through one screen for a six-season programme -
        # and keeping one episode was only possible from inside its season.
        # What the cursor is on becomes the first and default choice; the
        # wider ones are offered beside it rather than reached by navigating.
        choices, actions = [], []
        entry = self._selected_episode()
        # Only a TMDB episode can be queued: the downloader finds a torrent
        # for it, and a broadcaster stream is not one.
        if entry is not None and entry.get("type") != "episode":
            entry = None
        if entry is not None:
            choices.append(kodi.localize(32648, int(entry.get("season") or 0),
                                         int(entry.get("episode") or 0)))
            actions.append(("episode", entry.get("season"),
                            entry.get("episode")))

        # **The season comes from the list that is open**, not from the entry
        # under the cursor. Taking it from the entry meant a cursor on
        # anything that is not a TMDB episode - a broadcaster entry, say -
        # lost "this season" as well, and the chooser quietly collapsed to
        # the one remaining option and acted on it without asking.
        if self.season is not None:
            number = self.season
        else:
            number = (self._selected_season() or {}).get("season")
        count = self._episode_count(number)
        if number:
            choices.append(kodi.localize(32649, count))
            actions.append(("season", number, None))

        total = self._series_episode_count()
        if total:
            choices.append(kodi.localize(32650, total))
            actions.append(("series", None, None))

        if not actions:
            return
        picked = 0 if len(actions) == 1 else kodi.select(choices,
                                                         kodi.localize(32647))
        if picked < 0:
            return
        kind, season_number, episode_number = actions[picked]
        if kind == "episode":
            self._queue_one("episode", season=season_number,
                            episode=episode_number)
            return
        route = "offline_season" if kind == "season" else "offline_series"
        self._cleanup()
        self.close()
        kodi.run_builtin("RunPlugin(%s)" % router.url_for(
            route, tmdb=self._tmdb_id(),
            season=season_number if kind == "season" else None))

    def _episode_count(self, number):
        """How many episodes that season holds, from whichever list is up."""
        if not number:
            return 0
        if self.season is not None:
            return len([e for e in self.entries
                        if e.get("type") == "episode"])
        for entry in self.entries:
            if (entry.get("type") == "season"
                    and entry.get("season") == number):
                return int((entry.get("extra") or {}).get("episode_count") or 0)
        return 0

    def _series_episode_count(self):
        """Every episode the show has, specials excluded.

        Read off the season list where it is on screen, and from TMDB when
        the viewer is already inside a season - one cached call, and without
        it "the whole series" could not say how much it was about to fetch,
        which for a download is the number that matters most.
        """
        from ..meta import tmdb

        seasons = self.entries if self.season is None else None
        if seasons is None:
            try:
                seasons = tmdb.seasons(self._tmdb_id()) or []
            except Exception:
                kodi.log_exception("could not count the show's episodes")
                return 0
        total = 0
        for entry in seasons:
            if entry.get("type") != "season" or not entry.get("season"):
                continue
            total += int((entry.get("extra") or {}).get("episode_count") or 0)
        return total

    def _queue_one(self, item_type, season=None, episode=None):
        """Hand one item to the picker, then to the queue.

        The window closes first, as it does for the source picker: this
        opens that same picker, and opening one modal window from inside
        another is what `_choose_source` already refuses to do.
        """
        ids = self.item.get("ids") or {}
        url = router.url_for("offline_add", tmdb=self._tmdb_id()
                             or ids.get("tmdb"), imdb=ids.get("imdb"),
                             type=item_type, season=season, episode=episode)
        self._cleanup()
        self.close()
        kodi.run_builtin("RunPlugin(%s)" % url)

    def _selected_season(self):
        """The season under the cursor, when the list is showing seasons."""
        if self.season is not None:
            return None
        try:
            position = self.getControl(LIST_CONTENT).getSelectedPosition()
        except Exception:
            return None
        if not (0 <= position < len(self.entries)):
            return None
        entry = self.entries[position]
        return entry if entry.get("type") == "season" else None

    def _add_to_watchlist(self):
        ids = self.item.get("ids") or {}
        kodi.run_builtin("RunPlugin(%s)" % router.url_for(
            "trakt_watchlist_add", tmdb=ids.get("tmdb"),
            type=self.item.get("type", "movie")))

    def _cleanup(self):
        for name in ("title", "plot", "poster", "fanart", "meta", "cast",
                     "altlabel", "listheading", "playlabel"):
            self.clearProperty("pinky.detail.%s" % name)
        self.entries = []


def _is_episode(entry):
    """An episode of this season, whoever listed it.

    One a broadcaster supplied is typed `vod` because that is how it plays,
    and it is still an episode with a number on it. Everything that asked
    for the type by name therefore walked straight past it: Play could not
    reach the newest episode of an Israeli programme, the plot panel showed
    the series description over it, and the Play button would not name it.
    Listing it and then being unable to open it is the worse half of the bug
    it was added to fix.
    """
    kind = entry.get("type")
    return kind == "episode" or (kind == "vod" and bool(entry.get("episode")))


def _first_unwatched(entries):
    """The first episode in this list nobody has watched yet."""
    for entry in entries or []:
        if _is_episode(entry) and not entry.get("playcount"):
            return entry
    return None


def _meta_line(item):
    bits = []
    # First, because it is the one fact that decides whether pressing Play is
    # worth doing at all. A film dated next December sat here looking exactly
    # like one that is out, and the only way to find out was to press Play and
    # wait for "no sources found".
    not_out = meta_items.out_on(item)
    if not_out:
        bits.append(kodi.localize(32625, meta_items.day_of(not_out)))
    if item.get("year"):
        bits.append(str(item["year"]))
    if item.get("rating"):
        bits.append("%.1f" % item["rating"])
    if item.get("mpaa"):
        bits.append(item["mpaa"])
    if item.get("duration"):
        # Localised: this line is read in Hebrew, and "min" was the one word
        # in it that never was.
        bits.append(kodi.localize(32234, item["duration"] // 60))
    genres = item.get("genres") or []
    if genres:
        bits.append(" / ".join(genres[:3]))
    return "  \u2022  ".join(bits)


def _cast_line(item):
    names = [person.get("name", "") for person in (item.get("cast") or [])[:6]]
    names = [name for name in names if name]
    if not names:
        return ""
    return "%s  %s" % (kodi.localize(32394), ", ".join(names))


def _row_label(entry):
    if entry.get("type") == "season":
        return entry.get("title") or kodi.localize(32392, entry.get("season") or 0)
    return meta_items.label(entry)


def _row_subtitle(entry):
    if entry.get("type") == "season":
        count = (entry.get("extra") or {}).get("episode_count") or 0
        if not count:
            return ""
        # Hebrew takes the singular after one. A season with a single episode
        # read "1 \u05e4\u05e8\u05e7\u05d9\u05dd", which is the plural, and Silo has exactly such a
        # season.
        return kodi.localize(32415) if count == 1 else kodi.localize(32395,
                                                                    count)
    bits = []
    if entry.get("premiered"):
        bits.append(entry["premiered"])
    if entry.get("duration"):
        # Localised, like the information line above it. This was the last
        # "min" left in a window that is otherwise entirely Hebrew - the meta
        # line was fixed earlier tonight and the episode rows were missed.
        bits.append(kodi.localize(32234, entry["duration"] // 60))
    return "  \u2022  ".join(bits)


def open_details(item, season=None, episode=None):
    """Show the details for one item. Returns True if playback started.

    `season` and `episode` open the window inside that season with the
    cursor on that episode, for a caller that is sending the viewer to look
    at one in particular.
    """
    if not item:
        return False

    full = _expand(item)
    window = DetailsWindow("pinky-details.xml", kodi.addon_path(),
                           "default", "1080i")
    window.item = full
    if season:
        window.land_on = (int(season), int(episode or 0))
    try:
        kodi.clear_busy_dialogs()
        window.doModal()
        played = window.played
    finally:
        del window
    return played


def _expand(item):
    """Rows hold summaries; the details screen needs cast, runtime and trailer."""
    from ..meta import tmdb

    tmdb_id = (item.get("ids") or {}).get("tmdb")
    if not tmdb_id or not tmdb.has_key():
        return item
    try:
        if item.get("type") == "movie":
            full = tmdb.movie(tmdb_id)
        elif item.get("type") == "show":
            full = tmdb.show(tmdb_id)
        else:
            return item
    except Exception:
        kodi.log_exception("could not expand the item for details")
        return item
    return full or item
