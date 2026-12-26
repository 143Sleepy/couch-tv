"""The Samsung Home button watch (bridge/samsung.py left_app, "home_button": true in config.json).

The couch-tv app tells the bridge when it goes to the background. The bridge puts it back only when
nothing else is on screen, and never for a key it sent itself from the phone.

Run: python3 -m unittest tests/test_samsung_home_button.py
"""
import asyncio
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "bridge"))
import config  # noqa: E402
import samsung  # noqa: E402


def make(home_button=True, front=None, on=True):
    with patch.object(config, "DATA", tempfile.mkdtemp()):
        tv = samsung.SamsungTV({"id": "lounge", "name": "Lounge", "ip": "192.0.2.5",
                                "home_button": home_button})
    tv.connected, tv.power = on, "on" if on else "standby"
    opened = []

    async def _front():
        return front

    async def _open_couch(why="TV came on"):
        opened.append(why)
    tv._front, tv._open_couch = _front, _open_couch

    async def nosleep(_):
        return None
    tv.opened = opened
    return tv, nosleep


def run(tv, nosleep):
    with patch.object(samsung.asyncio, "sleep", nosleep):
        return asyncio.run(tv.left_app())


class HomeButtonTests(unittest.TestCase):
    def test_reopens_when_nothing_else_is_on_screen(self):
        tv, ns = make()
        self.assertEqual(run(tv, ns), "reopened")
        self.assertEqual(tv.opened, ["Home pressed"])

    def test_a_slow_tv_that_still_says_visible_is_asked_again(self):
        tv, ns = make()
        said = [tv.app_id, tv.app_id, None]

        async def _front():
            return said.pop(0)
        tv._front = _front
        self.assertEqual(run(tv, ns), "reopened")
        self.assertEqual(tv.opened, ["Home pressed"])

    def test_couch_tv_still_on_screen_is_left_alone(self):
        tv, ns = make()

        async def _front():
            return tv.app_id
        tv._front = _front
        self.assertEqual(run(tv, ns), "open")
        self.assertEqual(tv.opened, [])

    def test_a_tv_going_off_is_not_opened_again(self):
        tv, ns = make()

        async def _front():
            tv.connected, tv.power = False, "standby"
            return None
        tv._front = _front
        self.assertEqual(run(tv, ns), "off")
        self.assertEqual(tv.opened, [])

    def test_off_by_default(self):
        tv, ns = make(home_button=False)
        self.assertEqual(run(tv, ns), "off")
        self.assertEqual(tv.opened, [])

    def test_leaves_another_app_alone(self):
        tv, ns = make(front="3201907018807")
        self.assertEqual(run(tv, ns), "app")
        self.assertEqual(tv.opened, [])

    def test_does_nothing_when_tv_is_off(self):
        tv, ns = make(on=False)
        self.assertEqual(run(tv, ns), "off")
        self.assertEqual(tv.opened, [])

    def test_phone_key_that_leaves_is_respected(self):
        tv, ns = make()
        async def send(*a, **k): return None
        tv._key = send
        with patch.object(samsung.asyncio, "sleep", ns):
            asyncio.run(tv.key("source"))
        self.assertEqual(run(tv, ns), "phone")
        self.assertEqual(tv.opened, [])

    def test_repeat_within_five_seconds_is_ignored(self):
        tv, ns = make()
        run(tv, ns)
        self.assertEqual(run(tv, ns), "again")
        self.assertEqual(tv.opened, ["Home pressed"])


NETFLIX, YOUTUBE = "3201907018807", "111299001912"


class AppClosedTests(unittest.TestCase):
    """couch-tv comes back when the app opened after it closes to Samsung's home (_follow)."""

    def setUp(self):
        self.tv, self.ns = make()
        self.tv.ids = {self.tv.app_id: "home", NETFLIX: "netflix", YOUTUBE: "youtube"}
        self.on_screen, self.silent = self.tv.app_id, False

        async def state(tid):
            return None if self.silent else {"id": tid, "visible": tid == self.on_screen}
        self.tv._app_state = state

    def steps(self, n=1):
        async def go():
            for _ in range(n):
                await self.tv._follow()
        with patch.object(samsung.asyncio, "sleep", self.ns):
            asyncio.run(go())

    def show(self, what, n=2):
        self.on_screen = what
        self.steps(n)

    def test_app_closed_brings_couch_tv_back(self):
        self.show(self.tv.app_id)
        self.show(None)                 # Netflix is loading
        self.assertEqual(self.tv.opened, [])
        self.show(NETFLIX, 5)
        self.assertEqual(self.tv.opened, [])
        self.show(None, 1)
        self.assertEqual(len(self.tv.opened), 1)
        self.show(self.tv.app_id)
        self.assertEqual(len(self.tv.opened), 1)

    def test_one_app_to_another_is_left_alone(self):
        self.show(self.tv.app_id)
        self.show(NETFLIX)
        self.show(YOUTUBE, 3)
        self.assertEqual(self.tv.opened, [])
        self.show(None, 1)
        self.assertEqual(len(self.tv.opened), 1)

    def test_no_answer_is_not_a_closed_app(self):
        self.show(self.tv.app_id)
        self.show(NETFLIX)
        self.silent = True
        self.steps(5)
        self.silent = False
        self.steps(2)
        self.assertEqual(self.tv.opened, [])

    def test_app_the_bridge_is_opening_is_waited_for(self):
        self.show(self.tv.app_id)
        self.show(NETFLIX)
        self.tv._launch_until = samsung.time.monotonic() + 60
        self.show(None, 3)
        self.assertEqual(self.tv.opened, [])
        self.show(YOUTUBE)
        self.assertEqual(self.tv.opened, [])

    def test_a_video_opened_over_samsungs_home_is_watched(self):
        """A YouTube link goes through DIAL, not _launch_tizen."""
        class Created:
            status = 201
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

        async def http():
            return type("S", (), {"post": lambda *a, **k: Created()})()
        self.tv._http = http
        self.on_screen = None
        asyncio.run(self.tv._dial("YouTube", "v=abc"))
        self.show(YOUTUBE)
        self.tv._launch_until = samsung.time.monotonic() - 1
        self.show(None, 1)
        self.assertEqual(len(self.tv.opened), 1)

    def test_unknown_app_or_input_after_couch_tv_is_left_alone(self):
        self.show(self.tv.app_id)
        self.show(None, 5)
        self.assertEqual(self.tv.opened, [])

    def test_phone_key_that_leaves_is_respected(self):
        self.show(self.tv.app_id)
        self.show(NETFLIX)
        self.tv._left_ok_until = samsung.time.monotonic() + 15
        self.show(None, 3)
        self.assertEqual(self.tv.opened, [])

    def test_app_closed_soon_after_the_bridge_opened_it(self):
        self.show(self.tv.app_id)
        self.tv._launch_until = samsung.time.monotonic() + 60
        self.show(NETFLIX)
        self.show(None, 3)
        self.assertEqual(self.tv.opened, [])     # still inside the launch wait
        self.tv._launch_until = 0.0
        self.steps(1)
        self.assertEqual(len(self.tv.opened), 1)

    def test_a_missed_device_answer_does_not_forget_the_app(self):
        self.show(self.tv.app_id)
        self.show(NETFLIX)
        self.tv.connected = False
        self.steps(2)
        self.tv.connected = True
        self.show(None, 1)
        self.assertEqual(len(self.tv.opened), 1)

    def test_app_the_bridge_opened_is_watched_without_seeing_couch_tv_first(self):
        class Yes:
            status = 200
            async def text(self): return "true"
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

        async def http():
            return type("S", (), {"post": lambda *a, **k: Yes()})()
        self.tv._http = http
        self.on_screen = None
        asyncio.run(self.tv._launch_tizen(YOUTUBE))
        self.show(YOUTUBE)
        self.tv._launch_until = samsung.time.monotonic() - 1
        self.show(None, 1)
        self.assertEqual(len(self.tv.opened), 1)

    def test_off_by_default(self):
        self.tv.home_button = False
        self.show(self.tv.app_id)
        self.show(NETFLIX)
        self.show(None, 3)
        self.assertEqual(self.tv.opened, [])


class HdmiTests(unittest.TestCase):
    """couch-tv must not take the screen from a game: on 26 Dec 2026 it kept pulling a TV off HDMI 1,
    because the TV reports an HDMI input exactly as it reports Samsung's own home."""

    def tv(self, console=None):
        tv, _ = make()
        del tv._open_couch
        tv.ids = {tv.app_id: "home", NETFLIX: "netflix"}
        tv.playstations = ["AB12"] if console is not None else []
        self.answer, self.launched, self.front = console, [], None

        async def launch(tid, meta=""):
            self.launched.append(tid)
            self.front = tid
            return "rest"

        async def front():
            return self.front

        async def ask(ids, near):
            return None if self.answer == "silent" else self.answer
        tv._launch_tizen, tv._front = launch, front
        self.ask = ask
        return tv

    def go(self, coro):
        async def nosleep(_):
            return None
        with patch.object(samsung, "CONSOLE_SETTLE", 0.02), patch.object(samsung.asyncio, "sleep", nosleep), patch.object(samsung.playstation, "awake", self.ask):
            return asyncio.run(coro)

    def test_a_playstation_that_is_on_is_left_alone(self):
        for way in ("left_app", "_hook"):
            tv = self.tv(console=True)
            self.go(getattr(tv, way)())
            self.assertEqual(self.launched, [], way)

    def test_a_playstation_in_rest_mode_changes_nothing(self):
        tv = self.tv(console=False)
        self.go(tv.left_app())
        self.assertEqual(self.launched, [tv.app_id])

    def test_a_silent_playstation_counts_as_on_only_when_it_answered_lately(self):
        tv = self.tv(console="silent")
        self.go(tv._open_couch("test"))
        self.assertEqual(len(self.launched), 1)     # never heard: fully off, or not there
        for before in (True, False):                # a game, or rest mode: silent means waking up
            tv = self.tv(console=before)
            self.go(tv._console_on())
            self.answer = "silent"
            self.go(tv._hook())
            self.assertEqual(self.launched, [], before)
            tv._console_heard_at -= 700
            self.go(tv._open_couch("test"))
            self.assertEqual(len(self.launched), 1)

    def test_a_playstation_still_starting_up_is_waited_for(self):
        tv, asked = self.tv(console=False), []

        async def ask(ids, near):
            asked.append(1)
            return True if len(asked) >= 3 else None    # silent twice (it was fully off), then on
        self.ask = ask
        for way in (tv.left_app, tv._hook, lambda: tv._open_couch("Netflix closed")):
            asked.clear()
            tv._console_heard_at = -3600.0
            self.go(way())
            self.assertEqual(self.launched, [])

    def test_leaving_again_while_the_console_is_asked_stops_it(self):
        tv = self.tv(console=False)

        async def ask(ids, near):
            await tv.left_app()     # the person opened couch-tv and left it for HDMI meanwhile
            return False
        self.ask = ask
        self.go(tv._open_couch("test"))
        self.assertEqual(self.launched, [])

    def test_an_app_opened_while_asking_is_left_alone(self):
        tv = self.tv(console=False)

        async def ask(ids, near):
            self.front = NETFLIX
            return False
        self.ask = ask
        self.go(tv._open_couch("test"))
        self.assertEqual(self.launched, [])

    def test_leaving_again_right_after_it_came_back_is_respected(self):
        tv = self.tv()
        self.go(tv.left_app())
        self.assertEqual(len(self.launched), 1)
        self.front, tv._left_at = None, -60.0     # Source, HDMI again
        self.assertEqual(self.go(tv.left_app()), "left again")
        self.assertEqual(len(self.launched), 1)

    def test_leaving_while_it_is_still_opening_stops_it(self):
        tv = self.tv()

        async def launch(tid, meta=""):
            self.launched.append(tid)
            self.assertEqual(await tv.left_app(), "opening")   # up and left before it was seen
            return "rest"
        tv._launch_tizen = launch
        self.go(tv._open_couch("Home pressed"))
        self.assertEqual(len(self.launched), 1)

    def test_one_at_a_time(self):
        tv, pause = self.tv(), asyncio.sleep

        async def launch(tid, meta=""):
            self.launched.append(tid)
            await pause(0.01)
            self.front = tid
            return "rest"
        tv._launch_tizen = launch

        async def both():
            await asyncio.gather(tv._open_couch("a"), tv._open_couch("b"))
        self.go(both())
        self.assertEqual(len(self.launched), 1)


class SlowTVTests(unittest.TestCase):
    """A 2020 TV (Tizen 5.5) takes over a second for each read and does them one at a time."""

    def test_one_request_at_a_time(self):
        tv, _ = make()
        now, most = 0, 0

        async def slow(path, timeout):
            nonlocal now, most
            now += 1
            most = max(most, now)
            await asyncio.sleep(0.001)
            now -= 1
            return {}
        tv._get_json_now = slow

        async def go():
            await asyncio.gather(*(tv._get_json("/x") for _ in range(5)))
        asyncio.run(go())
        self.assertEqual(most, 1)

    def test_app_scan_does_not_hold_up_the_caller(self):
        tv, _ = make()

        async def go():
            gate = asyncio.Event()

            async def wait(path, timeout=5):
                await gate.wait()
                return {"id": "x"}
            tv._get_json = wait
            await asyncio.wait_for(tv.refresh_installed(), 1)
            self.assertEqual(tv.ids, {})
            gate.set()
            await tv._scan
            self.assertIn(tv.app_id, tv.ids)
        asyncio.run(go())

    def test_opening_late_is_not_launched_again(self):
        tv, ns = make()
        launches, looks = [], []

        async def launch(tid, meta=""):
            launches.append(tid)
            return "rest"

        async def front():
            looks.append(1)
            return tv.app_id if len(looks) >= 3 else None
        tv._launch_tizen, tv._front = launch, front
        with patch.object(samsung.asyncio, "sleep", ns):
            asyncio.run(samsung.SamsungTV._open_couch(tv, "test"))
        self.assertEqual(launches, [tv.app_id])
        self.assertEqual(tv._following, tv.app_id)


if __name__ == "__main__":
    unittest.main()
