"""Keyboard shortcuts and the pan drag sent to the foreground app for the tablet-screen buttons
and finger gestures.

Keys go through keybd_event and the drag through mouse_event (both the SendInput path), so they
reach whatever window has focus, just like a keyboard and mouse would. Held keys are tracked so
they can always be released when the tablet screen closes or the cable is pulled; a stuck
modifier would make the whole PC act strangely.

Key names are lower case and layout-independent, as the desktop app records them from
KeyboardEvent.code: "a".."z", "0".."9", "f1".."f24", "space", "enter", "left", "[", "=", ...
A combination is names joined with "+", e.g. "ctrl+shift+z".
"""
import string
import sys
import threading

VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
      "space": 0x20, "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "backspace": 0x08,
      "delete": 0x2E, "capslock": 0x14, "printscreen": 0x2C, "insert": 0x2D,
      "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "playpause": 0xB3, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
      ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
      "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}
VK.update({c: ord(c.upper()) for c in string.ascii_lowercase})
VK.update({str(d): 0x30 + d for d in range(10)})
VK.update({f"f{n}": 0x6F + n for n in range(1, 25)})
# Keys that need KEYEVENTF_EXTENDEDKEY, or Windows reads them as the numeric keypad.
EXTENDED = {"volumemute", "volumedown", "volumeup", "playpause", "delete", "insert", "home", "end", "pageup", "pagedown", "left", "up", "right", "down"}
KEYUP, EXTKEY = 0x2, 0x1
LABEL = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win", "space": "Space", "tab": "Tab",
         "enter": "Enter", "esc": "Esc", "backspace": "Bksp", "capslock": "Caps", "printscreen": "PrtSc", "delete": "Del", "insert": "Ins",
         "volumemute": "Mute", "volumedown": "Vol-", "volumeup": "Vol+", "playpause": "Play",
         "home": "Home", "end": "End", "pageup": "PgUp", "pagedown": "PgDn", "left": "Left",
         "up": "Up", "right": "Right", "down": "Down"}

# Gesture and built-in actions. Photoshop / Krita / Clip Studio defaults; redo is Ctrl+Shift+Z
# there (Clip Studio also accepts Ctrl+Y).
SHORTCUTS = {
    "undo": "ctrl+z", "redo": "ctrl+shift+z",
    "smaller": "[", "bigger": "]",
    "brush": "b", "eraser": "e",
    "zoomin": "ctrl+=", "zoomout": "ctrl+-", "fit": "ctrl+0",
}


def parse(spec):
    """Key names of a combination, or ValueError naming the unknown key."""
    names = [n.strip().lower() for n in str(spec).split("+") if n.strip()]
    if not names:
        raise ValueError("no key")
    for n in names:
        if n not in VK:
            raise ValueError(f"unknown key {n!r}")
    return names


def label(spec):
    """Short text for a button's second line: "ctrl+shift+z" -> "Ctrl Shift Z"."""
    try:
        return " ".join(LABEL.get(n, n.upper()) for n in parse(spec))
    except ValueError:
        return ""


class Keys:
    def __init__(self, send=None, unicode=None):
        self.held = set()
        self._unicode = unicode   # tests: catch text() instead of typing it
        self.lock = threading.Lock()
        self._send = send or self._keybd
        self._linux = send is None and sys.platform.startswith("linux")

    @staticmethod
    def _keybd(vk, up, ext=False):
        if sys.platform != "win32":
            return
        import ctypes
        ctypes.windll.user32.keybd_event(vk, 0, (KEYUP if up else 0) | (EXTKEY if ext else 0), 0)

    def _key(self, name, up):
        if self._linux:
            import linuxinput
            linuxinput.devices().key(name, up)
        elif name in EXTENDED:
            self._send(VK[name], up, True)
        else:
            self._send(VK[name], up)

    def combo(self, spec):
        """Tap a combination like "ctrl+shift+z" (keys already held stay held)."""
        names = parse(spec)
        with self.lock:
            pressed = []
            for n in names:
                if n not in self.held:
                    self._key(n, False)
                    pressed.append(n)
            for n in reversed(pressed):
                self._key(n, True)

    def down(self, spec):
        """Hold every key of a combination down until up()."""
        with self.lock:
            for n in parse(spec):
                if n not in self.held:
                    self._key(n, False)
                    self.held.add(n)

    def up(self, spec, mask=True):
        """mask: Alt or Win let go on its own gets a Ctrl tap first, so no menu opens (shortcut
        buttons); the keyboard screen passes False, as a real keyboard would."""
        with self.lock:
            for n in reversed(parse(spec)):
                if n in self.held:
                    if mask and n in ("alt", "win"):
                        # Alt (or Win) pressed and released on its own opens the menu bar (Start
                        # menu); a Ctrl tap in between cancels that (the usual "mask key" trick).
                        self._key("ctrl", False)
                        self._key("ctrl", True)
                    self._key(n, True)
                    self.held.discard(n)

    def release_all(self):
        for n in list(self.held):
            self.up(n)

    def text(self, s):
        """Type any text into the focused window, accents and other scripts included (handwriting).
        Windows: each character as a Unicode key event, so the keyboard layout doesn't matter.
        Linux: characters on a US keyboard as keys; anything else through the clipboard and Ctrl+V."""
        if self._unicode is not None:
            self._unicode(s)
        elif sys.platform == "win32":
            with self.lock:
                _send_unicode(s)
        elif self._linux:
            for chunk, plain in _split_ascii(s):
                if plain:
                    for ch in chunk:
                        self.combo(US_KEYS[ch])
                else:
                    _paste(chunk, self.combo)


# Characters a US layout types directly (Linux uinput sends key codes, not characters).
US_KEYS = {c: c for c in string.ascii_lowercase + string.digits + "`-=[]\\;',./"}
US_KEYS.update({c.upper(): "shift+" + c for c in string.ascii_lowercase})
US_KEYS.update(dict(zip('~!@#$%^&*()_+{}|:"<>?', ["shift+" + k for k in "`1234567890-=[]\\;',./"])))
US_KEYS.update({" ": "space", "\n": "enter", "\t": "tab"})


def _split_ascii(s):
    """Runs of text: (chunk, True) typed as keys, (chunk, False) pasted."""
    out = []
    for ch in s:
        plain = ch in US_KEYS
        if out and out[-1][1] == plain:
            out[-1][0] += ch
        else:
            out.append([ch, plain])
    return [(c, p) for c, p in out]


def _paste(text, combo):
    """Linux: put text on the clipboard (wl-copy on Wayland, xclip or xsel on X11) and press Ctrl+V."""
    import os
    import shutil
    import subprocess
    tools = ([["wl-copy"]] if os.environ.get("WAYLAND_DISPLAY") else []) + [["xclip", "-selection", "clipboard"], ["xsel", "-ib"]]
    for cmd in tools:
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text.encode("utf-8"), timeout=2, check=True)
            except Exception as ex:
                print("keys: clipboard:", repr(ex), flush=True)
                continue
            combo("ctrl+v")
            return True
    print("keys: no clipboard tool (wl-copy, xclip, xsel): can't type", repr(text), flush=True)
    return False


def _send_unicode(s):
    """Windows: SendInput with KEYEVENTF_UNICODE, one down/up pair per UTF-16 unit; Enter and Tab
    as their keys (edit boxes expect the key, not the character)."""
    import ctypes
    from ctypes import wintypes
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):  # the union's largest member sets INPUT's size
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    KEYEVENTF_UNICODE, INPUT_KEYBOARD = 0x4, 1
    events = []
    for ch in s:
        if ch in "\n\t":
            vk = VK["enter" if ch == "\n" else "tab"]
            events += [(vk, 0, 0), (vk, 0, KEYUP)]
            continue
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i:i + 2], "little")
            events += [(0, unit, KEYEVENTF_UNICODE), (0, unit, KEYEVENTF_UNICODE | KEYUP)]
    arr = (INPUT * len(events))()
    for i, (vk, scan, flags) in enumerate(events):
        arr[i].type = INPUT_KEYBOARD
        arr[i].u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


class Mouse:
    """Left-button drag in screen pixels, for the two-finger pan (Space + drag)."""

    MOVE, LDOWN, LUP, ABSOLUTE, VIRTUALDESK = 0x1, 0x2, 0x4, 0x8000, 0x4000

    def __init__(self, send=None, cursor=None, desk=None):
        self._send = send or self._mouse_event
        self._cursor = cursor or self._get_cursor
        self._desk = desk or self._virtual_desk
        self.start = None

    @staticmethod
    def _mouse_event(flags, x=0, y=0):
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.mouse_event(flags, x, y, 0, 0)

    @staticmethod
    def _get_cursor():
        if sys.platform != "win32":
            return 0, 0
        import ctypes
        from ctypes import wintypes as wt
        p = wt.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    @staticmethod
    def _virtual_desk():
        if sys.platform != "win32":
            return 0, 0, 1920, 1080
        import ctypes
        g = ctypes.windll.user32.GetSystemMetrics
        return g(76), g(77), g(78), g(79)  # SM_X/YVIRTUALSCREEN, SM_CX/CYVIRTUALSCREEN

    def _abs(self, x, y):
        # absolute moves (0..65535 across the virtual desktop) ignore pointer acceleration
        l, t, w, h = self._desk()
        return (int((x - l) * 65535 / max(1, w - 1)), int((y - t) * 65535 / max(1, h - 1)))

    def begin(self):
        self.start = self._cursor()
        self._send(self.LDOWN)

    def goto(self, x, y):
        """Put the cursor at screen pixel (x, y) without pressing anything."""
        ax, ay = self._abs(x, y)
        self._send(self.MOVE | self.ABSOLUTE | self.VIRTUALDESK, ax, ay)

    def begin_at(self, x, y):
        """Press the left button at (x, y); move() is then relative to that point."""
        self.goto(x, y)
        self.start = (x, y)
        self._send(self.LDOWN)

    def move(self, dx, dy):
        if self.start is None:
            return
        x, y = self._abs(self.start[0] + dx, self.start[1] + dy)
        self._send(self.MOVE | self.ABSOLUTE | self.VIRTUALDESK, x, y)

    def end(self):
        if self.start is not None:
            self._send(self.LUP)
            self.start = None


class LinuxMouse(Mouse):
    """The same drags through the virtual absolute mouse (linuxinput)."""

    def __init__(self):
        import linuxinput
        self.dev = linuxinput.devices()
        super().__init__(send=lambda *a: None, cursor=linuxinput.cursor_pos)

    def begin(self):
        self.start = self._cursor()
        self.dev.move(*self.start)
        self.dev.button(True)

    def goto(self, x, y):
        self.dev.move(x, y)

    def begin_at(self, x, y):
        self.dev.move(x, y)
        self.start = (x, y)
        self.dev.button(True)

    def move(self, dx, dy):
        if self.start is not None:
            self.dev.move(self.start[0] + dx, self.start[1] + dy)

    def end(self):
        if self.start is not None:
            self.dev.button(False)
            self.start = None


def make_mouse():
    return LinuxMouse() if sys.platform.startswith("linux") else Mouse()


def foreground_center():
    """Centre of the focused window in screen pixels: the pivot for the rotate drag (drawing
    apps rotate the view around the middle of their window)."""
    if sys.platform.startswith("linux"):
        import linuxinput
        c = linuxinput.active_window()[1]
        if c:
            return c
        l, t, r, b = linuxinput.layout_box()
        return (l + r) // 2, (t + b) // 2
    if sys.platform != "win32":
        return 960, 540
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.windll.user32
    r = wt.RECT()
    if not u.GetWindowRect(u.GetForegroundWindow(), ctypes.byref(r)):
        return 960, 540
    return (r.left + r.right) // 2, (r.top + r.bottom) // 2
