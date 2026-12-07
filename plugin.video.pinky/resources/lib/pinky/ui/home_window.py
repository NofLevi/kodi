"""The Netflix-style home screen.

Why a custom window instead of a skin fork: a skin is loaded for the whole
Kodi session and costs memory even when the add-on is closed, while this window
exists only while it is on screen. Kodi keeps running stock Estuary underneath.

The performance rules that matter here:

* Ten row controls exist in the XML. Only rows near the viewport are filled,
  and a row is filled once.
* Rows render from the SQLite cache the service warmed, so opening the window
  is a database read.
* Artwork is handed to Kodi as URLs; Kodi fetches and caches textures on its
  own threads.
"""
import threading

import xbmc
import xbmcgui

from .. import catalog, kodi, router
from ..meta import items, trakt_state
from . import listing

ACTION_PREVIOUS_MENU = 10
ACTION_NAV_BACK = 92
ACTION_MOVE_LEFT = 1
ACTION_MOVE_RIGHT = 2
ACTION_MOVE_UP = 3
ACTION_MOVE_DOWN = 4
ACTION_CONTEXT_MENU = 117
ACTION_MOUSE_MOVE = 107

# Any of these can change which item is under the cursor or the highlight, and
# the hero has to follow. Mouse movement matters because Kodi moves the
# selection on hover without firing a focus event.
MOVE_ACTIONS = (ACTION_MOVE_LEFT, ACTION_MOVE_RIGHT, ACTION_MOVE_UP,
                ACTION_MOVE_DOWN, ACTION_MOUSE_MOVE)

# How many row controls exist in pinky-home.xml. Ten was not a limit anybody
# would notice hitting - it was five rows quietly cut off the end of the list,
# and the Israeli live channels were among them: the add-on's own reason for
# existing, enabled, warmed by the service, and never drawn. `_pick_rows` now
# says so in the log if it ever happens again, and test_addon_integrity checks
# this number against the skin and against the largest section.
ROW_SLOTS = 24
LIST_BASE = 5000
# Search is the only thing on the top bar. Tools used to sit beside it, and
# every entry behind it opened a plain Kodi directory - which is two presses
# from Kodi's own home screen, and a door out of the interface for somebody
# who did not mean to open one. It is all in the settings dialog now.
BUTTON_SEARCH = 9010
BUTTON_NOW_PLAYING = 9013     # only on screen while something is playing
BUTTON_EXIT = 9014

# The section rail down the left-hand side. The ids run in the same order as
# catalog.SECTIONS, and an integrity test holds them to that. Settings is the
# last entry rather than a section - it opens the dialog and comes back - and
# it lives here rather than in the top bar because that is where somebody
# looks for it.
RAIL = 9019
SECTION_BASE = 9020
BUTTON_RAIL_SETTINGS = SECTION_BASE + len(catalog.SECTIONS)
# A shortcut rather than a section: Downloads is empty until there is a
# download, and a tab that is blank on every fresh install is worse than one
# that appears when it has something in it. Sits under Series in the rail and
# vanishes with the last download. Numbered past Settings so the section
# buttons keep running SECTION_BASE + index, which a test pins.
BUTTON_RAIL_DOWNLOADS = BUTTON_RAIL_SETTINGS + 1

PRELOAD_ROWS = 3          # rows filled before the window is shown
LOOKAHEAD = 2             # rows filled ahead of the focused one

# Rows grow as you scroll along them rather than ending at one page. The
# margin is how close to the end the selection has to get before the next page
# is fetched, and it is set from how fast a held-down remote actually moves:
# Kodi repeats at roughly eight items a second, so eight items is about a
# second of runway - enough for a TMDB page over the projector's wifi rather
# than over a desk's ethernet. A row nobody scrolls still costs exactly one
# page, which is the part that matters for a device with a gigabyte of RAM.
EXTEND_MARGIN = 8
# And a ceiling, because "infinite" on a device with a gigabyte of RAM is a
# promise that ends in the process being killed. TMDB pages are twenty items,
# so this is ten pages: far past where anyone is still browsing rather than
# searching, and about 200 list items, which is cheap - Kodi only decodes the
# artwork for the handful actually on screen.
MAX_ITEMS = 200

# How many pages in a row may come back with nothing new before the row is
# treated as finished. More than one, because a single repeated page is normal
# for a list that reshuffles between requests - and trending is exactly such a
# list, and is the first row of both the Films and Series tabs. Fewer than a
# handful, because a list that really has run out should stop being asked.
BARREN_PAGES = 3


class HomeWindow(xbmcgui.WindowXML):
    def __init__(self, *args, **kwargs):
        super(HomeWindow, self).__init__()
        self.rows = []            # row definitions actually shown
        self.data = {}            # slot index -> list of item dicts
        self.filled = set()       # slot indexes already populated
        self.loading = set()
        self.pages = {}           # slot index -> last page fetched
        self.exhausted = set()    # rows with nothing further to fetch
        self.extending = set()    # rows with a page in flight
        self.pending = {}         # slot index -> items fetched, not yet added
        self.barren = {}          # slot index -> pages running with nothing new
        self.section = catalog.DEFAULT_SECTION
        self.lock = threading.Lock()
        self.generation = 0
        # Whether onInit has already done its work. This has to be its own flag
        # rather than "do we know the rows yet", because prepare() now works
        # them out before the window is shown: guarding on self.rows made
        # onInit return immediately and the window rendered its headings above
        # completely empty rows. The other three windows already use a flag.
        self.ready = False

    # -- lifecycle ---------------------------------------------------------

    def onInit(self):
        if self.ready:
            # onInit fires again when returning from a dialog - and from the
            # video, which is the one moment Continue Watching can have moved.
            self._refresh_continue()
            self._refresh_downloads()
            return
        self.ready = True
        self._continue_seen = _continue_signature()
        self._downloads_seen = _downloads_signature()
        # Before the first draw, not only on a later one: a resume point
        # saved while the window was shut is exactly the case where the
        # cached "nothing here" is wrong and nothing else would notice.
        self._reconcile_local_rows()

        # This used to close on the spot when there was no TMDB key, and offer
        # the wizard instead, because "almost every row is unavailable" and
        # filling the first slots would leave a black screen. Neither half is
        # true any more. `_pick_rows` asks the catalog, which already drops
        # rows whose credentials are missing, so the five that need none - the
        # Israeli channels, the Israeli catalogue, Kitsu anime and the two
        # public Trakt charts - are exactly what comes back. The check below
        # is the honest version of the same guard: close only when there is
        # genuinely nothing to draw.
        #
        # It mattered more than it looks. A viewer opening the add-on for the
        # first time got a modal yes/no over a window that then tore itself
        # down, so a fresh install never once showed the home screen.
        if not self.rows:
            self.rows = _pick_rows(self.section)
        if not self.rows:
            # The tab this opened on has nothing to draw. On a configured box
            # that means an outage; on a fresh one it means the Films tab,
            # every row of which needs a TMDB key, while Live TV has ten rows
            # of bundled Israeli channels sitting one tab away. Landing on the
            # empty one and closing is how a first run came to show a file
            # list instead of the home screen.
            for section in catalog.SECTION_ORDER:
                if section == self.section:
                    continue
                found = _pick_rows(section)
                if found:
                    kodi.log("home: %s is empty, opening on %s instead"
                             % (self.section, section))
                    self.section = section
                    self.rows = found
                    break
        if not self.rows:
            kodi.notify(kodi.localize(32256))
            self.close()
            return
        self.setProperty("pinky.section", self.section)
        self._label_rail()
        self._lay_out_rows()

        self._focus_first_row()
        # Seed the hero from the first item rather than waiting for a focus
        # event, or the top of the screen stays blank until the user moves.
        self._seed_hero()
        self._fill_rest_async()

    def prepare(self):
        """Work out the rows and set their headings before the window is shown.

        A row group is only visible once its heading property is set, and a
        control that is not visible cannot take focus. Doing this inside onInit
        meant the property and the setFocusId landed in the same pass, before
        Kodi had re-evaluated visibility, so the first row refused focus:
        "Control 5000 in window 13000 has been asked to focus, but it can't".
        The arrow keys then moved around the top bar instead of the rows.

        Setting the properties on the window object before doModal means the
        groups are already visible the first time it renders.
        """
        self.rows = _pick_rows(self.section)
        self.setProperty("pinky.section", self.section)
        self.setProperty("pinky.version", "Pinky %s" % kodi.addon_version())
        self._label_rail()
        for index in range(len(self.rows)):
            self._set_title(index, catalog.row_title(self.rows[index]))
        return bool(self.rows)

    def _lay_out_rows(self):
        """Title every row, then fill until three of them have something in.

        Preloading the *first* three would spend every visible slot on rows
        that are enabled but empty - a Trakt chart with no account, an anime
        row the service has not warmed - so it counts the ones that actually
        came back with items.

        Both the first paint and a change of tab do exactly this, and did it
        in two copies.
        """
        for index in range(len(self.rows)):
            self._set_title(index, catalog.row_title(self.rows[index]))

        filled = 0
        for index in range(len(self.rows)):
            if filled >= PRELOAD_ROWS:
                break
            self._fill(index)
            if self.data.get(index):
                filled += 1

    def _focus_first_row(self):
        """Focus the first row that actually has something in it.

        Rows that came back empty have had their heading cleared and are
        therefore hidden, so focusing row zero regardless would land on a
        control that is not there.
        """
        for index in sorted(self.data):
            if self.data.get(index):
                self.setFocusId(LIST_BASE + index)
                self._start_of_row(LIST_BASE + index)
                self._update_hero(index)
                return True
        # Nothing filled: every row is hidden, so row zero is not there to
        # focus either and the screen would be black with no way off it but
        # the back button. The top bar is always visible, so the viewer can
        # still reach search, tools and the settings that will fix it. That
        # became easier to hit when an empty row started being remembered as
        # empty - a TMDB outage now paints this screen rather than a stale one.
        kodi.log("home: no row has anything in it, focusing the top bar")
        self.setFocusId(BUTTON_SEARCH)
        # Deliberately not "set up Pinky". Every row being empty is usually an
        # outage rather than a missing key, and the rows that need no key at
        # all are in this list too - so a wizard is as likely to have nothing
        # to fix as something.
        #
        # The rest of the hero has to be cleared with it. Setting only the
        # title left the previous tab's year, rating, plot and backdrop
        # underneath, so an empty Films tab read "Nothing to show right now"
        # over Attack on Titan's synopsis - which looks like a bug in the
        # thing that *is* working rather than an empty tab.
        self._blank_hero(kodi.localize(32414))

    def _blank_hero(self, title=""):
        """Put a message in the hero and clear everything that described the
        item that used to be there."""
        self.setProperty("pinky.hero.title", title)
        for name in ("plot", "meta", "fanart"):
            self.setProperty("pinky.hero.%s" % name, "")

    def onAction(self, action):
        code = action.getId()
        # First thing, and before anything reads a position: this is the GUI
        # thread, which is the only place a list may be added to.
        self._absorb()
        if code in (ACTION_PREVIOUS_MENU, ACTION_NAV_BACK):
            if self._stay_put():
                return
            self._cleanup()
            self.close()
            return
        if code == ACTION_MOVE_RIGHT and self._on_rail():
            # Back into the content. The skin points the rail at row 5000,
            # which is the wrong row whenever the first one came back empty -
            # and on the Live tab without the bundled data, every one of them.
            self._focus_first_row()
            return
        if code in (ACTION_MOVE_UP, ACTION_MOVE_DOWN) and self._move_row(code):
            return
        if code in MOVE_ACTIONS:
            self._update_hero()
            self._fill_ahead()
            # Deliberately not on mouse movement. Kodi sends ACTION_MOUSE_MOVE
            # while the pointer merely rests over the window, and Kodi moves
            # the selection on hover, so a pointer left anywhere near the end
            # of a row fetched page after page on its own: measured at 94
            # items in a row nobody had touched, during the startup wait, with
            # no input of any kind. Hovering is not scrolling.
            if code != ACTION_MOUSE_MOVE:
                self._extend_ahead()
        elif code == ACTION_CONTEXT_MENU:
            self._context_menu()

    def _quit(self):
        """Leave, one way or the other. Asks first, and offers both.

        The two are genuinely different and the difference is worth a menu
        rather than a guess. Minimise leaves Kodi running and drops to
        whatever is behind it - the Android launcher, the desktop - so coming
        back is immediate and nothing is reloaded. Close ends Kodi, which
        frees the memory: on a box with a gigabyte of it shared with Android,
        that is not a detail.
        """
        options = [kodi.localize(32477), kodi.localize(32478)]
        choice = kodi.select(options, kodi.localize(32473))
        if choice < 0:
            return
        self._cleanup()
        self.close()
        if choice == 0:
            kodi.log("minimising at the viewer's request", kodi.LOG_INFO)
            kodi.run_builtin("Minimize()")
        else:
            kodi.log("closing at the viewer's request", kodi.LOG_INFO)
            kodi.run_builtin("Quit()")

    def _stay_put(self):
        """Should back keep us here rather than drop out to Kodi?

        On a box that exists to run this add-on, backing out of the home
        screen lands on Kodi's own interface, which is not somewhere anyone
        wanted to go - it is the screen this add-on replaces. So with "stay in
        Pinky" switched on, back does nothing here.

        Only *here*. Back still works everywhere inside Pinky - out of a film's
        details, out of the source picker, out of a season's episodes - because
        those are places you can be finished with. The home screen is not.

        And there is deliberately still a way out: the top bar's settings
        button opens this add-on's own settings, where the switch is. A door
        with no handle on the inside is a worse idea than the problem it
        solves.
        """
        from .. import settings

        # If something is playing, back means "take me back to it". That is
        # the gesture anyone would try, and without it a film left running
        # behind this window can only be heard, never returned to.
        import xbmc
        if xbmc.getCondVisibility("Player.HasMedia"):
            kodi.log("back with something playing, returning to it")
            kodi.run_builtin("ActivateWindow(FullScreenVideo)")
            return True

        if not settings.get_bool("ui.stay_in_pinky"):
            return False
        kodi.log("back on the home screen, staying in Pinky")
        return True

    def _move_row(self, code):
        """Move up or down between rows, skipping the ones that are empty.

        Kodi does this itself when a skin says where up and down go. These
        lists say nothing - they only wire left and right, so a horizontal
        list wraps within itself - and Kodi's geometric fallback does not find
        its way out of the nested groups. The result was that **down never
        left the first row**: the main screen of the add-on showed one row and
        everything under it was visible and unreachable with a remote. Six
        presses, focus never moved, confirmed by asking Kodi which control it
        thought was focused.

        Python is the right place to fix it rather than the skin, because only
        Python knows which rows came back empty, and an explicit <ondown> at a
        hidden row would simply fail.
        """
        if self._on_rail():
            # The rail is a vertical grouplist, so Kodi already walks up and
            # down it correctly. Taking over here sent the first press
            # straight into the rows, which made the sections below Home
            # unreachable with a remote.
            return False

        current = self._focused_row()
        if current is None:
            # On the top bar: down goes into the content, up stays put.
            if code == ACTION_MOVE_DOWN:
                return self._focus_first_row()
            return False

        filled = sorted(index for index in self.data if self.data.get(index))
        if not filled:
            return False
        later = [i for i in filled if i > current] if code == ACTION_MOVE_DOWN \
            else [i for i in reversed(filled) if i < current]
        if not later:
            # Past the last row, or above the first: the top bar is up there.
            if code == ACTION_MOVE_UP:
                self.setFocusId(BUTTON_SEARCH)
                return True
            return False

        self.setFocusId(LIST_BASE + later[0])
        self._fill_ahead()
        self._extend_ahead()
        # Last, and the hero after it: filling a row resets it, so a reset
        # done before the fill would be undone by it, and the hero read
        # before the move would describe the item the cursor just left.
        self._start_of_row(LIST_BASE + later[0])
        # The row this is moving to, not whichever one Kodi still thinks is
        # focused: setFocusId above has not necessarily taken effect yet.
        self._update_hero(later[0])
        return True

    def _start_of_row(self, control_id):
        """Land on the row's first item, whatever it was left on before.

        A list keeps its own cursor, so a row scrolled into earlier handed it
        back six titles in - with the row's own heading off to the left and no
        way to tell, from looking, why this row started in the middle while
        the one above it started at the edge. Up and down are how this screen
        is read, and they now read it the same way every time.

        Carrying the *column* across was tried instead and taken back out:
        `_fill` does reset() then addItems(), so a row that arrived late
        dropped the cursor to the start anyway, and the column survived only
        on the rows that happened to be filled already. Going to the start
        deliberately is the behaviour those resets were producing by accident
        on half the screen, which is the version that cannot disagree with
        itself.
        """
        try:
            self.getControl(control_id).selectItem(0)
        except Exception:
            # A row that is hidden or not in this skin: nothing to select,
            # and nothing worth a line in the log on every press.
            pass

    # -- sections ----------------------------------------------------------

    def _offer_resume(self, item):
        """Carry on with something half-watched. True when it was handled.

        **A resume point was a number of seconds and nothing else**, so
        pressing Continue Watching searched every provider over again and
        opened the picker: carrying on with a film meant choosing a release a
        second time and hoping it was the one that had been playing. The
        release travels with the place now (`bookmarks.save`), and
        `play._follow` already knows how to find it again among a fresh
        search - that is how the next-episode card stays in the same release.

        A film resumes outright, because there is nothing else a press on a
        half-watched film could reasonably mean. An episode asks, because
        there are two reasonable meanings and they are far apart: carry on
        where you stopped, or go and look at the series it belongs to. The
        second lands on that same episode rather than at the top of the list,
        so the answer to "which one was I on" is on the screen.

        **The question does not depend on knowing the release.** It did at
        first, and that was wrong twice over: a bookmark written before the
        release began travelling with it has none, and neither does one for a
        programme that played from a broadcaster rather than from a torrent -
        so on those series pressing Continue Watching silently went back to
        doing the old thing instead of asking. Carrying on without a release
        still carries on at the right place; it only means the picker opens
        to choose a copy, which is what used to happen every time.
        """
        resume = (item.get("extra") or {}).get("resume") or {}
        if not resume.get("position") and not resume.get("release"):
            return False
        kind = item.get("type")
        if kind == "movie":
            self._play_resume(item, resume)
            return True
        if kind != "episode":
            return False

        season = int(item.get("season") or 0)
        episode = int(item.get("episode") or 0)
        picked = kodi.select(
            [kodi.localize(32651, "%dx%02d" % (season, episode)),
             kodi.localize(32652)],
            item.get("show_title") or item.get("title") or "")
        if picked == 0:
            self._play_resume(item, resume)
        elif picked == 1:
            self._open_series_at(item)
        return True

    def _play_resume(self, item, resume):
        """Hand Kodi the same release, and let it resume where it stopped.

        The position itself is not passed: Kodi resumes from the resume point
        on the item, which `trakt_state.annotate` has already put there and
        which is what draws the progress bar under the poster. Passing a
        start offset as well would be two sources of truth for one number.
        """
        ids = item.get("ids") or {}
        extra = item.get("extra") or {}
        if item.get("type") == "episode":
            url = router.url_for("episode", tmdb=extra.get("tmdb_show"),
                                 season=item.get("season"),
                                 episode=item.get("episode"),
                                 follow=resume.get("release"),
                                 route=resume.get("route"))
        else:
            url = router.url_for("movie", tmdb=ids.get("tmdb"),
                                 imdb=ids.get("imdb"),
                                 follow=resume.get("release"),
                                 route=resume.get("route"))
        kodi.log("resuming %s in %s"
                 % (item.get("title", ""), (resume.get("release") or "")[:70]))
        kodi.play_media(url, item)

    def _open_series_at(self, item):
        """The show this episode belongs to, open on this episode.

        Landing at the top of season one after asking to see the series an
        episode belongs to is the add-on losing the viewer's place a second
        time, which is the whole complaint this answers.
        """
        from ..meta import tmdb
        from .details_window import open_details

        tmdb_show = (item.get("extra") or {}).get("tmdb_show")
        if not tmdb_show:
            return
        try:
            show = tmdb.show(tmdb_show)
        except Exception:
            kodi.log_exception("could not open the series")
            return
        if not show:
            return
        open_details(show, season=item.get("season"),
                     episode=item.get("episode"))

    def _open_downloads(self):
        """Everything kept on the device, as a list of its own.

        A listing rather than a tab of rows: there is one row's worth of it,
        and what somebody opening this wants is to see all of it at once and
        to be able to remove something, which a directory does and a poster
        rail does not.
        """
        self._cleanup()
        self.close()
        kodi.activate_window(router.url_for("row", id="downloaded"))

    def _label_rail(self):
        """Name the rail's entries from the catalog rather than from the XML.

        The skin could hold the string ids itself, and did at first. Putting
        them here keeps one list of sections instead of two that have to agree
        - adding a section to `catalog.SECTIONS` and forgetting the XML would
        otherwise give an unlabelled button that still worked.
        """
        for index, section_id in enumerate(catalog.section_ids()):
            self.setProperty("pinky.rail%d.title" % index,
                             catalog.section_title(section_id))
        self.setProperty("pinky.rail%d.title" % len(catalog.SECTIONS),
                         kodi.localize(32261))       # Settings
        # The Downloads shortcut labels itself into existence: the skin binds
        # the button's visibility to this property, so an empty string is how
        # it stays off the rail until there is a download to reach.
        self._refresh_rail_shortcut()

    def _switch_section(self, section):
        """Swap the whole set of rows for another section's.

        Everything per-row is thrown away, because every index now means a
        different row: the data, which pages have been fetched, which rows are
        finished, and any page still in flight. Keeping any of it would show
        one section's films under another section's heading.
        """
        if section == self.section:
            return
        kodi.log("switching to the %s section" % section)
        self.section = section
        self.setProperty("pinky.section", section)
        self._rebuild()

    def _reload(self):
        """Draw this section again from scratch.

        Kids mode replaces the rows rather than filtering them, so switching
        it leaves every slot on screen holding something from the catalogue
        that no longer applies. `kodi.refresh_container` cannot help: it
        refreshes a *directory*, and this is a window.
        """
        kodi.log("reloading the %s section" % self.section)
        self._rebuild()

    def _reconcile_local_rows(self):
        """Forget a cached "nothing here" that the files on disk contradict.

        Continue Watching and Downloaded are built from `bookmarks.json` and
        `downloads.json`, and `catalog.load` remembers an empty answer for
        five minutes the way it does for any row - which is right for a row
        that asks somebody else's API and wrong for one that reads a file
        this process just wrote. Stop something, go back to the menu, and the
        row stayed empty until that expired: "I started and stopped it and
        Continue Watching is not there."

        `_refresh_row` already invalidates, but only `onInit` calls it, so
        every other way of redrawing - opening the window, switching tab -
        went on reading the stale nothing. This asks the only question that
        matters, and asks it of the cache rather than of the network: the
        file says there is something and the cache says there is not.
        """
        for row_id, signature in (("continue", _continue_signature()),
                                  ("downloaded", _downloads_signature())):
            if not signature:
                continue
            try:
                if catalog.peek(row_id, section=self.section) == []:
                    kodi.log("home: %s is cached empty but the file is not, "
                             "so asking again" % row_id)
                    catalog.invalidate(row_id)
            except Exception:
                kodi.log_exception("could not reconcile the %s row" % row_id)

    def _rebuild(self):
        self._reconcile_local_rows()
        with self.lock:
            self.generation += 1
            self.loading.clear()
            self.extending.clear()

        for index in range(ROW_SLOTS):
            self._set_title(index, "")
            try:
                self.getControl(LIST_BASE + index).reset()
            except Exception:
                pass          # a slot the skin has but this section never used

        self.data.clear()
        self.filled.clear()
        self.pages.clear()
        self.exhausted.clear()
        self.pending.clear()
        self.barren.clear()

        self.rows = _pick_rows(self.section)
        self._lay_out_rows()

        if not self._focus_first_row():
            # Nothing in this section yet. Leave focus on the rail rather than
            # sending it to the top bar: the viewer is picking sections, and
            # the next thing they will want is a different one.
            self.setFocusId(SECTION_BASE + catalog.section_ids().index(self.section))
        self._seed_hero()
        self._fill_rest_async()

    def _section_for(self, control_id):
        index = control_id - SECTION_BASE
        ids = catalog.section_ids()
        return ids[index] if 0 <= index < len(ids) else None

    def _on_rail(self):
        """Anywhere on the rail, settings included.

        Settings is not a section, so asking `_section_for` about it answers
        None - which would have made up, down and right behave on that one
        entry as though focus were in the rows.
        """
        return (SECTION_BASE <= self.getFocusId() <= BUTTON_RAIL_SETTINGS
                or self.getFocusId() == BUTTON_RAIL_DOWNLOADS)

    def onClick(self, control_id):
        section = self._section_for(control_id)
        if section:
            self._switch_section(section)
            return
        if control_id == BUTTON_RAIL_SETTINGS:
            self._tools()
            return
        if control_id == BUTTON_RAIL_DOWNLOADS:
            self._open_downloads()
            return
        if control_id == BUTTON_NOW_PLAYING:
            kodi.run_builtin("ActivateWindow(FullScreenVideo)")
            return
        if control_id == BUTTON_EXIT:
            self._quit()
            return
        if control_id == BUTTON_SEARCH:
            self._open_search()
            return
        if LIST_BASE <= control_id < LIST_BASE + ROW_SLOTS:
            self._open_selected(control_id - LIST_BASE)

    def onFocus(self, control_id):
        if LIST_BASE <= control_id < LIST_BASE + ROW_SLOTS:
            self._absorb()
            self._fill_ahead()
            # The only event that fires while somebody waits for a download,
            # so this is where the bar advances. Costs a stamped read of a
            # small JSON file, and rebuilds nothing unless it has moved.
            self._refresh_downloads()

    # -- filling rows ------------------------------------------------------

    def _set_title(self, index, title):
        self.setProperty("pinky.row%d.title" % index, title or "")

    def _refresh_continue(self):
        """Draw Continue Watching again when what it holds has changed.

        The window is built once and stays open under every video, so this
        row kept what it held when Pinky opened: Top Gun: Maverick was saved
        at 1:22 and the row went on starting at Hikaru no Go. Only a change
        in which titles, and in what order, redraws it - the position inside
        one is saved every few seconds and changes nothing on this row.
        """
        self._refresh_row("continue", _continue_signature(), "_continue_seen")

    def _refresh_rail_shortcut(self):
        """Put Downloads on the rail, or take it off, as downloads come and go.

        The rail is labelled when the window is built and when a section is
        switched, and a download finishing does neither - so the first thing
        anybody ever downloads left the shortcut absent until Pinky was
        closed and opened again, which is the one moment they would look for
        it. This runs where the Downloaded row is already refreshed, so it
        costs the read that was happening anyway.
        """
        downloaded = False
        try:
            from ..offline import library
            downloaded = bool(library.all_entries())
        except Exception:
            kodi.log_exception("could not look for downloads")
        self.setProperty("pinky.rail%d.title" % (len(catalog.SECTIONS) + 1),
                         kodi.localize(32653) if downloaded else "")

    def _refresh_downloads(self):
        """Draw Downloaded again as files arrive, and when one is removed.

        The same problem as Continue Watching and a worse version of it: the
        progress bar under a downloading poster is fed by a ListItem property,
        which is fixed when the item is built, so the only way it moves is to
        build the row again. The signature rounds to 32 MB, because the bar is
        190 pixels wide and anything finer is a redraw nobody can see.
        """
        self._refresh_row("downloaded", _downloads_signature(),
                          "_downloads_seen")
        self._refresh_rail_shortcut()

    def _refresh_row(self, row_id, signature, attr):
        """Rebuild one row, if what it holds has changed since last time."""
        if signature == getattr(self, attr, None):
            return
        setattr(self, attr, signature)
        catalog.invalidate(row_id)
        slots = [index for index, row in enumerate(self.rows)
                 if row.get("id") == row_id]
        if not slots:
            if signature and row_id in catalog.enabled_row_ids(self.section):
                self._rebuild()          # the row was not drawn at all yet
            return
        with self.lock:
            self.filled.discard(slots[0])
        worker = threading.Thread(target=self._fill, args=(slots[0],),
                                  name="pinky-%s" % row_id)
        worker.daemon = True
        worker.start()

    def _fill(self, index):
        """Populate one row slot from cache, falling back to a live fetch."""
        with self.lock:
            if index in self.filled or index in self.loading:
                return
            self.loading.add(index)
        try:
            row = self.rows[index]
            entries = catalog.peek(row["id"], section=self.section)
            if entries is None:
                entries = catalog.load(row["id"], section=self.section)
            entries = trakt_state.annotate(entries or [])
            if not entries:
                self._set_title(index, "")     # hides the whole group
                return
            self.data[index] = entries
            self.pages[index] = 1
            control = self.getControl(LIST_BASE + index)
            control.reset()
            control.addItems([
                listing.make_list_item(item, items.row_label(item))
                for item in entries])
        except Exception:
            kodi.log_exception("failed to fill home row %d" % index)
            self._set_title(index, "")
        finally:
            with self.lock:
                self.loading.discard(index)
                self.filled.add(index)

    def _fill_rest_async(self):
        """Fill the remaining rows on one worker thread, newest first.

        A single thread is used on purpose. Parallel filling would fight the
        GUI thread for the Python lock and make scrolling stutter.
        """
        def worker():
            for index in range(PRELOAD_ROWS, len(self.rows)):
                if kodi.abort_requested():
                    return
                self._fill(index)

        # Named, so a test can wait for this window's work rather than for
        # every daemon thread in the process - the shared HTTP pool's workers
        # are daemons under Python 3.8 and never finish by design.
        thread = threading.Thread(target=worker, name="pinky-home-worker")
        thread.daemon = True
        thread.start()

    def _fill_ahead(self):
        """Make sure the rows just below the focused one are ready."""
        current = self._focused_row()
        if current is None:
            return
        for index in range(current, min(current + LOOKAHEAD + 1, len(self.rows))):
            if index not in self.filled:
                self._fill(index)

    # -- growing a row as it is scrolled -----------------------------------

    def _extend_ahead(self):
        """Fetch the next page of the focused row if the end is in sight.

        A row used to be one page and stop, so scrolling right ran into a wall
        after twenty items with no indication that there was more - the
        catalogue looked far smaller than it is. Now the row grows under the
        cursor.

        Two decisions worth keeping. It is done on a worker thread, because a
        page is an HTTP round trip and doing it on the GUI thread would freeze
        the scroll for as long as TMDB takes to answer, which is exactly the
        moment the viewer is holding the button down. And the new items are
        appended rather than the list being rebuilt: `reset()` would drop the
        selection back to the start, which on a device where the fetch takes a
        second reads as the row throwing the viewer out.
        """
        index = self._focused_row()
        if index is None or not self._wants_more(index):
            return
        with self.lock:
            if index in self.extending:
                return
            self.extending.add(index)

        thread = threading.Thread(target=self._extend, args=(index,),
                                  name="pinky-home-worker")
        thread.daemon = True
        thread.start()

    def _wants_more(self, index):
        """Is the selection near the end of a row that has more to give?"""
        if (index in self.exhausted or index in self.extending
                or self.pending.get(index)):
            return False
        entries = self.data.get(index)
        if not entries or len(entries) >= MAX_ITEMS:
            return False
        row = self.rows[index] if index < len(self.rows) else None
        if not row or not catalog.has_more(row["id"]):
            return False
        try:
            position = self.getControl(LIST_BASE + index).getSelectedPosition()
        except Exception:
            return False
        return position >= len(entries) - EXTEND_MARGIN

    def _extend(self, index):
        """Fetch one more page for a row. Runs on a worker thread."""
        with self.lock:
            generation = self.generation
            section = self.section
            try:
                row = self.rows[index]
            except IndexError:
                self.extending.discard(index)
                return
            row_id = row["id"]
            page = self.pages.get(index, 1) + 1
            current = (self.data.get(index, []) + self.pending.get(index, []))
            known = {items.unique_key(item) for item in current}
        try:
            entries = catalog.load(row_id, page=page, section=section) or []
            fresh = [] if not entries else [
                item for item in trakt_state.annotate(entries)
                if items.unique_key(item) not in known]
            with self.lock:
                current_row = self.rows[index] if index < len(self.rows) else None
                if (generation != self.generation or section != self.section
                        or not current_row or current_row.get("id") != row_id):
                    return
                if not entries:
                    self.exhausted.add(index)
                    kodi.log("row %s has no page %d" % (row_id, page))
                    return
                if not fresh:
                    self.pages[index] = page
                    self.barren[index] = self.barren.get(index, 0) + 1
                    kodi.log("row %s page %d repeated what we had (%d in a row)"
                             % (row_id, page, self.barren[index]))
                    if self.barren[index] >= BARREN_PAGES:
                        self.exhausted.add(index)
                    return
                self.barren[index] = 0
                self.pages[index] = page
                self.pending.setdefault(index, []).extend(fresh)
        except Exception:
            with self.lock:
                if generation != self.generation:
                    return
                self.barren[index] = self.barren.get(index, 0) + 1
                if self.barren[index] >= BARREN_PAGES:
                    self.exhausted.add(index)
            kodi.log_exception("failed to extend home row %d" % index)
        finally:
            with self.lock:
                if generation == self.generation:
                    self.extending.discard(index)

    def _absorb(self):
        """Put fetched pages into their controls. GUI thread only.

        This exists because of a bug the viewer described exactly: scrolling
        right faster than the next page loaded threw the selection back to the
        start of the row. Adding items to a list Kodi is *currently
        navigating*, from a worker thread, makes it reflow underneath the
        cursor - measured in a real Kodi, the cursor went 56 -> 0 on one
        append, and slid backwards by ten or twenty on several others. From
        the sofa that reads as the row throwing you out for scrolling too
        fast, which is the one thing an endless row must never do.

        So the worker only fetches, and the items are added here, inside a
        Kodi callback, which is the GUI thread. The position is read before
        and restored after regardless, because a list that has just changed
        length is entitled to move its own cursor and this is cheap insurance.
        """
        if not self.pending:
            return
        for index in sorted(self.pending):
            fresh = self.pending.pop(index, None)
            if not fresh:
                continue
            try:
                control = self.getControl(LIST_BASE + index)
                before = control.getSelectedPosition()
                self.data[index] = self.data.get(index, []) + fresh
                control.addItems(
                    [listing.make_list_item(item, items.row_label(item))
                     for item in fresh])
                # Unconditionally, and this is the whole fix. Both addItems
                # and selectItem post *thread messages* rather than acting on
                # the control there and then, so getSelectedPosition() right
                # after an append reads the state before it - which is why
                # guarding this on "did the position change?" did nothing at
                # all, and the row still threw the viewer back to the start.
                # The messages are processed in the order they were posted, so
                # the rebind lands first and this lands on top of it.
                control.selectItem(before)
                kodi.log("row %s grew to %d items, cursor held at %d"
                         % (self.rows[index]["id"], len(self.data[index]),
                            before))
            except Exception:
                self.exhausted.add(index)
                kodi.log_exception("failed to add page to home row %d" % index)

    # -- selection ---------------------------------------------------------

    def _focused_row(self):
        control_id = self.getFocusId()
        if LIST_BASE <= control_id < LIST_BASE + ROW_SLOTS:
            return control_id - LIST_BASE
        return None

    def _focused_item(self):
        index = self._focused_row()
        if index is None:
            return None
        entries = self.data.get(index)
        if not entries:
            return None
        try:
            position = self.getControl(LIST_BASE + index).getSelectedPosition()
        except Exception:
            return None
        if 0 <= position < len(entries):
            return entries[position]
        return None

    def _seed_hero(self):
        """Fill the hero from the first row, before any focus event arrives."""
        for index in sorted(self.data):
            entries = self.data.get(index)
            if entries:
                self._show_hero(entries[0])
                return

    def _show_hero(self, item):
        art = item.get("art") or {}
        self.setProperty("pinky.hero.title", _hero_title(item))
        self.setProperty("pinky.hero.plot", item.get("plot") or "")
        # Only a real backdrop goes behind the hero. Falling back to the poster
        # stretches a portrait image, or a channel logo, across the whole
        # screen, which looks worse than the plain background.
        self.setProperty("pinky.hero.fanart", art.get("fanart") or "")
        self.setProperty("pinky.hero.meta", _hero_meta(item))

    def _update_hero(self, index=None):
        """Describe what the cursor is on, or what it is being sent to.

        **setFocusId is queued, and getFocusId answers now.** Moving between
        rows sets focus and then asked Kodi which control was focused, which
        still said the row being left - so the hero described a title from
        the row above or below the one the cursor had landed on. Intermittent
        by nature: it depended on whether Kodi had got round to the focus
        change before the next line of Python ran, which is why it showed the
        wrong name only sometimes.

        A caller that knows where it is sending the cursor passes the row,
        and then nothing is asked of Kodi at all.
        """
        item = (self._focused_item() if index is None
                else self._item_in_row(index))
        if item:
            self._show_hero(item)

    def _item_in_row(self, index, position=0):
        """One item from a row, without asking Kodi anything."""
        entries = self.data.get(index) or []
        return entries[position] if 0 <= position < len(entries) else None

    def _open_selected(self, index):
        entries = self.data.get(index)
        if not entries:
            return
        try:
            position = self.getControl(LIST_BASE + index).getSelectedPosition()
        except Exception:
            return
        if not (0 <= position < len(entries)):
            return
        item = entries[position]

        # Something half-watched is a different press from something new.
        if self._offer_resume(item):
            return

        # Movies and shows get the details screen. Channels and VOD entries
        # have nothing to show there, so they act immediately.
        if item.get("type") in ("movie", "show"):
            from .details_window import open_details
            open_details(item)
            return

        url, is_folder = listing.target_url(item)
        if not url:
            return
        if is_folder:
            self._cleanup()
            self.close()
            kodi.activate_window(url)
        else:
            kodi.play_media(url, item)

    def _tools(self):
        """The Tools menu, without leaving the window.

        It used to open the settings dialog directly, so everything else Tools
        offers - the setup wizard, the accounts screen, the device report,
        checking for an update - was reachable only from the plain directory
        listing, which the dashboard never shows. They were, in effect, not
        there. Opening the directory instead would navigate out of this window
        into Kodi's file browser, which is the thing this add-on exists to
        avoid, so the entries are offered as a list and the chosen one runs in
        place. A group opens a second list rather than a directory, for the
        same reason.
        """
        from .handlers import tool_entries

        group = ""
        while True:
            entries = tool_entries(group)
            choice = kodi.select([kodi.localize(string_id)
                                  for string_id, _url, _group in entries],
                                 kodi.localize(32255))
            if not (0 <= choice < len(entries)):
                return
            _string_id, url, is_group = entries[choice]
            if not is_group:
                if "action=kids_toggle" in url:
                    # In place, not through RunPlugin: a plugin call is
                    # asynchronous, so the window would have no idea when to
                    # redraw - and kids mode replaces every row on screen.
                    from .handlers import toggle_kids

                    toggle_kids()
                    self._reload()
                    return
                kodi.run_builtin("RunPlugin(%s)" % url)
                return
            # A group's url is the same route with a group parameter, which is
            # what the directory listing follows. Here the name is enough.
            group = url.rsplit("group=", 1)[-1]

    def _context_menu(self):
        item = self._focused_item()
        if not item:
            return
        entries = listing.context_menu(item)
        if not entries:
            return
        choice = kodi.select([label for label, _ in entries], item.get("title", ""))
        if choice >= 0:
            kodi.run_builtin(entries[choice][1])

    def _open_search(self):
        """Open the search window, which now shows its own results.

        It used to hand the typed query to the `search_query` directory route
        and close the dashboard, which put the viewer in Kodi's video browser
        - a different interface, where our details window and its "Choose a
        source" button do not exist. Searching therefore lost the picker
        entirely, while picking a *suggestion* kept it, because that path came
        back through our own window.
        """
        from .search_window import open_search
        open_search(modal_result=True)

    def _cleanup(self):
        for index in range(ROW_SLOTS):
            self.clearProperty("pinky.row%d.title" % index)
        for name in ("title", "plot", "fanart", "meta"):
            self.clearProperty("pinky.hero.%s" % name)
        self.clearProperty("pinky.section")
        for index in range(len(catalog.SECTIONS) + 1):
            self.clearProperty("pinky.rail%d.title" % index)
        self.data.clear()
        self.pages.clear()
        self.exhausted.clear()
        self.barren.clear()


def _continue_signature():
    """The half-watched titles, newest first - what Continue Watching shows."""
    from .. import bookmarks
    try:
        entries = bookmarks.all_entries()
    except Exception:
        return ()
    return tuple(sorted(entries, key=lambda key: -entries[key].get("at", 0)))


def _downloads_signature():
    """What is downloaded and roughly how far each has got."""
    try:
        from ..offline import library
        entries = library.all_entries()
    except Exception:
        return ()
    return tuple(sorted(
        (key, record.get("state"),
         int(record.get("got") or 0) // (32 * 1024 ** 2))
        for key, record in entries.items()))


def _pick_rows(section=catalog.HOME):
    """The rows this window will draw, and a complaint about any it cannot.

    The window has a fixed number of row controls, so a viewer who enables
    more rows than that gets the first ROW_SLOTS of them. That part is fine.
    What was not fine is that it happened in silence: the slice sat inline in
    two places, and the rows it removed had every appearance of working -
    enabled in the settings, warmed by the background service, present in the
    cache, listed by every tool that asks the catalog rather than the window.
    Only the screen disagreed, and a screen that is missing a row does not say
    which one.
    """
    rows = catalog.enabled_rows(section)
    if len(rows) <= ROW_SLOTS:
        return rows
    dropped = [row["id"] for row in rows[ROW_SLOTS:]]
    kodi.log("home: section %s has %d rows but only %d can be drawn, so these "
             "are not on the screen: %s"
             % (section, len(rows), ROW_SLOTS, ", ".join(dropped)),
             kodi.LOG_WARNING)
    return rows[:ROW_SLOTS]


def _hero_title(item):
    """The big line: the show, where there is one.

    An episode's `title` is the episode's own name, so the hero read "אמון"
    over a description of Mike Tyson and nothing on the screen said which
    programme that was. The show is what somebody recognises; the episode
    moves to the grey line below, which has room for it.
    """
    if item.get("type") == "episode" and (item.get("show_title") or "").strip():
        return item["show_title"].strip()
    return item.get("title") or ""


def _hero_meta(item):
    """The small grey line under the hero title."""
    bits = []
    # The episode's own name, because the line above it is now the show's.
    # Only its name: "1x03" beside it was tried and Kodi's left-to-right
    # layout tore the pair apart, putting the number at the far end of a
    # Hebrew line with three bullets between it and the title it belonged to.
    # The number is already under the poster the viewer is looking at, in a
    # label that is one run and survives, so printing it twice bought a
    # reordering bug and nothing else.
    if (item.get("type") == "episode"
            and (item.get("show_title") or "").strip()
            and (item.get("title") or "").strip()):
        bits.append(item["title"].strip())
    if item.get("year"):
        bits.append(str(item["year"]))
    if item.get("rating"):
        bits.append("%.1f" % item["rating"])
    genres = item.get("genres") or []
    if genres:
        bits.append(" / ".join(genres[:3]))
    if item.get("mpaa"):
        bits.append(item["mpaa"])
    return "  \u2022  ".join(bits)


def open_home():
    window = HomeWindow("pinky-home.xml", kodi.addon_path(), "default", "1080i")
    stop = threading.Event()
    try:
        # The headings are set before the window is shown so its row groups are
        # already visible on the first render and can take focus.
        window.prepare()
        kodi.clear_busy_dialogs()
        _close_on_abort(window, stop)
        window.doModal()
    finally:
        stop.set()
        del window


def _close_on_abort(window, stop):
    """Close the window when Kodi is shutting down, so the plugin call ends.

    `doModal` blocks until the window closes, and Kodi's abort does not close
    a window - so on quit the invocation holding this window sat there, Kodi
    waited its five seconds and killed the interpreter:

        main.py: trigger Monitor abort request
        main.py: script didn't stop in 5 seconds - let's kill it

    Which is worse than untidy. The process stayed alive after the window had
    gone, so starting Kodi again found the old one still holding its files and
    simply would not open.

    A thread rather than a check inside `doModal`, because there is no inside:
    it does not return until the window is closed, and closing it is the whole
    point. `waitForAbort` is the wait, so this costs nothing while Kodi runs.
    """
    def watch():
        monitor = xbmc.Monitor()
        while not stop.is_set():
            if monitor.waitForAbort(0.5):
                try:
                    window.close()
                except Exception:
                    pass
                return

    thread = threading.Thread(target=watch, name="pinky-quit")
    thread.daemon = True
    thread.start()
    return thread
