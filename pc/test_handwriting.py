"""Handwriting on the Hybrid screen: the writing area, editing gestures, the pause, auto space,
routing the pen away from Windows, and Unicode typing."""
import sys
import threading
import types
import unittest

import core
import handwriting
import keys
import rmtablet as rt
from test_panel import bare_engine


class Out:
    def __init__(self):
        self.done = []

    def text(self, s):
        self.done.append(("text", s))

    def key(self, spec):
        self.done.append(("key", spec))

    def clear(self, n):
        self.done.append(("clear", n))

    def log(self, line):
        pass


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def word_stroke(x0=0):
    """Some letter-like wiggle: not a gesture."""
    return [(x0 + i * 6, 300 + (40 if i % 4 < 2 else -40) * (i % 2), 0.5) for i in range(12)]


def line(x0, x1, y=300):
    n = 20
    return [(x0 + (x1 - x0) * i / n, y + (i % 2), 0.5) for i in range(n + 1)]


class Layout(unittest.TestCase):
    def test_landscape_pad_matches_the_tablet(self):
        # companion kbLayout, Paper Pro landscape (2160 x 1620): pad half the width, centred, under
        # five rows of keys; the 130 px button strip is not for writing
        x, y, w, h = handwriting.pad_rect(2160, 1620)
        u = (2160 - 40) / 15
        self.assertAlmostEqual(w, 1080)
        self.assertAlmostEqual(x, 540)
        self.assertAlmostEqual(y, 20 + 120 + 5 * u + 20)
        self.assertAlmostEqual(y + h, 1620 - 20 - 130)

    def test_upright_pad_is_above_the_keys(self):
        x, y, w, h = handwriting.pad_rect(1620, 2160)
        self.assertEqual((x, y), (84, 20))
        self.assertEqual(w, 1620 - 2 * 84)   # the media column left, the light bar right
        self.assertGreater(h, 600)


class Gestures(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(handwriting.gesture(line(600, 200)), "backspace")
        self.assertEqual(handwriting.gesture(line(200, 600)), "space")
        self.assertEqual(handwriting.gesture(line(200, 300)), "")  # a dash is too short

    def test_enter_hook(self):
        st = [(500, 100 + i * 15, 0.5) for i in range(15)] + [(500 - i * 15, 310, 0.5) for i in range(1, 15)]
        self.assertEqual(handwriting.gesture(st), "enter")

    def test_scratch_out(self):
        st = []
        for k in range(8):
            a, b = (200, 400) if k % 2 == 0 else (400, 200)
            st += [(a + (b - a) * i / 6, 300 + k * 3, 0.5) for i in range(7)]
        self.assertEqual(handwriting.gesture(st), "scratch")

    def test_letters_are_not_gestures(self):
        self.assertEqual(handwriting.gesture(word_stroke()), "")
        # an "l": straight but vertical
        self.assertEqual(handwriting.gesture([(300, 100 + i * 10, 0.5) for i in range(30)]), "")


class Writing(unittest.TestCase):
    def scribe(self, words=(["hello", "hallo"],)):
        out, clock = Out(), Clock()
        seen = []
        sc = handwriting.Scribe(out, recognize=lambda strokes: seen.append(strokes) or [list(w) for w in words],
                                clock=clock, threaded=False)
        return sc, out, clock, seen

    def write(self, sc, st):
        for x, y, p in st:
            sc.feed(x, y, p, True)
        sc.feed(0, 0, 0, False)

    def test_types_after_the_pause_and_clears_the_ink(self):
        sc, out, clock, seen = self.scribe()
        self.write(sc, word_stroke())
        self.write(sc, word_stroke(200))
        clock.t = 0.5
        sc.tick()
        self.assertEqual(out.done, [])          # still within the pause
        clock.t = 0.81
        sc.tick()
        self.assertEqual(len(seen[0]), 2)       # both strokes, one call
        self.assertEqual(out.done, [("clear", 2), ("text", "hello")])

    def test_no_typing_while_the_pen_is_down(self):
        sc, out, clock, _ = self.scribe()
        self.write(sc, word_stroke())
        sc.feed(10, 10, 0.5, True)
        clock.t = 5
        sc.tick()
        self.assertEqual(out.done, [])

    def test_auto_space_between_written_words_not_after_a_key(self):
        sc, out, clock, _ = self.scribe()
        for t in (1, 2):
            self.write(sc, word_stroke())
            clock.t = t
            sc.tick()
        self.assertEqual([d for d in out.done if d[0] == "text"], [("text", "hello"), ("text", " hello")])
        sc.broke()  # a key typed on the keyboard
        self.write(sc, word_stroke())
        clock.t = 3
        sc.tick()
        self.assertEqual(out.done[-1], ("text", "hello"))
        sc.auto_space = False
        self.write(sc, word_stroke())
        clock.t = 4
        sc.tick()
        self.assertEqual(out.done[-1], ("text", "hello"))

    def test_scratch_out_deletes_the_written_word(self):
        sc, out, clock, seen = self.scribe()
        self.write(sc, word_stroke())
        clock.t = 1
        sc.tick()
        self.write(sc, word_stroke())
        clock.t = 2
        sc.tick()  # " hello" typed
        out.done.clear()
        scratch = []
        for k in range(8):
            a, b = (200, 400) if k % 2 == 0 else (400, 200)
            scratch += [(a + (b - a) * i / 6, 300, 0.5) for i in range(7)]
        self.write(sc, scratch)
        clock.t = 3
        sc.tick()
        self.assertEqual(out.done, [("clear", 1)] + [("key", "backspace")] * len(" hello"))
        self.assertEqual(len(seen), 2)  # the gesture never went to the recognizer
        # nothing written to take back: Ctrl+Backspace deletes the word before the caret
        out.done.clear()
        self.write(sc, scratch)
        clock.t = 4
        sc.tick()
        self.assertEqual(out.done, [("clear", 1), ("key", "ctrl+backspace")])

    def test_line_gestures_press_keys(self):
        sc, out, clock, _ = self.scribe()
        self.write(sc, line(600, 200))
        clock.t = 1
        sc.tick()
        self.assertEqual(out.done, [("clear", 1), ("key", "backspace")])
        sc.gestures = False  # off: the same line is handwriting
        self.write(sc, line(600, 200))
        clock.t = 2
        sc.tick()
        self.assertEqual(out.done[-1], ("text", "hello"))

    def test_a_dot_is_kept(self):
        sc, out, clock, seen = self.scribe()
        sc.feed(5, 5, 0.5, True)
        sc.feed(0, 0, 0, False)
        clock.t = 1
        sc.tick()
        self.assertEqual(len(seen[0][0]), 2)

    def test_nothing_recognized_types_nothing(self):
        sc, out, clock, _ = self.scribe(words=())
        self.write(sc, word_stroke())
        clock.t = 1
        sc.tick()
        self.assertEqual(out.done, [("clear", 1)])


class FakeMapper:
    absinfo = {"PRESSURE": {"max": 4096}}

    def uv(self, x, y):
        return x / 10000, y / 10000

    def oriented(self, u, v):
        return u, v


def pen(u, v, down=True, pressure=2000, rubber=False):
    return rt.PenState(x=int(u * 10000), y=int(v * 10000), pressure=pressure if down else 0,
                       pen=not rubber, rubber=rubber, touch=down)


class Routing(unittest.TestCase):
    def engine(self, **cfg):
        e = bare_engine({"input_mode": "hybrid", "hw_enabled": True, **cfg})
        e.mapper = FakeMapper()
        e.lock = threading.RLock()
        e.scribe = handwriting.Scribe(Out(), recognize=lambda s: [["x"]], threaded=False)
        e.companion = types.SimpleNamespace(running=True)
        return e

    def test_pen_on_the_pad_writes_elsewhere_is_the_pc_pen(self):
        e = self.engine()
        W, H = e.hw_size()
        self.assertEqual((W, H), (2160, 1620))  # landscape (rotation 3)
        x, y, w, h = handwriting.pad_rect(W, H)
        mid = ((x + w / 2) / W, (y + h / 2) / H)
        self.assertTrue(e.hw_route(pen(*mid, down=False)))   # hovering over the pad: no PC cursor
        self.assertTrue(e.hw_route(pen(*mid)))
        self.assertTrue(e.scribe.writing())
        # the stroke runs off the pad: still writing until the pen lifts
        self.assertTrue(e.hw_route(pen(0.05, 0.1)))
        self.assertTrue(e.hw_route(pen(0.05, 0.1, down=False)))
        self.assertFalse(e.scribe.writing())
        self.assertFalse(e.hw_route(pen(0.05, 0.1)))          # over the keys: the PC's pen

    def test_a_pen_stroke_from_the_keys_crosses_the_pad_unbroken(self):
        e = self.engine()
        W, H = e.hw_size()
        x, y, w, h = handwriting.pad_rect(W, H)
        mid = ((x + w / 2) / W, (y + h / 2) / H)
        self.assertFalse(e.hw_route(pen(0.05, 0.1)))          # lands on the keys: the PC's pen
        self.assertFalse(e.hw_route(pen(*mid)))               # drags onto the pad: still the PC's pen
        self.assertFalse(e.scribe.writing())
        self.assertTrue(e.hw_route(pen(*mid, down=False)))    # lifted over the pad: hovering there
        self.assertFalse(e._hw_pass)
        self.assertTrue(e.hw_route(pen(*mid)))                # the next stroke on the pad writes
        self.assertTrue(e.scribe.writing())

    def test_write_toggle_writes_anywhere_and_pen_on_pad_setting(self):
        e = self.engine(hw_write=True, hw_pad="pen")
        self.assertTrue(e.hw_route(pen(0.05, 0.1)))
        e.cfg["hw_write"] = False
        e.scribe.lift()
        self.assertFalse(e.hw_route(pen(0.5, 0.85)))          # pad is a pen now

    def test_handwriting_is_off_until_switched_on(self):
        # Ted, 2026-12-07: "mark handwriting section as experimental and turned off ... by default"
        self.assertFalse(core.DEFAULTS["hw_enabled"])
        e = self.engine(hw_enabled=False, hw_write=True)
        self.assertFalse(e.hw_on("any"))
        self.assertFalse(e.hw_route(pen(0.5, 0.85)))

    def test_tablet_mode_and_no_engine_never_write(self):
        e = self.engine(input_mode="tablet")
        self.assertFalse(e.hw_route(pen(0.5, 0.85)))
        e = self.engine()
        e.scribe = None
        self.assertFalse(e.hw_route(pen(0.5, 0.85)))

    def test_eraser_end_does_not_write(self):
        e = self.engine(hw_write=True)
        self.assertFalse(e.hw_route(pen(0.5, 0.85, rubber=True)))           # the PC erases, even with Write on
        self.assertFalse(e.hw_route(pen(0.5, 0.85, down=False, rubber=True)))  # eraser hover reaches the PC too
        self.assertFalse(e.scribe.writing())

    def test_an_eraser_stroke_crosses_the_pad_unbroken(self):
        e = self.engine()
        W, H = e.hw_size()
        x, y, w, h = handwriting.pad_rect(W, H)
        mid = ((x + w / 2) / W, (y + h / 2) / H)
        for u, v in [(0.05, 0.1), mid, (0.05, 0.1)]:
            self.assertFalse(e.hw_route(pen(u, v, rubber=True)))
        self.assertFalse(e.scribe.writing())

    def test_write_toggle_without_an_engine_says_why(self):
        e = self.engine()
        e.scribe, e.hw_why = None, "none"
        e.save = lambda: None
        e.sync_companion = lambda: None
        e.companion = types.SimpleNamespace(running=True, lines=[])
        e.companion.send = e.companion.lines.append
        e.tablet_action("kbwrite 1")
        self.assertFalse(e.cfg["hw_write"])
        self.assertIn("toast No handwriting language installed in Windows", e.companion.lines)

    def test_settings_are_checked(self):
        e = bare_engine()
        e.set = core.Engine.set.__get__(e)
        e.lock = threading.RLock()
        e.refresh_mapper = e.save = e.sync_companion = lambda: None
        e.set("hw_pause_ms", 50)
        self.assertEqual(e.cfg["hw_pause_ms"], 300)
        e.set("hw_pad", "nonsense")
        self.assertEqual(e.cfg["hw_pad"], "write")


class UnicodeTyping(unittest.TestCase):
    def test_text_goes_through_the_unicode_path(self):
        got = []
        k = keys.Keys(send=lambda *a: None, unicode=got.append)
        k.text("Grüße")
        self.assertEqual(got, ["Grüße"])

    def test_linux_splits_keys_and_paste(self):
        self.assertEqual(keys._split_ascii("Héllo!"), [("H", True), ("é", False), ("llo!", True)])
        for ch, spec in keys.US_KEYS.items():
            keys.parse(spec)  # every typed character has a real key


@unittest.skipUnless(sys.platform == "win32", "Windows' recognizer")
class WindowsEngine(unittest.TestCase):
    def test_the_binding_loads_and_recognizes(self):
        r, why = handwriting.make_recognizer()
        self.assertNotEqual(why, "missing")  # pywinrt is in the requirements
        if r is None:
            self.skipTest(f"no handwriting language on this machine ({why})")
        print("handwriting languages:", r.languages())
        got = r.recognize([line(100, 400), [(250, 200 + i * 10, 0.5) for i in range(20)]])
        self.assertIsInstance(got, list)
        print("recognized:", got)


if __name__ == "__main__":
    unittest.main()
