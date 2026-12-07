"""The custom home and search windows.

These are the main interface, so an error in them is a black screen. The stub
WindowXML records controls and properties, which is enough to check that rows
are filled, the hero updates, and typing produces suggestions.
"""
import time
import urllib.parse

import pytest

from pinky.ui import home_window, search_window


class FakeAction(object):
    def __init__(self, action_id=0, unicode_char=""):
        self._id = action_id
        self._char = unicode_char

    def getId(self):
        return self._id

    def getUnicode(self):
        return self._char


class Kodi21Action(object):
    """An action shaped like the real thing on Kodi 21.

    xbmcgui.Action there has getId, getButtonCode and the two amounts, and no
    getUnicode at all. The suite's own fake grew a getUnicode that Kodi does
    not have, so the search window called it on every keypress and raised an
    AttributeError that only showed up in a real Kodi.
    """

    def __init__(self, action_id=0):
        self._id = action_id

    def getId(self):
        return self._id

    def getButtonCode(self):
        return 0

    def getAmount1(self):
        return 0.0

    def getAmount2(self):
        return 0.0


def make_items(count, prefix="Title"):
    from pinky.meta import items
    offset = sum((index + 1) * ord(char) for index, char in enumerate(prefix)) * 100
    return [items.new_item("movie", ids={"tmdb": offset + index + 1},
                           title="%s %d" % (prefix, index),
                           year=2020 + index, plot="plot %d" % index,
                           genres=["Drama"], rating=7.5,
                           art={"poster": "p.jpg", "fanart": "f.jpg"})
            for index in range(count)]


# --------------------------------------------------------------------------
# home
# --------------------------------------------------------------------------


@pytest.fixture
def configured(monkeypatch):
    """A TMDB key, which the home window now requires before it builds itself."""
    from pinky.meta import tmdb
    monkeypatch.setattr(tmdb, "has_key", lambda: True)


@pytest.fixture
def home(monkeypatch, configured):
    from pinky import catalog
    from pinky.meta import trakt_state

    rows = [{"id": "row%d" % n, "title_id": 32201, "loader": lambda: [],
             "ttl": 60, "needs": [], "default": True} for n in range(4)]
    monkeypatch.setattr(catalog, "enabled_rows", lambda section=None: rows)
    monkeypatch.setattr(catalog, "row_title", lambda row: "Row " + row["id"])
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: make_items(5, row_id))
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)

    window = home_window.HomeWindow()
    window.onInit()
    return window


def test_the_real_flow_fills_the_rows(monkeypatch, configured):
    """open_home calls prepare() and then Kodi calls onInit().

    Every other home test calls onInit() alone, so none of them exercised the
    order the add-on actually uses. When prepare() started working out the rows
    early, onInit's "have I run already" guard was reading self.rows and
    returned at once: the window drew its headings above completely empty rows.
    """
    from pinky import catalog
    from pinky.meta import trakt_state

    rows = [{"id": "row%d" % n, "title_id": 32201, "loader": lambda: [],
             "ttl": 60, "needs": [], "default": True} for n in range(3)]
    monkeypatch.setattr(catalog, "enabled_rows", lambda section=None: rows)
    monkeypatch.setattr(catalog, "row_title", lambda row: "Row " + row["id"])
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: make_items(5, row_id))
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)

    window = home_window.HomeWindow()
    window.prepare()          # what open_home does before showing the window
    window.onInit()           # what Kodi does when it appears

    assert window.data, "prepare() must not stop onInit from filling the rows"
    assert window.getControl(home_window.LIST_BASE).size() == 5
    assert window.getProperty("pinky.hero.title"), "the hero should be seeded"


def test_onInit_still_only_runs_once(home):
    """It fires again when a dialog closes; the second pass must be a no-op."""
    before = dict(home.data)
    home.onInit()
    assert home.data == before


def test_home_fills_its_rows_and_sets_headings(home):
    assert len(home.rows) == 4
    assert home.getProperty("pinky.row0.title") == "Row row0"
    first = home.getControl(home_window.LIST_BASE)
    assert first.size() == 5


def test_home_only_preloads_the_rows_near_the_top(home):
    """A long home page must not cost more than a short one."""
    assert len(home.filled) <= home_window.PRELOAD_ROWS + 1


def test_opening_the_addon_goes_straight_to_the_pinky_window(monkeypatch,
                                                             settings_module):
    """Entering the add-on should land in the Pinky GUI, not a Kodi file list."""
    from pinky.meta import tmdb
    from pinky.ui import handlers

    settings_module.set("ui.window_home", "true")
    monkeypatch.setattr(tmdb, "has_key", lambda: True)

    opened = []
    import pinky.ui.home_window as hw
    monkeypatch.setattr(hw, "open_home", lambda: opened.append(True))

    handlers.home({})
    assert opened, "the custom window should have been opened"


def test_it_lists_instead_of_flashing_an_empty_window(monkeypatch,
                                                      settings_module):
    """An empty window is worse than a listing that explains itself.

    This used to key on the TMDB key, on the grounds that almost every row
    needs one. It does not any more: the Israeli channels and catalogue are
    bundled data and anime comes from Kitsu, so five rows draw with nothing
    configured, and a fresh install was being shown a file list while the
    window had content waiting. What actually decides is whether any row can
    draw at all.
    """
    from pinky import catalog
    from pinky.ui import handlers

    settings_module.set("ui.window_home", "true")
    monkeypatch.setattr(catalog, "enabled_rows", lambda *a, **k: [])

    opened = []
    import pinky.ui.home_window as hw
    monkeypatch.setattr(hw, "open_home", lambda: opened.append(True))

    handlers.home({})
    assert not opened, "an empty window is worse than a listing that explains"


def test_a_fresh_install_still_gets_the_window(monkeypatch, settings_module):
    """No key configured, but the Israeli and anime rows need none."""
    from pinky.meta import tmdb
    from pinky.ui import handlers

    settings_module.set("ui.window_home", "true")
    monkeypatch.setattr(tmdb, "has_key", lambda: False)

    opened = []
    import pinky.ui.home_window as hw
    monkeypatch.setattr(hw, "open_home", lambda: opened.append(True))

    handlers.home({})
    assert opened, "a first-time viewer was shown a file list"


def test_finishing_setup_opens_the_window(monkeypatch, settings_module):
    """Setup is not the destination; finishing it should show the GUI."""
    from pinky import catalog
    from pinky.ui import wizard

    settings_module.set("tmdb.apikey", "a-key")
    settings_module.set("ui.window_home", "true")
    monkeypatch.setattr(catalog, "invalidate", lambda *a, **kw: None)
    monkeypatch.setattr(catalog, "warm", lambda *a, **kw: 0)

    opened = []
    import pinky.ui.home_window as hw
    monkeypatch.setattr(hw, "open_home", lambda: opened.append(True))

    wizard._finish()
    assert opened, "the viewer should end up in the GUI, not back in a list"


def test_abandoning_setup_does_not_loop_back_into_the_window(monkeypatch,
                                                            settings_module):
    """No key means no window, or declining setup would reopen it forever."""
    from pinky import catalog
    from pinky.ui import wizard

    settings_module.set("tmdb.apikey", "")
    monkeypatch.setattr(catalog, "invalidate", lambda *a, **kw: None)
    monkeypatch.setattr(catalog, "warm", lambda *a, **kw: 0)

    opened = []
    import pinky.ui.home_window as hw
    monkeypatch.setattr(hw, "open_home", lambda: opened.append(True))

    wizard._finish()
    assert not opened


def test_home_draws_the_rows_that_need_no_key(monkeypatch):
    """Without a TMDB key the window used to close itself and offer a wizard.

    That was written when almost every row needed a key. It does not hold any
    more: the Israeli channels and catalogue are bundled data, Kitsu anime
    needs nothing, and the two public Trakt charts need only a client id. The
    catalog already drops rows whose credentials are missing, so what comes
    back is exactly what can be drawn - and closing over a modal yes/no meant
    a fresh install never once saw the home screen.
    """
    from pinky import kodi
    from pinky.meta import tmdb

    monkeypatch.setattr(tmdb, "has_key", lambda: False)
    asked = []
    monkeypatch.setattr(kodi, "yes_no", lambda *a, **kw: asked.append(a) or False)

    window = home_window.HomeWindow()
    window.onInit()

    assert not asked, "a modal over the window is what tore it down"
    assert not window.closed, "the window closed itself on a fresh install"
    assert window.rows, "the rows that need no key should still be drawn"
    assert window.section != "movies", (
        "it should move off the tab whose every row needs a key")


def test_home_still_closes_when_there_is_genuinely_nothing(monkeypatch):
    """The honest version of the guard that was removed."""
    from pinky import catalog

    monkeypatch.setattr(catalog, "enabled_rows", lambda *a, **k: [])

    window = home_window.HomeWindow()
    window.onInit()
    assert window.closed, "a window with no rows at all is a black screen"


def test_home_preloads_past_rows_that_come_back_empty(monkeypatch, configured):
    """An enabled but empty row must not use up a visible slot.

    A Trakt chart with no account and an unwarmed row both return nothing, and
    they sit above the Israeli rows in the default order. Filling the first
    three slots regardless left a blank screen with content further down.
    """
    from pinky import catalog
    from pinky.meta import trakt_state

    rows = [{"id": "row%d" % n, "title_id": 32201, "loader": lambda: [],
             "ttl": 60, "needs": [], "default": True} for n in range(6)]
    empty = {"row0", "row1", "row2"}
    monkeypatch.setattr(catalog, "enabled_rows", lambda section=None: rows)
    monkeypatch.setattr(catalog, "row_title", lambda row: "Row " + row["id"])
    monkeypatch.setattr(catalog, "peek",
                        lambda row_id, section=None: [] if row_id in empty
                        else make_items(5, row_id))
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)

    window = home_window.HomeWindow()
    window.onInit()

    assert window.data.get(3), "the first row with content must be filled"
    assert len([i for i in window.data.values() if i]) >= 1
    assert window.getProperty("pinky.hero.title"), \
        "the hero should come from the first row that actually has something"


def test_home_updates_the_hero_from_the_focused_item(home):
    home.setFocusId(home_window.LIST_BASE)
    home.onAction(FakeAction(home_window.ACTION_MOVE_RIGHT))
    assert home.getProperty("pinky.hero.title") == "row0 0"
    assert home.getProperty("pinky.hero.fanart") == "f.jpg"
    assert "2020" in home.getProperty("pinky.hero.meta")


def test_the_hero_backdrop_is_left_empty_without_a_real_fanart(home):
    """A poster or a channel logo stretched to 16:9 looks broken."""
    home._show_hero({"title": "A channel", "art": {"poster": "logo.png"}})
    assert home.getProperty("pinky.hero.fanart") == ""
    assert home.getProperty("pinky.hero.title") == "A channel"


def test_home_fills_further_rows_as_focus_moves(home):
    before = len(home.filled)
    home.setFocusId(home_window.LIST_BASE + 3)
    home.onAction(FakeAction(home_window.ACTION_MOVE_DOWN))
    assert len(home.filled) >= before


def test_up_and_down_land_on_the_first_item_of_the_row(home):
    """A row scrolled into earlier used to hand the cursor back where it was.

    Six titles in, with the row's own heading off to the left and nothing to
    say why this row started in the middle while the one above it started at
    the edge.
    """
    second = home.getControl(home_window.LIST_BASE + 1)
    second.selectItem(3)                      # been down this row before

    home.setFocusId(home_window.LIST_BASE)
    home.onAction(FakeAction(home_window.ACTION_MOVE_DOWN))

    assert home._focused_row() == 1
    assert second.getSelectedPosition() == 0


def test_it_lands_on_the_first_item_going_up_as_well(home):
    first = home.getControl(home_window.LIST_BASE)
    first.selectItem(4)

    home.setFocusId(home_window.LIST_BASE + 1)
    home.onAction(FakeAction(home_window.ACTION_MOVE_UP))

    assert home._focused_row() == 0
    assert first.getSelectedPosition() == 0


def test_the_hero_describes_the_item_arrived_at_not_the_one_left(home):
    """The hero used to be read before the move, so it named the wrong title."""
    home.getControl(home_window.LIST_BASE + 1).selectItem(3)
    home.setFocusId(home_window.LIST_BASE)
    home.onAction(FakeAction(home_window.ACTION_MOVE_DOWN))

    shown = home.getProperty("pinky.hero.title")
    assert shown, "the hero has to say something for this to be a test"
    assert shown == home.data[1][0]["title"], shown
    assert shown != home.data[1][3]["title"], "that is the item it moved past"


def test_arriving_from_the_top_bar_starts_at_the_first_item(home):
    home.getControl(home_window.LIST_BASE).selectItem(2)
    home.setFocusId(home_window.BUTTON_SEARCH)
    home.onAction(FakeAction(home_window.ACTION_MOVE_DOWN))

    assert home.getControl(home_window.LIST_BASE).getSelectedPosition() == 0


def test_an_empty_row_hides_itself(monkeypatch):
    from pinky import catalog
    from pinky.meta import trakt_state

    rows = [{"id": "empty", "title_id": 32201, "loader": lambda: [],
             "ttl": 60, "needs": [], "default": True}]
    monkeypatch.setattr(catalog, "enabled_rows", lambda section=None: rows)
    monkeypatch.setattr(catalog, "row_title", lambda row: "Empty")
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: [])
    monkeypatch.setattr(catalog, "load",
                        lambda row_id, refresh=False, page=1,
                        section=None: [])
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)

    window = home_window.HomeWindow()
    window.onInit()
    assert window.getProperty("pinky.row0.title") == "", "an empty row should hide"


def test_back_does_not_close_the_home_window(home, settings_module):
    """Escape used to drop the viewer into the Kodi interface this replaces.

    The home screen is the one place back has nowhere good to go. It still
    works everywhere inside Pinky - out of a film, out of the picker, out of
    a season - because those are places you can be finished with.
    """
    home.onAction(FakeAction(home_window.ACTION_NAV_BACK))
    assert home.closed is False

    settings_module.set("ui.stay_in_pinky", "false")
    home.onAction(FakeAction(home_window.ACTION_NAV_BACK))
    assert home.closed is True


# --------------------------------------------------------------------------
# search
# --------------------------------------------------------------------------


@pytest.fixture
def search(monkeypatch):
    from pinky.search import unified

    monkeypatch.setattr(unified, "recent", lambda: ["dune", "severance"])
    monkeypatch.setattr(unified, "remember", lambda q: None)
    monkeypatch.setattr(unified, "suggest",
                        lambda q, limit=12: make_items(3, "Suggest"))

    window = search_window.SearchWindow()
    window.onInit()
    yield window
    window.close()


def test_search_starts_with_recent_queries(search):
    control = search.getControl(search_window.LIST_RESULTS)
    assert control.size() == 2
    assert control.items[0].getLabel() == "dune"




def _type_into_field(search, text, action_id=0):
    """What Kodi does with a physical keyboard: the edit control takes the key
    first, then the window's onAction runs with the field already updated."""
    search.setFocusId(search_window.EDIT_QUERY)
    search.getControl(search_window.EDIT_QUERY).setText(text)
    search.onAction(Kodi21Action(action_id))


def test_search_opens_ready_to_type(search):
    """With the grid focused, a keyboard's first keys run the keymap: measured
    in a real Kodi, Backspace was Back and walked out of the add-on."""
    assert search.getFocusId() == search_window.EDIT_QUERY


def test_a_physical_keyboard_types_into_the_field(search):
    """Kodi 21 gives an action no character, so the grid was the only input
    and a letter typed on a keyboard ran a keymap shortcut instead - one of
    them opens the PVR channel list. A focused edit control is the one place
    Kodi delivers keys as text."""
    _type_into_field(search, "d")
    _type_into_field(search, "du")
    assert search.text == "du"
    assert search.getProperty("pinky.search.text") == "du"


def test_backspace_in_the_field_deletes_one_character_not_two(search):
    _type_into_field(search, "dune")
    _type_into_field(search, "dun", search_window.ACTION_BACKSPACE)
    assert search.text == "dun"


def test_enter_in_the_field_searches_for_what_was_typed(search):
    _type_into_field(search, "dune")
    _type_into_field(search, "dune", search_window.ACTION_ENTER)
    assert search.submitted == "dune"


def test_enter_on_a_keyboard_arrives_as_select_and_still_searches(search):
    """Measured in Kodi 21: the Return key reaches the field as action 7."""
    _type_into_field(search, "hikaru")
    _type_into_field(search, "hikaru", search_window.ACTION_SELECT_ITEM)
    assert search.submitted == "hikaru"


def test_ok_on_an_empty_field_leaves_kodis_keyboard_open(search):
    """A remote pressing OK on the field wants to type, not to search."""
    _type_into_field(search, "", search_window.ACTION_SELECT_ITEM)
    assert search.submitted is None
    assert search.closed is not True


def test_ok_on_a_query_already_run_reopens_the_keyboard_instead(search,
                                                                monkeypatch):
    """A remote has to be able to add a word to a search.

    The only route to Kodi's keyboard is OK on the field, and OK on the field
    searched - so once a query had been run there was no way to change it. The
    second OK on the same text now leaves the keyboard Kodi has just opened
    alone, with the text already in it.
    """
    ran = []
    monkeypatch.setattr(search_window.kodi, "run_builtin", ran.append)

    _type_into_field(search, "hikaru", search_window.ACTION_SELECT_ITEM)
    assert search.submitted == "hikaru"
    assert any("virtualkeyboard" in command for command in ran),         "the first OK searches, so the keyboard has to be closed"

    del ran[:]
    _type_into_field(search, "hikaru", search_window.ACTION_SELECT_ITEM)
    assert not ran, "the keyboard must be left open to be typed into"

    # And adding to it searches again, rather than being stuck.
    _type_into_field(search, "hikaru no go", search_window.ACTION_SELECT_ITEM)
    assert search.submitted == "hikaru no go"


def test_the_field_is_read_on_a_timer_not_only_when_kodi_reports_it(search):
    """Suggestions have to appear however the text arrived.

    They used to wait for Kodi to send this window a click when its keyboard
    closed. Android's keyboard is the system IME and what it returns does not
    reliably reach the control that opened it, so on the platform this add-on
    is written for the list stayed on the recent searches and nothing was ever
    suggested. Nothing below touches an action or a click - which is exactly
    what that case looks like.
    """
    search.getControl(search_window.EDIT_QUERY).setText("severance")
    assert search.text == "", "the window has not been told anything yet"

    deadline = time.time() + 3
    while search.text != "severance" and time.time() < deadline:
        time.sleep(0.01)
    assert search.text == "severance",         "the field watcher never read the field"
    assert search.getProperty("pinky.search.text") == "severance"


def test_the_search_results_list_can_be_left_upwards():
    """Up from the first row has to reach the field again.

    A container keeps up and down for its own items and wraps at the edge
    unless its navigation points elsewhere, so with no `onup` the list was a
    trap: pressing up on the first recent search went to the last one, and the
    only way back to the field was to close the window and open it again.

    Read from the skin, because that is where the bug was - the Python was
    right throughout. The buttons are covered by the test above; this is the
    list, which that one does not look at.
    """
    import os
    import xml.etree.ElementTree as ET

    from conftest import ROOT

    skin = os.path.join(ROOT, "plugin.video.pinky", "resources", "skins",
                        "default", "1080i", "pinky-search.xml")
    root = ET.parse(skin).getroot()
    lists = [c for c in root.iter("control")
             if c.get("type") == "list" and c.get("id")]
    assert lists, "no list in the search skin - has it been restructured?"

    for control in lists:
        control_id = control.get("id")
        target = (control.findtext("onup") or "").strip()
        assert target, "list %s declares no onup, so it cannot be left" % control_id
        assert target != control_id,             "list %s points up at itself, which keeps the focus inside it" % control_id



def test_typing_survives_a_kodi_with_no_getUnicode(search):
    """Kodi 21's Action has no getUnicode, and calling it threw on every key.

    The on-screen grid is the input that always works, so an action the build
    cannot decode has to be ignored rather than fatal.
    """
    search.onAction(Kodi21Action())
    search.onAction(Kodi21Action())
    assert search.text == "", "an undecodable action types nothing"

    _type_into_field(search, "a")
    assert search.text == "a", "the field must still work"



def test_a_physical_keyboard_also_types(search):
    search.setFocusId(search_window.BUTTON_SEARCH)  # not the field
    search.onAction(FakeAction(unicode_char="d"))
    search.onAction(FakeAction(unicode_char="u"))
    assert search.text == "du"



def test_suggestions_never_overwrite_what_was_typed(search):
    """Autocomplete offers, it does not complete for you."""
    search.setFocusId(search_window.BUTTON_SEARCH)  # not the field
    for char in "dun":
        search.onAction(FakeAction(unicode_char=char))
    search._schedule_suggestions()
    import time
    time.sleep(0.5)
    assert search.text == "dun", "the typed text must survive suggestions"


def test_submitting_searches_here_rather_than_handing_kodi_the_query(search):
    """Searching used to close this window and hand the query to the
    `search_query` directory route, which Kodi draws in its own video browser.
    That browser has no details window and no "Choose a source" button, so a
    search could not reach the source picker at all - while picking a
    *suggestion* could, because that path comes back through our own window.
    So the feature looked fine and failed only when somebody searched."""
    search.setFocusId(search_window.BUTTON_SEARCH)  # not the field
    for char in "dune":
        search.onAction(FakeAction(unicode_char=char))
    search.onClick(search_window.BUTTON_SEARCH)
    assert search.submitted == "dune"
    assert search.closed is False, "the results belong in this window"


def test_a_query_that_is_too_short_is_not_submitted(search):
    search.setFocusId(search_window.BUTTON_SEARCH)  # not the field
    search.onAction(FakeAction(unicode_char="d"))
    search.onClick(search_window.BUTTON_SEARCH)
    assert search.submitted is None
    assert search.closed is False


def test_choosing_a_recent_query_reruns_it(search):
    control = search.getControl(search_window.LIST_RESULTS)
    control.position = 1
    search.onClick(search_window.LIST_RESULTS)
    assert search.submitted == "severance"


# --------------------------------------------------------------------------
# which keyboard the search window opens on
# --------------------------------------------------------------------------








def test_a_home_with_nothing_in_it_is_still_navigable(monkeypatch,
                                                      settings_module):
    """Every row hidden means row zero is not there to focus either.

    The screen would be black with no way off it but the back button. The top
    bar is always visible, so search, tools and the settings that will fix it
    stay reachable. This became easier to reach once an empty row started
    being remembered as empty.
    """
    from pinky import catalog
    from pinky.meta import tmdb
    from pinky.ui import home_window

    monkeypatch.setattr(tmdb, "has_key", lambda: True)
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: [])
    monkeypatch.setattr(catalog, "load",
                        lambda row_id, refresh=False, page=1,
                        section=None: [])

    window = home_window.HomeWindow()
    window.prepare()
    window.onInit()

    assert window.getFocusId() == home_window.BUTTON_SEARCH
    assert window.getProperty("pinky.hero.title"), \
        "and it should say something rather than sit blank"


# --------------------------------------------------------------------------
# moving between rows, which Kodi was not doing
# --------------------------------------------------------------------------


class MoveAction(object):
    def __init__(self, action_id):
        self._id = action_id

    def getId(self):
        return self._id


def _home_with_rows(monkeypatch, filled):
    """A home window whose slots hold exactly the rows named in `filled`."""
    from pinky import catalog
    from pinky.meta import tmdb
    from pinky.ui import home_window

    monkeypatch.setattr(tmdb, "has_key", lambda: True)
    window = home_window.HomeWindow()
    window.rows = [{"id": "r%d" % n, "title_id": 0} for n in range(5)]
    window.data = {n: [{"title": "item %d" % n, "type": "movie",
                        "ids": {}, "art": {}}] for n in filled}
    assert catalog is not None
    return window


def test_down_moves_to_the_next_row(monkeypatch):
    """It did not. Six presses and focus never left the first row, so the
    main screen showed one row and everything below it was visible and
    unreachable with a remote."""
    from pinky.ui import home_window

    window = _home_with_rows(monkeypatch, [0, 1, 2])
    window.setFocusId(home_window.LIST_BASE)

    window.onAction(MoveAction(home_window.ACTION_MOVE_DOWN))
    assert window.getFocusId() == home_window.LIST_BASE + 1
    window.onAction(MoveAction(home_window.ACTION_MOVE_DOWN))
    assert window.getFocusId() == home_window.LIST_BASE + 2


def test_up_moves_back_and_then_to_the_top_bar(monkeypatch):
    from pinky.ui import home_window

    window = _home_with_rows(monkeypatch, [0, 1])
    window.setFocusId(home_window.LIST_BASE + 1)

    window.onAction(MoveAction(home_window.ACTION_MOVE_UP))
    assert window.getFocusId() == home_window.LIST_BASE
    window.onAction(MoveAction(home_window.ACTION_MOVE_UP))
    assert window.getFocusId() == home_window.BUTTON_SEARCH


def test_an_empty_row_is_stepped_over(monkeypatch):
    """A row that came back empty has had its heading cleared and is hidden,
    so focusing it would land on a control that is not there."""
    from pinky.ui import home_window

    window = _home_with_rows(monkeypatch, [0, 3])
    window.setFocusId(home_window.LIST_BASE)

    window.onAction(MoveAction(home_window.ACTION_MOVE_DOWN))
    assert window.getFocusId() == home_window.LIST_BASE + 3


def test_down_past_the_last_row_stays_put(monkeypatch):
    from pinky.ui import home_window

    window = _home_with_rows(monkeypatch, [0, 1])
    window.setFocusId(home_window.LIST_BASE + 1)
    window.onAction(MoveAction(home_window.ACTION_MOVE_DOWN))
    assert window.getFocusId() == home_window.LIST_BASE + 1


def test_down_from_the_top_bar_goes_into_the_content(monkeypatch):
    from pinky.ui import home_window

    window = _home_with_rows(monkeypatch, [2])
    window.setFocusId(home_window.BUTTON_SEARCH)
    window.onAction(MoveAction(home_window.ACTION_MOVE_DOWN))
    assert window.getFocusId() == home_window.LIST_BASE + 2


# --------------------------------------------------------------------------
# rows that grow as they are scrolled
# --------------------------------------------------------------------------


def _scrollable_home(monkeypatch, pages, paged=True):
    """A home window with one row whose pages come from `pages`.

    `pages` maps a page number to the items that page returns, so a test can
    say what the second page holds, or that there is not one.
    """
    from pinky import catalog
    from pinky.meta import tmdb, trakt_state
    from pinky.ui import home_window

    monkeypatch.setattr(tmdb, "has_key", lambda: True)
    monkeypatch.setattr(catalog, "has_more", lambda row_id: paged)
    monkeypatch.setattr(catalog, "row_title", lambda row: "Row")
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: list(pages.get(1, [])))
    monkeypatch.setattr(catalog, "enabled_rows",
                        lambda section=None: [
                            {"id": "r0", "title_id": 0, "loader": None,
                             "ttl": 60, "needs": [], "default": True,
                             "paged": paged}])
    monkeypatch.setattr(catalog, "load",
                        lambda row_id, page=1, **kw: list(pages.get(page, [])))
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)

    window = home_window.HomeWindow()
    window.onInit()
    return window


def test_a_row_grows_when_the_selection_nears_its_end(monkeypatch):
    """Scrolling right used to run into a wall after one page, with nothing
    to say there was more, so the catalogue looked far smaller than it is."""
    from pinky.ui import home_window

    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)
    control = window.getControl(home_window.LIST_BASE)
    assert control.size() == 20

    control.selectItem(18)                 # inside EXTEND_MARGIN of the end
    window._extend_ahead()
    _settle()
    window._absorb()                       # what the next keypress does

    assert control.size() == 40, "the next page should have been appended"
    assert len(window.data[0]) == 40
    assert window.pages[0] == 2


def test_a_page_is_never_added_from_the_worker_thread(monkeypatch):
    """The fetch happens off the GUI thread; the append must not.

    This is the bug the viewer hit: adding items to a list Kodi is currently
    navigating makes it reflow under the cursor. Measured in a real Kodi, one
    append moved the selection from item 56 to item 0 - scrolling right faster
    than the page loaded threw you back to the start of the row.
    """
    from pinky.ui import home_window

    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)
    control = window.getControl(home_window.LIST_BASE)

    control.selectItem(18)
    window._extend_ahead()
    _settle()

    assert control.size() == 20, \
        "the worker must not touch the control - only fetch"
    assert window.pending, "the page should be waiting for the GUI thread"

    window._absorb()
    assert control.size() == 40
    assert not window.pending


def test_the_cursor_does_not_move_when_a_row_grows(monkeypatch):
    """Scrolling fast must feel like waiting, never like being thrown out.

    The stub list is better behaved than Kodi's, so this makes it misbehave
    the way the real one was measured to: the append drops the selection back
    to the start. `_absorb` has to put it back.
    """
    from pinky.ui import home_window

    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)
    control = window.getControl(home_window.LIST_BASE)
    control.selectItem(18)

    original = control.addItems

    def reflows(items):
        original(items)
        control.position = 0          # what a real Kodi list did at item 56

    monkeypatch.setattr(control, "addItems", reflows)

    window._extend_ahead()
    _settle()
    window._absorb()

    assert control.size() == 40, "the page still arrives"
    assert control.getSelectedPosition() == 18, \
        "the viewer stays where they were scrolling, not back at the start"


def test_the_cursor_is_put_back_without_asking_whether_it_moved(monkeypatch):
    """The restore must not be guarded on reading the position first.

    In Kodi both addItems and selectItem post thread messages rather than
    acting on the control immediately, so a getSelectedPosition() taken just
    after an append reads the state *before* it. Guarding the restore on "has
    the position changed?" therefore answered no every time and the restore
    never ran - the first version of this fix looked right, passed its tests
    against a synchronous stub, and did nothing at all in a real Kodi.
    """
    from pinky.ui import home_window

    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)
    control = window.getControl(home_window.LIST_BASE)
    control.selectItem(18)

    selected = []
    monkeypatch.setattr(control, "selectItem", lambda n: selected.append(n))

    window._extend_ahead()
    _settle()
    window._absorb()

    assert selected == [18], (
        "the position must be restored whatever the control claims it is; "
        "got %s" % selected)


def test_a_resting_mouse_pointer_does_not_page_through_the_catalogue(
        monkeypatch):
    """Kodi sends mouse-move actions while the pointer merely sits there, and
    moves the selection on hover. A pointer left near the end of a row fetched
    page after page on its own - 94 items in a row nobody had touched, during
    start-up, with no input at all."""
    from pinky.ui import home_window

    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)
    control = window.getControl(home_window.LIST_BASE)
    control.selectItem(19)
    window.setFocusId(home_window.LIST_BASE)

    window.onAction(MoveAction(home_window.ACTION_MOUSE_MOVE))
    _settle()
    assert not window.pending, "hovering is not scrolling"

    window.onAction(MoveAction(home_window.ACTION_MOVE_RIGHT))
    _settle()
    assert window.pending, "but pressing right still grows the row"


def test_a_keypress_absorbs_a_page_that_arrived(monkeypatch):
    """The GUI thread only exists between callbacks, so a page waits for one."""
    from pinky.ui import home_window

    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)
    control = window.getControl(home_window.LIST_BASE)

    control.selectItem(18)
    window._extend_ahead()
    _settle()
    assert control.size() == 20

    window.onAction(MoveAction(home_window.ACTION_MOVE_RIGHT))
    assert control.size() == 40, "the next keypress should take the new page"


def test_a_row_is_left_alone_until_the_end_is_in_sight(monkeypatch):
    """A row nobody scrolls must cost exactly one page."""
    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages)

    window.getControl(home_window.LIST_BASE).selectItem(2)
    assert window._wants_more(0) is False
    window._extend_ahead()
    _settle()
    assert len(window.data[0]) == 20


def test_a_row_that_cannot_page_never_asks(monkeypatch):
    """The live channels and the VOD catalogue are whole lists, not pages."""
    pages = {1: make_items(20, "one"), 2: make_items(20, "two")}
    window = _scrollable_home(monkeypatch, pages, paged=False)

    window.getControl(home_window.LIST_BASE).selectItem(19)
    assert window._wants_more(0) is False


def test_a_row_that_runs_out_stops_being_asked(monkeypatch):
    """TMDB answers past the last page with an empty list rather than an
    error, so an exhausted row would otherwise be re-fetched on every press."""
    from pinky.ui import home_window

    calls = []
    pages = {1: make_items(20, "one")}
    window = _scrollable_home(monkeypatch, pages)

    from pinky import catalog
    monkeypatch.setattr(catalog, "load",
                        lambda row_id, page=1, **kw: calls.append(page) or [])

    window.getControl(home_window.LIST_BASE).selectItem(19)
    window._extend_ahead()
    _settle()
    window._absorb()
    assert calls == [2]

    window._extend_ahead()
    _settle()
    assert calls == [2], "an exhausted row must not be asked again"
    assert window._wants_more(0) is False


def test_a_page_that_repeats_what_we_have_is_not_appended(monkeypatch):
    """A trending list reshuffles between requests and hands back items the
    row already holds. Appending those would grow the row with duplicates."""
    from pinky.ui import home_window

    first = make_items(20, "one")
    window = _scrollable_home(monkeypatch, {1: first, 2: list(first)})

    window.getControl(home_window.LIST_BASE).selectItem(19)
    window._extend_ahead()
    _settle()
    window._absorb()

    assert len(window.data[0]) == 20


def test_one_repeated_page_does_not_end_the_row(monkeypatch):
    """This is what stopped the trending rows after a single page.

    Trending reshuffles, so page two legitimately repeats much of page one -
    and trending is the first row of both the Films and Series tabs, so that
    one duplicate page killed scrolling on the row most likely to be
    scrolled. It steps over the page and carries on.
    """
    from pinky.ui import home_window

    first = make_items(20, "one")
    window = _scrollable_home(monkeypatch, {1: first, 2: list(first),
                                            3: make_items(20, "three")})

    window.getControl(home_window.LIST_BASE).selectItem(19)
    window._extend_ahead()
    _settle()
    window._absorb()
    assert 0 not in window.exhausted, "one repeated page is not the end"
    assert window.pages[0] == 2, "and the row moved past it"

    # The next attempt reaches page three, which has something new.
    window._extend_ahead()
    _settle()
    window._absorb()
    assert len(window.data[0]) == 40


def test_a_row_that_keeps_repeating_is_eventually_finished(monkeypatch):
    """A list that has genuinely run out should stop being asked."""
    from pinky.ui import home_window

    first = make_items(20, "one")
    pages = {n: list(first) for n in range(1, 12)}
    window = _scrollable_home(monkeypatch, pages)

    window.getControl(home_window.LIST_BASE).selectItem(19)
    for _ in range(home_window.BARREN_PAGES):
        window._extend_ahead()
        _settle()
        window._absorb()

    assert 0 in window.exhausted
    assert len(window.data[0]) == 20


def test_a_row_stops_growing_at_the_ceiling(monkeypatch):
    """"Infinite" on a device with a gigabyte of RAM ends in a killed
    process, so the row has a ceiling."""
    from pinky.ui import home_window

    window = _scrollable_home(monkeypatch, {1: make_items(20, "one")})
    window.data[0] = make_items(home_window.MAX_ITEMS, "many")
    window.getControl(home_window.LIST_BASE).selectItem(
        home_window.MAX_ITEMS - 1)
    assert window._wants_more(0) is False


def test_a_row_that_fails_to_grow_still_works(monkeypatch):
    """One page that will not load is not a reason to break the row."""
    from pinky import catalog
    from pinky.ui import home_window

    window = _scrollable_home(monkeypatch, {1: make_items(20, "one")})

    def explode(row_id, page=1, **kw):
        raise ValueError("TMDB is having a moment")

    monkeypatch.setattr(catalog, "load", explode)
    window.getControl(home_window.LIST_BASE).selectItem(19)
    window._extend_ahead()
    _settle()
    window._absorb()

    assert len(window.data[0]) == 20, "the row keeps what it already had"
    assert 0 not in window.exhausted, (
        "one failure is not the end of a row - a request can time out on a "
        "wireless projector and mean nothing at all")

    for _ in range(home_window.BARREN_PAGES):
        window._extend_ahead()
        _settle()
    assert 0 in window.exhausted, "but it does give up eventually"


def _settle():
    """Wait for the worker thread the window starts to finish.

    By name, and that matters. Waiting for every daemon thread in the process
    passed here and failed twelve tests in CI, because a ThreadPoolExecutor's
    workers are daemon threads under Python 3.8 - what Kodi 21 ships and what
    CI runs - and non-daemon from 3.9 on. The shared HTTP pool is process-wide
    and deliberately outlives any one call, so once anything had used it those
    threads were alive forever and this could never return.
    """
    import threading
    import time
    deadline = time.time() + 5
    while time.time() < deadline:
        workers = [t for t in threading.enumerate()
                   if t is not threading.current_thread() and t.is_alive()
                   and t.name == "pinky-home-worker"]
        if not workers:
            return
        for worker in workers:
            worker.join(0.05)
    raise AssertionError("a home window worker never finished")


# --------------------------------------------------------------------------
# back on the home screen
# --------------------------------------------------------------------------


class BackAction(object):
    def getId(self):
        from pinky.ui import home_window
        return home_window.ACTION_NAV_BACK


def test_back_stays_in_pinky_by_default(monkeypatch, settings_module):
    """Because backing out of the home screen has nowhere good to go.

    This add-on is the interface on the box it was written for, so the thing
    behind its home screen is the Kodi interface it replaces. Leaving by
    accident - one press of Escape - put people somewhere nobody meant to be.
    """

    window = _home_with_rows(monkeypatch, [0])
    assert settings_module.get_bool("ui.stay_in_pinky") is True
    window.onAction(BackAction())
    assert window.closed is False


def test_old_home_page_cannot_land_after_section_switch(monkeypatch):
    import threading
    from pinky import catalog
    from pinky.meta import trakt_state
    from pinky.ui import home_window
    old_item = {"type": "movie", "title": "OLD", "ids": {}, "art": {}}
    new_item = {"type": "movie", "title": "NEW", "ids": {}, "art": {}}
    rows = {"movies": [{"id": "old", "title_id": 0}],
            "tv": [{"id": "new", "title_id": 0}]}
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(catalog, "enabled_rows", lambda section=None: rows[section])
    monkeypatch.setattr(catalog, "row_title", lambda row: row["id"])
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None:
                        [new_item] if row_id == "new" else [old_item])

    def load(row_id, page=1, section=None, **_kwargs):
        if row_id == "old" and page == 2:
            entered.set()
            release.wait(2)
            return [dict(old_item, title="OLD PAGE 2")]
        return [new_item] if row_id == "new" else [old_item]

    monkeypatch.setattr(catalog, "load", load)
    monkeypatch.setattr(catalog, "has_more", lambda _row_id: True)
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)
    window = home_window.HomeWindow()
    window.section = "movies"
    window.rows = rows["movies"]
    window.data[0] = [old_item]
    window.pages[0] = 1
    worker = threading.Thread(target=window._extend, args=(0,))
    worker.start()
    assert entered.wait(1)
    window._switch_section("tv")
    release.set()
    worker.join(1)
    window._absorb()
    assert [item["title"] for item in window.data[0]] == ["NEW"]


def test_clearing_short_query_invalidates_inflight_suggestions(monkeypatch):
    import threading
    import time
    from pinky.search import unified
    from pinky.ui import search_window
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(search_window.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(unified, "recent", lambda: ["recent"])

    def suggest(_query):
        entered.set()
        release.wait(2)
        return [{"type": "movie", "title": "stale", "ids": {}, "art": {}}]

    monkeypatch.setattr(unified, "suggest", suggest)
    window = search_window.SearchWindow()
    window._set_text("ab")
    assert entered.wait(1)
    window._set_text("")
    window._show_recent()
    release.set()
    time.sleep(0.02)
    assert window.entries == [{"type": "query", "title": "recent"}]
    # Closed, so its suggestion worker does not outlive the test and read a
    # cache whose profile the next teardown removes.
    window.close()


def test_back_still_leaves_when_the_switch_is_off(monkeypatch, settings_module):
    """A door with no handle on the inside is worse than the problem it solves."""

    settings_module.set("ui.stay_in_pinky", "false")
    window = _home_with_rows(monkeypatch, [0])
    window.onAction(BackAction())
    assert window.closed is True


def test_back_stays_put_when_asked(monkeypatch, settings_module):
    """On a box that exists to run this add-on, backing out of the home screen
    lands on the Kodi interface this add-on replaces."""

    settings_module.set("ui.stay_in_pinky", "true")
    window = _home_with_rows(monkeypatch, [0])
    window.onAction(BackAction())
    window.onAction(BackAction())
    assert window.closed is False


def test_staying_put_does_not_break_the_rest_of_the_window(monkeypatch,
                                                            settings_module):
    """Only the home screen holds on. Everything inside Pinky still goes back,
    and the rest of the window still works - including the way out, which is
    the settings entry at the bottom of the rail."""
    from pinky.ui import home_window

    settings_module.set("ui.stay_in_pinky", "true")
    window = _home_with_rows(monkeypatch, [0, 1])
    window.setFocusId(home_window.LIST_BASE)

    window.onAction(MoveAction(home_window.ACTION_MOVE_DOWN))
    assert window.getFocusId() == home_window.LIST_BASE + 1
    window.onAction(MoveAction(home_window.ACTION_MOVE_UP))
    window.onAction(MoveAction(home_window.ACTION_MOVE_UP))
    assert window.getFocusId() == home_window.BUTTON_SEARCH, \
        "the top bar is still reachable"

    # The way out is one press further in than it used to be: the rail button
    # opens Tools, and the settings dialog holding the switch is one of its
    # entries. A door with no handle on the inside would be worse than the
    # problem staying put solves, so the handle is what is checked here.
    from pinky.ui import handlers

    # By what it is, not where it sits: picking index 2 broke the moment an
    # entry above it was removed, and picked the kids toggle instead.
    settings_at = [n for n, (_s, url, _g) in enumerate(handlers.tool_entries())
                   if "action=open_settings" in url][0]
    offered = {}
    ran = []
    monkeypatch.setattr(home_window.kodi, "select",
                        lambda labels, heading="", **kw:
                        offered.setdefault("labels", labels) is None or settings_at)
    monkeypatch.setattr(home_window.kodi, "run_builtin", ran.append)
    window.onClick(home_window.BUTTON_RAIL_SETTINGS)

    assert offered["labels"], "the rail button has to offer something"
    assert ran and "action=open_settings" in ran[0],         "the switch that turns this off has to stay reachable"


def test_the_rail_button_reaches_everything_tools_offers(monkeypatch,
                                                         settings_module):
    """It used to open the settings dialog and nothing else.

    So the setup wizard, the accounts screen, the device report and checking
    for an update were reachable only from the plain directory listing - which
    the dashboard never shows. They were, in effect, not there.
    """
    from pinky.ui import handlers

    window = _home_with_rows(monkeypatch, [0])
    offered = {}
    monkeypatch.setattr(home_window.kodi, "select",
                        lambda labels, heading="", **kw:
                        offered.setdefault("labels", labels) is None or -1)
    monkeypatch.setattr(home_window.kodi, "run_builtin", lambda command: None)
    window.onClick(home_window.BUTTON_RAIL_SETTINGS)

    assert len(offered["labels"]) == len(handlers.tool_entries())

    # Nothing may be stranded: every entry is either something to run or a
    # group that leads to more, and the maintenance group is the only one.
    reachable = []
    for _string_id, url, is_group in handlers.tool_entries():
        if is_group:
            reachable.extend(u for _s, u, _g
                             in handlers.tool_entries(url.rsplit("group=", 1)[-1]))
        else:
            reachable.append(url)
    for action in ("check_update", "diagnostics", "clear_cache",
                   "open_settings", "kids_toggle"):
        assert any("action=%s" % action in url for url in reachable),             "%s is not reachable from the dashboard" % action

    # Accounts is deliberately absent. It is in the settings dialog, where
    # every service also has its own connect button, so a Tools entry would
    # repeat what is one press away.
    assert not any("action=accounts" in url for url in reachable), \
        "Accounts is back in Tools; it belongs in the settings dialog"


def test_a_group_opens_another_list_rather_than_a_directory(monkeypatch,
                                                            settings_module):
    """Opening the directory would navigate out of the window."""
    from pinky.ui import handlers

    window = _home_with_rows(monkeypatch, [0])
    seen = []
    ran = []
    # Choose the last entry - the group - then the first thing inside it.
    monkeypatch.setattr(home_window.kodi, "select",
                        lambda labels, heading="", **kw:
                        seen.append(list(labels)) or (len(labels) - 1
                                                      if len(seen) == 1 else 0))
    monkeypatch.setattr(home_window.kodi, "run_builtin", ran.append)
    window.onClick(home_window.BUTTON_RAIL_SETTINGS)

    assert len(seen) == 2, "the group has to open a second list"
    assert len(seen[1]) == len(handlers.tool_entries("maintenance"))
    assert ran and "RunPlugin(" in ran[0]
    assert "action=tools" not in ran[0], "a group must not be run as a directory"



def test_enter_still_submits(search):
    """135 is Kodi's real ACTION_ENTER. A physical keyboard's Return, measured
    on Kodi 21, sends 7 instead - see the Select test beside the field ones."""
    _type_into_field(search, "aa")
    search.setFocusId(search_window.BUTTON_SEARCH)
    search.onAction(Kodi21Action(search_window.ACTION_ENTER))

    assert search.submitted == "aa"


def test_the_search_button_still_submits(search):
    _type_into_field(search, "aa")
    search.onClick(search_window.BUTTON_SEARCH)

    assert search.submitted == "aa"


def test_a_bundled_tmdb_key_is_used_when_the_setting_is_empty(monkeypatch,
                                                              settings_module):
    """Shipping a key is what makes a fresh install show the Films tab."""
    from pinky.meta import tmdb

    settings_module.set("tmdb.apikey", "")
    monkeypatch.setattr(tmdb, "BUNDLED_KEY", "shipped-key")
    assert tmdb.api_key() == "shipped-key"
    assert tmdb.has_key() is True


def test_the_setting_beats_the_bundled_key(monkeypatch, settings_module):
    """Anyone who wants their own quota just enters theirs."""
    from pinky.meta import tmdb

    monkeypatch.setattr(tmdb, "BUNDLED_KEY", "shipped-key")
    settings_module.set("tmdb.apikey", "my-own-key")
    assert tmdb.api_key() == "my-own-key"


def test_an_empty_tab_clears_the_hero_it_inherited(monkeypatch):
    """Setting only the title left the previous tab's plot and backdrop, so an
    empty Films tab read "Nothing to show right now" over another show's
    synopsis - which looks like a bug in the thing that is working."""
    from pinky import catalog

    window = home_window.HomeWindow()
    window._show_hero({"title": "Attack on Titan", "plot": "Centuries ago...",
                       "year": 2013, "rating": 8.4,
                       "art": {"fanart": "aot.jpg"}})
    assert window.getProperty("pinky.hero.plot")

    monkeypatch.setattr(catalog, "enabled_rows", lambda *a, **k: [])
    window.rows = []
    window._focus_first_row()

    assert window.getProperty("pinky.hero.title")
    assert window.getProperty("pinky.hero.plot") == ""
    assert window.getProperty("pinky.hero.meta") == ""
    assert window.getProperty("pinky.hero.fanart") == ""


def test_the_shipped_key_actually_reaches_the_catalog(monkeypatch):
    """The point of shipping a key: a fresh install has content in every tab.

    The suite blanks BUNDLED_KEY so it can still test the no-key path, so this
    is the one place that puts it back and checks it does what it is for.
    """
    from pinky import catalog
    from pinky.meta import tmdb

    monkeypatch.setattr(tmdb, "BUNDLED_KEY", "a-shipped-key")
    assert tmdb.has_key(), "the bundled key should apply with nothing configured"

    for section in catalog.SECTION_ORDER:
        assert catalog.enabled_rows(section), "%s tab is empty" % section


def test_the_home_screen_says_which_version_it_is(monkeypatch, settings_module):
    """Because the first question after any update is whether it took.

    Answering it used to mean opening a settings dialog or reading the log,
    on a device driven by a remote. Set in prepare() rather than onInit,
    which is where this window sets every property - a control Kodi has not
    yet decided is visible cannot be addressed.
    """
    from pinky import catalog
    from pinky.meta import tmdb

    monkeypatch.setattr(tmdb, "has_key", lambda: True)
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: [])
    window = home_window.HomeWindow()
    window.prepare()

    shown = window.getProperty("pinky.version")
    assert shown, "the version has to be on screen"
    assert home_window.kodi.addon_version() in shown


# --------------------------------------------------------------------------
# the search keyboard is a hand-placed grid, so it needs hand-written navigation
# --------------------------------------------------------------------------


def test_every_key_on_the_search_keyboard_can_be_reached():
    """Arrows moved nowhere, because no button said where to go.

    Kodi derives navigation only inside a list or grouplist. These
    thirty-five buttons are absolutely positioned, so whatever the skin
    declares is all there is - and it declared nothing, which left the only
    usable key the one that happened to be focused.

    This reads the skin rather than the code: the bug was in the XML and a
    test of the Python would have passed throughout.
    """
    import os
    import xml.etree.ElementTree as ET

    from conftest import ROOT

    skin = os.path.join(ROOT, "plugin.video.pinky", "resources", "skins",
                        "default", "1080i", "pinky-search.xml")
    root = ET.parse(skin).getroot()

    buttons = {}
    every_id = set()
    for control in root.iter("control"):
        control_id = control.get("id")
        if control_id:
            every_id.add(int(control_id))
        if control.get("type") == "button" and control_id:
            buttons[int(control_id)] = control

    assert buttons, "no buttons found - has the skin been restructured?"

    unreachable = []
    for control_id, control in sorted(buttons.items()):
        for direction in ("onleft", "onright", "onup", "ondown"):
            node = control.find(direction)
            if node is None or not (node.text or "").strip():
                unreachable.append("%d has no %s" % (control_id, direction))
                continue
            target = int(node.text.strip())
            if target not in every_id:
                unreachable.append("%d %s points at %d, which does not exist"
                                   % (control_id, direction, target))
    assert not unreachable, "; ".join(unreachable[:8])

    # And every key must be arrived at from somewhere, or it can be seen and
    # never focused.
    arrived_at = set()
    for control in buttons.values():
        for direction in ("onleft", "onright", "onup", "ondown"):
            node = control.find(direction)
            if node is not None and node.text:
                arrived_at.add(int(node.text.strip()))
    orphans = sorted(set(buttons) - arrived_at)
    assert not orphans, "no arrow reaches %s" % orphans


def test_the_home_window_closes_when_kodi_is_shutting_down(monkeypatch):
    """Quitting Kodi used to leave the process alive, holding its files.

    `doModal` blocks until the window closes, and Kodi's abort does not close
    a window - so the plugin invocation holding the home window sat there:

        main.py: trigger Monitor abort request
        main.py: script didn't stop in 5 seconds - let's kill it

    The symptom was not a log line. Kodi appeared to close, the old process
    kept running, and starting Kodi again found it still holding its files and
    would not open at all.

    Only testable since the stub learned to signal an abort; before that
    `abortRequested` was hard-coded False and this whole class of bug was
    unreachable from the suite.
    """
    import threading
    import xbmc
    from pinky.ui import home_window

    closed = threading.Event()

    class FakeWindow(object):
        def close(self):
            closed.set()

    stop = threading.Event()
    xbmc.Monitor.ABORT = True
    try:
        thread = home_window._close_on_abort(FakeWindow(), stop)
        thread.join(2.0)
        assert closed.is_set(), "the window was not closed on shutdown"
    finally:
        xbmc.Monitor.ABORT = False
        stop.set()


def test_the_quit_watcher_stops_when_the_window_closes_normally(monkeypatch):
    """It must not outlive the window it watches: the thread is a daemon, but
    a thread per playback that never ends is still a leak."""
    import threading
    import xbmc
    from pinky.ui import home_window

    class FakeWindow(object):
        def close(self):
            raise AssertionError("closed a window nobody asked to close")

    xbmc.Monitor.ABORT = False
    stop = threading.Event()
    thread = home_window._close_on_abort(FakeWindow(), stop)
    stop.set()
    thread.join(2.0)
    assert not thread.is_alive(), "the watcher outlived its window"


def test_the_search_history_survives_the_cache_being_cleared(settings_module):
    """It was a cache row with a ninety day expiry, and the cache is
    size-capped with LRU eviction - so a busy evening of artwork and source
    lists could drop somebody's searches to make room. Everything else in
    there can be fetched again; this is the only copy."""
    from pinky import cache
    from pinky.search import unified

    unified.remember("hikaru no go")
    unified.remember(u"רמזור")
    cache.clear()

    assert unified.recent()[:2] == [u"רמזור", "hikaru no go"]


def test_a_repeated_search_moves_to_the_front_rather_than_doubling(settings_module):
    from pinky.search import unified

    unified.remember("black lagoon")
    unified.remember("top gun")
    unified.remember("BLACK LAGOON")
    assert unified.recent()[0] == "BLACK LAGOON"
    assert len([q for q in unified.recent() if q.lower() == "black lagoon"]) == 1


# --------------------------------------------------------------------------
# the microphone, which is Kodi's rather than ours
# --------------------------------------------------------------------------


def test_speak_hands_the_field_to_kodis_own_keyboard(search, monkeypatch):
    """The grid was written believing a television has no microphone this
    add-on can reach, so it served a page on the local network and drew a QR
    code for a phone to dictate into. The belief was wrong: Kodi's keyboard
    on Android hands its field to the system IME, and holding OK there starts
    Android's dictation. There is no API for it - there is only Kodi's
    keyboard, which a grid of buttons never opens."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "has_voice_input", lambda: True)
    asked = {}

    def fake_keyboard(default="", heading=None, hidden=False):
        asked["default"], asked["heading"] = default, heading
        return "hikaru no go"

    monkeypatch.setattr(kodi, "keyboard", fake_keyboard)
    _type_into_field(search, "hik")
    search.onClick(search_window.BUTTON_VOICE)

    assert asked["default"] == "hik", "it must carry on from what was typed"
    assert asked["heading"], "the heading is where 'hold OK to speak' is said"
    assert search.submitted == "hikaru no go"


def test_cancelling_the_keyboard_keeps_what_was_already_typed(search, monkeypatch):
    from pinky import kodi

    monkeypatch.setattr(kodi, "has_voice_input", lambda: True)
    monkeypatch.setattr(kodi, "keyboard", lambda *a, **k: None)
    _type_into_field(search, "dune")
    search.onClick(search_window.BUTTON_VOICE)

    assert search.text == "dune", "an abandoned dictation must not clear it"
    assert search.submitted is None


def test_off_android_it_says_there_is_no_microphone(search, monkeypatch):
    """Voice typing is Android's, not Kodi's, so no other platform has it.
    Opening a keyboard that cannot listen would be the button lying."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "has_voice_input", lambda: False)
    monkeypatch.setattr(kodi, "keyboard",
                        lambda *a, **k: pytest.fail("opened a deaf keyboard"))
    said = []
    monkeypatch.setattr(kodi, "notify", lambda msg, *a, **k: said.append(msg))
    search.onClick(search_window.BUTTON_VOICE)

    assert said and said[0] == kodi.localize(32524)


def test_voice_input_is_the_platform_question(monkeypatch):
    """It cannot see whether Kodi holds RECORD_AUDIO - a refused permission
    is a recogniser that opens and hears nothing, which only Android's own
    settings can fix."""
    import xbmc
    from pinky import kodi

    asked = []
    monkeypatch.setattr(xbmc, "getCondVisibility",
                        lambda cond: asked.append(cond) or True)
    assert kodi.has_voice_input() is True
    assert asked == ["System.Platform.Android"]


def _kodi_answering(monkeypatch, layouts, writes_fail=False,
                    ignores_writes=False):
    """Kodi with `layouts` configured, recording and honouring what is written.

    A write changes what the next read answers, because a fake that always
    answers the same thing cannot tell a write that took from one that was
    accepted and dropped - and that difference is the whole bug here.
    `ignores_writes` is the projector: the call succeeds, nothing changes.
    """
    import json
    import xbmc
    calls = []
    # Not list(layouts): a string is a sequence of characters, and wrapping
    # one turns "a|b" into ["a", "|", "b"].
    state = {"value": layouts if isinstance(layouts, str) else list(layouts)}

    def fake_rpc(request):
        sent = json.loads(request)
        calls.append(sent)
        if sent["method"] == "Settings.GetSettingValue":
            return json.dumps({"result": {"value": state["value"]}})
        if writes_fail:
            return json.dumps({"error": {"message": "no"}})
        if not ignores_writes:
            state["value"] = sent["params"]["value"]
        return json.dumps({"result": True})

    monkeypatch.setattr(xbmc, "executeJSONRPC", fake_rpc)
    return calls


def test_kodis_keyboard_is_offered_hebrew_once(monkeypatch, settings_module):
    """Kodi ships English QWERTY alone, so the layout button cycled between
    English and accented Latin - the row of a-acute and friends that reads as
    gibberish when what you wanted was Hebrew - and a catalogue titled
    entirely in Hebrew could not be typed in Hebrew at all."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    calls = _kodi_answering(monkeypatch, ["English QWERTY"])

    assert kodi.ensure_hebrew_keyboard() is True
    written = [c for c in calls if c["method"] == "Settings.SetSettingValue"]
    assert written[0]["params"]["value"] == ["English QWERTY", "Hebrew QWERTY"],         "additive - whatever else is configured has to survive"

    calls[:] = []
    assert kodi.ensure_hebrew_keyboard() is False
    assert not [c for c in calls if c["method"] == "Settings.SetSettingValue"],         "it reads once per start, but must not write every start"
    assert calls, "and it does read, so a layout wiped by a reset comes back"


def test_the_layout_name_comes_from_kodi_rather_than_from_us(monkeypatch,
                                                             settings_module):
    """The projector showed "English QWERTY" and "IP address" and no Hebrew,
    which is what a hand-written name one word out looks like. Whatever this
    Kodi calls its Hebrew layout is the name that gets written."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew"])
    calls = _kodi_answering(monkeypatch, ["English QWERTY"])

    assert kodi.ensure_hebrew_keyboard() is True
    written = [c for c in calls if c["method"] == "Settings.SetSettingValue"]
    assert written[0]["params"]["value"][-1] == "Hebrew"


def test_a_failure_is_not_remembered_as_success(monkeypatch, settings_module):
    """The flag used to be written before the attempt, so one failed call was
    remembered forever and the keyboard never got Hebrew again."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    _kodi_answering(monkeypatch, ["English QWERTY"], writes_fail=True)
    assert kodi.ensure_hebrew_keyboard() is False

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    calls = _kodi_answering(monkeypatch, ["English QWERTY"])
    assert kodi.ensure_hebrew_keyboard() is True, "it has to try again"
    assert [c for c in calls if c["method"] == "Settings.SetSettingValue"]


def test_a_kodi_with_no_hebrew_layout_at_all_says_so(monkeypatch,
                                                     settings_module):
    """Nothing to add, and nothing pretended: the log names what was offered
    so the next person is not guessing at it either."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts", lambda: ["English QWERTY"])
    _kodi_answering(monkeypatch, ["English QWERTY"])
    assert kodi.ensure_hebrew_keyboard() is False


def test_a_keyboard_that_already_has_hebrew_is_left_alone(monkeypatch,
                                                          settings_module):
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    calls = _kodi_answering(monkeypatch, ["Hebrew QWERTY"])
    assert kodi.ensure_hebrew_keyboard() is False
    assert not [c for c in calls if c["method"] == "Settings.SetSettingValue"]


def test_a_kodi_that_refuses_the_question_is_not_a_crash(monkeypatch,
                                                         settings_module):
    import xbmc
    from pinky import kodi

    monkeypatch.setattr(xbmc, "executeJSONRPC",
                        lambda request: '{"error": {"message": "no"}}')
    assert kodi.ensure_hebrew_keyboard() is False


def test_coming_back_from_a_video_redraws_continue_watching(monkeypatch, configured):
    """The window stays open under every video, so the row kept what it held
    when Pinky opened: Top Gun was saved at 1:22 and never appeared."""
    import time
    from pinky import bookmarks, catalog
    from pinky.meta import trakt_state

    rows = [{"id": row_id, "title_id": 32201, "loader": lambda: [], "ttl": 60,
             "needs": [], "default": True} for row_id in ("continue", "row1")]
    monkeypatch.setattr(catalog, "enabled_rows", lambda section=None: rows)
    monkeypatch.setattr(catalog, "row_title", lambda row: "Row " + row["id"])
    drawn = {"continue": make_items(2, "Hikaru")}
    monkeypatch.setattr(catalog, "peek",
                        lambda row_id, section=None: drawn.get(row_id) or make_items(3, row_id))
    monkeypatch.setattr(trakt_state, "annotate", lambda entries: entries)
    invalidated = []
    monkeypatch.setattr(catalog, "invalidate", lambda row_id=None: invalidated.append(row_id))

    bookmarks.save("episode:tmdb:30982:1:3", 550, 1408)
    window = home_window.HomeWindow()
    window.onInit()
    bookmarks.save("episode:tmdb:30982:1:3", 600, 1408)    # a position, not a title
    window.onInit()
    assert invalidated == [], "the same titles in the same order redraw nothing"

    time.sleep(1.1)                                         # a later "at"
    bookmarks.save("movie:tmdb:361743", 82, 7800)
    drawn["continue"] = make_items(3, "TopGun")
    window.onInit()                                         # back from the video
    for _ in range(50):
        if window.getControl(home_window.LIST_BASE).size() == 3:
            break
        time.sleep(0.05)
    assert invalidated == ["continue"]
    assert window.getControl(home_window.LIST_BASE).size() == 3


def test_the_layout_name_is_built_the_way_kodi_builds_it(monkeypatch, tmp_path):
    """Kodi's own layout files carry no name. Each holds

        <layout language="Hebrew" layout="QWERTY">

    and the name the setting stores is the two put together. Read off a
    Kodi 21 install on 14 October 2026, after a first attempt looked for a
    `name` attribute, found none anywhere, and would have concluded that no
    Kodi on earth has a Hebrew keyboard.
    """
    import xbmcvfs
    from pinky import kodi

    folder = tmp_path / "keyboardlayouts"
    folder.mkdir()
    (folder / "hebrew.xml").write_text(
        '<keyboardlayouts><layout language="Hebrew" layout="QWERTY">'
        '</layout></keyboardlayouts>', encoding="utf-8")
    (folder / "english.xml").write_text(
        '<keyboardlayouts><layout language="English" layout="QWERTY">'
        '</layout></keyboardlayouts>', encoding="utf-8")
    monkeypatch.setattr(xbmcvfs, "translatePath", lambda path: str(folder))

    assert kodi.keyboard_layouts() == ["English QWERTY", "Hebrew QWERTY"]
    assert kodi.hebrew_layout() == "Hebrew QWERTY"


def test_a_kodi_whose_layouts_cannot_be_read_adds_nothing(monkeypatch):
    """Rather than writing a name nobody asked for into the settings."""
    import xbmcvfs
    from pinky import kodi

    monkeypatch.setattr(xbmcvfs, "translatePath", lambda path: "/nowhere")
    assert kodi.keyboard_layouts() == []
    assert kodi.hebrew_layout() == ""


def test_the_layout_setting_may_arrive_as_a_delimited_string(monkeypatch,
                                                             settings_module):
    """Kodi declares it `list[string]` with a `|` delimiter, and hands it
    back as a list on one box and a string on another. Reading only the list
    shape is why the Mi Box got Hebrew and the projector did not: it
    answered a string, a string is not a list, and the function returned
    without logging anything at all."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    calls = _kodi_answering(monkeypatch, "English QWERTY|IP address")

    assert kodi.ensure_hebrew_keyboard() is True
    written = [c for c in calls if c["method"] == "Settings.SetSettingValue"]
    assert "Hebrew QWERTY" in written[0]["params"]["value"]
    assert "English QWERTY" in written[0]["params"]["value"], "still additive"


def test_a_full_layout_list_makes_room_rather_than_failing(monkeypatch,
                                                           settings_module):
    """Kodi caps the list at three. A box already holding three would have
    had Hebrew refused outright."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    calls = _kodi_answering(
        monkeypatch, ["English QWERTY", "IP address", "English Dvorak"])

    assert kodi.ensure_hebrew_keyboard() is True
    value = [c for c in calls
             if c["method"] == "Settings.SetSettingValue"][0]["params"]["value"]
    assert len(value) <= kodi.KEYBOARD_LAYOUT_CAP
    assert value[-1] == "Hebrew QWERTY"
    assert value[0] == "English QWERTY", "the one everybody types on stays"


def test_nothing_fails_without_saying_so(monkeypatch, settings_module, caplog):
    """A feature that fails silently costs more to diagnose than it cost to
    write - this one burned a fortnight."""
    import xbmc
    from pinky import kodi

    monkeypatch.setattr(xbmc, "executeJSONRPC",
                        lambda request: '{"error": {"message": "no"}}')
    logged = []
    monkeypatch.setattr(kodi, "log",
                        lambda message, *a, **k: logged.append(message))
    assert kodi.ensure_hebrew_keyboard() is False
    assert logged, "it has to leave a trace of why"


def test_a_write_that_is_accepted_and_dropped_is_not_a_success(monkeypatch,
                                                               settings_module):
    """What the projector did for a fortnight. Over FTP, afterwards:

        guisettings.xml: locale.keyboardlayouts default="true" English QWERTY
        Pinky settings:  ui.keyboard_hebrew_added  true

    The call returned true, Kodi kept its default, and the flag then stopped
    it ever trying again. Nothing is recorded as done now until the setting
    has been read back and really contains Hebrew.
    """
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    _kodi_answering(monkeypatch, "English QWERTY", ignores_writes=True)

    assert kodi.ensure_hebrew_keyboard() is False
    assert settings_module.get_bool("ui.keyboard_hebrew_added") is False, \
        "a write that did nothing must not be remembered as having worked"


def test_hebrew_goes_back_if_something_took_it_away(monkeypatch,
                                                    settings_module):
    """An upgrade cannot lose it - Kodi keeps guisettings.xml and the
    add-on's profile data across one. A settings reset or a firmware update
    that rewrites userdata can, and the flag would then have stopped it ever
    being added again. So the list is read rather than the flag trusted."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    settings_module.set("ui.keyboard_hebrew_added", "true")
    calls = _kodi_answering(monkeypatch, "English QWERTY")

    assert kodi.ensure_hebrew_keyboard() is True
    written = [c for c in calls if c["method"] == "Settings.SetSettingValue"]
    assert written, "it has to put the layout back"


def test_a_layout_already_there_is_not_written_again(monkeypatch,
                                                     settings_module):
    """Once per start it reads; it must not write every start as well."""
    from pinky import kodi

    monkeypatch.setattr(kodi, "keyboard_layouts",
                        lambda: ["English QWERTY", "Hebrew QWERTY"])
    settings_module.set("ui.keyboard_hebrew_added", "true")
    calls = _kodi_answering(monkeypatch, "English QWERTY|Hebrew QWERTY")

    assert kodi.ensure_hebrew_keyboard() is False
    assert not [c for c in calls if c["method"] == "Settings.SetSettingValue"]


# --------------------------------------------------------------------------
# the workers must not outlive the window
# --------------------------------------------------------------------------


def test_closing_the_search_window_stops_its_workers(search):
    """**This is what took the 0.0.13 release down.** The window's workers
    were daemon threads that checked nothing, and the field poller starts one
    every 200 ms - so they went on reading the SQLite cache long after the
    screen was gone. A daemon dies when the *process* exits, and a Kodi
    plugin invocation outlives a window by a long way.

    In the suite it was worse than a leak. Every test gets a fresh profile
    and the teardown removes it, and the cache is SQLite in WAL mode, which
    memory-maps its -shm file: reading one whose directory has just gone is a
    SIGBUS on Linux. The whole suite core-dumped in CI while every local run
    on Windows passed, because Windows refuses to delete a file still open.
    """
    import threading as _threading

    search._set_text("du")
    search._submit()
    search.close()
    assert search.stop.is_set()
    alive = [t.name for t in _threading.enumerate()
             if (t.name or "").startswith("pinky-search") and t.is_alive()]
    assert not alive, "these outlived the window: %s" % alive


def test_a_worker_started_before_closing_does_not_render_after(search):
    """The stop flag is checked after the search as well as before it: a
    source search is seconds of network and the window can close inside it."""
    search.stop.set()
    rendered = []
    search._render = lambda results, status: rendered.append(status)
    search._set_text("dune")
    search._submit()
    for thread in list(search.workers):
        thread.join(2.0)
    assert rendered == []


def test_the_field_watcher_ends_when_the_window_closes(search):
    """It waits on the stop event rather than sleeping, so closing ends the
    poll immediately instead of up to a tick later."""
    import threading as _threading

    assert any((t.name or "") == "pinky-search-field"
               for t in _threading.enumerate())
    search.close()
    assert not any((t.name or "") == "pinky-search-field" and t.is_alive()
                   for t in _threading.enumerate())


# --------------------------------------------------------------------------
# a cached "nothing here" that the file on disk contradicts
# --------------------------------------------------------------------------


def _bare_window(section="movies"):
    """The window without its skin: these are data decisions, not drawing."""
    from pinky.ui import home_window

    window = object.__new__(home_window.HomeWindow)
    window.section = section
    return window


def test_a_resume_point_is_not_hidden_by_a_cached_empty_row(monkeypatch):
    """Stop something, go back to the menu, and the row stayed empty.

    `catalog.load` remembers an empty answer for five minutes, which is
    right for a row that asks somebody else's API and wrong for one that
    reads a file this process just wrote. Only `onInit` invalidated it, so
    opening the window or switching tab went on reading the stale nothing.
    """
    from pinky import catalog
    from pinky.ui import home_window

    monkeypatch.setattr(home_window, "_continue_signature",
                        lambda: ("episode:tmdb:1:1:3",))
    monkeypatch.setattr(home_window, "_downloads_signature", lambda: ())
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: [])
    forgotten = []
    monkeypatch.setattr(catalog, "invalidate", forgotten.append)

    _bare_window()._reconcile_local_rows()
    assert forgotten == ["continue"]


def test_a_row_the_cache_agrees_with_is_left_alone(monkeypatch):
    """No cost when the two agree, which is almost always."""
    from pinky import catalog
    from pinky.ui import home_window

    monkeypatch.setattr(home_window, "_continue_signature",
                        lambda: ("episode:tmdb:1:1:3",))
    monkeypatch.setattr(home_window, "_downloads_signature", lambda: ())
    monkeypatch.setattr(catalog, "peek",
                        lambda row_id, section=None: [{"title": "x"}])
    forgotten = []
    monkeypatch.setattr(catalog, "invalidate", forgotten.append)

    _bare_window()._reconcile_local_rows()
    assert forgotten == []


def test_a_cold_cache_is_not_invalidated(monkeypatch):
    """None means "never warmed", and the window fetches it live anyway."""
    from pinky import catalog
    from pinky.ui import home_window

    monkeypatch.setattr(home_window, "_continue_signature",
                        lambda: ("episode:tmdb:1:1:3",))
    monkeypatch.setattr(home_window, "_downloads_signature", lambda: ())
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: None)
    forgotten = []
    monkeypatch.setattr(catalog, "invalidate", forgotten.append)

    _bare_window()._reconcile_local_rows()
    assert forgotten == []


def test_nothing_on_disk_asks_nothing(monkeypatch):
    """An empty file and an empty row agree, and a row nobody has anything
    for must not be re-fetched on every redraw."""
    from pinky import catalog
    from pinky.ui import home_window

    monkeypatch.setattr(home_window, "_continue_signature", lambda: ())
    monkeypatch.setattr(home_window, "_downloads_signature", lambda: ())
    monkeypatch.setattr(catalog, "peek", lambda row_id, section=None: [])
    forgotten = []
    monkeypatch.setattr(catalog, "invalidate", forgotten.append)

    _bare_window()._reconcile_local_rows()
    assert forgotten == []


# --------------------------------------------------------------------------
# an episode in a row that mixes shows
# --------------------------------------------------------------------------


def _episode(**extra):
    item = {"type": "episode", "title": u"אמון", "show_title": u"טייסון",
            "season": 1, "episode": 3}
    item.update(extra)
    return item


def test_a_row_names_the_show_an_episode_belongs_to():
    """Continue Watching said "1x03. אמון" for an episode of טייסון.

    That is the episode's own name and nothing to say what it belongs to,
    which in a row that mixes shows is the part somebody recognises.
    """
    from pinky.meta import items

    assert items.row_label(_episode()) == u"טייסון: 1x03 אמון"


def test_an_episode_list_is_left_as_it_was():
    """Inside a season the show is the heading above the list, so repeating
    it on every line would be noise."""
    from pinky.meta import items

    assert items.label(_episode()) == u"1x03. אמון"


def test_an_episode_with_no_show_name_falls_back():
    from pinky.meta import items

    assert items.row_label(_episode(show_title="")) == u"1x03. אמון"


def test_a_film_in_a_row_is_unchanged():
    from pinky.meta import items

    film = {"type": "movie", "title": u"האודיסאה", "year": 2026}
    assert items.row_label(film) == items.label(film)


def test_the_hero_puts_the_show_on_the_big_line():
    """The hero read "אמון" over a description of Mike Tyson."""
    from pinky.ui import home_window

    assert home_window._hero_title(_episode()) == u"טייסון"
    meta = home_window._hero_meta(_episode(year=2026))
    # The name alone: a number beside it is torn to the far end of a Hebrew
    # line by Kodi's left-to-right layout, and the poster caption carries it.
    assert meta.startswith(u"אמון")
    assert "1x03" not in meta
    assert "2026" in meta


def test_the_hero_does_not_print_the_episode_name_twice():
    """With no show to take the line above, the title stays the episode's
    own name and the grey line must not repeat it."""
    from pinky.ui import home_window

    item = _episode(show_title="")
    assert home_window._hero_title(item) == u"אמון"
    assert u"אמון" not in home_window._hero_meta(item)


def test_a_film_hero_is_unchanged():
    from pinky.ui import home_window

    film = {"type": "movie", "title": u"האודיסאה", "year": 2026,
            "rating": 8.0}
    assert home_window._hero_title(film) == u"האודיסאה"
    assert home_window._hero_meta(film).startswith("2026")


# --------------------------------------------------------------------------
# carrying on with something half-watched
# --------------------------------------------------------------------------


def test_a_resume_point_remembers_what_it_was_playing(settings_module):
    """A number of seconds is not resumable on its own.

    Pressing Continue Watching searched every provider again and opened the
    picker, so carrying on with a film meant choosing a release a second time
    and hoping it was the one that had been playing.
    """
    from pinky import bookmarks

    bookmarks.save("movie:tmdb:1", 310.0, 4000.0,
                   release="Dune.Part.Three.2026.1080p.WEB-DL-GRP.mkv",
                   route="llm")
    entry = bookmarks.all_entries()["movie:tmdb:1"]
    assert entry["release"] == "Dune.Part.Three.2026.1080p.WEB-DL-GRP.mkv"
    assert entry["route"] == "llm"
    assert entry["position"] == 310.0


def test_an_older_resume_point_still_works(settings_module):
    """A bookmark written before this carries neither, and then a press
    behaves exactly as it did - the picker opens."""
    from pinky import bookmarks

    bookmarks.save("movie:tmdb:2", 10.0, 4000.0)
    entry = bookmarks.all_entries()["movie:tmdb:2"]
    assert "release" not in entry and "route" not in entry


def _half_watched_movie():
    return {"type": "movie", "title": "Dune: Part Three",
            "ids": {"tmdb": 1061474, "imdb": "tt0000001"},
            "extra": {"resume": {"release": "Dune.Part.Three.1080p-GRP.mkv",
                                 "route": "llm", "position": 310.0}}}


def _half_watched_episode():
    return {"type": "episode", "title": u"אמון", "show_title": u"טייסון",
            "season": 1, "episode": 3, "ids": {"tmdb": 7817530},
            "extra": {"tmdb_show": 335536,
                      "resume": {"release": "TYSON.S01E03.1080p-GRP.mkv",
                                 "route": "native", "position": 310.0}}}


def _window():
    from pinky.ui import home_window

    window = object.__new__(home_window.HomeWindow)
    window.section = "movies"
    return window


def test_a_half_watched_film_resumes_in_the_same_release(monkeypatch):
    from pinky.ui import home_window

    played = []
    monkeypatch.setattr(home_window.kodi, "play_media",
                        lambda url, item=None: played.append(url))
    assert _window()._offer_resume(_half_watched_movie()) is True
    assert len(played) == 1
    assert "action=movie" in played[0]
    assert "Dune.Part.Three.1080p-GRP.mkv" in urllib.parse.unquote(played[0])
    assert "route=llm" in played[0]


def test_a_half_watched_episode_asks_first(monkeypatch):
    """Two reasonable meanings, far apart: carry on, or go and look at the
    series it belongs to."""
    from pinky.ui import home_window

    asked, played = [], []
    monkeypatch.setattr(home_window.kodi, "select",
                        lambda options, heading=None, **kw:
                        (asked.append(options), 0)[1])
    monkeypatch.setattr(home_window.kodi, "play_media",
                        lambda url, item=None: played.append(url))
    assert _window()._offer_resume(_half_watched_episode()) is True
    assert len(asked) == 1 and len(asked[0]) == 2
    assert "1x03" in asked[0][0]
    assert "action=episode" in played[0]
    assert "TYSON.S01E03.1080p-GRP.mkv" in urllib.parse.unquote(played[0])
    assert "route=native" in played[0]


def test_the_second_answer_opens_the_series_on_that_episode(monkeypatch):
    from pinky.meta import tmdb
    from pinky.ui import home_window, details_window

    monkeypatch.setattr(home_window.kodi, "select",
                        lambda options, heading=None, **kw: 1)
    monkeypatch.setattr(tmdb, "show",
                        lambda tmdb_id: {"type": "show", "title": "TYSON",
                                         "ids": {"tmdb": tmdb_id}})
    opened = []
    monkeypatch.setattr(details_window, "open_details",
                        lambda item, season=None, episode=None:
                        opened.append((season, episode)))
    assert _window()._offer_resume(_half_watched_episode()) is True
    assert opened == [(1, 3)]


def test_cancelling_the_question_does_nothing(monkeypatch):
    from pinky.ui import home_window

    monkeypatch.setattr(home_window.kodi, "select",
                        lambda options, heading=None, **kw: -1)
    monkeypatch.setattr(home_window.kodi, "play_media",
                        lambda url, item=None: pytest.fail("should not play"))
    assert _window()._offer_resume(_half_watched_episode()) is True


def test_something_never_watched_is_not_a_resume():
    """Everything else on the screen still opens its details page."""
    assert _window()._offer_resume(
        {"type": "movie", "title": "x", "ids": {"tmdb": 1}}) is False
    assert _window()._offer_resume(
        {"type": "movie", "title": "x", "ids": {"tmdb": 1},
         "extra": {"resume": {"release": "", "route": ""}}}) is False


def test_an_episode_with_no_stored_release_is_still_asked_about(monkeypatch):
    """The question must not depend on knowing the release.

    A bookmark written before the release began travelling with it has none,
    and neither does one for a programme that played from a broadcaster - so
    on those series pressing Continue Watching silently went back to doing
    the old thing instead of asking.
    """
    from pinky.ui import home_window

    asked, played = [], []
    monkeypatch.setattr(home_window.kodi, "select",
                        lambda options, heading=None, **kw:
                        (asked.append(options), 0)[1])
    monkeypatch.setattr(home_window.kodi, "play_media",
                        lambda url, item=None: played.append(url))

    item = _half_watched_episode()
    item["extra"]["resume"] = {"release": "", "route": "", "position": 310.0}
    assert _window()._offer_resume(item) is True
    assert len(asked) == 1
    assert "action=episode" in played[0]


def test_a_film_with_no_stored_release_still_resumes(monkeypatch):
    from pinky.ui import home_window

    played = []
    monkeypatch.setattr(home_window.kodi, "play_media",
                        lambda url, item=None: played.append(url))
    item = _half_watched_movie()
    item["extra"]["resume"] = {"release": "", "route": "", "position": 310.0}
    assert _window()._offer_resume(item) is True
    assert "action=movie" in played[0]


# --------------------------------------------------------------------------
# the hero following the cursor rather than racing it
# --------------------------------------------------------------------------


def test_the_hero_describes_the_row_it_is_sent_to(monkeypatch):
    """setFocusId is queued and getFocusId answers now.

    Moving between rows set focus and then asked Kodi which control was
    focused, which still said the row being left - so the hero showed a title
    from the row above or below the one the cursor had landed on, and only
    sometimes, depending on whether Kodi had got round to it yet.
    """
    from pinky.ui import home_window

    window = object.__new__(home_window.HomeWindow)
    window.section = "movies"
    window.data = {0: [{"type": "movie", "title": "Row zero film"}],
                   1: [{"type": "movie", "title": "Row one film"}]}
    shown = []
    monkeypatch.setattr(type(window), "_show_hero",
                        lambda self, item: shown.append(item["title"]))
    # Kodi still reports the row being left, which is the whole bug.
    monkeypatch.setattr(type(window), "_focused_row", lambda self: 0)

    window._update_hero(1)
    assert shown == ["Row one film"]


def test_without_a_row_it_still_asks_kodi(monkeypatch):
    """Moving along a row has no target index to pass, and there Kodi has
    already moved the selection."""
    from pinky.ui import home_window

    window = object.__new__(home_window.HomeWindow)
    window.section = "movies"
    window.data = {0: [{"type": "movie", "title": "Row zero film"}]}
    shown = []
    monkeypatch.setattr(type(window), "_show_hero",
                        lambda self, item: shown.append(item["title"]))
    monkeypatch.setattr(type(window), "_focused_item",
                        lambda self: window.data[0][0])

    window._update_hero()
    assert shown == ["Row zero film"]
