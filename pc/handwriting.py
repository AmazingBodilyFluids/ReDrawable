"""Handwriting to text on the Hybrid screen (Ted, 2026-12-06: picks R1 W1 W2 B1 B3 B4 B5 D1-D3 T1).

The pen writes on Hybrid's touchpad ("Pen on pad: Write"), or anywhere with the Write toggle in the
bottom-right row. Those strokes never reach the PC as a pen: the worker hands them to a Scribe,
which waits for the pen to rest (Type after, default 0.8 s), asks the recognizer for the words and
types them into whatever has focus. A single stroke can be an editing gesture instead:

    scratch out          deletes the word just written (else the word before the caret)
    line right to left   Backspace
    line left to right   Space
    down, then left      Enter

Recognizers:
    Windows  the ink recognizer Windows ships (Windows.UI.Input.Inking.InkRecognizerContainer),
             through pywinrt. Local, one engine per installed handwriting language (58 exist; a
             language's "Handwriting" feature is not preinstalled on most desktops).
    Linux    none yet: the only ready open stroke model is trained on data that is free for
             non-commercial research only (IAM-OnDB), which clashes with the MIT licence.

Coordinates are pixels of the Hybrid frame as the tablet is held (the companion's imFrame), so
text runs left to right for the recognizer whether the keyboard is landscape or upright.
"""
import math
import queue
import sys
import threading
import time

# The companion's Hybrid layout (kbLayout in companion_qml.cpp); only the touchpad is needed here.
KB_M, KB_ROW_H, TAB_S, PAD_BTN_H = 20, 120, 84, 130


def pad_rect(W, H):
    """The touchpad's writing area (the pad without its mouse-button strip) in frame pixels:
    (x, y, w, h). Mirrors kbLayout: landscape = laptop (keys on top, pad below, half the width),
    upright = pad on top, keys at the bottom."""
    M = KB_M
    u = (W - 2 * M) / 15
    if W > H:
        ky = M + KB_ROW_H
        py = ky + 5 * u + M
        pw = min(W * 0.5, 1100)
        x, y, w, h = (W - pw) / 2, py, pw, H - M - py
    else:
        rh = round(u * 1.1)
        ky = H - TAB_S - 8 - 5 * rh
        row_y = ky - KB_ROW_H
        x, y, w, h = TAB_S, M, W - 2 * TAB_S, row_y - 2 * M   # media column left, light bar right
    return x, y, w, max(0.0, h - PAD_BTN_H)


# ------------------------------------------------------------------ recognizers

class WindowsRecognizer:
    """Windows' own handwriting recognizer. recognize() takes strokes of (x, y, pressure 0..1) in
    frame pixels and returns the words, each a list of candidates, best first."""
    kind = "windows"
    DIP = 96 / 229  # Paper Pro pixels (229 ppi) -> Windows' device-independent pixels (96 per inch)

    def __init__(self):
        from winrt.windows.ui.input.inking import (InkRecognizerContainer, InkStrokeBuilder, InkPoint,
                                                  InkStrokeContainer, InkRecognitionTarget)
        import winrt.windows.foundation  # noqa: F401  (Point, IAsyncOperation)
        import winrt.windows.foundation.numerics  # noqa: F401  (Matrix3x2 for the stroke transform)
        import winrt.windows.foundation.collections  # noqa: F401  (the results come back as WinRT vectors)
        self._w = dict(Builder=InkStrokeBuilder, InkPoint=InkPoint, Container=InkStrokeContainer,
                       Target=InkRecognitionTarget)
        self.box = InkRecognizerContainer()
        self.lang = ""

    def languages(self):
        return [r.name for r in self.box.get_recognizers()]

    def use(self, name):
        """Pick the engine by its name ("" = Windows' default). Returns the name in use."""
        for r in self.box.get_recognizers():
            if r.name == name:
                self.box.set_default_recognizer(r)
                self.lang = name
                return name
        self.lang = ""
        return ""

    def recognize(self, strokes):
        w = self._w
        builder, box = w["Builder"](), w["Container"]()
        ident = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)   # Matrix3x2 identity (pywinrt takes the 6-tuple)
        for st in strokes:
            pts = [w["InkPoint"]((x * self.DIP, y * self.DIP), max(0.05, min(1.0, p))) for x, y, p in st]
            if len(pts) >= 2:
                box.add_stroke(builder.create_stroke_from_ink_points(pts, ident))
        # .get() blocks this (scribe) thread until Windows answers; never called on the UI thread
        results = self.box.recognize_async(box, w["Target"].ALL).get()
        return [list(r.get_text_candidates()) for r in results]


def make_recognizer():
    """(recognizer or None, why not). Never raises: a missing engine only greys out Handwriting."""
    if sys.platform == "win32":
        try:
            r = WindowsRecognizer()
            if not r.languages():
                return None, "none"   # no handwriting language installed
            return r, ""
        except ImportError:
            return None, "missing"   # pywinrt not bundled (a dev checkout without the requirements)
        except Exception as ex:  # the class is null when no engine exists, or COM refuses
            print("handwriting: Windows recognizer:", repr(ex), flush=True)
            return None, "none"
    return None, "platform"


# ------------------------------------------------------------------ editing gestures (B4)

def _length(st):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(st, st[1:]))


def gesture(st, scale=1.0):
    """The editing gesture a single stroke draws, or "". st = [(x, y, ...)] in frame pixels; scale
    = frame pixels per Paper Pro pixel (other screens)."""
    if len(st) < 3:
        return ""
    L = _length(st)
    xs, ys = [p[0] for p in st], [p[1] for p in st]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    dx, dy = st[-1][0] - st[0][0], st[-1][1] - st[0][1]
    chord = math.hypot(dx, dy)
    line = 200 * scale   # ~22 mm: longer than any written dash
    # scratch out: back and forth sideways at least four times, wider than tall-ish
    turns, last, run = 0, 0, 0.0
    for a, b in zip(st, st[1:]):
        d = b[0] - a[0]
        if abs(d) < 1:
            continue
        s = 1 if d > 0 else -1
        if s != last and last != 0 and run > 25 * scale:
            turns += 1
            run = 0.0
        run = run + abs(d) if s == last or last == 0 else abs(d)
        last = s
    if turns >= 4 and w > 120 * scale and L > 3 * max(chord, 1):
        return "scratch"
    # straight lines sideways: Backspace (right to left), Space (left to right)
    if L < 1.15 * chord and abs(dx) > line and abs(dy) < 0.25 * abs(dx):
        return "backspace" if dx < 0 else "space"
    # down, then left: Enter. The corner is the point farthest from the start-end chord.
    if chord > 0:
        k = max(range(len(st)), key=lambda i: abs((st[i][0] - st[0][0]) * dy - (st[i][1] - st[0][1]) * dx))
        c = st[k]
        d1x, d1y = c[0] - st[0][0], c[1] - st[0][1]
        d2x, d2y = st[-1][0] - c[0], st[-1][1] - c[1]
        part = _length(st[:k + 1]) + _length(st[k:])
        if (d1y > 120 * scale and abs(d1x) < 0.35 * d1y and -d2x > 120 * scale and abs(d2y) < 0.35 * -d2x
                and part < 1.2 * (math.hypot(d1x, d1y) + math.hypot(d2x, d2y))):
            return "enter"
    return ""


# ------------------------------------------------------------------ the writer

class Scribe:
    """Collects the written strokes and turns them into typing.

    out: object with text(str), key(name) (a key combo like "backspace"), clear(n) (drop the
    oldest n strokes from the tablet's ink), log(str). recognize(strokes) -> [[candidates]].
    """

    def __init__(self, out, recognize=None, clock=time.monotonic, threaded=True):
        self.out = out
        self.recognize = recognize
        self.clock = clock
        self.pause_ms = 800
        self.gestures = True
        self.auto_space = True
        self.scale = 1.0
        self.lock = threading.Lock()
        self.strokes = []        # finished strokes waiting for the pause: [[(x, y, p), ...]]
        self.cur = None          # the stroke being drawn
        self.up_at = None        # when the pen last lifted
        self.typed = ""          # what the last written word typed (with its leading space)
        self.follow = False      # the next word gets a space first (nothing else typed since)
        self.last = ""           # the last recognized text, for the desktop picture
        self.stats = {"words": 0, "ms": 0, "deletes": 0, "gestures": 0}
        self.jobs = None
        if threaded:
            self.jobs = queue.Queue()
            threading.Thread(target=self._run, daemon=True, name="scribe").start()

    # -- pen
    def feed(self, x, y, pressure, down):
        """One pen report inside the writing area (frame pixels, pressure 0..1)."""
        with self.lock:
            if down:
                if self.cur is None:
                    self.cur = []
                if not self.cur or math.hypot(x - self.cur[-1][0], y - self.cur[-1][1]) >= 1.5:
                    self.cur.append((x, y, pressure))
            elif self.cur is not None:
                self._end()

    def lift(self):
        """The pen left the writing area or went out of range."""
        with self.lock:
            if self.cur is not None:
                self._end()

    def _end(self):
        if len(self.cur) >= 2:
            self.strokes.append(self.cur)
        elif self.cur:  # a dot (i, j, full stop): keep it as a tiny stroke
            x, y, p = self.cur[0]
            self.strokes.append([(x, y, p), (x + 1, y + 1, p)])
        self.cur = None
        self.up_at = self.clock()

    def writing(self):
        return self.cur is not None

    def tick(self):
        """Called often: after the pause, the strokes so far become text."""
        with self.lock:
            if self.cur is not None or not self.strokes or self.up_at is None:
                return
            if (self.clock() - self.up_at) * 1000 < self.pause_ms:
                return
            batch, self.strokes = self.strokes, []
        if self.jobs is not None:
            self.jobs.put(batch)
        else:
            self._commit(batch)

    def broke(self):
        """Something else was typed (a key on the keyboard): no auto space, nothing to scratch out."""
        self.follow = False
        self.typed = ""

    def reset(self):
        with self.lock:
            n = len(self.strokes) + (1 if self.cur else 0)
            self.strokes, self.cur, self.up_at = [], None, None
        if n:
            self.out.clear(n)

    # -- turning strokes into typing
    def _run(self):
        while True:
            batch = self.jobs.get()
            try:
                self._commit(batch)
            except Exception as ex:
                self.out.log(f"handwriting: failed: {ex!r}")
                self.out.clear(len(batch))

    def _commit(self, batch):
        g = gesture(batch[0], self.scale) if self.gestures and len(batch) == 1 else ""
        if g:
            self.stats["gestures"] += 1
            self.out.clear(len(batch))
            if g == "scratch":
                self.stats["deletes"] += 1
                if self.typed:
                    for _ in self.typed:
                        self.out.key("backspace")
                else:
                    self.out.key("ctrl+backspace")
                self.typed, self.follow = "", False
            else:
                self.out.key(g)
                self.typed, self.follow = "", False
            self.last = {"scratch": "⌫ word", "backspace": "⌫", "space": "␣", "enter": "↵"}[g]
            self.out.log(f"handwriting: gesture {g}")
            return
        if self.recognize is None:
            self.out.clear(len(batch))
            return
        t0 = time.perf_counter()
        words = self.recognize(batch)
        ms = (time.perf_counter() - t0) * 1000
        text = " ".join(c[0] for c in words if c and c[0])
        self.out.clear(len(batch))
        self.stats["ms"] = round(ms)
        if not text:
            self.out.log(f"handwriting: nothing recognized in {ms:.0f} ms")
            return
        typed = (" " if self.follow and self.auto_space else "") + text
        self.out.text(typed)
        self.typed, self.follow, self.last = typed, True, text
        self.stats["words"] += len(text.split())
        alts = " | ".join("/".join(c[:4]) for c in words)
        self.out.log(f"handwriting: {text!r} in {ms:.0f} ms ({alts})")

    def live(self, W, H):
        """For the desktop picture: the ink waiting to be typed, as fractions of the frame."""
        with self.lock:
            sts = self.strokes + ([self.cur] if self.cur else [])
            ink = [[[round(x / W, 4), round(y / H, 4)] for x, y, _ in st[::2]] for st in sts]
        return {"ink": ink, "last": self.last, "ms": self.stats["ms"]}
