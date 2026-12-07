import collections
import json
import math
"""Panel buttons, key combinations and tablet actions (no Windows, no tablet needed)."""
import threading
import time
import types
import base64
import os
import shutil
import tempfile
import unittest
import zlib

import core
import penmask
import rmtablet as rt
import keys
import swipetype


class KeyNames(unittest.TestCase):
    def test_parse_and_label(self):
        self.assertEqual(keys.parse("Ctrl + Shift + S"), ["ctrl", "shift", "s"])
        self.assertEqual(keys.label("ctrl+shift+z"), "Ctrl Shift Z")
        self.assertEqual(keys.label("ctrl+="), "Ctrl =")
        self.assertEqual(keys.label("pagedown"), "PgDn")
        self.assertEqual(keys.label("bogus"), "")
        for bad in ("", "+", "ctrl+numpadplus"):
            with self.assertRaises(ValueError):
                keys.parse(bad)

    def test_every_name_the_editor_records_is_known(self):
        # the names app.js makes from KeyboardEvent.code
        recorded = list("abcdefghijklmnopqrstuvwxyz0123456789") + [f"f{n}" for n in range(1, 25)] + [
            "space", "enter", "esc", "backspace", "tab", "delete", "insert", "home", "end", "pageup", "pagedown",
            "left", "right", "up", "down", "[", "]", "\\", ";", "'", ",", ".", "/", "`", "-", "=",
            "ctrl", "shift", "alt", "win"]
        for n in recorded:
            self.assertIn(n, keys.VK, n)

    def test_arrows_are_extended_and_holds_release(self):
        sent = []
        k = keys.Keys(send=lambda vk, up, ext=False: sent.append((vk, up, ext)))
        k.combo("ctrl+left")
        self.assertEqual(sent, [(0x11, False, False), (0x25, False, True), (0x25, True, True), (0x11, True, False)])
        sent.clear()
        k.down("ctrl+shift")
        self.assertEqual(k.held, {"ctrl", "shift"})
        k.release_all()
        self.assertEqual(k.held, set())
        self.assertEqual({s for s in sent if s[1]}, {(0x10, True, False), (0x11, True, False)})

    def test_alt_release_is_masked(self):
        sent = []
        k = keys.Keys(send=lambda vk, up, ext=False: sent.append((vk, up)))
        k.down("alt")
        k.up("alt")
        self.assertEqual(sent, [(0x12, False), (0x11, False), (0x11, True), (0x12, True)])


class CleanButtons(unittest.TestCase):
    def test_defaults_are_clean_and_sixteen(self):
        self.assertEqual(core.clean_buttons(core.DEFAULT_BUTTONS), core.DEFAULT_BUTTONS)
        self.assertEqual(len(core.DEFAULT_BUTTONS), core.PANEL_SLOTS)

    def test_pads_trims_and_validates(self):
        out = core.clean_buttons([
            {"t": "A very long title here, longer than a button takes", "kind": "shortcut", "keys": "Ctrl + S"},
            {"t": "Bad", "kind": "shortcut", "keys": "ctrl+nope"},
            {"t": "Weird", "kind": "launch-rockets", "keys": "x"},
            {"t": "Pen", "kind": "pen", "keys": "ctrl+z"},
            "not a dict",
        ] + [{}] * 20)
        self.assertEqual(len(out), core.PANEL_SLOTS)
        self.assertEqual(out[0], {"t": "A very long title here, longer t", "kind": "shortcut", "keys": "ctrl+s"})
        self.assertEqual(len(out[0]["t"]), core.TITLE_MAX)
        self.assertEqual(out[1]["kind"], "none")
        self.assertEqual(out[2]["kind"], "none")
        self.assertEqual(out[3], {"t": "Pen", "kind": "pen", "keys": ""})
        self.assertEqual(out[4], {"t": "", "kind": "none", "keys": ""})
        self.assertEqual(len(core.clean_buttons(None)), core.PANEL_SLOTS)


def bare_engine(cfg=None):
    """An Engine without its constructor (no config file, monitors or threads)."""
    e = object.__new__(core.Engine)
    # the mask and tracing panels are off by default; these tests are about them, so turn them on
    e.cfg = {**core.DEFAULTS, "mask_panel": True, "trace_panel": True, **(cfg or {})}
    e.model = core.devices.DEFAULT
    e.sent = []
    e.keys = keys.Keys(send=lambda vk, up, ext=False: e.sent.append((vk, up)))
    moves = e.moves = []
    e.mouse = keys.Mouse(send=lambda f, x=0, y=0: moves.append((f, x, y)), cursor=lambda: (500, 400),
                         desk=lambda: (0, 0, 1920, 1080))
    e.pan_space = False
    e.last_action = None
    e.gestures_seen, e.gestures_n = collections.deque(maxlen=64), 0
    e.kb_seen = {}
    e.touchpad = None
    e.mapper = None
    e.changed = lambda: None
    e.settings = []
    e.set = lambda k, v: e.settings.append((k, v))
    e.set_output = lambda on: e.settings.append(("output", on))
    e.companion = types.SimpleNamespace(running=True)
    e.cal = None
    e.light_now, e.light_back = None, 85
    e.companion_rotation = lambda: 3
    e.pair, e.cfg_problem, e.cfg_kept = None, "", ""
    return e


class TabletActions(unittest.TestCase):
    def test_shortcut_button_taps_its_keys(self):
        e = bare_engine({"panel_buttons": [{"t": "Save", "kind": "shortcut", "keys": "ctrl+s"}]})
        e.tablet_action("press 0")
        self.assertEqual(e.sent, [(0x11, False), (0x53, False), (0x53, True), (0x11, True)])
        e.sent.clear()
        e.tablet_action("release 0")
        self.assertEqual(e.sent, [])
        self.assertEqual(e.last_action["action"], "press 0")  # a tap button ignores its release

    def test_hold_button_holds_until_release(self):
        e = bare_engine({"panel_buttons": [{}, {"t": "Rotate", "kind": "hold", "keys": "r"}]})
        e.tablet_action("press 1")
        self.assertEqual(e.keys.held, {"r"})
        e.tablet_action("release 1")
        self.assertEqual(e.keys.held, set())
        self.assertEqual(e.sent, [(0x52, False), (0x52, True)])

    def test_gestures_are_kept_for_the_sample_image(self):
        e = bare_engine()
        e.touch = None
        for a in ("pan begin", "pan 10 5", "pan end", "zoomin", "inkcleared", "press 99", "bogus"):
            e.tablet_action(a)
        self.assertEqual([g for _, _, g in e.gestures_seen], ["pan begin", "pan 10 5", "pan end", "zoomin", "inkcleared"])
        self.assertEqual(e.last_action["action"], "inkcleared")  # a swipe down shows in the activity line too
        e.worker, e.trail_seen = None, 0
        self.assertEqual([g for _, g in e.live()["gev"]], ["pan begin", "pan 10 5", "pan end", "zoomin", "inkcleared"])

    def test_empty_and_out_of_range_do_nothing(self):
        e = bare_engine()
        e.tablet_action("press 99")
        e.tablet_action("press x")
        e.tablet_action("bogus")
        self.assertEqual((e.sent, e.last_action), ([], None))

    def test_gestures_send_shortcuts(self):
        e = bare_engine()
        e.tablet_action("undo")
        e.tablet_action("zoomin")
        self.assertEqual([vk for vk, up in e.sent if not up], [0x11, 0x5A, 0x11, 0xBB])

    def test_pan_holds_space_and_drags(self):
        e = bare_engine()
        e.pan_scale = lambda: (2.0, 1.0)
        e.tablet_action("pan begin")
        self.assertEqual(e.keys.held, {"space"})
        e.tablet_action("pan 10 -20")
        e.tablet_action("pan end")
        self.assertEqual(e.keys.held, set())
        flags = [m[0] for m in e.moves]
        self.assertEqual(flags[0], keys.Mouse.LDOWN)
        self.assertEqual(flags[-1], keys.Mouse.LUP)
        f, x, y = e.moves[1]
        self.assertEqual((x, y), e.mouse._abs(520, 380))
        self.assertEqual(e.last_action["action"], "pan end")

    def test_pan_keeps_a_space_already_held(self):
        e = bare_engine()
        e.pan_scale = lambda: (1.0, 1.0)
        e.keys.down("space")
        e.tablet_action("pan begin")
        e.tablet_action("pan end")
        self.assertEqual(e.keys.held, {"space"})

    def test_fold_pen_and_snap(self):
        e = bare_engine()
        e.tablet_action("panel 0")
        e.tablet_action("pen 1")
        e.tablet_action("snap 0")
        self.assertEqual(e.settings, [("panel_open", False), ("output", True), ("snap", False)])

    def test_right_panel_buttons_and_fold(self):
        e = bare_engine({"panel": "both", "panel_buttons_right": [{"t": "Copy", "kind": "shortcut", "keys": "ctrl+c"}]})
        e.tablet_action("press 16")  # the right panel's first button
        self.assertEqual([vk for vk, up in e.sent if not up], [0x11, 0x43])
        e.tablet_action("panel right 0")
        e.tablet_action("panel left 1")
        self.assertEqual(e.settings, [("panel_open_right", False), ("panel_open", True)])
        self.assertEqual(len(e.companion_buttons()), 2 * core.PANEL_SLOTS)


class Profiles(unittest.TestCase):
    def engine(self, cfg=None):
        e = bare_engine(cfg)
        core.load_profiles(e.cfg)
        e.set = core.Engine.set.__get__(e)
        e.lock = threading.RLock()
        e.refresh_mapper = e.save = e.sync_companion = lambda: None
        e.worker = None
        e.companion = types.SimpleNamespace(running=True, lines=[])
        e.companion.send = e.companion.lines.append
        e.companion.light = lambda pct=None: pct
        return e

    def test_old_layout_becomes_first_profile(self):
        mine = core.clean_buttons([{"t": "Mine", "kind": "shortcut", "keys": "m"}])
        e = self.engine({"panel_buttons": mine})
        names = [p["name"] for p in e.cfg["panel_profiles"]]
        # the presets join after it, except one with the same name (Linux: the default is called Krita too)
        self.assertEqual(names, [core.DEFAULT_PROFILE] + [p["name"] for p in core.PRESETS if p["name"] != core.DEFAULT_PROFILE])
        self.assertEqual(e.cfg["panel_profiles"][0]["buttons"], mine)
        self.assertEqual(e.buttons()[:core.PANEL_SLOTS], mine)

    def test_cycle_switches_buttons_and_wraps(self):
        a = core.clean_buttons([{"t": "A", "kind": "shortcut", "keys": "a"}])
        b = core.clean_buttons([{"t": "B", "kind": "hold", "keys": "b"}])
        e = self.engine({"panel_profiles": [{"name": "PS", "buttons": a}, {"name": "Krita", "buttons": b}], "presets_version": core.PRESETS_VERSION})
        e.tablet_action("press 0")
        self.assertEqual(e.sent[0], (0x41, False))  # A
        e.keys.down("shift")
        e.tablet_action("profile next")
        self.assertEqual(e.cfg["panel_profile"], 1)
        self.assertEqual(e.keys.held, set())  # held keys let go on a switch
        self.assertIn("unlatch", e.companion.lines)
        self.assertNotIn("toast Krita", e.companion.lines)  # the profile row shows the name already
        e.tablet_action("press 0")
        self.assertEqual(e.keys.held, {"b"})
        e.tablet_action("profile next")
        self.assertEqual(e.cfg["panel_profile"], 0)  # wraps round
        e.tablet_action("profile prev")
        self.assertEqual(e.cfg["panel_profile"], 1)

    def test_editing_buttons_edits_the_active_profile(self):
        e = self.engine({"panel_profiles": [{"name": "One"}, {"name": "Two"}], "panel_profile": 1, "presets_version": core.PRESETS_VERSION})
        e.set("panel_buttons", [{"t": "X", "kind": "shortcut", "keys": "x"}])
        self.assertEqual(e.cfg["panel_profiles"][1]["buttons"][0]["t"], "X")
        self.assertEqual(e.cfg["panel_profiles"][0]["buttons"], core.clean_buttons(None))

    def test_deleting_profiles_keeps_a_valid_selection(self):
        e = self.engine({"panel_profiles": [{"name": "One"}, {"name": "Two"}], "panel_profile": 1, "presets_version": core.PRESETS_VERSION})
        e.set("panel_profiles", [{"name": "  Only   one ", "buttons": []}])
        self.assertEqual(e.cfg["panel_profile"], 0)
        self.assertEqual(e.cfg["panel_profiles"][0]["name"], "Only one")
        e.set("panel_profiles", [])
        names = [p["name"] for p in e.cfg["panel_profiles"]]
        self.assertTrue(names and set(p["name"] for p in core.PRESETS) <= set(names))  # never none: the presets come back

    def test_presets_join_existing_profiles_once(self):
        e = self.engine({"panel_profiles": [{"name": "Mine"}, {"name": "art"}], "panel_profile": 1})
        names = [p["name"] for p in e.cfg["panel_profiles"]]
        # "art" is taken: no second Art (Windows presets; Linux has the one Krita preset)
        self.assertEqual(names, ["Mine", "art"] + [p["name"] for p in core.PRESETS if p["name"] != "Art"])
        self.assertEqual(e.cfg["panel_profile"], 1)  # the one in use stays in use
        e.set("panel_profiles", e.cfg["panel_profiles"][:2])  # deleting presets sticks
        e2 = self.engine(dict(e.cfg))
        self.assertEqual([p["name"] for p in e2.cfg["panel_profiles"]], ["Mine", "art"])

    def test_presets_are_valid_layouts(self):
        for p in core.PRESETS:
            for side in ("buttons", "buttons_right"):
                self.assertEqual(len(p[side]), core.PANEL_SLOTS)
                self.assertEqual(core.clean_buttons(p[side]), p[side], p["name"])  # no key dropped, no title cut


class OnePanelOpen(Profiles):
    def test_opening_one_kind_folds_the_others(self):
        e = self.engine({"panel": "both", "panel_open": True, "panel_open_right": True})
        e.set("mask_strip_open", True)
        self.assertEqual([e.cfg[k] for k in core.OPEN_KEYS], [False, False, True, False])
        e.tablet_action("tracestrip 1")
        self.assertEqual([e.cfg[k] for k in core.OPEN_KEYS], [False, False, False, True])
        e.tablet_action("panel left 1")
        e.tablet_action("panel right 1")                     # the two shortcut panels are one kind
        self.assertEqual([e.cfg[k] for k in core.OPEN_KEYS], [True, True, False, False])
        e.set("panel_open", False)                           # folding folds nothing else
        self.assertEqual([e.cfg[k] for k in core.OPEN_KEYS], [False, True, False, False])

    def test_old_settings_with_two_open_keep_the_shortcuts(self):
        e = self.engine({"panel_open": True, "mask_strip_open": True, "trace_strip_open": True})
        e.one_open()
        self.assertEqual([e.cfg[k] for k in core.OPEN_KEYS], [True, True, False, False])


class TraceLibrary(Profiles):
    def engine(self, cfg=None):
        e = super().engine(cfg)
        e.changed = lambda: None
        e.companion.tab = None
        e.trace_thumb_path = lambda tid: os.path.join(self.tmp, f"trace-{tid}-thumb.png")
        e.load_traces()
        return e

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_old_single_image_is_carried_over(self):
        e = self.engine({"trace_file": "/pics/Hand study.png", "trace_opacity": 0.8, "trace_x": 12.0})
        self.assertEqual(e.cfg["traces"], [{"id": "t1", "name": "Hand study", "file": "/pics/Hand study.png",
                                            "opacity": 0.8, "scale": 1.0, "x": 12.0, "y": 0.0}])
        self.assertEqual((e.cfg["trace_active"], e.cfg["trace_file"]), ("t1", "/pics/Hand study.png"))

    def test_each_image_keeps_its_own_place(self):
        e = self.engine()
        a = e.add_trace("/pics/a.png")
        e.tablet_action("trace 100 -20 2")                   # moved on the tablet
        e.set("trace_opacity", 0.9)
        b = e.add_trace("/pics/b.jpg", "Second")
        self.assertEqual((e.cfg["trace_active"], e.cfg["trace_file"], e.cfg["trace_x"], e.cfg["trace_scale"]), (b, "/pics/b.jpg", 0.0, 1.0))
        e.tablet_action("tracepick " + a)                    # picked in the tablet's panel, which folds
        self.assertEqual((e.cfg["trace_file"], e.cfg["trace_x"], e.cfg["trace_y"], e.cfg["trace_scale"], e.cfg["trace_opacity"]),
                         ("/pics/a.png", 100.0, -20.0, 2.0, 0.9))
        self.assertFalse(e.cfg["trace_strip_open"])
        e.tablet_action("tracepick none")
        self.assertEqual((e.cfg["trace_active"], e.cfg["trace_file"]), ("", ""))
        e.delete_trace(a)
        self.assertEqual([t["name"] for t in e.cfg["traces"]], ["Second"])

    def test_thumbnail_is_kept_and_listed_for_the_tablet(self):
        e = self.engine()
        a = e.add_trace("/pics/a.png")
        self.assertEqual(e.trace_thumb_vers(), {a: 0})
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
        e.set_trace_thumb(a, "data:image/png;base64," + base64.b64encode(png).decode())
        self.assertTrue(e.trace_thumb_vers()[a])
        self.assertEqual(base64.b64decode(e.trace_thumbs()[a].split(",")[1]), png)
        e.set_trace_thumb(a, "data:image/png;base64," + base64.b64encode(b"not a png").decode())   # refused
        self.assertEqual(base64.b64decode(e.trace_thumbs()[a].split(",")[1]), png)
        e.companion.tab = types.SimpleNamespace(run=lambda cmd, data=None: e.companion.lines.append("RUN " + cmd.split(";")[-1].strip()))
        e.companion.REMOTE, e.companion.tthumb_sent = "/r", {}
        e.cfg["trace_side"] = "left"
        e.push_tstrip()
        self.assertEqual(e.companion.lines[-3], "tracestrip 1 left 0")
        self.assertTrue(e.companion.lines[-2].startswith(f"RUN cat > /r/tthumb-{a}-"))
        got = json.loads(e.companion.lines[-1].split(" ", 1)[1])
        self.assertEqual((got["active"], got["list"][0]["name"]), (a, "a"))
        self.assertTrue(got["list"][0]["thumb"].startswith(f"/r/tthumb-{a}-"))


class PaperAndTrace(Profiles):
    def test_tablet_moves_the_image_and_buttons_toggle(self):
        e = self.engine()
        e.tablet_action("trace 120.5 -40 2.5")
        self.assertEqual((e.cfg["trace_x"], e.cfg["trace_y"], e.cfg["trace_scale"]), (120.5, -40.0, 2.5))
        e.tablet_action("traceadjust")
        self.assertTrue(e.cfg["trace_adjust"])

    def test_paper_tile_in_the_mask_strip(self):
        e = self.engine()
        e.tablet_action("paper squared")
        self.assertEqual(e.cfg["paper"], "squared")
        e.tablet_action("paper wallpaper")  # not a paper: ignored
        self.assertEqual(e.cfg["paper"], "squared")

    def test_light_bar_and_light_button(self):
        e = self.engine()
        e.tablet_action("lightset 60")  # the bar under the panel: the tablet set it already
        self.assertEqual((e.cfg["light_level"], e.light_now), (60, 60))
        self.assertNotIn("light 60", e.companion.lines)
        e.tablet_action("light")        # a Light button: full ...
        self.assertEqual(e.cfg["light_level"], 100)
        self.assertIn("light 100", e.companion.lines)
        e.tablet_action("light")        # ... and back to where it was
        self.assertEqual(e.cfg["light_level"], 60)
        e.set_light(250)
        self.assertEqual(e.cfg["light_level"], 100)  # clamped

    def test_light_powers_the_frontlight_up(self):
        # Seen on the device 2026-11-11: bl_power stuck at 4 (powered down), so brightness writes
        # read back fine but nothing lit. A level above 0 must power it up, 0 powers it down.
        class Tab:
            def __init__(self, out): self.cmds, self.out = [], out
            def run(self, cmd): self.cmds.append(cmd); return 0, self.out, ""
        c = core.Companion(None)
        c.tab = Tab("1023 2047 0")
        self.assertEqual(c.light(50), 50)
        self.assertIn("echo 0 > /sys/class/backlight/rm_frontlight/bl_power", c.tab.cmds[0])
        c.light(0)
        self.assertIn("echo 4 > /sys/class/backlight/rm_frontlight/bl_power", c.tab.cmds[1])
        c.tab = Tab("2047 2047 4")
        self.assertEqual(c.light(), 0)  # powered down reads as dark, not full
        self.assertNotIn("echo", c.tab.cmds[0])

    def test_screen_is_not_optional(self):
        for gone in ("auto_screen", "grab", "light"):
            self.assertNotIn(gone, core.DEFAULTS)
        e = self.engine()
        e.companion.running = False
        self.assertFalse(e.want_grab())  # closed on the tablet: the notebooks get the pen
        e.cal = {"mode": "sheet9", "taps": []}
        self.assertTrue(e.want_grab())   # calibrating without the screen: keep taps off xochitl

    def test_values_are_clamped(self):
        e = self.engine()
        e.set("paper", "nonsense")
        e.set("paper_mm", 100)
        e.set("trace_opacity", 0)
        self.assertEqual((e.cfg["paper"], e.cfg["paper_mm"], e.cfg["trace_opacity"]), ("plain", 30.0, 0.05))

    def test_new_button_kinds_survive_cleaning(self):
        b = core.clean_buttons([{"t": "Image", "kind": "trace"}, {"t": "Light", "kind": "light"}])
        self.assertEqual([x["kind"] for x in b[:2]], ["trace", "light"])


class TraceMask(Profiles):
    N = penmask.N

    def state(self, x, y):
        return rt.PenState(x=x, y=y, pen=True)

    def masked_engine(self, **cfg):
        e = self.engine(cfg)
        e.mapper = rt.Mapper(absinfo={"X": {"min": 0, "max": 7199}, "Y": {"min": 0, "max": 7199},
                                      "PRESSURE": {"min": 0, "max": 4096}}, monitor=(0, 0, 1920, 1080), fit="stretch")
        e.cal = None
        e.cfg["masks"], e.masks, e.blank = [], {}, penmask.Mask()
        e.mask_path = lambda mid: None
        e.push_mask = lambda: e.companion.lines.append("maskimg")
        e.push_strip = lambda: None
        e.use_mask("")
        return e

    def cell(self, c, r):  # the middle of a cell, in digitizer units (7200 / N per cell)
        k = 7200 / self.N
        return self.state(int((c + 0.5) * k), int((r + 0.5) * k))

    def test_mask_from_the_page_and_hit_test(self):
        e = self.masked_engine()
        lv = bytearray(self.N * self.N)
        lv[0] = 255
        lv[100 * self.N + 200] = 255
        lv[100 * self.N + 220] = 128
        e.set_mask(base64.b64encode(bytes(lv)).decode())
        self.assertTrue(e.cfg["mask_on"])  # making a mask switches it on
        self.assertIn("maskimg", e.companion.lines)
        self.assertTrue(e.masked(self.cell(0, 0)))
        self.assertTrue(e.masked(self.cell(200, 100)))
        self.assertFalse(e.masked(self.cell(201, 100)))
        self.assertEqual(e.mask_level(self.cell(220, 100)), 128)
        e.set("mask_on", False)
        self.assertFalse(e.masked(self.cell(0, 0)))

    def test_live_hands_over_each_report_once(self):
        e = self.masked_engine()
        e.touch = e.last_action = None
        e.trail_seen, e.pen, e.peak = 0, {"path": "x"}, 0
        w = core.Worker.__new__(core.Worker)
        w.trail, w.n = collections.deque(maxlen=3000), 0
        for i, pr in enumerate([0, 1000, 2000]):  # one hover report, then two with ink
            w.n += 1
            w.latest = rt.PenState(x=100 * i, y=100, pen=True, touch=pr > 0, pressure=pr)
            w.trail.append((w.n, w.latest))
        e.worker = w
        pts = e.live()["trail"]
        self.assertEqual(len(pts), 3)
        self.assertEqual(pts[0][2], 0)          # hovering
        self.assertGreater(pts[2][2], pts[1][2])  # harder press, bigger number
        self.assertEqual(e.live()["trail"], [])  # nothing new: nothing again

    def test_grey_fades_or_gates_the_pressure(self):
        e = self.masked_engine()
        s = rt.PenState(x=1, y=1, pen=True, touch=True, pressure=2048)
        self.assertEqual(e.mask_pressure(s, 0).pressure, 2048)
        self.assertEqual(e.mask_pressure(s, 255).pressure, 0)
        self.assertEqual(e.mask_pressure(s, 85).pressure, round(2048 * 170 / 255))  # fade: a third lighter
        e.set("mask_mode", "gate")
        self.assertEqual(e.mask_pressure(s, 153).pressure, 0)     # below the 60% threshold: no ink
        self.assertEqual(e.mask_pressure(s, 51).pressure, round(4096 * (0.5 - 0.2) / 0.8))
        e.set("mask_strength", 2.0)  # intensity doubles the grey's hold: a 20% grey now needs 40%
        self.assertEqual(e.mask_pressure(s, 51).pressure, round(4096 * (0.5 - 0.4) / 0.6))
        e.set("mask_strength", 0.0)  # none: grey lets the pen through untouched
        self.assertEqual(e.mask_pressure(s, 153).pressure, 2048)
        e.set("mask_mode", "fade"); e.set("mask_strength", 0.5)
        self.assertEqual(e.mask_pressure(s, 102).pressure, round(2048 * 0.8))
        e.set("mask_mode", "bogus")
        self.assertEqual(e.cfg["mask_mode"], "fade")

    def test_contrast_applies_over_the_stored_mask(self):
        e = self.masked_engine(mask_on=True)
        lv = bytearray(self.N * self.N)
        lv[0], lv[1] = 64, 191
        e.pmask.set_raw(lv)
        e.set("mask_contrast", 2.0)
        self.assertEqual((e.pmask.eff[0], e.pmask.eff[1]), (1, 255))
        self.assertEqual(e.pmask.raw[:2], bytearray([64, 191]))   # stored as it was
        self.assertEqual(e.mask_level(self.cell(1, 0)), 255)

    def test_invert_toggles_over_the_stored_mask(self):
        e = self.masked_engine()
        e.tablet_action("maskinvert")                 # no mask yet: nothing happens
        self.assertFalse(e.cfg["mask_invert"])
        a = e.new_mask()
        self.assertFalse(e.masked(self.cell(0, 0)))
        e.tablet_action("maskinvert")                 # the strip's Invert tile
        self.assertTrue(e.cfg["mask_invert"])
        self.assertTrue(e.masked(self.cell(0, 0)))
        self.assertEqual(e.pmask.raw[0], 0)           # stored as it was
        b = e.new_mask()
        self.assertFalse(e.cfg["mask_invert"])        # each mask keeps its own
        e.pick_mask(a)
        self.assertTrue(e.cfg["mask_invert"])
        e.set("mask_invert", False)
        self.assertFalse(e.masked(self.cell(0, 0)))

    def test_a_library_of_masks(self):
        e = self.masked_engine()
        self.assertFalse(e.masked(self.cell(0, 0)))
        a = e.new_mask()
        e.mask_op("invert")                       # all black
        self.assertEqual(e.cfg["mask_active"], a)
        self.assertTrue(e.masked(self.cell(0, 0)))
        e.set("mask_contrast", 2.0)
        b = e.new_mask("Rails")
        self.assertEqual([m["name"] for m in e.cfg["masks"]], ["Mask 1", "Rails"])
        self.assertFalse(e.masked(self.cell(0, 0)))  # the new one is empty
        self.assertEqual(e.cfg["mask_contrast"], 1.0)
        e.tablet_action(f"maskpick {a}")
        self.assertTrue(e.masked(self.cell(0, 0)))
        self.assertEqual(e.cfg["mask_contrast"], 2.0)  # each mask keeps its own settings
        e.tablet_action("maskpick none")
        self.assertFalse(e.cfg["mask_on"])
        self.assertFalse(e.masked(self.cell(0, 0)))
        e.pick_mask(a)
        e.delete_mask(a)
        self.assertEqual(e.cfg["mask_active"], b)
        e.rename_mask(b, "  Ruler  ")
        self.assertEqual(e.cfg["masks"], [{"id": b, "name": "Ruler", "contrast": 1.0, "mode": "fade", "invert": False, "strength": 1.0}])

    def test_a_mask_keeps_its_image_and_place(self):
        e = self.masked_engine()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        e.mask_src_path = lambda mid: os.path.join(d, f"{mid}-src.png")
        e.save = lambda: None
        a = e.new_mask("Circle")
        self.assertIsNone(e.mask_source())                      # no image yet
        with self.assertRaises(ValueError):
            e.set_mask_source("data:text/html;base64," + base64.b64encode(b"<b>").decode())
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
        self.assertTrue(e.set_mask_source("data:image/png;base64," + base64.b64encode(png).decode()))
        lv = base64.b64encode(bytes(self.N * self.N)).decode()
        e.set_mask(lv, {"s": 0.5, "ox": 0.25, "oy": -0.1})
        m = e.mask_source()
        self.assertEqual((m["s"], m["ox"], m["oy"]), (0.5, 0.25, -0.1))
        self.assertEqual(base64.b64decode(m["url"].split(",", 1)[1]), png)
        e.set_mask(lv, {"s": 0, "ox": 99, "oy": 0})              # kept in sensible bounds
        self.assertEqual((e.mask_source()["s"], e.mask_source()["ox"]), (0.05, 20.0))
        e.mask_op("clear")                                      # cleared: the cells no longer come from the image
        self.assertIsNone(e.mask_source())
        e.delete_mask(a)
        self.assertFalse(os.path.exists(os.path.join(d, f"{a}-src.png")))

    def test_old_hex_masks_carry_over(self):
        old = "8" + "0" * (72 * 72 // 4 - 1)  # 1-bit format: only the first cell set
        lv = penmask.legacy(old)
        f = self.N // 72
        self.assertEqual((lv[0], lv[f - 1], lv[f], lv[(f - 1) * self.N], lv[f * self.N]), (255, 255, 0, 255, 0))
        self.assertEqual(penmask.legacy("0" * 5184), None)
        self.assertEqual(penmask.legacy("8" * 5184)[0], 136)    # level format: 8 of 15

    def test_png_is_a_valid_image(self):
        png = penmask.png_la(bytes(range(16)) * 1, n=4)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        raw = zlib.decompress(png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8])
        self.assertEqual(raw[:9], bytes([0, 0, 0, 0, 1, 0, 2, 0, 3]))


class SwipeTyping(unittest.TestCase):
    """A finger swiped across the hybrid keyboard's letters: the PC types the likeliest word."""

    def engine(self):
        e = InputModes.engine(InputModes(), input_mode="hybrid")
        e.companion.send = lambda line: e.lines.append(line)
        e.lines = []
        return e

    @staticmethod
    def path(word):
        return ["%.2f,%.2f" % k for k in swipetype.word_path(word)]

    def typed(self, e):
        return [vk for vk, up in e.sent if not up]

    def test_word_spaces_and_pick(self):
        e = self.engine()
        e.tablet_action("swipe 0 " + " ".join(self.path("hello")))
        self.assertEqual(self.typed(e), [ord(c) for c in "HELO"[:2]] + [ord("L")] * 2 + [ord("O")])
        self.assertTrue(e.lines[-1].startswith("swipecands hello "))
        e.sent.clear()
        e.tablet_action("swipe 1 " + " ".join(self.path("world")))   # Shift: capital, and a space first
        self.assertEqual(self.typed(e), [0x20, 0x10, ord("W"), ord("O"), ord("R"), ord("L"), ord("D")])
        alt = e.lines[-1].split()[2]
        e.sent.clear()
        e.tablet_action("swipepick 1")                                  # the second suggestion replaces it
        self.assertEqual(self.typed(e)[:5], [0x08] * 5)
        self.assertIn(alt.lower(), e.cfg["swipe_words"])
        e.sent.clear()
        e.tablet_action("keytap .")                                     # a tapped key: no space before the next
        e.tablet_action("swipe 0 " + " ".join(self.path("good")))
        self.assertNotEqual(self.typed(e)[1], 0x20)


class InputModes(unittest.TestCase):
    """The tablet's mode tab (bottom right): tablet, or hybrid (keyboard + touchpad, pen everywhere)."""

    def pen(self, p, q):
        return types.SimpleNamespace(x=p, y=q, in_range=True)

    def engine(self, **cfg):
        e = bare_engine(cfg)
        e.mapper = types.SimpleNamespace(oriented=lambda u, v: (u, v), uv=lambda x, y: (x, y))
        e.save = lambda: None
        e.lock = threading.RLock()
        e.cfg["panel_open"] = True
        return e

    def test_mode_tab_switches_and_fingers_become_a_touchpad(self):
        e = self.engine(panel_profiles=[{"name": "P", "buttons": [], "buttons_right": [], "touch": "shortcuts"}], panel_profile=0)
        e.tablet_action("imode hybrid")
        e.tablet_action("imode bogus")
        self.assertEqual(e.settings, [("input_mode", "hybrid")])
        self.assertEqual(e.touch_mode(), "shortcuts")
        e.cfg["input_mode"] = "hybrid"
        self.assertEqual(e.touch_mode(), "touchpad")

    def test_keys_tap_and_modifiers_hold_without_the_alt_mask(self):
        e = self.engine(input_mode="hybrid")
        e.tablet_action("key ctrl 1")
        e.tablet_action("keytap c")
        e.tablet_action("key ctrl 0")
        self.assertEqual(e.sent, [(0x11, False), (0x43, False), (0x43, True), (0x11, True)])
        e.sent.clear()
        e.tablet_action("key win 1")   # Win on its own opens Start, as on a real keyboard (no Ctrl tap)
        e.tablet_action("key win 0")
        self.assertEqual(e.sent, [(0x5B, False), (0x5B, True)])
        e.sent.clear()
        e.tablet_action("keytap capslock")
        e.tablet_action("keytap nosuchkey")
        self.assertEqual(e.sent, [(0x14, False), (0x14, True)])
        e.sent.clear()
        for k in ("esc", "f1", "f12", "printscreen", "insert", "delete"):   # the top row
            e.tablet_action("keytap " + k)
        self.assertEqual([vk for vk, up in e.sent if not up], [0x1B, 0x70, 0x7B, 0x2C, 0x2D, 0x2E])
        e.sent.clear()
        for k in ("volumeup", "volumedown", "volumemute", "playpause"):   # the media keys, bottom left
            e.tablet_action("keytap " + k)
        self.assertEqual([vk for vk, up in e.sent if not up], [0xAF, 0xAE, 0xAD, 0xB3])
        e.tablet_action("kbhl 1")                                          # the highlight toggle is kept
        self.assertTrue(e.cfg["kb_highlight"])
        e.cfg["input_mode"] = "hybrid"                                     # the desktop picture lights pressed keys
        e.kb_seen.clear(); e.touch = None; e.trail_seen = 0; e.worker = None
        e.tablet_action("key shift 1"); e.tablet_action("keytap g")
        self.assertEqual(sorted(e.live()["keys"]), ["g", "shift"])

    def test_show_pen_strokes_toggle_is_kept_and_sent(self):
        # Ted, 2026-12-06: "next to swipe typing and key highlights ... an option to show strokes"
        self.assertFalse(core.DEFAULTS["kb_ink"])
        e = self.engine(input_mode="hybrid")
        e.lock, e.save = threading.RLock(), lambda: None
        e.tablet_action("kbink 1")
        self.assertTrue(e.cfg["kb_ink"])
        sent = []
        e.companion = types.SimpleNamespace(running=True, send=sent.append, chan=None)
        e.refresh_mapper = e.push_stickers = lambda: None
        try:
            e.sync_companion()
        except Exception:
            pass  # the bare engine lacks what later lines of the sync need
        self.assertIn("imode hybrid 0 0 1 1 0 0", sent)                   # mode, turn, highlight, swipe typing, strokes, write all, pad writes
        e.tablet_action("kbink 0")
        self.assertFalse(e.cfg["kb_ink"])

    def test_pen_is_a_pen_all_over_the_hybrid_screen(self):
        e = self.engine(input_mode="tablet", panel="left")
        f = core.PANEL_PX / 2160
        self.assertTrue(e.over_panel(self.pen(f / 2, 0.5)))              # tablet: the open panel
        self.assertTrue(e.over_panel(self.pen(0.99, 0.99)))              # tablet: the mode tab, bottom right
        self.assertAlmostEqual(e.effective_area()[0], f)
        e.cfg["input_mode"] = "hybrid"
        for p, q in ((f / 2, 0.5), (0.99, 0.99), (0.5, 0.05), (0.5, 0.5)):
            self.assertFalse(e.over_panel(self.pen(p, q)), (p, q))
        self.assertEqual(e.effective_area()[0], e.cfg["area"][0])       # the whole tablet maps to the screen

    def test_rotate_button_is_kept_and_releases_keys(self):
        e = self.engine(input_mode="hybrid")
        e.refresh_mapper = lambda: None
        e.tablet_action("key shift 1")
        e.tablet_action("kbturn 1")
        self.assertTrue(e.cfg["kb_turn"])
        self.assertEqual(e.keys.held, set())

    def test_pen_mapping_follows_the_rotate_button(self):
        # Ted, 2026-12-05: upright Hybrid still mapped the pen as landscape
        e = self.engine(input_mode="hybrid", area=[0.1, 0.0, 1.0, 0.8])
        e.monitors, e.calibration, e.pen, e.worker = [(0, 0, 1920, 1080)], None, None, None
        e.save = lambda: None
        e.lock = threading.RLock()
        e.refresh_mapper()
        self.assertFalse(e.mapper.turn)
        self.assertEqual(e.mapper.area, (0.1, 0.0, 1.0, 0.8))
        e.tablet_action("kbturn 1")                              # the mapper is rebuilt at once
        self.assertTrue(e.mapper.turn)
        # the same rectangle of the glass, in the held frame: x = down the screen, y = 1 - across
        for got, want in zip(e.mapper.area, (0.0, 0.0, 0.8, 0.9)):
            self.assertAlmostEqual(got, want)
        e.tablet_action("kbturn 0")
        self.assertFalse(e.mapper.turn)
        e.cfg.update(kb_turn=True, input_mode="tablet")          # the turn belongs to Hybrid only
        e.refresh_mapper()
        self.assertFalse(e.mapper.turn)

    def test_hybrid_has_its_own_fit_and_never_stretches(self):
        # Ted, 2026-12-05: Fit = Stretch pulled the upright 3:4 tablet over the 16:9 display.
        # "make whole area the default and disable stretch in both hybrid modes"
        self.assertEqual(core.DEFAULTS["hybrid_fit"], "letterbox")
        e = self.engine(input_mode="hybrid", fit="stretch", area=[0.0, 0.0, 1.0, 1.0], orientation="landscape-cw")
        e.monitors, e.calibration, e.pen, e.worker = [(0, 0, 1920, 1080)], None, None, None
        e.save = lambda: None
        e.lock = threading.RLock()
        e.refresh_mapper()
        self.assertEqual(e.mapper.fit, "letterbox")              # landscape Hybrid: whole tablet, not Stretch
        self.assertEqual(e.mapper.used_region(), (0.0, 0.0, 1.0, 1.0))
        e.tablet_action("kbturn 1")
        self.assertEqual(e.mapper.fit, "letterbox")              # upright too
        self.assertEqual(e.mapper.used_region(), (0.0, 0.0, 1.0, 1.0))
        e.cfg["hybrid_fit"] = "stretch"                          # not a choice in Hybrid
        e.refresh_mapper()
        self.assertEqual(e.mapper.fit, "letterbox")
        e.cfg["input_mode"] = "tablet"                           # Tablet mode keeps what was chosen there
        e.refresh_mapper()
        self.assertEqual(e.mapper.fit, "stretch")
        e.cfg.update(input_mode="hybrid", hybrid_fit="crop")     # Fill, upright: a band across the width
        e.refresh_mapper()
        m = e.mapper
        self.assertTrue(m.turn)
        self.assertEqual(m.fit, "crop")
        # the same distance along either edge of the glass (3 wide, 4 tall) is the same distance on the display
        x0, y0 = 11180 / 2, 15340 / 2
        a, b, c = m._pq(x0, y0), m._pq(x0 + 11180 / 30, y0), m._pq(x0, y0 + 15340 / 40)
        along_x = math.hypot((b[0] - a[0]) * 1920, (b[1] - a[1]) * 1080)
        along_y = math.hypot((c[0] - a[0]) * 1920, (c[1] - a[1]) * 1080)
        self.assertAlmostEqual(along_x, along_y, places=3)
        # the whole display is reached from a band across the upright tablet's width
        for got, want in zip(m.used_region(), (0.0, 0.2891, 1.0, 0.7109)):
            self.assertAlmostEqual(got, want, places=3)


class PanelGeometry(unittest.TestCase):
    def engine(self, **cfg):
        e = bare_engine(cfg)
        e.mapper = types.SimpleNamespace(oriented=lambda u, v: (u, v), uv=lambda x, y: (x, y))
        return e

    def pen(self, p, q):
        return types.SimpleNamespace(x=p, y=q, in_range=True)

    def test_open_panel_takes_its_strip(self):
        e = self.engine(panel="left", panel_open=True)
        f = core.PANEL_PX / 2160
        self.assertAlmostEqual(e.panel_frac(), f)
        self.assertTrue(e.over_panel(self.pen(f / 2, 0.9)))
        self.assertFalse(e.over_panel(self.pen(f * 1.5, 0.5)))
        self.assertAlmostEqual(e.effective_area()[0], f)

    def test_folded_panel_leaves_only_the_tab(self):
        e = self.engine(panel="left", panel_open=False)
        self.assertEqual(e.panel_frac(), 0)
        self.assertEqual(e.effective_area(), list(core.DEFAULTS["area"]))
        self.assertTrue(e.over_panel(self.pen(0.02, 0.02)))
        self.assertFalse(e.over_panel(self.pen(0.02, 0.5)))
        self.assertFalse(e.over_panel(self.pen(0.1, 0.02)))

    def test_pen_hover_hides_the_fold_button_until_the_tablet_shows_it(self):
        e = self.engine(panel="left", panel_open=False, panel_show="hover")
        self.assertFalse(e.over_panel(self.pen(0.02, 0.02)))   # hidden: the pen draws in the corner
        e.tablet_action("peek 1 0")
        self.assertTrue(e.over_panel(self.pen(0.02, 0.02)))    # shown: the pen taps it
        e.tablet_action("peek 0 0")
        e.cfg["panel_open"] = True                             # opened: an ordinary panel
        f = core.PANEL_PX / 2160
        self.assertAlmostEqual(e.panel_frac(), f)
        self.assertTrue(e.over_panel(self.pen(f / 2, 0.5)))

    def test_mask_and_tracing_panels_are_off_by_default(self):
        self.assertFalse(core.DEFAULTS["mask_panel"])
        self.assertFalse(core.DEFAULTS["trace_panel"])
        self.assertNotEqual(core.DEFAULTS["panel"], "off")

    def test_mask_button_modes(self):
        e = self.engine(panel="off", mask_side="right", masks=[{"id": "a"}], mask_strip_open=False, mask_show="hover")
        self.assertFalse(e.over_panel(self.pen(0.99, 0.02)))   # folded panel's tab hidden: draw there
        e.tablet_action("peek 0 1")
        self.assertTrue(e.over_panel(self.pen(0.99, 0.02)))
        e.cfg.update(mask_show="always", mask_fingers=True, mask_strip_open=True)
        self.assertEqual(e.strip_frac(), 0)
        self.assertFalse(e.over_panel(self.pen(0.99, 0.5)))    # Finger tap only: the pen draws through

    def test_finger_only_panel_lets_the_pen_draw_through(self):
        f = core.PANEL_PX / 2160
        e = self.engine(panel="left", panel_open=True, panel_fingers=True)
        self.assertEqual(e.panel_frac(), 0)
        self.assertEqual(e.effective_area(), list(core.DEFAULTS["area"]))
        self.assertFalse(e.over_panel(self.pen(f / 2, 0.5)))
        self.assertFalse(e.over_panel(self.pen(0.02, 0.02)))

    def test_finger_tap_only_goes_with_pen_hover(self):
        # the two are separate settings: the button shows on pen hover, and still only fingers press it
        e = self.engine(panel="left", panel_open=False, panel_show="hover", panel_fingers=True)
        self.assertFalse(e.over_panel(self.pen(0.02, 0.02)))
        e.tablet_action("peek 1 0")                            # the tablet shows the button under the pen
        self.assertFalse(e.over_panel(self.pen(0.02, 0.02)))   # the pen still draws through it
        e.cfg["panel_fingers"] = False
        self.assertTrue(e.over_panel(self.pen(0.02, 0.02)))    # without the switch the shown button is the pen's

    def test_old_finger_only_value_becomes_the_switch(self):
        cfg = {"panel_show": "tap", "mask_show": "hover", "trace_show": "nonsense"}
        core.load_show(cfg)
        self.assertEqual((cfg["panel_show"], cfg["panel_fingers"]), ("always", True))
        self.assertEqual((cfg["mask_show"], cfg.get("mask_fingers", False)), ("hover", False))
        self.assertEqual(cfg["trace_show"], "always")

    def test_tablet_is_told_both_settings(self):
        e = self.engine(panel="left", panel_show="hover", panel_fingers=True, mask_fingers=False, trace_fingers=True)
        sent = []
        e.companion = types.SimpleNamespace(running=True, send=sent.append, chan=None)
        e.refresh_mapper = e.push_stickers = lambda: None
        try:
            e.sync_companion()
        except Exception:
            pass  # the bare engine lacks what later lines of the sync need; these two come before them
        self.assertIn("panelshow hover always always", sent)
        self.assertIn("fingersonly 1 0 1", sent)

    def test_right_panel_tab_is_top_right(self):
        e = self.engine(panel="right", panel_open_right=False)
        self.assertTrue(e.over_panel(self.pen(0.99, 0.02)))
        self.assertFalse(e.over_panel(self.pen(0.01, 0.02)))

    def test_both_panels_fold_on_their_own(self):
        e = self.engine(panel="both", panel_open=True, panel_open_right=False)
        f = core.PANEL_PX / 2160
        self.assertAlmostEqual(e.panel_frac("left"), f)
        self.assertEqual(e.panel_frac("right"), 0)
        self.assertEqual(e.effective_area()[:3:2], [f, 1.0])
        self.assertTrue(e.over_panel(self.pen(f / 2, 0.5)))      # left, open
        self.assertTrue(e.over_panel(self.pen(0.99, 0.02)))      # right, folded: its tab
        self.assertFalse(e.over_panel(self.pen(0.99, 0.5)))

    def test_a_sides_panels_share_its_corner_and_place(self):
        tr = [{"id": "t1", "name": "A", "file": "a.png"}]
        e = self.engine(panel="right", panel_open_right=False, mask_side="right", masks=[{"id": "a"}],
                        trace_side="right", traces=tr, mask_strip_open=True)
        w, P, T = 2160, core.PANEL_PX, core.TAB_PX
        self.assertEqual(e.side_kinds("right"), ["keys", "mask", "trace"])   # tabs in this order from the corner
        self.assertEqual(e.side_kinds("left"), [])
        self.assertEqual(e.open_kind("right"), "mask")
        self.assertAlmostEqual(e.effective_area()[2], 1 - P / w)             # the mask panel is as wide as the shortcuts'
        self.assertTrue(e.over_panel(self.pen(1 - P / 2 / w, 0.5)))
        e.cfg["mask_strip_open"] = False                                     # all folded: three tabs, nothing below
        self.assertEqual(e.effective_area()[2], 1.0)
        for i in range(3):
            self.assertTrue(e.over_panel(self.pen(1 - (i + 0.5) * T / w, 0.01)), i)
        self.assertFalse(e.over_panel(self.pen(1 - 3.5 * T / w, 0.01)))
        self.assertFalse(e.over_panel(self.pen(1 - T / 2 / w, 0.5)))
        e.cfg.update(trace_side="left")                                      # each kind sits on its own side
        self.assertEqual((e.side_kinds("left"), e.side_kinds("right")), (["trace"], ["keys", "mask"]))
        self.assertTrue(e.over_panel(self.pen(T / 2 / w, 0.01)))

    def test_a_hover_tab_shows_while_another_panel_on_its_side_is_open(self):
        e = self.engine(panel="left", panel_open=True, mask_side="left", masks=[{"id": "a"}], mask_show="hover")
        x = 1.5 * core.TAB_PX / 2160
        self.assertTrue(e.over_panel(self.pen(x, 0.01)))     # in the open shortcut panel's tab row
        e.cfg.update(panel_open=False)
        self.assertFalse(e.over_panel(self.pen(x, 0.01)))    # all folded: hidden until the pen hovers
        e.tablet_action("peek 1 0")
        self.assertTrue(e.over_panel(self.pen(x, 0.01)))

    def test_profiles_carry_both_panels(self):
        profs = core.clean_profiles([{"name": "Old", "buttons": core.DEFAULT_BUTTONS}])
        self.assertEqual(profs[0]["buttons_right"], core.clean_buttons(core.DEFAULT_BUTTONS_RIGHT))
        cfg = {"panel_profiles": profs, "panel_profile": 0}
        core.load_profiles(cfg)
        self.assertEqual(cfg["panel_buttons_right"], profs[0]["buttons_right"])


class TapGestures(unittest.TestCase):
    def test_clean_taps(self):
        out = core.clean_taps({"1x3": {"t": "New layer", "keys": "Ctrl+Shift+Alt+N"}, "2x1": {"t": "X", "keys": "nope"},
                               "9x9": {"t": "?", "keys": "a"}})
        self.assertEqual(set(out), set(core.TAP_SLOTS))
        self.assertEqual(out["1x3"], {"t": "New layer", "keys": "ctrl+shift+alt+n"})
        self.assertEqual(out["2x1"], {"t": "", "keys": ""})
        self.assertEqual(core.clean_taps(core.DEFAULT_TAPS), core.DEFAULT_TAPS)

    def test_tap_sends_its_keys_and_toast(self):
        e = bare_engine()
        sent = []
        e.companion = types.SimpleNamespace(running=True, send=sent.append)
        e.tablet_action("tap 1 3")
        want = [keys.VK[k] for k in core.DEFAULT_TAPS["1x3"]["keys"].split("+")]  # Ctrl+Shift+Alt+N; Linux: Insert
        self.assertEqual([vk for vk, up in e.sent if not up], want)
        self.assertEqual(sent, ["toast New layer"])
        e.sent.clear()
        e.tablet_action("tap 2 1")  # unassigned
        e.tablet_action("tap 7 7")
        self.assertEqual(e.sent, [])


class Rotate(unittest.TestCase):
    def patch_center(self):
        old = keys.foreground_center
        keys.foreground_center = lambda: (1000, 600)
        self.addCleanup(setattr, keys, "foreground_center", old)

    def test_twist_holds_key_and_drags_round_the_centre(self):
        e = bare_engine()
        self.patch_center()
        e.tablet_action("rotate begin")
        self.assertEqual(e.keys.held, set(core.DEFAULTS["rotate_keys"].split("+")))  # R; Linux: Shift+Space
        self.assertEqual(e.mouse.start, (1000, 300))  # straight above the centre
        e.tablet_action("rotate 90")
        f, x, y = e.moves[-1]
        self.assertEqual((x, y), e.mouse._abs(1300, 600))  # a quarter turn clockwise
        e.tablet_action("rotate end")
        self.assertEqual(e.keys.held, set())
        self.assertEqual(e.moves[-2][0], keys.Mouse.LUP)
        self.assertEqual(e.moves[-1][1:], e.mouse._abs(500, 400))  # cursor put back
        self.assertEqual(e.last_action["action"], "rotate end")

    def test_rotate_key_is_configurable_and_keeps_held_keys(self):
        e = bare_engine({"rotate_keys": "shift+space"})
        self.patch_center()
        e.keys.down("shift")
        e.tablet_action("rotate begin")
        e.tablet_action("rotate end")
        self.assertEqual(e.keys.held, {"shift"})

    def test_radius_fits_a_small_screen(self):
        # Omarchy laptop, 1366 x 768: 300 px above Krita's centre (683, 397) landed in its toolbar
        e = bare_engine()
        e.monitors = [(0, 0, 1366, 768)]
        keys_c = keys.foreground_center
        keys.foreground_center = lambda: (683, 397)
        self.addCleanup(setattr, keys, "foreground_center", keys_c)
        e.tablet_action("rotate begin")
        self.assertEqual(e.mouse.start, (683, 397 - 153))  # a fifth of 768
        e.tablet_action("rotate end")
        e.monitors = [(0, 0, 3840, 2160)]
        self.assertEqual(e.rot_radius(1920, 1080), core.Engine.ROT_RADIUS)  # big screens: as before

    def test_stray_rotate_moves_are_ignored(self):
        e = bare_engine()
        e.tablet_action("rotate 30")
        e.tablet_action("rotate end")
        self.assertEqual(e.moves, [])


class ReportRate(unittest.TestCase):
    def test_parser_keeps_kernel_timestamps(self):
        import struct as st
        import rmtablet as rt
        rec = lambda sec, usec, t, c, v: st.pack("<qqHHi", sec, usec, t, c, v)
        p = rt.EvdevParser("<qqHHi")
        out = list(p.feed(rec(10, 500000, 3, 0, 5) + rec(10, 500000, 0, 0, 0)))
        self.assertEqual(out[0].t, 10.5)

    def test_rate_meter_median_and_gaps(self):
        r = core.RateMeter()
        t = 0.0
        for k in range(200):
            t += 0.5 if k == 100 else 1 / 240  # one long pause in the middle
            r.add(t, t + 3 + (0.002 if k % 3 else 0))
        res = r.compute()
        self.assertEqual(res["tablet"], 240)
        self.assertAlmostEqual(res["pc"], 240, delta=8)
        self.assertIsNotNone(r.last)


if __name__ == "__main__":
    unittest.main()


class WiFi(unittest.TestCase):
    class Tab:
        def __init__(self, ip="192.168.0.100"):
            self.cmds, self.ip = [], ip

        def run(self, cmd):
            self.cmds.append(cmd)
            if cmd.startswith("ip -4"):
                return 0, (f"3: wlan0    inet {self.ip}/24 brd 192.168.0.255 scope global wlan0\n" if self.ip else "").encode(), b""
            return 0, b"", b""

        def server_key(self):
            return "ssh-ed25519 AAAAkey"

    def engine(self, via="usb", connected=True, **cfg):
        e = bare_engine(cfg)
        e.lock = threading.RLock()
        e.save = lambda: None
        e.via = via
        e.worker = types.SimpleNamespace(tab=self.Tab(), connected=connected)
        e.disconnect = lambda: None
        real, core.port_open = core.port_open, lambda *a, **k: True
        self.addCleanup(setattr, core, "port_open", real)
        return e

    def test_cable_out_carries_on_over_wifi(self):  # Settings > Switch with the cable
        for switch, want in ((True, True), (False, False)):
            e = self.engine(cable_switch=switch, wifi=True, wifi_host="192.168.0.100", host_key="k")
            e.companion = types.SimpleNamespace(chan=1)
            e.mouse = keys.Mouse(send=lambda *a: None, cursor=lambda: (0, 0), desk=lambda: (0, 0, 1, 1))
            e.manual_off, e.link, e.ssh_port, e.wifi_up, e.status = False, True, True, False, ("connected", "")
            e.wifi_go = e.wifi_knock = e.wifi_lost = e.wifi_search_at = 0
            e.set_status = lambda kind, text: setattr(e, "status", (kind, text))
            real, core.usb_link = core.usb_link, lambda h: False
            self.addCleanup(setattr, core, "usb_link", real)
            e.on_disconnected(e.worker)
            self.assertEqual(bool(e.wifi_go), want)
            self.assertEqual(e.status[0], "connecting" if want else "idle")

    def test_finds_the_tablet_at_a_new_address_by_its_key_only(self):
        self.assertEqual(len(core.lan_candidates("192.168.0.100", "192.168.0.20")), 252)
        self.assertEqual(core.lan_candidates("8.8.8.8", "81.2.3.4"), [])         # public: never scan
        self.assertEqual(core.lan_candidates("10.11.99.1", "10.11.99.2"), [])    # the USB link
        keys = {"192.168.0.31": "ssh-ed25519 AAAAother", "192.168.0.57": "ssh-ed25519 AAAAkey"}
        find = lambda want: core.find_tablet(want, "192.168.0.100", open_port=lambda ip, *a: ip in keys,
                                             key_at=keys.get, candidates=["192.168.0.31", "192.168.0.57", "192.168.0.80"])
        self.assertEqual(find("ssh-ed25519 AAAAkey"), "192.168.0.57")
        self.assertEqual(find("ssh-ed25519 AAAAgone"), "")  # an open SSH port with another key is not the tablet
        self.assertEqual(find(""), "")

    def test_reads_the_wlan_address(self):
        self.assertEqual(core.Engine.wlan_ip(b"3: wlan0    inet 10.0.0.7/24 brd 10.0.0.255 scope global wlan0"), "10.0.0.7")
        self.assertEqual(core.Engine.wlan_ip(b""), "")

    def watch_once(self, e):
        class Stop:
            def __init__(self): self.n = 0
            def is_set(self): return self.n > 0
            def wait(self, t): self.n += 1
        e._stop = Stop()
        e._watch()

    def test_wifi_connects_only_on_the_button(self):
        e = self.engine(via="", connected=False, wifi=True, wifi_host="192.168.0.100", host_key="ssh-ed25519 AAAAkey",
                        onboarded=True, auto_connect=True)
        e.worker = None
        e.link = e.ssh_port = e.wifi_up = False
        e.wifi_go = e.wifi_knock = e.wifi_lost = e.wifi_search_at = 0
        e.wifi_search = None
        e.manual_off, e.retry_at = False, 0
        e.status = ("idle", "")
        e.set_status = lambda k, t: setattr(e, "status", (k, t))
        knocked, started = [], []
        real_link, core.usb_link = core.usb_link, lambda h: False
        self.addCleanup(setattr, core, "usb_link", real_link)
        core.port_open = lambda h, *a, **k: knocked.append(h) or h == "192.168.0.100"
        real_w, core.Worker = core.Worker, lambda eng: types.SimpleNamespace(start=lambda: started.append(1), is_alive=lambda: True, connected=False)
        self.addCleanup(setattr, core, "Worker", real_w)
        for _ in range(3):
            self.watch_once(e)
        self.assertNotIn("192.168.0.100", knocked)  # never knocks on Wi-Fi by itself
        self.assertEqual(started, [])
        e.connect()                                 # the button
        self.assertEqual(e.status[0], "connecting")
        self.assertEqual(started, [])
        self.watch_once(e)
        self.assertEqual((e.via, started), ("wifi", [1]))
        e.worker = types.SimpleNamespace(connected=False, is_alive=lambda: False)
        e.companion = types.SimpleNamespace(chan=None, stop=lambda: None)
        e.on_disconnected(e.worker)                 # Wi-Fi dropped: no reconnect by itself
        self.assertEqual(e.wifi_go, 0)
        knocked.clear()
        e.wifi_knock = 0
        self.watch_once(e)
        self.assertNotIn("192.168.0.100", knocked)

    def test_automatic_wifi_never_scans_the_network(self):
        # S7: with "Connect over Wi-Fi automatically" the app knocks at the known address only. The
        # search of the whole network for a moved tablet belongs to a Connect press.
        e = self.engine(via="", connected=False, wifi=True, wifi_host="192.168.0.100", host_key="ssh-ed25519 AAAAkey",
                        onboarded=True, wifi_auto=True)
        e.worker = None
        e.link = e.ssh_port = e.wifi_up = False
        e.wifi_go = e.wifi_knock = e.wifi_lost = e.wifi_search_at = 0
        e.wifi_search = None
        e.manual_off, e.retry_at = False, 0
        e.set_status = lambda k, t: setattr(e, "status", (k, t))
        real_link, core.usb_link = core.usb_link, lambda h: False
        self.addCleanup(setattr, core, "usb_link", real_link)
        knocked, searched = [], []
        core.port_open = lambda h, *a, **k: knocked.append(h) and False
        e.maybe_search_wifi = lambda: searched.append(1)
        for _ in range(3):
            e.wifi_knock = 0
            self.watch_once(e)
        self.assertIn("192.168.0.100", knocked)
        self.assertEqual(searched, [])
        e.connect()                                 # the button: now it may look for it
        e.wifi_knock = 0
        self.watch_once(e)
        self.assertEqual(searched, [1])

    def test_a_wifi_session_stays_wifi_while_it_logs_in(self):
        # Ted, 2026-12-06: "in wireless mode the footer still says USB". With "Connect over Wi-Fi
        # automatically" the knock comes every 10 s; in between, the watch worked the link out afresh
        # and forgot the session being opened was a Wi-Fi one.
        e = self.engine(via="", connected=False, wifi=True, wifi_host="192.168.0.100", host_key="ssh-ed25519 AAAAkey",
                        onboarded=True, wifi_auto=True)
        e.worker = None
        e.link = e.ssh_port = e.wifi_up = False
        e.wifi_go = e.wifi_knock = e.wifi_lost = e.wifi_search_at = 0
        e.wifi_search = None
        e.manual_off, e.retry_at = False, 0
        e.set_status = lambda k, t: setattr(e, "status", (k, t))
        real_link, core.usb_link = core.usb_link, lambda h: False
        self.addCleanup(setattr, core, "usb_link", real_link)
        core.port_open = lambda h, *a, **k: h == "192.168.0.100"
        started = []
        real_w, core.Worker = core.Worker, lambda eng: types.SimpleNamespace(start=lambda: started.append(1), is_alive=lambda: True, connected=False)
        self.addCleanup(setattr, core, "Worker", real_w)
        for _ in range(4):                          # the knock, then three rounds while it logs in
            self.watch_once(e)
        self.assertEqual((e.via, started, e.link, e.ssh_port), ("wifi", [1], True, True))
        e.worker.connected = True
        self.watch_once(e)
        self.assertEqual((e.connected, e.via), (True, "wifi"))

    def test_the_tablet_is_told_how_it_is_connected(self):
        e = self.engine(via="usb", connected=True, wifi=True, wifi_host="192.168.0.100")
        self.assertEqual(e.link_words(), "Cable connected")
        e.via = "wifi"
        self.assertEqual(e.link_words(), "Wi-Fi connected")
        e.link_note = "Cable out, Wi-Fi connected"  # left by the switch from the cable
        self.assertEqual(e.link_words(), "Cable out, Wi-Fi connected")
        self.assertEqual(e.link_words(), "Wi-Fi connected")   # said once

    def test_cable_in_and_out_during_a_wifi_session_reaches_the_tablet(self):
        e = self.engine(via="wifi", connected=True, wifi=True, wifi_host="192.168.0.100", cable_switch=False)
        said, cable = [], [False]
        e.companion = types.SimpleNamespace(send=said.append)
        real_link, core.usb_link = core.usb_link, lambda h: cable[0]
        self.addCleanup(setattr, core, "usb_link", real_link)
        for state in (False, False, True, True, False, False):
            cable[0] = state
            e.cable_watch("10.11.99.1")
        self.assertEqual(said, ["say Cable connected", "say Cable disconnected"])   # once per change, none at the start
        said.clear()
        e.cfg["cable_switch"] = True                # Follow the cable: the cable session speaks for itself
        cable[0] = True
        e.cable_watch("10.11.99.1")
        self.assertEqual(said, [])
        e.via = "usb"                               # a cable session: nothing to watch
        e.cable_watch("10.11.99.1")
        cable[0] = False
        e.cable_watch("10.11.99.1")
        self.assertEqual((said, e.cable_seen), ([], None))

    def screen_rig(self, since_stop, refusals=0):
        """An engine with a session `w` and a tablet screen that ended `since_stop` seconds ago and
        answers "not starting another" the first `refusals` times."""
        e = self.engine(via="usb", connected=True)
        w = types.SimpleNamespace(tab=object(), stop_flag=threading.Event(), connected=True, is_alive=lambda: True)
        e.worker = w
        log = []
        c = types.SimpleNamespace(started_at=time.time() - since_stop, running=False, refused=False)
        def start(tab):
            log.append("start")
            c.started_at = time.time()
            c.refused = len([x for x in log if x == "start"]) <= refusals
            c.running = not c.refused
        c.start = start
        e.companion = c
        def wait(t):                                # time passes without the test waiting
            log.append(round(t, 1))
            c.started_at -= t
        return e, w, c, log, wait

    def test_the_screen_starts_after_the_hand_over_instead_of_never(self):
        # Ted, 2026-12-06: the cable went into a Wi-Fi session; the cable session connected two
        # seconds after the Wi-Fi screen was closed, inside the 4 s hand-over, and its one request
        # for the tablet screen was dropped: "Connected" on the PC, notebooks on the tablet.
        e, w, c, log, wait = self.screen_rig(since_stop=1.5)
        e.screen_up(w, wait=wait)
        self.assertEqual(log[0], 2.6)               # waits out the rest of the 4 s
        self.assertEqual(log[1], "start")
        self.assertTrue(c.running)
        e, w, c, log, wait = self.screen_rig(since_stop=3600)
        e.screen_up(w, wait=wait)
        self.assertEqual(log[0], "start")           # an ordinary connection starts at once

    def test_a_refused_screen_is_asked_again(self):
        e, w, c, log, wait = self.screen_rig(since_stop=3600, refusals=1)
        e.screen_up(w, wait=wait)
        self.assertEqual(log.count("start"), 2)
        self.assertTrue(c.running)
        e, w, c, log, wait = self.screen_rig(since_stop=3600, refusals=9)
        e.screen_up(w, wait=wait)
        self.assertEqual(log.count("start"), 8)     # and not for ever

    def test_no_screen_for_a_session_that_is_gone(self):
        e, w, c, log, wait = self.screen_rig(since_stop=1.0)
        e.worker = None                             # Disconnect during the wait
        e.screen_up(w, wait=wait)
        self.assertNotIn("start", log)
        e, w, c, log, wait = self.screen_rig(since_stop=1.0)
        c.running = True                            # already up (two requests at once)
        e.screen_up(w, wait=wait)
        self.assertNotIn("start", log)

    def test_cable_into_a_wifi_session_hands_the_screen_over(self):
        # Ted, 2026-12-06: "we don't want the tablet rebooting when the cable connected or
        # disconnected, ideally the modes switch seamlessly". The Wi-Fi session tells the screen to
        # stay ("handover") instead of closing it ("quit"), and the cable session joins it.
        e = self.engine(via="wifi", connected=True, wifi=True, wifi_host="192.168.0.100", host_key="ssh-ed25519 AAAAkey",
                        onboarded=True, cable_switch=True)
        sent, closed = [], []
        chan = types.SimpleNamespace(sendall=lambda b: sent.append(b.decode().strip()), exit_status_ready=lambda: False,
                                     shutdown_write=lambda: closed.append(1))
        c = core.Companion(e)
        c.chan = chan
        c.moving.set = c.moving.set                 # (the tablet's answer is not simulated: the wait times out)
        c.moving.wait = lambda t: sent.append("waited")
        e.companion = c
        e.worker = types.SimpleNamespace(connected=True, is_alive=lambda: True, shutdown=lambda: sent.append("worker closed"))
        e.link = e.ssh_port = True
        e.manual_off, e.retry_at, e.pair = False, 0, None
        real_link, core.usb_link = core.usb_link, lambda h: True
        self.addCleanup(setattr, core, "usb_link", real_link)
        core.port_open = lambda *a, **k: True
        self.watch_once(e)
        self.assertEqual(sent, ["handover", "waited", "worker closed"])     # no "quit"
        self.assertEqual((closed, c.chan, e.worker), ([1], None, None))
        self.assertLess(e.HANDOVER - (time.time() - c.started_at), 1.1)     # the cable session need not wait 4 s

    def test_the_tablet_waits_for_this_pc_only_with_follow_the_cable(self):
        e = self.engine(via="usb", connected=True, wifi=True, wifi_host="192.168.0.100", cable_switch=True)
        self.assertEqual(e.linger_s(), 30)
        e.cfg["cable_switch"] = False
        self.assertEqual(e.linger_s(), 0)
        e.cfg.update(cable_switch=True, wifi_host="")
        self.assertEqual(e.linger_s(), 0)

    def test_a_joined_screen_is_brought_up_to_date(self):
        e = self.engine(via="usb", connected=True)
        done = []
        e.refresh_mapper = lambda: done.append("mapper")
        e.sync_companion = lambda: done.append("sync")
        e.apply_light = lambda: done.append("light")
        e.changed = lambda: done.append("changed")
        e.model = types.SimpleNamespace(frontlight=True)
        c = core.Companion(e)
        c.chan = types.SimpleNamespace(sendall=lambda b: done.append(b.decode().strip()), exit_status_ready=lambda: False)
        c._line("companion: attached to the running screen")
        self.assertEqual(done, ["mapper", "sync", "say Cable connected", "changed"])   # as on a first frame, light left alone

    def test_an_old_session_ending_late_leaves_the_new_screen_alone(self):
        e = self.engine(via="usb", connected=True)
        old = types.SimpleNamespace(connected=False, tab=None)
        e.worker = types.SimpleNamespace(connected=True, tab=object(), is_alive=lambda: True)
        e.companion.chan = "the cable session's channel"
        e.touchpad = None
        e.mouse = types.SimpleNamespace(end=lambda: None)
        e.keys = types.SimpleNamespace(release_all=lambda: None)
        e.on_disconnected(old)
        self.assertEqual(e.companion.chan, "the cable session's channel")

    def test_wifi_button_gives_up_with_a_message(self):
        e = self.engine(via="", connected=False, wifi=True, wifi_host="192.168.0.100", host_key="", onboarded=True)
        e.worker = None
        e.link = e.ssh_port = e.wifi_up = False
        e.wifi_knock = e.wifi_lost = e.wifi_search_at = 0
        e.wifi_search = None
        e.manual_off, e.retry_at = False, 0
        e.set_status = lambda k, t: setattr(e, "status", (k, t))
        real_link, core.usb_link = core.usb_link, lambda h: False
        self.addCleanup(setattr, core, "usb_link", real_link)
        core.port_open = lambda *a, **k: False
        e.connect()
        e.wifi_go = time.time() - 1                 # its 25 s are up
        self.watch_once(e)
        self.assertEqual((e.status[0], e.wifi_go), ("error", 0))
        self.assertIn("press Connect again", e.status[1])

    def test_switching_on_needs_the_cable(self):
        e = self.engine(via="wifi")
        self.assertFalse(e.set_wifi(True)["ok"])
        e = self.engine(connected=False)
        self.assertFalse(e.set_wifi(True)["ok"])

    def test_switching_on_pins_the_key_and_learns_the_address(self):
        e = self.engine()
        r = e.set_wifi(True)
        self.assertTrue(r["ok"], r)
        self.assertEqual((e.cfg["wifi"], e.cfg["wifi_host"], e.cfg["host_key"]), (True, "192.168.0.100", "ssh-ed25519 AAAAkey"))
        self.assertIn("rm-ssh-over-wlan on", e.worker.tab.cmds[0])

    def test_no_wifi_on_the_tablet(self):
        e = self.engine()
        e.worker.tab.ip = ""
        self.assertFalse(e.set_wifi(True)["ok"])
        self.assertFalse(e.cfg["wifi"])

    def test_switching_off_while_away_waits_for_the_cable(self):
        e = self.engine(connected=False, wifi=True, wifi_host="192.168.0.100", host_key="ssh-ed25519 AAAAkey")
        e.set_wifi(False)
        self.assertEqual((e.cfg["wifi"], e.cfg["wifi_off_pending"]), (False, True))
        tab = self.Tab()
        e.cable_chores(tab)
        self.assertIn("rm-ssh-over-wlan off", tab.cmds[0])
        self.assertFalse(e.cfg["wifi_off_pending"])

    def test_cable_keeps_the_address_current(self):
        e = self.engine(wifi=True, wifi_host="192.168.0.50", host_key="ssh-ed25519 AAAAkey")
        e.cable_chores(self.Tab("192.168.0.77"))
        self.assertEqual(e.cfg["wifi_host"], "192.168.0.77")
        self.assertEqual(e.cfg["host_key"], "ssh-ed25519 AAAAkey")

    def test_cable_never_replaces_the_pinned_key(self):  # S3: it used to, on every cable connection
        e = self.engine(wifi=True, wifi_host="192.168.0.50", host_key="ssh-ed25519 AAAAmine")
        e.cable_chores(self.Tab("192.168.0.77"))               # some other tablet's session
        self.assertEqual((e.cfg["host_key"], e.cfg["wifi_host"]), ("ssh-ed25519 AAAAmine", "192.168.0.50"))

    def test_wifi_login_needs_a_pinned_key(self):
        e = self.engine(via="wifi", connected=False, wifi=True, wifi_host="192.168.0.100")
        with self.assertRaises(PermissionError):
            e.open_tablet()


class TrayMenu(unittest.TestCase):
    """U1: the tray menu has a Hybrid mode entry that follows the setting."""

    def tray(self, **on):
        import linuxtray
        t = object.__new__(linuxtray.Tray)
        t.GLib = types.SimpleNamespace(Variant=lambda kind, value: value, idle_add=lambda fn: fn())
        t.connected = t.output = t.hybrid = False
        t.revision, t.emitted = 1, []
        t._emit = lambda path, iface, signal, args=None: t.emitted.append(signal)
        t._off_loop = lambda fn: fn()
        t.on_open = t.on_toggle = t.on_exit = lambda: None
        t.on_mode = on.get("on_mode")
        return t

    def props(self, t, kind):
        return next(t._item_props(i, label, k) for i, label, k in t.ITEMS if k == kind)

    def test_entry_is_ticked_in_hybrid_and_usable_without_a_tablet(self):
        t = self.tray(on_mode=lambda: None)
        p = self.props(t, "mode")
        self.assertEqual((p["label"], p["enabled"], p["visible"], p["toggle-state"]), ("Hybrid mode", True, True, 0))
        t.update(False, False, True)
        self.assertEqual(self.props(t, "mode")["toggle-state"], 1)
        self.assertIn("LayoutUpdated", t.emitted)   # the menu is redrawn when only the mode changed

    def test_click_switches_the_mode(self):
        clicks = []
        t = self.tray(on_mode=lambda: clicks.append(1))
        t._clicked(next(i for i, _l, k in t.ITEMS if k == "mode"))
        self.assertEqual(clicks, [1])

    def test_hidden_when_the_app_gives_no_handler(self):
        self.assertFalse(self.props(self.tray(), "mode")["visible"])

    def test_app_toggle_writes_the_setting(self):
        try:
            import app
        except ImportError as ex:   # pywebview is not installed where only the engine is tested
            self.skipTest(str(ex))
        e = bare_engine({"input_mode": "tablet"})
        sets = []
        e.set = lambda k, v: (sets.append((k, v)), e.cfg.__setitem__(k, v))
        api = types.SimpleNamespace(_engine=e)
        app.Api._toggle_mode(api)
        app.Api._toggle_mode(api)
        self.assertEqual(sets, [("input_mode", "hybrid"), ("input_mode", "tablet")])


class LinuxKeys(unittest.TestCase):
    """Settings from the Windows / Photoshop setup: the global rotate and tap keys become Krita's once."""
    def run_on_linux(self, cfg):
        old = core.sys.platform
        core.sys.platform = "linux"
        try:
            core.linux_keys(cfg)
        finally:
            core.sys.platform = old
        return cfg

    def test_photoshop_keys_become_krita_once(self):
        cfg = self.run_on_linux({"rotate_keys": "r", "taps": {"5x2": {"t": "Reset rotation", "keys": "r+esc"},
                                                                "1x3": {"t": "New layer", "keys": "ctrl+shift+alt+n"},
                                                                "2x1": {"t": "Save", "keys": "ctrl+s"}}})
        if core.sys.platform.startswith("linux"):
            self.assertEqual(cfg["rotate_keys"], "shift+space")
            self.assertEqual(cfg["taps"]["5x2"]["keys"], "5")
            self.assertEqual(cfg["taps"]["1x3"]["keys"], "insert")
        self.assertEqual(cfg["taps"]["2x1"]["keys"], "ctrl+s")  # the user's own: kept
        self.assertEqual(cfg["linux_keys"], 1)
        cfg["rotate_keys"] = "r"  # chosen again later: stays
        self.run_on_linux(cfg)
        self.assertEqual(cfg["rotate_keys"], "r")


class CalibrationPerModel(unittest.TestCase):
    """A Paper Pro's calibration doesn't fit a Move: each model keeps its own."""

    def test_swaps_with_the_model(self):
        e = bare_engine({"companion_rot": "Landscape, left side up", "orientation": "as-calibrated"})
        pro = {"model": "ferrari", "homography": [1, 0, 0, 0, 1, 0, 0, 0, 1], "swap": True, "flip_u": True}
        e.calibration, e.calibrations = pro, {}
        e.set_model(core.devices.MODELS["chiappa"])
        self.assertIsNone(e.calibration)
        self.assertEqual(e.calibrations, {"ferrari": pro})
        self.assertEqual(e.cfg["orientation"], "landscape-cw")  # from the tablet's position until calibrated
        e.set_model(core.devices.MODELS["ferrari"])
        self.assertIs(e.calibration, pro)
        self.assertEqual(e.calibrations, {})
        self.assertEqual(e.cfg["orientation"], "as-calibrated")


class MoveNarrowPanels(unittest.TestCase):
    """The Move's panels are half as wide with one button across; the other models are unchanged."""

    def test_panel_width_by_model(self):
        e = bare_engine()
        for key, px in (("ferrari", 302), ("rm2", 302), ("rm1", 302), ("chiappa", 151)):
            e.model = core.devices.MODELS[key]
            self.assertEqual(e.panel_px(), px)
        self.assertEqual(core.devices.MODELS["chiappa"].panel_cols, 1)
        self.assertTrue(all(m.panel_cols == 2 for k, m in core.devices.MODELS.items() if k != "chiappa"))


class FakePointer:
    def __init__(self):
        self.ev = []

    def move(self, dx, dy):
        self.ev.append(("move", dx, dy))

    def button(self, name, down):
        self.ev.append((name, down))

    def wheel(self, n):
        self.ev.append(("wheel", n))


class TouchPadMode(unittest.TestCase):
    def pad(self):
        import touchpad
        self.t = [0.0]
        out = FakePointer()
        return touchpad.TouchPad(out, clock=lambda: self.t[0]), out

    # ---- the left / right button areas under Hybrid's pad (Ted, 2026-12-05: click and hold, click and drag)
    def test_button_area_holds_while_another_finger_drags(self):
        p, out = self.pad()
        p.hold("left", True)                       # a finger rests on the left area
        p.update({"a": (100, 100)})
        self.t[0] = 0.05
        p.update({"a": (140, 120)})                # another moves on the pad: a drag
        self.t[0] = 0.5
        p.update({})                               # that finger lifts: the button is still down
        self.assertEqual(out.ev, [("left", True), ("move", 40, 20)])
        p.hold("left", False)
        self.assertEqual(out.ev[-1], ("left", False))

    def test_tap_on_the_pad_does_not_click_while_a_button_is_held(self):
        # its click would let the held button go
        p, out = self.pad()
        p.hold("right", True)
        p.update({"a": (100, 100)})
        self.t[0] = 0.05
        p.update({})
        self.assertEqual(out.ev, [("right", True)])
        p.hold("right", False)
        self.t[0] = 1.0
        p.update({"a": (100, 100)})
        self.t[0] = 1.05
        p.update({})                               # released: taps click again
        self.assertEqual(out.ev[-2:], [("left", True), ("left", False)])

    def test_button_area_presses_once_and_ignores_other_names(self):
        p, out = self.pad()
        p.hold("left", True); p.hold("left", True); p.hold("middle", True); p.hold("right", False)
        self.assertEqual(out.ev, [("left", True)])
        p.hold("right", True)
        p.release_holds()
        self.assertEqual(out.ev[1:], [("right", True), ("left", False), ("right", False)])
        self.assertEqual(p.held, set())
        p.release_holds()                          # nothing held: nothing sent
        self.assertEqual(len(out.ev), 4)

    def test_pen_or_palm_does_not_drop_a_held_button(self):
        p, out = self.pad()
        p.hold("left", True)
        p.update({"a": (100, 100)})
        p.mute()
        self.assertEqual(out.ev, [("left", True)])
        p.close()                                  # the app closing does
        self.assertEqual(out.ev[-1], ("left", False))

    def test_button_area_takes_over_a_tap_drag(self):
        p, out = self.pad()
        p.update({"a": (100, 100)}); self.t[0] = 0.05; p.update({})          # tap
        self.t[0] = 0.15
        p.update({"a": (100, 100)}); self.t[0] = 0.2; p.update({"a": (140, 100)})   # touch again and drag
        p.hold("left", True)                       # left is already down: no second press
        self.t[0] = 0.6
        p.update({})                               # the pad finger lifts: the area still holds it
        self.assertEqual([e for e in out.ev if e[0] == "left"], [("left", True), ("left", False), ("left", True)])
        p.hold("left", False)
        self.assertEqual(out.ev[-1], ("left", False))

    def test_one_finger_moves_relative(self):
        p, out = self.pad()
        p.update({"a": (100, 100)})
        self.t[0] = 0.05
        p.update({"a": (130, 90)})
        self.t[0] = 0.4
        p.update({})
        self.assertEqual(out.ev, [("move", 30, -10)])  # long and moved: no click

    def test_speed_and_subpixel_carry(self):
        p, out = self.pad()
        p.speed = 0.5
        p.update({"a": (0, 0)})
        p.update({"a": (1, 0)})
        p.update({"a": (2, 0)})
        self.assertEqual(out.ev, [("move", 1, 0)])

    def test_tap_clicks_two_finger_tap_right_clicks(self):
        p, out = self.pad()
        p.update({"a": (10, 10)})
        self.t[0] = 0.1
        p.update({})
        self.assertEqual(out.ev, [("left", True), ("left", False)])
        out.ev.clear()
        self.t[0] = 1.0
        p.update({"a": (10, 10), "b": (60, 10)})
        self.t[0] = 1.1
        p.update({})
        self.assertEqual(out.ev, [("right", True), ("right", False)])

    def test_two_finger_drag_scrolls(self):
        p, out = self.pad()
        p.update({"a": (10, 10), "b": (60, 10)})
        p.update({"a": (10, 100), "b": (60, 100)})
        self.assertEqual(out.ev, [("wheel", 2)])
        self.assertNotIn(("move", 0, 90), out.ev)

    def test_gestures(self):  # hybrid touchpad: pinch zooms, 3 fingers undo / redo, 4 fingers swipe once
        p, out = self.pad()
        got = []
        p.gesture = got.append
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (40, 100), "b": (260, 100)})        # spread 100 -> 220: two zoom steps
        p.update({})
        self.assertEqual(got, ["zoomin", "zoomin"])
        self.assertEqual(out.ev, [])                        # no scroll, no right-click
        got.clear()
        three = lambda x: {"a": (x, 100), "b": (x + 30, 120), "c": (x + 60, 100)}
        p.update(three(500)); p.update(three(250)); p.update(three(380))   # left 2 steps, back 1
        p.update({})
        self.assertEqual(got, ["undo", "undo", "redo"])
        got.clear()
        four = lambda y: {k: (100 + 30 * i, y) for i, k in enumerate("abcd")}
        p.update(four(500)); p.update(four(300)); p.update(four(100))
        p.update({})
        self.assertEqual(got, ["swipe4 up"])
        got.clear()
        p.steps3 = False                                    # the Windows set: three fingers swipe once too
        p.update(three(500)); p.update(three(300)); p.update(three(100)); p.update({})
        self.assertEqual(got, ["swipe3 left"])

    def test_custom_top_row(self):  # an F-key replaced by a shortcut; others stay F-keys
        e = InputModes.engine(InputModes(), input_mode="hybrid")
        e.kb_seen = {}
        e.cfg["kb_top"] = core.clean_kb_top({"f1": {"t": "Save", "keys": "Ctrl + S"}, "f2": {"t": "x", "keys": "nosuchkey"}})
        self.assertEqual(e.cfg["kb_top"], {"f1": {"t": "Save", "keys": "ctrl+s"}})
        self.assertEqual(core.kb_top_labels(e.cfg["kb_top"])[:2], ["Save", ""])
        e.tablet_action("keytap f1"); e.tablet_action("keytap f2")
        self.assertEqual([vk for vk, up in e.sent if not up], [0x11, ord("S"), 0x71])

    def test_gesture_sets(self):
        e = InputModes.engine(InputModes(), input_mode="hybrid")
        e.tablet_action = lambda a: e.sent.append(a)
        for g, want in (("mixed", [0x12, 0x09, "undo"]), ("drawing", ["undo"]), ("windows", [0x11, 0x5B, 0x27])):
            e.cfg["pad_gestures"] = g
            e.sent.clear()
            e.pad_gesture("swipe4 left" if g != "windows" else "swipe4 right")
            e.pad_gesture("swipe3 left" if g == "windows" else "undo")
            got = [x if isinstance(x, str) else x[0] for x in e.sent if isinstance(x, str) or not x[1]]
            self.assertEqual(got[:len(want)], want, g)

    # ---- two fingers drag the canvas (Ted, 2026-12-06: Tablet mode's two-finger drag, on the pad)
    def pan_pad(self):
        p, out = self.pad()
        p.pan = True
        got = []
        p.gesture = got.append
        return p, out, got

    def test_two_fingers_drag_the_canvas_instead_of_scrolling(self):
        p, out, got = self.pan_pad()
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (130, 100), "b": (230, 100)})     # 30 px together: the drag starts here
        p.update({"a": (150, 140), "b": (250, 140)})
        p.update({"a": (140, 180), "b": (240, 180)})
        p.update({})
        self.assertEqual(got, ["pan begin", "pan 20 40", "pan 10 80", "pan end"])
        self.assertEqual(out.ev, [])                     # no wheel, no click, no cursor move

    def test_canvas_drag_follows_the_pad_speed(self):
        p, out, got = self.pan_pad()
        p.speed = 2.0
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (130, 100), "b": (230, 100)})
        p.update({"a": (140, 105), "b": (240, 105)})
        self.assertEqual(got, ["pan begin", "pan 20 10"])

    def test_canvas_drag_ends_when_a_finger_lifts_or_a_third_lands(self):
        p, out, got = self.pan_pad()
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (130, 100), "b": (230, 100)})
        p.update({"a": (160, 100)})                      # one finger left: over, and no cursor move
        p.update({"a": (260, 100)})
        p.update({"a": (260, 100), "b": (300, 100)})     # the second comes back: this touch is spent
        p.update({"a": (360, 100), "b": (400, 100)})
        p.update({})
        self.assertEqual(got, ["pan begin", "pan end"])
        self.assertEqual(out.ev, [])
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (130, 100), "b": (230, 100)})
        p.update({"a": (130, 100), "b": (230, 100), "c": (300, 100)})
        self.assertEqual(got[2:], ["pan begin", "pan end"])

    def test_canvas_drag_ends_when_the_pen_comes_near(self):
        p, out, got = self.pan_pad()
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (130, 100), "b": (230, 100)})
        p.mute()
        self.assertEqual(got, ["pan begin", "pan end"])
        self.assertEqual(out.ev, [])

    def test_pinch_still_zooms_and_tap_still_right_clicks_with_canvas_drag_on(self):
        p, out, got = self.pan_pad()
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (100, 100), "b": (270, 100)})     # one finger rests, one goes out 70: centre 35
        p.update({"a": (100, 100), "b": (330, 100)})
        p.update({})
        self.assertEqual(got, ["zoomin", "zoomin"])        # the spread grew 130: two steps, no drag
        p.update({"a": (100, 100), "b": (200, 100)})
        self.t[0] = 0.1
        p.update({})
        self.assertEqual(out.ev, [("right", True), ("right", False)])

    def test_no_canvas_drag_while_a_button_area_is_held(self):
        # Space + drag would press and let go of the button the area is holding
        p, out, got = self.pan_pad()
        p.hold("left", True)
        p.update({"a": (100, 100), "b": (200, 100)})
        p.update({"a": (100, 200), "b": (200, 200)})
        self.assertEqual(got, [])
        self.assertEqual(out.ev, [("left", True), ("wheel", 2)])

    def test_canvas_drag_reaches_the_app_as_space_and_a_mouse_drag(self):
        e = bare_engine({"input_mode": "hybrid", "pad_scroll": "pan"})
        e.pad_gesture("pan begin")
        e.pad_gesture("pan 20 40")
        M = keys.Mouse
        self.assertEqual(e.sent, [(0x20, False)])                      # Space down
        self.assertEqual(e.moves[0], (M.LDOWN, 0, 0))
        want = e.mouse._abs(520, 440)                                  # 1:1 from the cursor at (500, 400)
        self.assertEqual(e.moves[1], (M.MOVE | M.ABSOLUTE | M.VIRTUALDESK, *want))
        e.pad_gesture("pan end")
        self.assertEqual(e.moves[-1], (M.LUP, 0, 0))
        self.assertEqual(e.sent[-1], (0x20, True))

    def test_canvas_drag_from_the_pad_through_the_engine(self):
        import touchpad
        e = bare_engine({"input_mode": "hybrid", "pad_scroll": "pan", "touchpad_speed": 1.0})
        e.touchpad = touchpad.TouchPad(FakePointer())
        e.mapper = types.SimpleNamespace(frac_to_screen_f=lambda p, q: (p * 1000, q * 1000))
        e.on_touchpad(True, [("1", 0.10, 0.5), ("2", 0.20, 0.5)])
        e.on_touchpad(True, [("1", 0.13, 0.5), ("2", 0.23, 0.5)])
        e.on_touchpad(True, [("1", 0.15, 0.6), ("2", 0.25, 0.6)])
        M = keys.Mouse
        self.assertEqual(e.moves, [(M.LDOWN, 0, 0), (M.MOVE | M.ABSOLUTE | M.VIRTUALDESK, *e.mouse._abs(520, 500))])
        e.on_touchpad(False, [])                                       # the pen came near
        self.assertEqual(e.moves[-1], (M.LUP, 0, 0))
        self.assertEqual(e.sent, [(0x20, False), (0x20, True)])
        self.assertEqual(e.touchpad.out.ev, [])
        e.cfg["pad_scroll"] = "down"                                   # back to scrolling: the wheel again
        e.on_touchpad(True, [("1", 0.10, 0.5), ("2", 0.20, 0.5)])
        e.on_touchpad(True, [("1", 0.10, 0.6), ("2", 0.20, 0.6)])
        self.assertEqual(e.touchpad.out.ev, [("wheel", -2)])
        self.assertEqual(len(e.moves), 3)

    def test_two_finger_setting_takes_scroll_or_canvas_drag(self):
        e = bare_engine({"input_mode": "hybrid"})
        e.save = lambda: None
        e.lock = threading.RLock()
        e.sync_settings = lambda *a, **k: None
        for val, want in (("pan", "pan"), ("up", "up"), ("sideways", "down")):
            try:
                core.Engine.set(e, "pad_scroll", val)
            except (AttributeError, KeyError, TypeError):
                pass   # what set() does after storing the value needs more of an engine than this
            self.assertEqual(e.cfg["pad_scroll"], want)

    def test_scroll_direction_flips(self):  # Panel & gestures > Hybrid > Scrolling: swipe up scrolls down
        p, out = self.pad()
        p.flip = True
        p.update({"a": (10, 10), "b": (60, 10)})
        p.update({"a": (10, 100), "b": (60, 100)})
        self.assertEqual(out.ev, [("wheel", -2)])

    def test_tap_then_drag_holds_the_button(self):
        p, out = self.pad()
        p.update({"a": (10, 10)})
        self.t[0] = 0.1
        p.update({})
        out.ev.clear()
        self.t[0] = 0.25
        p.update({"b": (10, 10)})
        p.update({"b": (50, 10)})
        self.t[0] = 0.9
        p.update({})
        self.assertEqual(out.ev, [("left", True), ("move", 40, 0), ("left", False)])

    def test_muted_touch_never_clicks(self):
        p, out = self.pad()
        p.update({"a": (10, 10)})
        p.mute()
        self.assertEqual(out.ev, [])

    def test_engine_keeps_fingers_live_in_native_modes(self):
        e = bare_engine()
        for mode, flag in (("shortcuts", "0"), ("windows", "1")):
            e.cfg["panel_profiles"] = [{"name": "A", "buttons": [], "buttons_right": [], "touch": mode}]
            e.cfg["panel_profile"] = 0
            e.cfg["gestures"] = mode == "shortcuts"
            self.assertEqual(e.touch_mode(), mode)
            self.assertTrue(e.gesture_list())  # the sheet still lists what fingers do
        e.cfg["input_mode"], e.cfg["gestures"] = "hybrid", False
        self.assertEqual(e.touch_mode(), "touchpad")   # Hybrid's pad is the only touchpad now
        self.assertTrue(e.gesture_list())

    def test_touchpad_finger_mode_is_gone_from_tablet_mode(self):
        # Ted, 2026-12-06: Hybrid took its place. A profile saved with it goes back to Shortcuts, and
        # the finger gestures that choosing it had switched off come back on.
        self.assertNotIn("touchpad", core.TOUCH_MODES)
        self.assertEqual(core.clean_profiles([{"name": "A", "buttons": [], "touch": "touchpad"}], [])[0]["touch"], "shortcuts")
        self.assertEqual(core.clean_profiles([{"name": "A", "buttons": [], "touch": "windows"}], [])[0]["touch"], "windows")
        cfg = {"panel_profiles": [{"name": "A", "buttons": [], "touch": "shortcuts"}, {"name": "B", "buttons": [], "touch": "touchpad"}],
               "panel_profile": 1, "gestures": False, "presets_version": core.PRESETS_VERSION}
        core.load_profiles(cfg)
        self.assertEqual([p["touch"] for p in cfg["panel_profiles"]], ["shortcuts", "shortcuts"])
        self.assertTrue(cfg["gestures"])
        cfg = {"panel_profiles": [{"name": "A", "buttons": [], "touch": "shortcuts"}, {"name": "B", "buttons": [], "touch": "touchpad"}],
               "panel_profile": 0, "gestures": False, "presets_version": core.PRESETS_VERSION}
        core.load_profiles(cfg)
        self.assertFalse(cfg["gestures"])              # switched off by hand in a Shortcuts profile: stays off
        e = bare_engine({"input_mode": "tablet"})
        e.cfg["panel_profiles"] = core.clean_profiles([{"name": "A", "buttons": [], "touch": "touchpad"}], [])
        e.cfg["panel_profile"] = 0
        self.assertEqual(e.touch_mode(), "shortcuts")


class PressureSmoothing(unittest.TestCase):
    def frame(self, x, p, flags=("INRANGE", "INCONTACT", "UPDATE")):
        return rt.Frame(flags=set(flags), x=x, y=0, pressure=p)

    def test_off_passes_frames_untouched(self):
        sm = rt.PressureSmoother(0)
        fs = [self.frame(0, 100, ("INRANGE", "INCONTACT", "DOWN")), self.frame(100, 900)]
        self.assertIs(sm.feed(fs), fs)
        self.assertEqual(fs[1].pressure, 900)

    def test_filters_pressure_and_fills_gaps(self):
        sm = rt.PressureSmoother(1.0)
        out = sm.feed([self.frame(0, 100, ("INRANGE", "INCONTACT", "DOWN"))])
        self.assertEqual(out[0].pressure, 100)
        out = sm.feed([self.frame(30, 1000)])
        self.assertEqual(out[-1].pressure, 190)  # 100 + 0.1 * 900
        self.assertEqual([f.x for f in out], [6, 12, 18, 24, 30])  # 30 px apart: 4 frames in between
        self.assertEqual([f.pressure for f in out], sorted(f.pressure for f in out))
        out = sm.feed([rt.Frame(flags={"INRANGE", "UP"}, x=30, y=0)])
        self.assertEqual(len(out), 1)
        self.assertIsNone(sm.level)


class RateBursts(unittest.TestCase):
    def test_reads_summarised(self):
        r = core.RateMeter()
        for i in range(40):
            r.read(4 if i % 10 else 12, i * 0.008)
        b = r.burst()
        self.assertEqual((b["per_read"], b["per_read_max"]), (4, 12))
        self.assertAlmostEqual(b["wait_ms"], 8.0, places=1)


class StickerLook(unittest.TestCase):
    # Ted, 2026-12-07: "add contrast and saturation sliders to stickers options, individual sliders for either side",
    # then "add brightness as well", then "add scale slider please as well"
    def setUp(self):
        import base64, tempfile
        self.dir = tempfile.mkdtemp()
        real = rt.CONFIG_PATH
        rt.CONFIG_PATH = os.path.join(self.dir, "rmtablet.json")
        self.addCleanup(setattr, rt, "CONFIG_PATH", real)
        self.png = lambda tag: "data:image/png;base64," + base64.b64encode(b"\x89PNG" + tag).decode()
        e = self.e = bare_engine({})
        e.lock, e.save, e.changed, e.push_stickers = threading.RLock(), lambda: None, lambda: None, lambda: None

    def test_the_picked_picture_is_kept_and_each_side_has_its_own_values(self):
        e = self.e
        self.assertTrue(e.set_sticker("left", self.png(b"shown"), self.png(b"picked"), {"contrast": 100, "saturation": 100}))
        self.assertTrue(e.set_sticker("left", self.png(b"grey"), None, {"contrast": 250, "saturation": "x"}))
        self.assertEqual(e.cfg["sticker_fx"]["left"], {"brightness": 100, "contrast": 200, "saturation": 100, "scale": 100})   # clamped / defaulted
        self.assertEqual(e.sticker_source("left"), self.png(b"picked"))     # sliders start again from the picked one
        self.assertEqual(e.sticker_images()["left"], self.png(b"grey"))
        self.assertTrue(e.set_sticker("right", self.png(b"r"), self.png(b"r"), {"contrast": 50, "saturation": 0}))
        self.assertEqual(e.cfg["sticker_fx"]["left"]["contrast"], 200)
        e.clear_sticker("left")
        self.assertNotIn("left", e.cfg["sticker_fx"])
        self.assertIsNone(e.sticker_source("left"))
        self.assertFalse(os.path.exists(e.sticker_src_path("left")))

    def test_a_sticker_from_before_the_sliders_is_its_own_source(self):
        e = self.e
        self.assertTrue(e.set_sticker("left", self.png(b"old")))
        self.assertEqual(e.sticker_source("left"), self.png(b"old"))
        self.assertTrue(e.set_sticker("left", self.png(b"old-grey"), None, {"saturation": 0}))
        self.assertTrue(e.set_sticker("left", self.png(b"old-flat"), None, {"contrast": 50}))
        self.assertEqual(e.sticker_source("left"), self.png(b"old"))       # never the adjusted one
        self.assertFalse(e.set_sticker("left", self.png(b"x"), "data:image/jpeg;base64,AAAA"))
