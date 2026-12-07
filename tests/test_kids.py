"""Kids mode, which replaces the home screen rather than filtering it.

The design claim these tests exist to defend: filtering alone cannot make a
safe home screen, because a TMDB list result carries no certification, so a
filter that waits to see one lets everything through. Kids mode therefore has
to swap the row set, and both halves have to hold.
"""
import pytest

from pinky import catalog, kids, settings


@pytest.fixture
def kids_on(settings_module):
    settings_module.set("kids.enabled", "true")
    settings_module.set("kids.age", "older")
    return settings_module


def item(title, genres=(), mpaa="", adult=False):
    from pinky.meta import items
    return items.new_item("movie", title=title, genres=list(genres),
                          mpaa=mpaa, extra={"adult": adult})


# --------------------------------------------------------------------------
# the row swap, which is the actual protection
# --------------------------------------------------------------------------


def test_kids_mode_replaces_every_row(kids_on):
    assert catalog.enabled_row_ids() == kids.ROW_IDS


def test_the_normal_rows_come_back_when_it_is_off(settings_module):
    settings_module.set("kids.enabled", "false")
    assert catalog.enabled_row_ids() != kids.ROW_IDS
    assert "trending_movies" in catalog.enabled_row_ids()


def test_a_configured_row_order_is_ignored_in_kids_mode(kids_on, settings_module):
    """A child must not inherit whatever the adult had pinned to the top."""
    settings_module.set("ui.rows", "trending_movies,box_office")
    assert catalog.enabled_row_ids() == kids.ROW_IDS


def test_every_kids_row_exists(kids_on):
    for row_id in kids.ROW_IDS:
        assert catalog.by_id(row_id) is not None, row_id


def test_no_kids_row_is_on_by_default():
    """They are reached by turning the mode on, not by appearing for everyone."""
    for row_id in kids.ROW_IDS:
        assert catalog.by_id(row_id)["default"] is False


# --------------------------------------------------------------------------
# the filter, as the second line
# --------------------------------------------------------------------------


def test_a_blocked_genre_is_refused(kids_on):
    assert not kids.allows(item("A Nasty Film", genres=["Horror"]))
    assert not kids.allows(item("A War Film", genres=["War", "Drama"]))


def test_a_family_genre_is_allowed(kids_on):
    assert kids.allows(item("A Nice Film", genres=["Family", "Animation"]))


def test_an_adult_flag_is_refused(kids_on):
    assert not kids.allows(item("No", genres=["Family"], adult=True))


def test_a_certification_above_the_ceiling_is_refused(kids_on):
    assert not kids.allows(item("R Film", genres=["Comedy"], mpaa="R"))
    assert not kids.allows(item("Mature", genres=["Comedy"], mpaa="TV-MA"))


def test_a_certification_under_the_ceiling_is_allowed(kids_on):
    assert kids.allows(item("G Film", genres=["Comedy"], mpaa="G"))
    assert kids.allows(item("PG Film", genres=["Comedy"], mpaa="PG"))


def test_the_ceiling_follows_the_age_setting(kids_on, settings_module):
    teen = item("Teen Film", genres=["Comedy"], mpaa="PG-13")
    settings_module.set("kids.age", "young")
    assert not kids.allows(teen)
    settings_module.set("kids.age", "teen")
    assert kids.allows(teen)


def test_a_prefixed_certification_still_parses(kids_on):
    """TMDB and Trakt both emit "US:R" as well as plain "R"."""
    assert not kids.allows(item("x", genres=["Comedy"], mpaa="US:R"))
    assert kids.allows(item("y", genres=["Comedy"], mpaa="US:G"))


def test_an_unknown_certification_is_not_the_thing_that_blocks(kids_on):
    """List results carry no rating, so the rows must carry the safety."""
    assert kids.allows(item("Unrated", genres=["Family"], mpaa=""))
    assert kids.allows(item("Odd", genres=["Family"], mpaa="NOT-A-RATING"))


def test_nothing_is_filtered_when_the_mode_is_off(settings_module):
    settings_module.set("kids.enabled", "false")
    nasty = item("A Nasty Film", genres=["Horror"], mpaa="R")
    assert kids.allows(nasty)
    assert kids.filter_items([nasty]) == [nasty]


def test_filtering_a_row_drops_only_the_blocked_items(kids_on):
    good = item("Nice", genres=["Family"])
    bad = item("Nasty", genres=["Horror"])
    assert kids.filter_items([good, bad, good]) == [good, good]


def test_peek_still_says_none_when_a_row_was_never_warmed(settings_module):
    """None means "not warmed" and is what makes the window fetch it.

    Filtering the cache read turned a miss into an empty list, so the home
    window stopped falling back to a live load and every unwarmed row stayed
    permanently blank. Found by opening the real Kodi, not by the suite.
    """
    settings_module.set("kids.enabled", "false")
    assert catalog.peek("trending_movies") is None

    settings_module.set("kids.enabled", "true")
    assert catalog.peek("trending_movies") is None


def test_peek_returns_a_list_once_the_row_is_warmed(kids_on):
    from pinky import cache
    cache.set(catalog.cache_key("trending_movies"),
              [item("Nice", genres=["Family"])], 3600)
    assert catalog.peek("trending_movies") != []
    assert isinstance(catalog.peek("trending_movies"), list)


def test_a_row_warmed_before_kids_mode_is_still_filtered(kids_on):
    """Turning the mode on must not be defeated by a warm cache."""
    from pinky import cache
    cache.set(catalog.cache_key("trending_movies"),
              [item("Nasty", genres=["Horror"]), item("Nice", genres=["Family"])],
              3600)
    shown = catalog.peek("trending_movies")
    assert [i["title"] for i in shown] == ["Nice"]


# --------------------------------------------------------------------------
# the PIN
# --------------------------------------------------------------------------


def test_the_pin_is_not_stored_in_the_clear(settings_module):
    kids.set_pin("1234")
    stored = settings_module.get("kids.pin_hash")
    assert stored and "1234" not in stored
    assert len(stored) == 64, "expected a sha256 digest"


def test_the_right_pin_turns_it_off(kids_on):
    kids.set_pin("1234")
    kids.turn_on()
    assert kids.turn_off("1234") is True
    assert not kids.enabled()


def test_the_wrong_pin_does_not(kids_on):
    kids.set_pin("1234")
    kids.turn_on()
    assert kids.turn_off("9999") is False
    assert kids.enabled(), "kids mode must survive a wrong PIN"


def test_no_pin_set_means_it_can_be_turned_off(kids_on):
    kids.set_pin("")
    kids.turn_on()
    assert kids.turn_off("") is True


def test_setting_an_empty_pin_clears_it(settings_module):
    kids.set_pin("1234")
    assert kids.has_pin()
    kids.set_pin("")
    assert not kids.has_pin()


# --------------------------------------------------------------------------
# settings hygiene
# --------------------------------------------------------------------------


def test_the_settings_have_defaults():
    for key in ("kids.enabled", "kids.age", "kids.pin_hash"):
        assert key in settings.DEFAULTS


def test_kids_mode_is_off_by_default():
    assert settings.DEFAULTS["kids.enabled"] == "false"


# --------------------------------------------------------------------------
# the Israeli kids row
# --------------------------------------------------------------------------


def test_the_israeli_row_takes_the_broadcasters_own_childrens_section():
    """Kan curates a children's podcast section. That is the signal used."""
    from pinky import catalog

    found = catalog._kids_israel()
    assert found, "the row should not be empty"
    titles = [item["title"] for item in found]
    assert u"היסטוריה לילדים" in titles


def test_a_programme_about_children_is_not_a_programme_for_children():
    """A name describes the subject; only a section describes the audience.

    Matching names put "לא לפני הילדים", "מחפשת תשובה - חינוך ילדים" and
    "הילדים האבודים" into a row for small children - three adult programmes
    that happen to be about children.
    """
    from pinky import catalog

    titles = [item["title"] for item in catalog._kids_israel()]
    for adult in (u"לא לפני הילדים", u"הילדים האבודים",
                  u"מחפשת תשובה - חינוך ילדים"):
        assert adult not in titles, adult


def test_a_three_letter_substring_is_not_a_word():
    """"הופ" for the Hop! channel also matched "הופעה" (performance) and
    "הופקר" (abandoned), which is how a documentary about 7 October reached a
    row for small children."""
    from pinky import catalog

    assert u"הופ" not in catalog.KIDS_CATEGORY_WORDS
    assert u"הופ" not in catalog.KIDS_CHANNEL_WORDS
    titles = [item["title"] for item in catalog._kids_israel()]
    assert u"נחל עוז - המוצב שהופקר" not in titles


def test_the_row_stays_within_its_limit():
    from pinky import catalog

    assert len(catalog._kids_israel()) <= catalog.ROW_LIMIT


# --------------------------------------------------------------------------
# a row that came back empty
# --------------------------------------------------------------------------


def test_an_empty_row_is_remembered_as_empty_not_as_unknown(monkeypatch):
    """peek() has to tell "never warmed" from "warmed and empty".

    Not caching an empty answer at all left the two indistinguishable, so the
    home listing kept offering a row that opens an empty screen - the anime
    row, for as long as AniList has been refusing requests.
    """
    from pinky import catalog

    row_id = catalog.enabled_row_ids()[0]
    monkeypatch.setitem(catalog.by_id(row_id), "loader", lambda page: [])

    assert catalog.peek(row_id) is None, "cold to begin with"
    assert catalog.load(row_id) == []
    assert catalog.peek(row_id) == [], "now known to be empty"


def test_an_empty_row_is_forgotten_again_quickly(monkeypatch):
    """A service that comes back in five minutes must not stay hidden for a
    day, so the empty answer has its own short TTL rather than the row's.

    And never longer than the row's own: continue-watching refreshes every
    five minutes, so remembering "nothing here" for ten would have made it
    slower to notice an empty row than a full one.
    """
    from pinky import cache, catalog

    assert catalog.TTL_EMPTY <= 15 * 60

    written = []
    monkeypatch.setattr(cache, "set",
                        lambda key, value, ttl: written.append((key, ttl)))
    for row in catalog.rows():
        monkeypatch.setitem(row, "loader", lambda page: [])
        catalog.load(row["id"], refresh=True)
    for key, ttl in written:
        assert ttl <= catalog.TTL_EMPTY, key
    assert written, "expected every row to record an empty answer"

    fast = min(row["ttl"] for row in catalog.rows())
    assert any(ttl == min(catalog.TTL_EMPTY, fast) for _key, ttl in written)


def test_the_service_does_not_refetch_rows_that_are_still_fresh(monkeypatch):
    """Every row carries a TTL chosen for how fast it actually changes.

    The service used to force a refresh, which threw all of that away: all
    thirteen rows re-fetched every six hours whether or not any had gone
    stale. On a device with a few hundred megabytes for Kodi that is a burst
    worth not having.
    """
    from pinky import background, catalog

    calls = []
    monkeypatch.setattr(catalog, "warm",
                        lambda *a, **kw: calls.append((a, kw)) or 0)
    background.Service().warm_rows()

    assert calls, "it should still warm"
    args, kwargs = calls[0]
    assert not args and not kwargs.get("force"), \
        "a fresh row must not be re-fetched"


def test_a_settings_change_still_refills_everything(monkeypatch):
    """invalidate() empties the cache, so the unforced warm refills it."""
    from pinky import background, catalog

    cleared = []
    monkeypatch.setattr(catalog, "invalidate",
                        lambda *a: cleared.append(a or ("all",)))
    service = background.Service()
    service.onSettingsChanged()

    assert cleared, "the warmed copies should be dropped"
    assert service.next_warm <= __import__("time").time() + 5, \
        "and re-warmed almost immediately"


# --------------------------------------------------------------------------
# opening Pinky when Kodi starts
# --------------------------------------------------------------------------


def _kiosk(monkeypatch, settings_module, on_kodi_home=True, playing=False,
           player_on_screen=False, modal=False):
    """A service with "stay in Pinky" on and Kodi's state under control.

    `playing` and `player_on_screen` are separate on purpose: audio can carry
    on behind Kodi's home screen, and conflating the two is what stopped this
    working in the one case that mattered. `modal` is a dialog drawn over
    whatever window is underneath - Kodi's home stays "active" beneath it.
    """
    import xbmc
    from pinky import background, kodi

    settings_module.set("ui.stay_in_pinky", "true")
    windows = {
        "Window.IsActive(home)": on_kodi_home,
        "Window.IsActive(fullscreenvideo)": player_on_screen,
        "Window.IsActive(visualisation)": False,
        "Player.HasMedia": playing,
        "System.HasActiveModalDialog": modal,
        "System.HasVisibleModalDialog": modal,
    }
    monkeypatch.setattr(xbmc, "getCondVisibility",
                        lambda condition: windows.get(condition, False))
    ran = []
    monkeypatch.setattr(kodi, "run_builtin", lambda cmd: ran.append(cmd))
    return background.Service(), ran


def test_a_dialog_over_kodis_home_is_not_somebody_leaving(monkeypatch,
                                                         settings_module):
    """Kodi reports home as active under a dialog drawn over it.

    So this relaunched Pinky, Kodi refused to open it over the modal, home
    stayed active, and the next pass tried again - every 2.5 seconds for as
    long as the dialog stayed up. One run left 135 plugin invocations.
    """
    import time
    service, ran = _kiosk(monkeypatch, settings_module, modal=True)
    for _ in range(10):
        service.left_at = time.time() - 10
        service.keep_pinky_open()
    assert not ran, "relaunched Pinky under a dialog it cannot open over"
    assert service.left_at == 0.0, \
        "the grace period starts over, so closing the dialog is not leaving"


def test_landing_on_kodis_home_screen_brings_pinky_back(monkeypatch,
                                                        settings_module):
    """"Stay in Pinky" only ever held the home window's back button, and that
    is not where the doors are: almost everything else is a plain Kodi
    directory, and two presses of back from one lands on Kodi's home."""
    import time
    service, ran = _kiosk(monkeypatch, settings_module)

    service.keep_pinky_open()
    assert not ran, "not on the first sighting - Kodi's home flickers"

    service.left_at = time.time() - 10      # it has been there a while
    service.keep_pinky_open()
    assert ran and "plugin.video.pinky" in ran[0]


def test_it_does_nothing_when_the_switch_is_off(monkeypatch, settings_module):
    """Nobody's Kodi is taken over unless they asked for it."""
    import time
    service, ran = _kiosk(monkeypatch, settings_module)
    settings_module.set("ui.stay_in_pinky", "false")
    service.left_at = time.time() - 10
    service.keep_pinky_open()
    assert not ran


def test_it_does_not_interrupt_the_player_on_screen(monkeypatch,
                                                    settings_module):
    """Watching something is left alone."""
    import time
    service, ran = _kiosk(monkeypatch, settings_module, on_kodi_home=False,
                          playing=True, player_on_screen=True)
    service.left_at = time.time() - 10
    service.keep_pinky_open()
    assert not ran


def test_audio_playing_behind_kodis_home_still_brings_pinky_back(
        monkeypatch, settings_module):
    """The case this was disabled for, and the one where it is needed most.

    Play an episode from a VOD folder, press back twice, and you are on
    Kodi's home screen with the programme still audible behind it. The old
    guard asked "is anything playing" and gave up - so the viewer was left on
    the screen this add-on exists to replace, with no way back. Playing is not
    watching: if the player were in front of you, Kodi's home would not be the
    active window.
    """
    import time
    service, ran = _kiosk(monkeypatch, settings_module, on_kodi_home=True,
                          playing=True, player_on_screen=False)
    service.left_at = time.time() - 10
    service.keep_pinky_open()
    assert ran and "plugin.video.pinky" in ran[0],         "stranded on Kodi's home because something was still playing"


def test_being_anywhere_else_is_left_alone(monkeypatch, settings_module):
    """Settings, a VOD folder, the source picker - all fine. Only Kodi's own
    home screen means "you have left"."""
    import time
    service, ran = _kiosk(monkeypatch, settings_module, on_kodi_home=False)
    service.left_at = time.time() - 10
    service.keep_pinky_open()
    assert not ran
    assert service.left_at == 0.0, "the timer resets on the way past"


def test_kodi_is_not_taken_over_unless_asked(monkeypatch, settings_module):
    """Off by default. Somebody else's home screen is not ours to claim."""
    from pinky import background, kodi

    assert settings_module.get_bool("ui.start_on_boot") is False
    ran = []
    monkeypatch.setattr(kodi, "run_builtin", lambda cmd: ran.append(cmd))
    background.Service().open_on_boot()
    assert not ran


def _asked_to_open(monkeypatch, settings_module, home_active=True,
                   playing=False):
    """A service told to open on boot, with Kodi's state under control."""
    import xbmc
    from pinky import background, kodi

    settings_module.set("ui.start_on_boot", "true")
    monkeypatch.setattr(xbmc, "getCondVisibility", lambda condition:
                        (playing if condition == "Player.HasMedia"
                         else home_active))
    ran = []
    monkeypatch.setattr(kodi, "run_builtin", lambda cmd: ran.append(cmd))
    return background.Service(), ran


def test_it_opens_pinky_when_asked(monkeypatch, settings_module):
    service, ran = _asked_to_open(monkeypatch, settings_module)

    # The settle: it does not fire the instant Kodi's home appears.
    now = __import__("time").time()
    assert service.open_on_boot(now) is False
    assert not ran

    assert service.open_on_boot(now + 5) is True
    assert len(ran) == 1
    assert "plugin://plugin.video.pinky/" in ran[0]

    # The intent behind the old ",return" check: back should leave Pinky
    # rather than unwind a stack of plugin folders. RunPlugin satisfies it by
    # never building a stack - the window is not a directory, and routing
    # through the video browser to reach it left an empty plugin folder behind
    # it and a busy dialog over it.
    assert ran[0].startswith("RunPlugin("), ran[0]
    assert "ActivateWindow" not in ran[0],         "the window is not a directory and must not be opened as one"


def test_it_waits_for_kodis_home_screen_rather_than_a_clock(monkeypatch,
                                                            settings_module):
    """The first version slept eight seconds because eight looked safe, and
    eight seconds of staring at Kodi's home screen is the wasted step this is
    meant to remove."""
    service, ran = _asked_to_open(monkeypatch, settings_module,
                                  home_active=False)
    now = __import__("time").time()

    for offset in (0, 1, 5, 10):
        assert service.open_on_boot(now + offset) is False, offset
    assert not ran, "nothing should open while Kodi is still starting"


def test_it_opens_anyway_if_that_home_screen_never_comes(monkeypatch,
                                                         settings_module):
    """A skin that starts somewhere else must not mean Pinky never opens."""
    from pinky import background

    service, ran = _asked_to_open(monkeypatch, settings_module,
                                  home_active=False)
    assert service.open_on_boot(service.open_deadline + 1) is True
    assert len(ran) == 1
    assert background.OPEN_DEADLINE <= 30


def test_it_does_not_interrupt_something_already_playing(monkeypatch,
                                                         settings_module):
    service, ran = _asked_to_open(monkeypatch, settings_module, playing=True)
    assert service.open_on_boot() is True, "decided, and the answer is no"
    assert not ran


def test_it_happens_once_a_session(monkeypatch, settings_module):
    """Backing out of Pinky must leave you in Kodi, not bounce you back in.

    The loop stops asking as soon as open_on_boot returns True, and that is
    the only thing keeping it to once.
    """
    service, ran = _asked_to_open(monkeypatch, settings_module)
    now = __import__("time").time()

    service.open_on_boot(now)
    assert service.open_on_boot(now + 5) is True
    assert len(ran) == 1


def test_the_tools_entry_says_what_pressing_it_will_do(settings_module):
    """A blind toggle switched kids mode on by accident twice in one evening.

    "Kids mode" says nothing about the current state, so the only way to find
    out was to press it - which replaces the whole catalogue with the kid-safe
    one and, once a PIN is set, wants the PIN to undo.
    """
    from pinky import kids, kodi
    from pinky.ui import handlers

    def entry():
        return [string_id for string_id, url, _group in handlers.tool_entries()
                if "kids_toggle" in url][0]

    kids.turn_off()
    off_label = entry()
    kids.turn_on()
    on_label = entry()

    assert off_label != on_label, \
        "the entry reads the same whether it is on or off"
    assert kodi.localize(off_label) != kodi.localize(on_label)


def test_switching_kids_mode_needs_no_pin(settings_module):
    """Both ways, and even when a PIN has been set.

    The PIN existed so a child could not undo the mode from the menu they
    found it in. That is a real concern with the wrong owner: this runs on one
    television in one family, and the cost was that switching a browsing mode
    - done several times an evening while setting the thing up - wanted a
    password nobody had set.
    """
    from pinky import kids
    from pinky.ui import handlers

    kids.set_pin("1234")
    kids.turn_on()
    assert kids.enabled()

    assert handlers.toggle_kids() is False, "it did not switch off"
    assert not kids.enabled()
    assert handlers.toggle_kids() is True
    assert kids.enabled()


def test_the_pin_still_guards_turn_off_when_it_is_asked_for(settings_module):
    """Only the menu skips it. The check itself is untouched."""
    from pinky import kids

    kids.set_pin("1234")
    kids.turn_on()

    assert kids.turn_off("9999") is False
    assert kids.enabled(), "a wrong PIN must not switch it off"
    assert kids.turn_off("1234") is True
    assert not kids.enabled()


def test_the_home_screen_redraws_when_kids_mode_changes(monkeypatch,
                                                        settings_module):
    """Otherwise every row on screen is from the catalogue that no longer
    applies, and kodi.refresh_container cannot help - it refreshes a
    directory, and this is a window."""
    from pinky.ui import handlers, home_window

    window = home_window.HomeWindow()
    window.rows = [{"id": "r0", "title_id": 0}]
    reloaded = []
    monkeypatch.setattr(home_window.HomeWindow, "_reload",
                        lambda self: reloaded.append(True))
    monkeypatch.setattr(home_window.kodi, "run_builtin",
                        lambda command: reloaded.append("ran " + command))

    entries = handlers.tool_entries()
    kids_at = [n for n, (_s, url, _g) in enumerate(entries)
               if "kids_toggle" in url][0]
    monkeypatch.setattr(home_window.kodi, "select",
                        lambda labels, heading="", **kw: kids_at)
    monkeypatch.setattr(home_window.kodi, "notify", lambda *a, **k: None)

    window._tools()
    assert reloaded == [True], \
        "the window has to redraw itself, not run a plugin: %s" % reloaded


# --------------------------------------------------------------------------
# continue watching, without an account
# --------------------------------------------------------------------------


def test_continue_watching_works_without_trakt(monkeypatch, no_network):
    """The row was Trakt-only, so a box with no account never saw it.

    The resume point was being kept the whole time, in bookmarks.json, and
    was reachable only by finding the title again yourself - which is half
    the point of a home screen.
    """
    from pinky import bookmarks, catalog
    from pinky.meta import tmdb

    bookmarks.save("movie:tmdb:278", 600.0, 8000.0)
    monkeypatch.setattr(catalog, "_tmdb", lambda: tmdb)
    monkeypatch.setattr(tmdb, "movie", lambda tmdb_id: {
        "type": "movie", "ids": {"tmdb": int(tmdb_id)}, "title": "Shawshank",
        "year": 1994, "art": {}, "resume": {}})

    rows = catalog._continue_from_bookmarks()
    assert [item["title"] for item in rows] == ["Shawshank"]
    assert rows[0]["resume"]["position"] == 600.0


def test_the_continue_row_is_newest_first(monkeypatch, no_network):
    from pinky import bookmarks, catalog
    from pinky.meta import tmdb

    bookmarks.save("movie:tmdb:1", 10.0, 100.0)
    bookmarks.save("movie:tmdb:2", 10.0, 100.0)
    entries = bookmarks.all_entries()
    entries["movie:tmdb:1"]["at"] = 1
    entries["movie:tmdb:2"]["at"] = 2
    monkeypatch.setattr(bookmarks, "all_entries", lambda: entries)
    monkeypatch.setattr(catalog, "_tmdb", lambda: tmdb)
    monkeypatch.setattr(tmdb, "movie", lambda tmdb_id: {
        "type": "movie", "ids": {"tmdb": int(tmdb_id)},
        "title": "film %s" % tmdb_id, "year": 0, "art": {}, "resume": {}})

    assert [i["title"] for i in catalog._continue_from_bookmarks()] == \
        ["film 2", "film 1"]


def test_a_bookmark_tmdb_no_longer_knows_is_dropped(monkeypatch, no_network):
    """A blank poster with no title is worse than one fewer row entry."""
    from pinky import bookmarks, catalog
    from pinky.meta import tmdb

    bookmarks.save("movie:tmdb:999999999", 10.0, 100.0)
    monkeypatch.setattr(catalog, "_tmdb", lambda: tmdb)
    monkeypatch.setattr(tmdb, "movie", lambda tmdb_id: None)
    assert catalog._continue_from_bookmarks() == []


# --------------------------------------------------------------------------
# Trakt says what is half-watched; this device remembers what it played
# --------------------------------------------------------------------------


def test_connecting_trakt_does_not_lose_the_release(settings_module):
    """Trakt knows every box and has no idea which copy was playing.

    Its rows carry a resume point and nothing else, so with an account
    connected Continue Watching went back to a fresh search and a picker -
    the behaviour the resume point exists to replace.
    """
    from pinky import bookmarks, catalog
    from pinky.meta import trakt_state

    key = trakt_state.state_key("movie", {"tmdb": 1061474})
    bookmarks.save(key, 310.0, 4000.0,
                   release="Dune.Part.Three.1080p-GRP.mkv", route="llm")

    rows = catalog._with_remembered_release([
        {"type": "movie", "title": "Dune: Part Three",
         "ids": {"tmdb": 1061474}, "extra": {},
         "resume": {"position": 8, "total": 100}}])
    resume = (rows[0].get("extra") or {}).get("resume") or {}
    assert resume["release"] == "Dune.Part.Three.1080p-GRP.mkv"
    assert resume["route"] == "llm"


def test_an_episode_is_joined_on_the_show_id(settings_module):
    from pinky import bookmarks, catalog
    from pinky.meta import trakt_state

    key = trakt_state.state_key("episode", {"tmdb": 335536}, 1, 3)
    bookmarks.save(key, 310.0, 4000.0, release="TYSON.S01E03-GRP.mkv")

    rows = catalog._with_remembered_release([
        {"type": "episode", "title": u"אמון", "season": 1, "episode": 3,
         "ids": {"tmdb": 7817530},
         "extra": {"show_ids": {"tmdb": 335536}, "tmdb_show": "335536"},
         "resume": {"position": 8, "total": 100}}])
    resume = (rows[0].get("extra") or {}).get("resume") or {}
    assert resume["release"] == "TYSON.S01E03-GRP.mkv"


def test_something_this_device_never_played_is_left_alone(settings_module):
    """Trakt knows about other boxes, and this one has nothing to add."""
    from pinky import catalog

    rows = catalog._with_remembered_release([
        {"type": "movie", "title": "Watched elsewhere",
         "ids": {"tmdb": 99999}, "extra": {}}])
    assert "resume" not in (rows[0].get("extra") or {})
