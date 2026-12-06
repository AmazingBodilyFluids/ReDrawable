"""Hybrid's touchpad: that part of the tablet's touch screen works like a laptop touchpad.
(Until 2026-12-06 it was also a Finger mode in Tablet mode, over the whole screen.)

One finger moves the cursor (relative, like a touchpad, not to where the finger is). A quick tap
clicks, a two-finger tap right-clicks, two fingers dragging up or down scroll. Tap, then touch
again and drag within a moment: the left button stays down for the drag (select, move windows).
Two fingers can drag the canvas instead of scrolling (pan; Ted, 2026-12-06: like Tablet mode's
two-finger drag): gesture("pan begin"), "pan <x> <y>" (the centre's travel since the begin, in
screen pixels, times the pad's speed) and "pan end", which the app turns into Space + drag.
Gestures (Ted, hybrid): two fingers pinching zoom; three fingers sideways undo / redo one step at
a time, like Tablet mode's swipe; four fingers swipe once: up Task view, down desktop, sideways
switch app. They go out through gesture(name), which the app maps to keys.
Hybrid's pad also has a left and a right button area under it (hold): the button is down for as
long as a finger rests there, so another finger on the pad drags, like a laptop's buttons.

Contacts come in as screen pixels (the pen's own mapping, so the tablet's rotation is already
applied); the output is a small pointer object (WinPointer / LinuxPointer below, or a fake in tests).
"""
import sys
import time

TAP_MS = 220          # a touch shorter than this that hardly moved is a tap
TAP_SLOP = 14         # screen pixels a tap may wander
DRAG_GAP_MS = 300     # touch again this soon after a tap and drag: the button stays down
SCROLL_PX = 40        # screen pixels of two-finger travel per wheel notch
PINCH_PX = 60         # change in the two fingers' spread per zoom step
PAN_START = 20        # screen pixels the two fingers' centre goes before the canvas drag starts
STEP_PX = 120         # three-finger sideways travel per undo / redo
SWIPE4_PX = 150       # four-finger travel for its one swipe


class TouchPad:
    def __init__(self, out, clock=time.monotonic):
        self.out = out
        self.clock = clock
        self.speed = 1.0
        self.held = set()     # buttons kept down by the pad's button areas (hold)
        self.reset()
        self.last_tap = -1.0
        self.flip = False     # True: swipe up scrolls down (Windows' way); False: swipe up scrolls up
        self.gesture = lambda name: None   # "zoomin" "zoomout" "undo" "redo" "swipe3|swipe4 up|down|left|right"
        self.steps3 = True    # three fingers sideways: undo / redo steps (False: one swipe, like four)
        self.pan = False      # True: two fingers drag the canvas instead of scrolling

    def reset(self):
        self.prev = {}        # id -> (x, y) last update
        self.t0 = None        # start of this touch (first finger down)
        self.max_n = 0
        self.travel = 0.0     # how far the fingers went this touch, in screen pixels
        self.frac = [0.0, 0.0]  # sub-pixel cursor travel carried to the next update
        self.scroll = 0.0
        self.spread0 = None   # two fingers: their first distance apart; None once scrolling won
        self.zoomed = 0       # zoom steps sent this touch
        self.scrolled = False
        self.panning = False  # two fingers are dragging the canvas ("pan begin" went out)
        self.pc = [0.0, 0.0]  # two fingers: their centre's travel since the second came down
        self.pan_sent = None
        self.g = [0.0, 0.0]   # three / four fingers: centre travel since that many came down
        self.gn = 0
        self.steps = 0        # undo (-) / redo (+) steps sent this touch
        self.swiped = False
        self.dragging = False
        self.drag_armed = False

    def update(self, contacts):
        """contacts: {id: (x, y)} in screen pixels; {} = every finger up (or muted: no click then)."""
        now = self.clock()
        if not contacts:
            self._lift(now, muted=False)
            return
        n = len(contacts)
        if self.t0 is None:
            self.t0 = now
            self.drag_armed = n == 1 and not self.held and 0 <= now - self.last_tap <= DRAG_GAP_MS / 1000
        self.max_n = max(self.max_n, n)
        spread = None
        if n == 2:
            (a, b) = [contacts[c] for c in sorted(contacts)]
            spread = ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
            if self.spread0 is None and not self.scrolled and not self.zoomed and not self.panning:
                self.spread0 = spread   # the second finger just came down
        if self.panning and (n != 2 or not self.pan or self.held):
            self._pan_end()             # a finger lifted or a third came down: the drag is over
        same = [cid for cid in contacts if cid in self.prev]
        if same:
            dx = sum(contacts[c][0] - self.prev[c][0] for c in same) / len(same)
            dy = sum(contacts[c][1] - self.prev[c][1] for c in same) / len(same)
            self.travel += abs(dx) + abs(dy)
            if n == 1 and self.max_n == 1:
                if self.drag_armed and not self.dragging and self.travel > TAP_SLOP:
                    self.dragging = True
                    self.out.button("left", True)
                self._move(dx, dy)
            elif n == 2 and self.max_n == 2:
                drag = self.pan and not self.held   # a held button area: Space + drag would fight it
                if drag and not self.zoomed:
                    self.pc[0] += dx
                    self.pc[1] += dy
                    went = (self.pc[0] ** 2 + self.pc[1] ** 2) ** 0.5
                    # the centre also moves when one finger pinches against a resting one, by half
                    # the change in spread: a drag is the centre going further than the spread changes
                    if (not self.panning and not self.scrolled and went > PAN_START
                            and (self.spread0 is None or went >= abs(spread - self.spread0))):
                        self.panning, self.spread0 = True, None
                        self.pc, self.pan_sent = [0.0, 0.0], (0, 0)
                        self.gesture("pan begin")
                    elif self.panning:
                        to = (int(round(self.pc[0] * self.speed)), int(round(self.pc[1] * self.speed)))
                        if to != self.pan_sent:
                            self.pan_sent = to
                            self.gesture("pan %d %d" % to)
                if self.spread0 is not None and not self.zoomed and abs(self.scroll) > SCROLL_PX / 2:
                    self.spread0, self.scrolled = None, True   # scrolling: the spread no longer matters
                if self.spread0 is not None:
                    k = int((spread - self.spread0) / PINCH_PX)
                    if k != self.zoomed:
                        while self.zoomed < k:
                            self.gesture("zoomin"); self.zoomed += 1
                        while self.zoomed > k:
                            self.gesture("zoomout"); self.zoomed -= 1
                        self.travel += TAP_SLOP + 1   # not a tap
                if not self.zoomed and not drag:
                    self.scroll += dy
                    notches = int(self.scroll / SCROLL_PX)
                    if notches:
                        self.scroll -= notches * SCROLL_PX
                        self.out.wheel(-notches if self.flip else notches)  # unflipped: fingers down = wheel down
            elif n in (3, 4):
                if self.gn != n:
                    self.gn, self.g = n, [0.0, 0.0]
                self.g[0] += dx
                self.g[1] += dy
                gx, gy = self.g
                if n == 3 and self.steps3 and not self.swiped and (self.steps or abs(gx) >= 1.5 * abs(gy)):
                    k = int(gx / STEP_PX)   # left undoes, right redoes; back the other way takes steps back
                    while self.steps > k:
                        self.gesture("undo"); self.steps -= 1
                    while self.steps < k:
                        self.gesture("redo"); self.steps += 1
                elif (n == 4 or not self.steps3) and not self.swiped and not self.steps and max(abs(gx), abs(gy)) >= SWIPE4_PX:
                    self.swiped = True
                    self.gesture(f"swipe{n} " + (("right" if gx > 0 else "left") if abs(gx) > abs(gy) else ("down" if gy > 0 else "up")))
        self.prev = dict(contacts)

    def mute(self):
        """The pen came near or a palm landed: let go of everything, no click."""
        self._lift(self.clock(), muted=True)

    def hold(self, name, down):
        """A finger went down on (True) or left (False) a button area: that mouse button, held."""
        if name not in ("left", "right"):
            return
        if down and name not in self.held:
            self.held.add(name)
            if name == "left" and self.dragging:
                self.dragging = False   # a tap-drag already has it down: the button area keeps it now
            else:
                self.out.button(name, True)
        elif not down and name in self.held:
            self.held.discard(name)
            self.out.button(name, False)

    def release_holds(self):
        """Every held button up: the keyboard screen went away, turned, or the tablet is gone."""
        for name in sorted(self.held):
            self.out.button(name, False)
        self.held.clear()

    def _pan_end(self):
        if self.panning:
            self.panning = False
            self.scrolled = True    # no zoom, scroll or second drag from what is left of this touch
            self.gesture("pan end")

    def _move(self, dx, dy):
        self.frac[0] += dx * self.speed
        self.frac[1] += dy * self.speed
        ix, iy = int(self.frac[0]), int(self.frac[1])
        if ix or iy:
            self.frac[0] -= ix
            self.frac[1] -= iy
            self.out.move(ix, iy)

    def _lift(self, now, muted):
        self._pan_end()
        if self.t0 is not None:
            quick = (now - self.t0) * 1000 <= TAP_MS and self.travel <= TAP_SLOP
            if self.dragging:
                self.out.button("left", False)
            elif not muted and quick and self.max_n in (1, 2) and not self.held:   # held: the areas do the clicking
                btn = "left" if self.max_n == 1 else "right"
                self.out.button(btn, True)
                self.out.button(btn, False)
                self.last_tap = now if self.max_n == 1 else -1.0
        self.reset()

    def close(self):
        self.mute()
        self.release_holds()


class WinPointer:
    """Mouse output through SendInput's mouse_event. Moves are absolute (cursor + delta), so
    Windows' pointer acceleration doesn't stack on top of the touchpad's own speed."""

    MOVE, ABSOLUTE, VIRTUALDESK, WHEEL = 0x1, 0x8000, 0x4000, 0x800
    BUTTONS = {"left": (0x2, 0x4), "right": (0x8, 0x10)}

    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.u = ctypes.windll.user32
        self.wt, self.ctypes = wt, ctypes

    def move(self, dx, dy):
        p = self.wt.POINT()
        self.u.GetCursorPos(self.ctypes.byref(p))
        g = self.u.GetSystemMetrics
        l, t, w, h = g(76), g(77), g(78), g(79)
        x = min(max(p.x + dx, l), l + w - 1)
        y = min(max(p.y + dy, t), t + h - 1)
        ax = int((x - l) * 65535 / max(1, w - 1))
        ay = int((y - t) * 65535 / max(1, h - 1))
        self.u.mouse_event(self.MOVE | self.ABSOLUTE | self.VIRTUALDESK, ax, ay, 0, 0)

    def button(self, name, down):
        self.u.mouse_event(self.BUTTONS[name][0 if down else 1], 0, 0, 0, 0)

    def wheel(self, notches):
        # positive wheel data scrolls up; fingers moving down (positive dy) should scroll down
        self.u.mouse_event(self.WHEEL, 0, 0, self.ctypes.c_uint32(-120 * notches & 0xFFFFFFFF).value, 0)


class LinuxPointer:
    """The same through ReDrawable's virtual mouse (linuxinput)."""

    def __init__(self, clock=time.monotonic):
        import linuxinput
        self.li = linuxinput
        self.dev = linuxinput.devices()
        self.clock = clock
        self.pos, self.at = None, 0.0

    def move(self, dx, dy):
        # Asking the compositor for the cursor is slow (a hyprctl call), so it is asked once per
        # stroke and the moves are added up here; the mouse or pen may have moved it in between.
        now = self.clock()
        if self.pos is None or now - self.at > 0.5:
            self.pos = self.li.cursor_pos()
        self.at = now
        self.dev.pointer()  # makes the virtual mouse once and learns the desktop's extent
        l, t, r, b = self.dev.box
        self.pos = (min(max(self.pos[0] + dx, l), r - 1), min(max(self.pos[1] + dy, t), b - 1))
        self.dev.move(*self.pos)

    def button(self, name, down):
        self.dev.press(name, down)

    def wheel(self, notches):
        self.dev.wheel(-notches)


def make_pointer():
    return LinuxPointer() if sys.platform.startswith("linux") else WinPointer()
