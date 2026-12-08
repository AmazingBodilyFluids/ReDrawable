"""
Headless engine behind the desktop app: finds the tablet, connects, streams the pen into
Windows, calibrates, runs the tablet screen, and keeps settings. The interface (app.py, a
pywebview window) only calls the public methods and reads `snapshot()`/`live()`.

Plug-and-play: while the app runs, a watcher checks for the tablet's USB network link once a
second. When it appears (and setup is done) the engine connects, turns on pen output and the
tablet screen as configured. When the cable is pulled the stream ends, and the tablet itself
gives the pen and the screen back to the notebook app a few seconds later (keepalive in
rmpp-pen and rmpp-companion), so nothing is left behind on either side.
"""
import base64
import collections
import dataclasses
import json
import math
import os
import re
import socket
import sys
import threading
import time

import rmtablet as rt
import devices
import keys
import penmask
import paths
import shapes
import handwriting
import touchpad

CAL_MODES = {
    "sheet9": {"label": "9 crosshairs on the calibration sheet", "numbers": [1, 2, 3, 4, 5, 6, 7, 8, 9], "inset": 0.1},
    "sheet4": {"label": "4 corner crosshairs on the sheet", "numbers": [1, 3, 9, 7], "inset": 0.1},
    "corners": {"label": "4 screen corners (no sheet)", "numbers": None, "inset": 0.0},
}
TARGET_NAMES = ["top-left", "top-middle", "top-right", "middle-left", "centre", "middle-right",
             "bottom-left", "bottom-middle", "bottom-right"]
CORNER_NAMES = ["top-left", "top-right", "bottom-right", "bottom-left"]
DEFAULTS = {
    "host": "10.11.99.1", "user": "root", "key": "",
    "model": "ferrari",     # the last reMarkable model seen (devices.py), so the pages fit it before it connects
    # Wi-Fi: SSH over Wi-Fi is switched on over the cable (rm-ssh-over-wlan); the tablet's Wi-Fi
    # address is refreshed on every cable connection, and its SSH host key is pinned then, so a
    # Wi-Fi login only goes to the tablet that was plugged in
    "wifi": False, "wifi_host": "", "host_key": "", "paired_at": "", "wifi_off_pending": False, "monitor": 0, "fit": "crop", "hybrid_fit": "letterbox", "edge_lift": True,
    "orientation": "as-calibrated", "area": [0.0, 0.0, 1.0, 1.0], "gamma": 1.0, "threshold": 0.0,
    "tilt": True, "feedback": "indirect", "companion_rot": "Match calibration",
    # plug-and-play
    "auto_connect": True, "auto_output": True, "trail_ms": 1500,
    "wifi_auto": False,            # Wi-Fi connects by itself when the tablet answers there (no Connect press)
    "cable_switch": False,         # plugging the cable in moves a Wi-Fi session to USB; unplugging moves to Wi-Fi
    "onboarded": False,
    # window: colour theme (web/themes.css), and whether closing the window keeps the app in the tray
    "theme": "intaglio", "close_to_tray": True,
    # hold-to-snap shapes
    "snap": True, "snap_hold_ms": 600, "snap_apps": ", ".join(shapes.DRAWING_APPS),
    # tablet-screen side panels with shortcut buttons: left | right | both | off; each folds on its own
    "panel": "left", "panel_open": True, "panel_open_right": True, "gestures": True,
    # Button: always | hover (a folded panel's fold button shows only while the pen hovers along that
    # edge; a pen tap on it opens the panel) | tap (panels shown, only fingers press them, the pen draws through)
    "panel_show": "always",        # the corner button of the shortcut panels: always | hover (while the pen hovers there)
    "panel_fingers": False,        # only fingers press the panel and its button; the pen draws through
    "mask_fingers": False, "trace_fingers": False,
    "mask_show": "always",  # the same for the mask strip's corner tab and the strip
    # touch contacts bigger than this are a palm; 0 = off. In Qt's units, about 0.75 x the panel's raw
    # TOUCH_MAJOR: measured fingertips 6-16 (raw 8-21), resting palm edge 19-49 (raw 25-63)
    "palm_size": 20,
    "touchpad_speed": 1.0,         # Hybrid's touchpad: cursor pixels per screen pixel of finger travel
    "input_mode": "tablet",        # the tablet's mode tab: tablet (pen tablet) | hybrid (keyboard + touchpad, pen everywhere)
    "kb_turn": False,              # the hybrid screen turned a quarter against the tablet screen (upright)
    # hybrid / touchpad, two fingers: swipe up scrolls up | down, or pan = they drag the canvas
    "pad_scroll": "up" if sys.platform.startswith("linux") else "down",
    "kb_highlight": False,
    "kb_ink": False,               # Hybrid: the tablet shows the pen's strokes (the toggle next to swipe typing)
    "swipe_type": True,            # hybrid keyboard: a finger sliding across the letters types a word
    "kb_top": {},                  # hybrid top row: F-keys replaced by shortcuts (clean_kb_top)
    "stickers": {},                # hybrid, landscape: side ("left"/"right") -> version of sticker-<side>.png
    "sticker_fx": {},              # side -> {"brightness", "contrast", "saturation", "scale": %} (100 = as picked / fits its space; scale is drawn by the tablet and may overlap the keys); the page applies them
    "pad_gestures": "mixed",       # touchpad gestures: mixed (3 fingers undo/redo, 4 Windows) | drawing | windows
    # handwriting (Hybrid): the pen on the touchpad writes text (pen | write); hw_write = the Write
    # toggle in the bottom row: the pen writes anywhere on the Hybrid screen
    "hw_enabled": False,           # handwriting (experimental, Ted 2026-12-07): off until switched on
    "hw_pad": "write", "hw_write": False,
    "hw_lang": "",                 # Windows handwriting engine by name; "" = Windows' default
    "hw_pause_ms": 800,            # the pen rests this long before the words are typed
    "hw_gestures": True,           # scratch out / lines / hook edit the text
    "hw_space": True,              # a space goes between words written one after another
    "swipe_words": [],             # swipe typing: words the user picked from the suggestions (learned)         # hybrid keys turn black while pressed (the toggle by the mode tab)
    "pressure_smooth": 0.0,  # 0 = off; up to 1 = strongest (rt.PressureSmoother)
    "panel_buttons": None,  # filled from DEFAULT_BUTTONS below; always the active profile's buttons
    "panel_buttons_right": None,  # the same for the right-hand panel (DEFAULT_BUTTONS_RIGHT)
    # named button sets, cycled with the arrows on the tablet panel: [{"name", "buttons"}]
    "panel_profiles": None, "panel_profile": 0, "presets_version": 0,
    # the tablet screen under the ink: paper pattern, a tracing image
    "paper": "plain", "paper_mm": 5.0,
    "trace_file": "", "trace_opacity": 0.5, "trace_scale": 1.0, "trace_x": 0.0, "trace_y": 0.0,
    "trace_adjust": False,
    # front light while the tablet screen runs, in percent; None leaves the tablet's own level.
    # The tablet's level comes back when the screen hands back to the notebooks (run.sh).
    "light_level": None,
    # pen mask (penmask.py, kept in its own file; "mask" is only the old hex form, carried over once):
    # black: the pen does nothing in Windows, grey: partly masked (mask_mode: "fade" scales the pressure
    # down, "gate" needs a firmer press). Made from an image and placed in the desktop app.
    "mask": "", "mask_on": False, "mask_mode": "fade",
    "mask_contrast": 1.0,   # applied over the stored mask: >1 pushes greys towards black / white
    "mask_strength": 1.0,   # how strongly grey holds the pen back, either mode: 0 = not at all, 2 = twice as much
    "mask_invert": False,   # black and white swapped, also over the stored mask (a toggle on the tablet too)
    # the mask library: [{"id", "name", "contrast", "mode", "invert"}], one file each (penmask-<id>.bin); the
    # active one is what the pen and the tablet use (mask_contrast / mask_mode / mask_invert mirror it),
    # and the tablet lists them in a strip on the side away from the shortcut panel
    "masks": None, "mask_active": "", "mask_panel": False,  # off until turned on (Ted, 0.12.0)
    # what the desktop preview draws of the pen besides its position: line width by pressure, tilt, hover path
    "view_pressure": True, "view_tilt": True, "view_hover": True,
    "mask_side": "right",      # which side of the tablet the strip is on, inside a panel on that side
    "mask_strip_open": False,  # the strip folds away to a corner tab; picking a mask folds it again
    # the tracing images: [{"id", "name", "file", "opacity", "scale", "x", "y"}]; the active one is what the
    # tablet shows (trace_file / trace_opacity / trace_scale / trace_x / trace_y mirror it). The tablet
    # picks between them in a panel of its own, like the masks'
    "traces": None, "trace_active": "", "trace_panel": False, "trace_side": "right",
    "trace_strip_open": False, "trace_show": "always",
    "swipe_step": 100,      # three-finger swipe: tablet pixels of drag per undo / redo step (~11 mm)
    "rotate_keys": "r",     # five-finger twist: key held while dragging in a circle (Photoshop R; Krita shift+space)
    "taps": None,           # tap gestures, filled from DEFAULT_TAPS below
}
PANEL_PX = 302  # panel width on the tablet, in panel pixels (about 34 mm)
# The Move's panels are half as wide, one button across, and scroll (devices.Model.panel_cols)
TAB_PX = 84     # one corner tab; a side's panels each have one, in a row from the corner (shortcuts, mask, image)
# Only one kind of panel is open at a time: opening one folds the others (both shortcut panels count as one kind)
OPEN_KEYS = ("panel_open", "panel_open_right", "mask_strip_open", "trace_strip_open")
SHOW_KEYS = {"keys": "panel_show", "mask": "mask_show", "trace": "trace_show"}
FINGER_KEYS = {"keys": "panel_fingers", "mask": "mask_fingers", "trace": "trace_fingers"}


def load_show(cfg):
    """Up to 0.15.0 "finger only" was a third value ("tap") of the show setting. It is its own
    switch now, so it can go together with Pen hover."""
    for kind, key in SHOW_KEYS.items():
        if cfg.get(key) == "tap":
            cfg[key], cfg[FINGER_KEYS[kind]] = "always", True
        elif cfg.get(key) not in ("always", "hover"):
            cfg[key] = "always"
TRACE_KEYS = {"trace_opacity": "opacity", "trace_scale": "scale", "trace_x": "x", "trace_y": "y"}  # cfg -> the active image's entry
PANEL_SLOTS = 16  # 8 rows of 2, as drawn on the tablet
# kinds: shortcut (tap the keys), hold (keys down while held / locked), pen, snap, clear, none
DEFAULT_BUTTONS = [
    {"t": "Undo", "kind": "shortcut", "keys": "ctrl+z"}, {"t": "Redo", "kind": "shortcut", "keys": "ctrl+shift+z"},
    {"t": "Size -", "kind": "shortcut", "keys": "["}, {"t": "Size +", "kind": "shortcut", "keys": "]"},
    {"t": "Brush", "kind": "shortcut", "keys": "b"}, {"t": "Eraser", "kind": "shortcut", "keys": "e"},
    {"t": "Hand", "kind": "hold", "keys": "space"}, {"t": "Pick", "kind": "hold", "keys": "alt"},
    {"t": "Ctrl", "kind": "hold", "keys": "ctrl"}, {"t": "Shift", "kind": "hold", "keys": "shift"},
    {"t": "Zoom -", "kind": "shortcut", "keys": "ctrl+-"}, {"t": "Zoom +", "kind": "shortcut", "keys": "ctrl+="},
    {"t": "Fit", "kind": "shortcut", "keys": "ctrl+0"}, {"t": "Shapes", "kind": "snap", "keys": ""},
    {"t": "Pen", "kind": "pen", "keys": ""}, {"t": "Save", "kind": "shortcut", "keys": "ctrl+s"},
]
# The first layout ended in "Clear" (tablet ink), pointless while trails clear themselves:
# a saved copy of that untouched layout moves to the new default.
OLD_DEFAULT_BUTTONS = DEFAULT_BUTTONS[:-1] + [{"t": "Clear", "kind": "clear", "keys": ""}]
DEFAULTS["panel_buttons"] = DEFAULT_BUTTONS
# the right-hand panel: selections, layers and the screen extras, so the two panels don't repeat
DEFAULT_BUTTONS_RIGHT = [
    {"t": "Move", "kind": "shortcut", "keys": "v"}, {"t": "Lasso", "kind": "shortcut", "keys": "l"},
    {"t": "Transform", "kind": "shortcut", "keys": "ctrl+t"}, {"t": "Deselect", "kind": "shortcut", "keys": "ctrl+d"},
    {"t": "Select all", "kind": "shortcut", "keys": "ctrl+a"}, {"t": "Invert sel", "kind": "shortcut", "keys": "ctrl+shift+i"},
    {"t": "New layer", "kind": "shortcut", "keys": "ctrl+shift+alt+n"}, {"t": "Merge down", "kind": "shortcut", "keys": "ctrl+e"},
    {"t": "Copy", "kind": "shortcut", "keys": "ctrl+c"}, {"t": "Paste", "kind": "shortcut", "keys": "ctrl+v"},
    {"t": "Swap col", "kind": "shortcut", "keys": "x"}, {"t": "Fill", "kind": "shortcut", "keys": "g"},
    {"t": "Rotate", "kind": "hold", "keys": "r"}, {"t": "Reset col", "kind": "shortcut", "keys": "d"},
    {"t": "Move image", "kind": "trace", "keys": ""}, {"t": "Light", "kind": "light", "keys": ""},
]
DEFAULTS["panel_buttons_right"] = DEFAULT_BUTTONS_RIGHT


def _b(t, keys="", kind="shortcut"):
    return {"t": t, "kind": kind, "keys": keys}


# Built-in Photoshop presets, one per kind of work, both panels each. Menu and tool keys were
# checked against Photoshop 2026 (27.10)'s own factory set, "Default Keyboard Shortcuts.kys"
# (Locales\en_US\Support Files\Shortcuts\Win). The type keys marked (text) only act while
# editing text and aren't in that file, so they're Photoshop's long-standing text keys, unchecked.
PRESETS = [
    {"name": "Photography",
     "buttons": [_b("Undo", "ctrl+z"), _b("Redo", "ctrl+shift+z"), _b("Size -", "["), _b("Size +", "]"),
                 _b("Brush", "b"), _b("Eraser", "e"), _b("Heal", "j"), _b("Clone", "s"),
                 _b("Dodge/Burn", "o"), _b("Crop", "c"), _b("Hand", "space", "hold"), _b("Sample", "alt", "hold"),
                 _b("Zoom -", "ctrl+-"), _b("Zoom +", "ctrl+="), _b("Fit", "ctrl+0"), _b("Pen", kind="pen")],
     "buttons_right": [_b("Levels", "ctrl+l"), _b("Curves", "ctrl+m"), _b("Hue/Sat", "ctrl+u"), _b("Colour bal", "ctrl+b"),
                       _b("B & W", "ctrl+shift+alt+b"), _b("Camera Raw", "ctrl+shift+a"), _b("Liquify", "ctrl+shift+x"), _b("Layer copy", "ctrl+j"),
                       _b("Quick sel", "w"), _b("Sel & mask", "ctrl+alt+r"), _b("Deselect", "ctrl+d"), _b("Invert sel", "ctrl+shift+i"),
                       _b("Transform", "ctrl+t"), _b("100%", "ctrl+1"), _b("Move image", kind="trace"), _b("Save", "ctrl+s")]},
    {"name": "Typography",
     "buttons": [_b("Undo", "ctrl+z"), _b("Redo", "ctrl+shift+z"), _b("Type", "t"), _b("Move", "v"),
                 _b("Bold", "ctrl+shift+b"), _b("Italic", "ctrl+shift+i"), _b("Text -", "ctrl+shift+,"), _b("Text +", "ctrl+shift+."),
                 _b("Track -", "alt+left"), _b("Track +", "alt+right"), _b("Align left", "ctrl+shift+l"), _b("Centre", "ctrl+shift+c"),
                 _b("Align right", "ctrl+shift+r"), _b("All caps", "ctrl+shift+k"), _b("Commit", "ctrl+enter"), _b("Pen", kind="pen")],
     "buttons_right": [_b("Hand", "space", "hold"), _b("Zoom -", "ctrl+-"), _b("Zoom +", "ctrl+="), _b("Fit", "ctrl+0"),
                       _b("Transform", "ctrl+t"), _b("Deselect", "ctrl+d"), _b("Layer copy", "ctrl+j"), _b("Group", "ctrl+g"),
                       _b("Clip mask", "ctrl+alt+g"), _b("Forward", "ctrl+]"), _b("Backward", "ctrl+["), _b("Rulers", "ctrl+r"),
                       _b("Grid", "ctrl+'"), _b("Extras", "ctrl+h"), _b("Export as", "ctrl+shift+alt+w"), _b("Save", "ctrl+s")]},
    {"name": "Design",
     "buttons": [_b("Undo", "ctrl+z"), _b("Redo", "ctrl+shift+z"), _b("Move", "v"), _b("Marquee", "m"),
                 _b("Pen tool", "p"), _b("Path sel", "a"), _b("Shape", "u"), _b("Type", "t"),
                 _b("Eyedropper", "i"), _b("Gradient", "g"), _b("Hand", "space", "hold"), _b("Transform", "ctrl+t"),
                 _b("Zoom -", "ctrl+-"), _b("Zoom +", "ctrl+="), _b("Fit", "ctrl+0"), _b("Pen", kind="pen")],
     "buttons_right": [_b("New layer", "ctrl+shift+n"), _b("Layer copy", "ctrl+j"), _b("Group", "ctrl+g"), _b("Ungroup", "ctrl+shift+g"),
                       _b("Merge", "ctrl+e"), _b("Clip mask", "ctrl+alt+g"), _b("Forward", "ctrl+]"), _b("Backward", "ctrl+["),
                       _b("Deselect", "ctrl+d"), _b("Invert sel", "ctrl+shift+i"), _b("Rulers", "ctrl+r"), _b("Grid", "ctrl+'"),
                       _b("Extras", "ctrl+h"), _b("Export as", "ctrl+shift+alt+w"), _b("Save", "ctrl+s"), _b("Shapes", kind="snap")]},
    {"name": "Art",
     "buttons": [_b("Undo", "ctrl+z"), _b("Redo", "ctrl+shift+z"), _b("Size -", "["), _b("Size +", "]"),
                 _b("Brush", "b"), _b("Eraser", "e"), _b("Hand", "space", "hold"), _b("Pick", "alt", "hold"),
                 _b("Ctrl", "ctrl", "hold"), _b("Shift", "shift", "hold"), _b("Zoom -", "ctrl+-"), _b("Zoom +", "ctrl+="),
                 _b("Fit", "ctrl+0"), _b("Shapes", kind="snap"), _b("Pen", kind="pen"), _b("Save", "ctrl+s")],
     "buttons_right": [_b("Lasso", "l"), _b("Move", "v"), _b("Transform", "ctrl+t"), _b("Deselect", "ctrl+d"),
                       _b("Swap col", "x"), _b("Reset col", "d"), _b("Fill tool", "g"), _b("New layer", "ctrl+shift+n"),
                       _b("Merge", "ctrl+e"), _b("Clip mask", "ctrl+alt+g"), _b("Liquify", "ctrl+shift+x"), _b("Hue/Sat", "ctrl+u"),
                       _b("Rotate", "r", "hold"), _b("Quick mask", "q"), _b("Move image", kind="trace"), _b("Light", kind="light")]},
]
PRESETS_VERSION = 1  # bump when PRESETS gains a preset that existing settings should get too

PANEL_SIDES = ("left", "right", "both", "off")
# Tap gestures on the drawing area: "fingers x taps" -> title and keys ("" = nothing).
# Ctrl+Shift+Alt+N is Photoshop's "new layer" without the dialog.
TAP_SLOTS = {"1x2": "One finger, double tap", "1x3": "One finger, triple tap", "2x1": "Two-finger tap",
             "2x2": "Two-finger double tap", "3x1": "Three-finger tap", "5x2": "Five-finger double tap"}
# 5x2 resets the canvas rotation: in Photoshop, Esc while the rotate tool is held (R); Krita uses 5
DEFAULT_TAPS = {"1x2": {"t": "", "keys": ""}, "1x3": {"t": "New layer", "keys": "ctrl+shift+alt+n"},
                "2x1": {"t": "", "keys": ""}, "2x2": {"t": "", "keys": ""}, "3x1": {"t": "", "keys": ""},
                "5x2": {"t": "Reset rotation", "keys": "r+esc"}}
DEFAULTS["taps"] = DEFAULT_TAPS

# Linux: Krita is the drawing app to expect, so the defaults and the built-in preset use Krita's own keys.
# Checked against Krita's source (github.com/KDE/krita, master, 2026-11-21): krita/krita.action and
# krita/kritamenu.action (menu actions), the tool factories' setShortcut() (B brush, T move, F fill,
# G gradient, P colour sampler, Ctrl+T transform, Ctrl+R rectangle select) and
# krita/data/input/kritadefault.profile (canvas input: Space+drag pan, Shift+Space+drag rotate,
# 5 reset rotation, 1 zoom 100 %, 2 fit to view, Ctrl+click samples the colour).
# Krita has no default key for the freehand lasso; Ctrl+0 is 100 %, not fit.
DEFAULT_PROFILE = "Photoshop"
if sys.platform.startswith("linux"):
    DEFAULT_PROFILE = "Krita"  # the default layout is the Krita preset, so the preset is not added twice
    KRITA_LEFT = [_b("Undo", "ctrl+z"), _b("Redo", "ctrl+shift+z"), _b("Size -", "["), _b("Size +", "]"),
                  _b("Brush", "b"), _b("Eraser", "e"), _b("Hand", "space", "hold"), _b("Pick", "ctrl", "hold"),
                  _b("Shift", "shift", "hold"), _b("Mirror", "m"), _b("Zoom -", "ctrl+-"), _b("Zoom +", "ctrl+="),
                  _b("Fit", "2"), _b("Shapes", kind="snap"), _b("Pen", kind="pen"), _b("Save", "ctrl+s")]
    KRITA_RIGHT = [_b("Move", "t"), _b("Transform", "ctrl+t"), _b("Rect sel", "ctrl+r"), _b("Deselect", "ctrl+shift+a"),
                   _b("Select all", "ctrl+a"), _b("Invert sel", "ctrl+shift+i"), _b("New layer", "insert"), _b("Duplicate", "ctrl+j"),
                   _b("Merge down", "ctrl+e"), _b("Group", "ctrl+g"), _b("Swap col", "x"), _b("Reset col", "d"),
                   _b("Fill", "f"), _b("Rotate", "shift+space", "hold"), _b("Move image", kind="trace"), _b("Light", kind="light")]
    DEFAULT_BUTTONS[:] = [dict(b) for b in KRITA_LEFT]
    DEFAULT_BUTTONS_RIGHT[:] = [dict(b) for b in KRITA_RIGHT]
    OLD_DEFAULT_BUTTONS = DEFAULT_BUTTONS[:-1] + [{"t": "Clear", "kind": "clear", "keys": ""}]
    PRESETS = [{"name": "Krita", "buttons": KRITA_LEFT, "buttons_right": KRITA_RIGHT}]
    DEFAULT_TAPS["1x3"]["keys"] = "insert"   # Krita: Insert = new paint layer
    DEFAULT_TAPS["5x2"]["keys"] = "5"        # Krita: 5 = reset canvas rotation
    DEFAULTS["rotate_keys"] = "shift+space"
MASK_KEYS = {"mask_contrast": "contrast", "mask_mode": "mode", "mask_invert": "invert", "mask_strength": "strength"}  # cfg -> the active mask's entry
BUTTON_KINDS = ("shortcut", "hold", "pen", "snap", "clear", "trace", "light", "mask", "none")
TITLE_MAX = 32  # a button or key title: the tablet sets it in up to three lines, smaller the longer it is
MASK_N = penmask.N
# fingers: "shortcuts" turns gestures into keys (pan = Space+drag ...); "windows" hands every
# contact to Windows as real touch, so apps do their own scrolling, zooming and inertia. These two
# are a profile's Finger mode. "touchpad" (cursor, tap to click, two-finger scroll: touchpad.py) is
# what touch_mode() gives in Hybrid only: it was a Finger mode too until Hybrid took its place
# (Ted, 2026-12-06), and a profile saved with it goes back to "shortcuts".
TOUCH_MODES = ("shortcuts", "windows")
NATIVE_TOUCH = ("windows", "touchpad")  # the tablet hands its fingers over and runs no gestures
PAPERS = ("plain", "lined", "squared", "dots", "cross", "blueprint", "isometric")
TRACE_MAX_BYTES = 30 * 1024 * 1024
FRONTLIGHT = "/sys/class/backlight/rm_frontlight"


MASK_MODES = ("fade", "gate")



def clean_profiles(profiles, current=None):
    """Validated profile list: at least one, each with a name and a full button layout."""
    out = []
    for i, p in enumerate(list(profiles or [])[:50]):
        p = p if isinstance(p, dict) else {}
        name = " ".join(str(p.get("name") or "").split())[:24] or f"Profile {i + 1}"
        touch = p.get("touch") if p.get("touch") in TOUCH_MODES else "shortcuts"
        out.append({"name": name, "buttons": clean_buttons(p.get("buttons")),
                    "buttons_right": clean_buttons(p.get("buttons_right") or DEFAULT_BUTTONS_RIGHT), "touch": touch})
    if out:
        return out
    if current:  # settings from before profiles: that layout comes first
        out.append({"name": DEFAULT_PROFILE, "buttons": clean_buttons(current),
                    "buttons_right": clean_buttons(DEFAULT_BUTTONS_RIGHT), "touch": "shortcuts"})
    return out + preset_profiles(p["name"] for p in out)


def preset_profiles(skip=()):
    """The built-in presets as profiles, leaving out any whose name is already taken."""
    taken = {n.lower() for n in skip}
    return [{"name": p["name"], "buttons": clean_buttons(p["buttons"]), "buttons_right": clean_buttons(p["buttons_right"]),
             "touch": "shortcuts"} for p in PRESETS if p["name"].lower() not in taken]


def load_profiles(cfg):
    """Settings from before profiles had one layout: it becomes the first profile."""
    try:   # the Touchpad finger mode is gone: choosing it had switched the finger gestures off
        was_pad = cfg["panel_profiles"][int(cfg.get("panel_profile") or 0)].get("touch") == "touchpad"
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        was_pad = False
    cfg["panel_profiles"] = clean_profiles(cfg.get("panel_profiles"), cfg.get("panel_buttons"))
    if was_pad:
        cfg["gestures"] = True
    if int(cfg.get("presets_version") or 0) < PRESETS_VERSION:  # existing profiles stay; new presets join after them
        cfg["panel_profiles"] += preset_profiles(p["name"] for p in cfg["panel_profiles"])
        cfg["presets_version"] = PRESETS_VERSION
    cfg["panel_profile"] = max(0, min(int(cfg.get("panel_profile") or 0), len(cfg["panel_profiles"]) - 1))
    cfg["panel_buttons"] = cfg["panel_profiles"][cfg["panel_profile"]]["buttons"]
    cfg["panel_buttons_right"] = cfg["panel_profiles"][cfg["panel_profile"]]["buttons_right"]


def clean_buttons(btns):
    """Validated copy of a panel layout: exactly PANEL_SLOTS buttons, known kinds, real keys."""
    out = []
    for b in list(btns or [])[:PANEL_SLOTS]:
        b = b if isinstance(b, dict) else {}
        kind = b.get("kind") if b.get("kind") in BUTTON_KINDS else "none"
        k = str(b.get("keys") or "").lower().replace(" ", "")
        if kind in ("shortcut", "hold"):
            try:
                k = "+".join(keys.parse(k))
            except ValueError:
                kind, k = "none", ""
        else:
            k = ""
        out.append({"t": str(b.get("t") or "")[:TITLE_MAX], "kind": kind, "keys": k})
    while len(out) < PANEL_SLOTS:
        out.append({"t": "", "kind": "none", "keys": ""})
    return out


# Photoshop's keys, the Windows defaults, for the settings that are not part of a profile
PHOTOSHOP_GLOBAL = {"rotate_keys": "r", "1x3": "ctrl+shift+alt+n", "5x2": "r+esc"}


def linux_keys(cfg):
    """Settings carried over from Windows (or a Paper Tablet test build) keep Photoshop's rotate key
    and tap keys, which are global, not per profile. On Linux they become Krita's once; anything
    the user changed stays."""
    if not sys.platform.startswith("linux") or cfg.get("linux_keys"):
        return
    cfg["linux_keys"] = 1
    if cfg.get("rotate_keys") in ("", None, PHOTOSHOP_GLOBAL["rotate_keys"]):
        cfg["rotate_keys"] = DEFAULTS["rotate_keys"]
    if isinstance(cfg.get("taps"), dict):
        taps = {k: dict(v) if isinstance(v, dict) else v for k, v in cfg["taps"].items()}
        for slot in ("1x3", "5x2"):
            t = taps.get(slot)
            if isinstance(t, dict) and str(t.get("keys") or "").lower().replace(" ", "") == PHOTOSHOP_GLOBAL[slot]:
                t["keys"] = DEFAULT_TAPS[slot]["keys"]
        cfg["taps"] = taps


def clean_taps(taps):
    """Validated copy of the tap gestures: every slot, real keys or none."""
    taps = taps if isinstance(taps, dict) else {}
    out = {}
    for slot in TAP_SLOTS:
        t = taps.get(slot) if isinstance(taps.get(slot), dict) else DEFAULT_TAPS.get(slot, {})  # new slots: default
        k = str(t.get("keys") or "").lower().replace(" ", "")
        try:
            k = "+".join(keys.parse(k)) if k else ""
        except ValueError:
            k = ""
        out[slot] = {"t": str(t.get("t") or "")[:TITLE_MAX] if k else "", "keys": k}
    return out


INPUT_MODES = ("tablet", "hybrid")
KB_TOP_SLOTS = tuple(f"f{n}" for n in range(1, 13))   # the hybrid top row's F-keys, each replaceable by a shortcut


def clean_kb_top(top):
    """Validated copy of the hybrid top row's custom keys: {"f1": {"t": title, "keys": spec}, ...};
    a slot without keys is the plain F-key."""
    top = top if isinstance(top, dict) else {}
    out = {}
    for slot in KB_TOP_SLOTS:
        t = top.get(slot) if isinstance(top.get(slot), dict) else {}
        k = str(t.get("keys") or "").lower().replace(" ", "")
        try:
            k = "+".join(keys.parse(k)) if k else ""
        except ValueError:
            k = ""
        if k:
            out[slot] = {"t": str(t.get("t") or "")[:20], "keys": k}
    return out


def kb_top_labels(top):
    """The 12 labels the tablet shows ("" = the F-key's own)."""
    top = clean_kb_top(top)
    return [(top[s]["t"] or keys.label(top[s]["keys"])) if s in top else "" for s in KB_TOP_SLOTS]
# Hybrid (companion_qml.cpp, kb*): a row of the panel's buttons, a keyboard and a touchpad for the
# fingers; the pen is a pen all over the screen. The mode tab sits in the bottom-right corner.

ROTATIONS = {"Match calibration": None, "Portrait": 0, "Landscape, left side up": 3,
             "Landscape, right side up": 1, "Upside down": 2}
# How the tablet lies on the desk, seen from the user (portrait: power button top-left, cable
# bottom-left). rot = quarter turns of the tablet-screen content; orientation = cursor mapping
# used until a calibration captures it exactly.
POSITIONS = {
    "landscape-left-up": {"rot": 3, "orientation": "landscape-cw", "name": "Landscape, left side up"},
    "landscape-right-up": {"rot": 1, "orientation": "landscape-ccw", "name": "Landscape, right side up"},
    "portrait": {"rot": 0, "orientation": "portrait", "name": "Portrait"},
    "portrait-flipped": {"rot": 2, "orientation": "portrait-flipped", "name": "Upside down"},
}
APP_KEY = paths.app_key()


def use_profile_config():
    """Keep settings and calibration in the user profile (%APPDATA%\\ReDrawable), not next to
    the code, so a new copy of the app keeps them; in a portable copy, in its own data folder
    (see paths.py). On first run an older rmtablet.json next to this file is carried over."""
    target = os.path.join(paths.data_dir(), "rmtablet.json")
    if not os.path.exists(target) and not paths.portable():
        candidates = [os.path.join(rt.HERE, "rmtablet.json")]
        found = [c for c in candidates if os.path.isfile(c)]
        if found:
            import shutil
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(max(found, key=os.path.getmtime), target)
            print(f"settings carried over from {max(found, key=os.path.getmtime)}", flush=True)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    rt.CONFIG_PATH = target
    return target


class RateMeter:
    """Pen report rate: how often the tablet's digitizer reports (kernel timestamps) and how
    often reports reach this PC, over the last stretch the pen was in range. Gaps over 50 ms
    (pen lifted out of range, pauses) don't count."""

    GAP = 0.05

    def __init__(self, keep=400):
        self.samples = collections.deque(maxlen=keep)  # (tablet time, arrival time)
        self.last = None  # last result with enough samples, kept after the pen leaves
        self.reads = collections.deque(maxlen=keep)  # (reports in contact in one network read, arrival time)

    def read(self, n, t_arrival):
        """One network read that carried n reports with the pen down. Reports bunched into few
        reads reach the app in bursts, which some apps draw as pressure steps on fast strokes."""
        self.reads.append((n, t_arrival))

    def add(self, t_tablet, t_arrival):
        self.samples.append((t_tablet, t_arrival))
        if len(self.samples) % 50 == 0:
            r = self.compute()
            if r:
                self.last = r

    @staticmethod
    def _hz(times, gap):
        dts = [b - a for a, b in zip(times, times[1:]) if 0 < b - a < gap]
        if len(dts) < 20:
            return None
        dts.sort()
        return 1 / dts[len(dts) // 2]  # median: robust to the odd late or bunched report

    def compute(self):
        tab = [a for a, _ in self.samples]
        pc = [b for _, b in self.samples]
        th = self._hz(tab, self.GAP)
        if th is None:
            return None
        # arrivals bunch up in network reads, so for the PC count reports per second of wall
        # clock over each unbroken stretch (split where the tablet's own clock shows a gap)
        n, span, start = 0, 0.0, 0
        for i in range(1, len(tab) + 1):
            if i == len(tab) or not 0 <= tab[i] - tab[i - 1] < self.GAP:
                if i - start > 1:
                    n += i - start - 1
                    span += pc[i - 1] - pc[start]
                start = i
        ph = n / span if span > 0.2 else None
        out = {"tablet": round(th), "pc": round(ph) if ph else None, "n": len(tab)}
        out.update(self.burst())
        return out

    def burst(self):
        """Reports per read (median, most) and the longest wait between reads while drawing
        (95th percentile, ms; waits over GAP are lifts or pauses, not counted)."""
        rd = list(self.reads)
        if len(rd) < 20:
            return {}
        per = sorted(n for n, _ in rd)
        waits = sorted(b - a for (_, a), (_, b) in zip(rd, rd[1:]) if 0 <= b - a < self.GAP)
        return {"per_read": per[len(per) // 2], "per_read_max": per[-1],
                "wait_ms": round(1000 * waits[int(len(waits) * 0.95)], 1) if waits else None}


class NullPen:
    def send(self, f):
        pass

    def close(self):
        pass


def usb_link(host):
    """True when this PC has a route to the tablet on its own subnet, i.e. the tablet's USB
    network adapter is up. Asks the routing table only (a UDP connect sends nothing), so it
    is cheap enough to run every second without touching the tablet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect((host, 9))
            mine = u.getsockname()[0]
        return mine.rsplit(".", 1)[0] == host.rsplit(".", 1)[0] and mine != host
    except OSError:
        return False


def local_address(host):
    """This PC's own address on the route to host (routing table only, nothing is sent), or ""."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect((host, 9))
            return u.getsockname()[0]
    except OSError:
        return ""


def _windows_adapter_bus(local_ip):
    """The bus of the Windows network adapter that owns local_ip, from its PnP device id
    ("USB\\VID_..." gives "USB"; "PCI", "ROOT" or "SWD" for built-in and virtual ones), or ""
    when it can't be told."""
    import subprocess
    if not re.fullmatch(r"[0-9.]+", local_ip):
        return ""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                              f"(Get-NetIPAddress -IPAddress {local_ip} -ErrorAction Stop | Get-NetAdapter).PnPDeviceID"],
                             capture_output=True, text=True, timeout=8,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except Exception:
        return ""
    last = out.splitlines()[-1].strip() if out else ""
    return last.split("\\")[0].upper() if "\\" in last else ""


def _linux_adapter_bus(local_ip):
    """The same on Linux, from sysfs: "USB", "PCI", ... or ""."""
    import fcntl
    import struct
    try:
        for _, name in socket.if_nameindex():
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
                try:
                    raw = fcntl.ioctl(u.fileno(), 0x8915, struct.pack("256s", name[:15].encode()))  # SIOCGIFADDR
                except OSError:
                    continue
            if socket.inet_ntoa(raw[20:24]) == local_ip:
                link = os.path.join("/sys/class/net", name, "device", "subsystem")
                return os.path.basename(os.path.realpath(link)).upper() if os.path.exists(link) else "VIRTUAL"
    except Exception:
        pass
    return ""


_adapter_cache = {}


def usb_adapter(host, bus_of=None):
    """Is the network adapter that reaches host a USB one, as the tablet's cable is? True, False,
    or None when this system can't tell. A second check beside the pinned SSH key, for the two
    moments when there is no pin to go by: the first pairing and sending the tablet's password.
    Without it, a VPN or Wi-Fi network that happens to use 10.11.99.x would count as the cable."""
    mine = local_address(host)
    if not mine:
        return False
    if bus_of is None:
        bus_of = (_windows_adapter_bus if sys.platform == "win32" else
                  _linux_adapter_bus if sys.platform.startswith("linux") else lambda ip: "")
        hit = _adapter_cache.get(mine)
        if hit and time.time() - hit[0] < 30:
            return hit[1]
    bus = bus_of(mine)
    ok = None if not bus else bus == "USB"
    _adapter_cache[mine] = (time.time(), ok)
    return ok


def key_fingerprint(host_key):
    """"SHA256:..." for a "type base64" host key, as ssh-keygen -l prints it."""
    import hashlib
    try:
        blob = base64.b64decode(host_key.split()[1])
    except Exception:
        return ""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


class UnknownTablet(Exception):
    """Something answered at the tablet's address with an SSH key this app has not paired with."""

    def __init__(self, key, known):
        super().__init__("unknown tablet")
        self.key, self.known = key, known


def port_open(host, port, timeout=0.6):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def lan_candidates(near, own_ip=None):
    """Addresses on this PC's own home network (the /24 it uses to reach `near`) where the tablet
    may have moved to. Private ranges only, never the USB link, so a scan stays on the local
    network."""
    import ipaddress
    try:
        if own_ip is None:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
                u.connect((near, 9))  # routing table only, nothing is sent
                own_ip = u.getsockname()[0]
        me = ipaddress.ip_address(own_ip)
    except (OSError, ValueError):
        return []
    if not me.is_private or me.is_loopback or own_ip.startswith("10.11.99."):
        return []
    net = ipaddress.ip_network(own_ip + "/24", strict=False)
    return [str(a) for a in net.hosts() if str(a) not in (own_ip, near)]


def ssh_host_key(host, timeout=2.0):
    """The SSH host key at host:22 ("type base64"), without logging in, or None."""
    import paramiko
    try:
        sock = socket.create_connection((host, 22), timeout=timeout)
    except OSError:
        return None
    t = paramiko.Transport(sock)
    try:
        t.banner_timeout = t.handshake_timeout = timeout
        t.start_client(timeout=timeout)
        k = t.get_remote_server_key()
        return f"{k.get_name()} {k.get_base64()}"
    except Exception:
        return None
    finally:
        t.close()


def find_tablet(host_key, near, open_port=port_open, key_at=ssh_host_key, candidates=None):
    """Look over the home network for the tablet whose SSH key was pinned on the cable, for when
    the router gave it a new address. Only an exact key match counts, so another machine can't
    pose as the tablet. Returns its address or ""."""
    from concurrent.futures import ThreadPoolExecutor
    want = " ".join(host_key.split()[:2])
    cands = lan_candidates(near) if candidates is None else candidates
    if not want or not cands:
        return ""
    with ThreadPoolExecutor(64) as pool:
        up = [ip for ip, ok in zip(cands, pool.map(lambda ip: open_port(ip, 22, 0.4), cands)) if ok]
    for ip in up:
        if key_at(ip) == want:
            return ip
    return ""


def ensure_app_key():
    """Create the app's own SSH key once (Ed25519, OpenSSH format, no passphrase, readable only
    by this Windows user's profile). Returns the public key line."""
    pub_path = APP_KEY + ".pub"
    if not os.path.exists(APP_KEY):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        key = Ed25519PrivateKey.generate()
        os.makedirs(os.path.dirname(APP_KEY), exist_ok=True)
        priv = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                 serialization.NoEncryption())
        pub = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        fd = os.open(APP_KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(priv)
        with open(pub_path, "wb") as f:
            f.write(pub + b" rmtablet-app\n")
    with open(pub_path) as f:
        return f.read().strip()


# Actions that type what the tablet says (the Hybrid keyboard and swipe typing) or hold a mouse
# button (the areas under its touchpad). Panel buttons and gestures are different: they only ever
# press what the PC's own settings assign to them.
KEYBOARD_ACTIONS = ("key", "keytap", "swipe", "swipepick", "padbtn")


class Companion:
    """The tablet screen (tablet/companion). While it runs, xochitl is stopped and the tablet
    shows targets, status and pen trails; closing it, or losing the PC, gives the screen back."""

    FILES = ("rmpp-companion", "run.sh")
    REMOTE = "/tmp/rmpp-companion"

    def __init__(self, engine):
        self.engine = engine
        self.chan = None
        self.tab = None
        self.trace_sent = {}    # (path, mtime, size) -> the image's path on the tablet
        self.tthumb_sent = {}   # tracing image id -> (version, path) of its thumbnail
        self.mask_sent = {}     # mask id -> (version, path) of its image on the tablet
        self.thumb_sent = {}    # mask id -> (version, path) of its thumbnail
        self.sticker_sent = {}  # side -> (version, path) of its sticker on the tablet
        self.log = collections.deque(maxlen=300)
        self.started_at = 0
        self.refused = False    # run.sh found the last session still holding the screen
        self.moving = threading.Event()   # the tablet confirmed "handover"

    def trace_remote(self, path, tid="x"):
        """Copy the tracing image to the tablet (once per file version); its path there, or ""."""
        if not path or not self.tab:
            return ""
        try:
            st = os.stat(path)
        except OSError:
            return ""
        if st.st_size > TRACE_MAX_BYTES:
            return ""
        key = (path, st.st_mtime, st.st_size)
        ext = os.path.splitext(path)[1].lower()[:5] or ".img"
        tid = re.sub(r"[^A-Za-z0-9]", "", str(tid)) or "x"
        remote = f"{self.REMOTE}/trace-{tid}-{int(st.st_mtime)}{ext}"
        if self.trace_sent.get(key) != remote:
            with open(path, "rb") as f:  # a new name per version: the tablet loads a new file, not a cached one
                self.tab.run(f"rm -f {self.REMOTE}/trace-{tid}-*; cat > {remote}", f.read())
            self.trace_sent[key] = remote
        return remote

    def light(self, pct=None):
        """Set the front light to pct percent (None: leave it) and return the level it is at now,
        in percent, or None if it can't be read. run.sh saved the notebook level at the start and
        puts it back itself however the session ends."""
        if not self.tab:
            return None
        cmd = ""
        if pct is not None:
            pct = max(0, min(100, int(pct)))
            cmd = (f"m=$(cat {FRONTLIGHT}/max_brightness) && "
                   f"echo $(( (m * {pct} + 50) / 100 )) > {FRONTLIGHT}/brightness; "
                   # bl_power 0 = lit, 4 = powered down; brightness does nothing while powered down
                   f"echo {0 if pct > 0 else 4} > {FRONTLIGHT}/bl_power; ")
        try:
            _, out, _ = self.tab.run(cmd + f"cat {FRONTLIGHT}/brightness {FRONTLIGHT}/max_brightness "
                                     f"{FRONTLIGHT}/bl_power")
            v = [int(x) for x in out.split()[:3]]
            now, top = v[0], v[1]
            if len(v) > 2 and v[2] != 0:
                return 0  # powered down: dark whatever brightness says
            return round(100 * now / top) if top > 0 else None
        except Exception:
            return None

    @property
    def running(self):
        return self.chan is not None and not self.chan.exit_status_ready()

    def start(self, tab):
        if self.running or time.time() - self.started_at < 4:
            return  # one hand-over at a time: overlapping sessions fight over the panel
        self.started_at = time.time()
        self.refused = False
        self.tab, self.trace_sent, self.mask_sent, self.thumb_sent, self.tthumb_sent = tab, {}, {}, {}, {}
        self.sticker_sent = {}
        src = os.path.join(rt.HERE, "..", "tablet", "companion")
        tab.run(f"mkdir -p {self.REMOTE}")
        for name in self.FILES:  # the app built for this model, under the one name run.sh starts
            local = self.engine.model.companion if name == "rmpp-companion" else name
            # Written beside the old file and swapped in: a session that joins a running screen
            # must not write into the program and script that screen is running from.
            with open(os.path.join(src, local), "rb") as f:
                tab.run(f"cat > {self.REMOTE}/{name}.new && chmod 755 {self.REMOTE}/{name}.new && "
                        f"mv -f {self.REMOTE}/{name}.new {self.REMOTE}/{name}", f.read())
        chan = tab.client.get_transport().open_session()
        # Patient (Wi-Fi): run.sh feeds the app its pings on the tablet and keeps the tablet
        # and its Wi-Fi awake, so a stalled link never times the screen out.
        chan.exec_command(f"{'PATIENT=1 ' if tab.patient else ''}sh {self.REMOTE}/run.sh 2>&1")
        self.chan = chan
        threading.Thread(target=self._read, args=(chan,), daemon=True).start()
        if not tab.patient:
            threading.Thread(target=self._keepalive, args=(chan,), daemon=True).start()
        else:
            threading.Thread(target=self._heartbeat, args=(chan,), daemon=True).start()

    def _read(self, chan):
        buf = b""
        for chunk in iter(lambda: chan.recv(4096), b""):
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._guarded(line.decode(errors="replace"))
            if len(buf) > 65536:  # no line is this long: drop it instead of growing without end
                buf = b""
        self._guarded("companion: closed")
        self.engine.changed()

    def _guarded(self, line):
        """One line from the tablet. Whatever it holds, the reader carries on: a line that makes
        the handler fail used to end this thread, and with it every button and gesture."""
        try:
            self._line(line)
        except Exception as ex:
            self.bad_lines = getattr(self, "bad_lines", 0) + 1
            if self.bad_lines <= 20:
                note = f"ignored a line from the tablet ({ex.__class__.__name__}: {ex}): {line[:120]!r}"
                self.log.append(note)
                print("tablet screen:", note, flush=True)

    def _line(self, line):
        if line.startswith("ACT:"):
            self.engine.tablet_action(line[4:].strip())
            return
        if "has fallen behind" in line:  # the e-paper driver's own warning, many per second while drawing
            now = time.time()
            self.behind_n = getattr(self, "behind_n", 0) + 1
            if now - getattr(self, "behind_at", 0) < 60:
                return
            if self.behind_n > 1:
                line += f"  ({self.behind_n - 1} more like this in the last minute)"
            self.behind_at, self.behind_n = now, 0
        self.log.append(line)
        print("tablet screen:", line, flush=True)
        if "not starting another" in line:
            self.refused = True
        if "moving to the other link" in line:
            self.moving.set()
        joined = "attached to the running screen" in line   # the session moved; the screen never closed
        if "first frame drawn" in line or joined:
            self.engine.refresh_mapper()  # the side panel now takes part of the tablet
            self.engine.sync_companion()
            self.send("say " + self.engine.link_words())  # cable or Wi-Fi: the tablet says which
            if self.engine.model.frontlight and not joined:
                threading.Thread(target=self.engine.apply_light, daemon=True).start()
            self.engine.changed()
        if line == "companion: closed":
            self.engine.mouse.end()
            self.engine.keys.release_all()
            self.engine.refresh_mapper()

    def _keepalive(self, chan):
        # The app gives the screen back to xochitl if these stop (cable pulled, PC asleep).
        while not chan.closed and not chan.exit_status_ready():
            try:
                chan.sendall(b"ping\n")
            except Exception:
                return
            time.sleep(1)

    HEARTBEAT = 20  # seconds

    def _heartbeat(self, chan, wait=time.sleep):
        # Wi-Fi: no silence ends the session, but the tablet should know whether this PC is still
        # there. After a minute without "alive" a new session may replace this one (run.sh);
        # after ten the tablet rests (light off, Wi-Fi power saving on) until it hears us again.
        while not chan.closed and not chan.exit_status_ready():
            try:
                chan.sendall(b"alive\n")
            except Exception:
                return
            wait(self.HEARTBEAT)

    def send(self, line):
        if self.running:
            try:
                self.chan.sendall((line + "\n").encode())
            except Exception:
                pass

    def handover(self):
        """The session is about to move to the other link (the cable went in during a Wi-Fi
        session). The screen is told to stay up without us, and this side lets go of it; the next
        session joins it (run.sh), so the notebook app never comes back in between."""
        if self.chan is not None:
            self.moving.clear()
            self.send("handover")
            self.moving.wait(1.5)   # its answer: the word arrived before this link is closed
            try:
                self.chan.shutdown_write()
            except Exception:
                pass
            self.chan = None
        self.started_at = time.time() - 3   # nothing is handed back, so the next start need not wait

    def stop(self):
        if self.chan is not None:
            self.send("quit")
            try:
                self.chan.shutdown_write()  # EOF also makes it exit
            except Exception:
                pass
            self.chan = None
            self.started_at = time.time()


class Worker(threading.Thread):
    """Owns one SSH session: pen stream, Windows pen, calibration taps."""

    def __init__(self, engine):
        super().__init__(daemon=True)
        self.e = engine
        self.latest = None
        self.trail = collections.deque(maxlen=3000)  # (number, report) for the page's ink trail
        self.n = 0
        self.stop_flag = threading.Event()
        self.translator = None
        self.snapper = None
        self.smoother = rt.PressureSmoother()
        self.chan = None
        self.tab = None
        self.connected = False

    def run(self):
        e = self.e
        pen_out = None
        try:
            e.set_status("connecting", "Connecting to the tablet…")
            self.tab, info = e.open_tablet()
            pen = rt.pick_pen(info, None)
            e.on_connected(info, pen)
            self.connected = True
            self.translator = rt.PenTranslator(e.mapper, e.cfg["tilt"] and "TILT_X" in pen["abs"],
                                               has_touch_key="TOUCH" in pen["keys"])
            self.snapper = shapes.Snapper(e.mapper, send=lambda f: None, hold_ms=e.cfg["snap_hold_ms"],
                                          allowed=e.snap_allowed, on_snap=e.on_snap,
                                          undo=lambda: e.keys.combo(keys.SHORTCUTS["undo"]))
            parser = rt.EvdevParser(rt.event_format(info), pen)
            was_down = False
            grabbed = None
            host = self.tab.host
            usb = host.startswith("10.11.99.")
            checked = time.time()
            while not self.stop_flag.is_set():
                if time.time() - checked > 1.0:
                    # A pulled cable never closes the TCP stream on this side; notice it from
                    # the network adapter going away instead of waiting for SSH timeouts.
                    checked = time.time()
                    if usb and not usb_link(host):
                        print("link: USB adapter gone", flush=True)
                        break
                    if not self.tab.client.get_transport().is_active():
                        print("link: SSH transport closed", flush=True)
                        break
                    # Over Wi-Fi no stretch of silence ends the session (see Tablet.patient): the
                    # tablet's power saving stalls the link for seconds at a time, and a 4 s
                    # deadline here dropped sessions every few minutes. Disconnect ends it, or the
                    # tablet's power button.
                want = e.want_grab()
                if want != grabbed:  # (re)open the stream with or without the exclusive grab
                    if self.chan:
                        self.chan.close()
                    self.chan = self.tab.stream(pen["path"], grab=want)
                    self.chan.settimeout(0.05)  # wake often enough to notice the pen resting
                    parser = rt.EvdevParser(rt.event_format(info), pen)
                    grabbed = want
                try:
                    chunk = self.chan.recv(65536)
                except socket.timeout:
                    chunk = None
                if chunk == b"":
                    if not self.stop_flag.is_set():  # not our own Disconnect closing it
                        err = b""
                        while self.chan.recv_stderr_ready():
                            err += self.chan.recv_stderr(4096)
                        print("link: pen stream ended", err.decode(errors="replace").strip(), flush=True)
                    break
                if e.output_on and pen_out is None:
                    pen_out = e.make_pen()
                    self.snapper.send = pen_out.send
                if not e.output_on and pen_out is not None:
                    self.release(pen_out)
                    pen_out = None
                snap = bool(e.cfg.get("snap")) and pen_out is not None and e.cal is None
                e.hw_tick()
                if not chunk:
                    if snap:
                        self.snapper.hold_ms = int(e.cfg.get("snap_hold_ms") or 600)
                        self.snapper.tick()
                    continue
                now = time.monotonic()
                self.smoother.strength = float(e.cfg.get("pressure_smooth") or 0)
                in_contact = 0
                for s in parser.feed(chunk):
                    if s.in_range and (s.touch or s.pressure > 0):
                        in_contact += 1
                    self.latest = s
                    self.n += 1
                    self.trail.append((self.n, s))
                    if s.in_range and s.t:
                        e.rate.add(s.t, now)
                    down = s.in_range and (s.touch or s.pressure > 0)
                    if e.cal is not None:
                        if down and not was_down:
                            e.on_tap((s.x, s.y))
                    elif pen_out is not None:
                        if e.hw_route(s):  # handwriting: these strokes become text, not pen input
                            s = rt.PenState()
                        level = e.mask_level(s)
                        if e.over_panel(s) or level >= penmask.FULL:
                            s = rt.PenState()  # over the tablet's buttons or masked: out of range for Windows
                        elif level:
                            s = e.mask_pressure(s, level)
                        frames = self.translator.step(s)
                        if snap:
                            frames = self.snapper.feed(s, frames)
                        elif self.snapper.pts or self.snapper.snapped:
                            self.snapper.reset()
                        for frame in self.smoother.feed(frames):
                            pen_out.send(frame)
                    was_down = down
                if in_contact:
                    e.rate.read(in_contact, now)
                if snap:
                    self.snapper.tick()
        except UnknownTablet as ex:
            # Not the paired tablet: no login was tried. The page asks (pair_answer); until then
            # the watcher leaves the cable alone.
            e.retry_at = time.time() + 3600
            e.pair = {"key": ex.key, "fp": key_fingerprint(ex.key), "host": e.cfg["host"], "known": ex.known}
            e.set_status("ask", e.explain(ex))
        except Exception as ex:  # auth, network, helper problems
            # back off before the watcher tries again; a refused key won't fix itself
            e.retry_at = time.time() + (120 if isinstance(ex, PermissionError) else 5)
            e.set_status("error", e.explain(ex))
        finally:
            if pen_out is not None:
                try:
                    self.release(pen_out)
                except Exception:
                    pass
            self.close_tablet()
            self.connected = False
            e.on_disconnected(self)

    def release(self, pen_out):
        if self.translator:
            for frame in self.translator.leave():
                pen_out.send(frame)
        pen_out.close()

    def close_tablet(self):
        try:
            if self.chan:
                self.chan.close()
            if self.tab:
                self.tab.close()
        except Exception:
            pass
        self.chan = self.tab = None

    def shutdown(self):
        self.stop_flag.set()
        self.close_tablet()  # unblocks recv


class Engine:
    scribe = None        # handwriting (class defaults: tests build engines without __init__)
    _hw_pass = False     # a pen stroke that began outside the writing area (stays the PC's pen until lift)
    recognizer = None
    hw_why = "starting"
    hw_langs = ()

    def __init__(self, on_change=None):
        self.lock = threading.RLock()
        self.on_change = on_change or (lambda: None)
        self.monitors = rt.monitors()  # sets DPI awareness on Windows before any window opens
        saved = rt.load_config()
        # A settings file that can't be read is never taken for an empty one (it used to be, and
        # the next save then replaced every setting, profile and calibration with the defaults).
        # "backup": the save before was readable and is used; the bad file is kept beside it.
        # "unreadable": nothing is written until the user picks Start afresh (cfg_answer).
        self.cfg_problem = rt.config_state["problem"]
        self.cfg_kept = rt.set_aside_config() if self.cfg_problem == "backup" else ""
        if self.cfg_problem:
            print(f"settings: {rt.CONFIG_PATH} could not be read ({rt.config_state['detail']}); "
                  + ("using the backup" if self.cfg_problem == "backup" else "nothing is saved until you choose"), flush=True)
        self.pair = None         # a tablet with an unknown SSH key is on the cable: {"key", "fp", "host", "known"}
        self.cfg = dict(DEFAULTS, **saved.get("gui", {}))
        if "autoconnect" in saved.get("gui", {}):  # settings from the old tkinter window
            self.cfg.setdefault("auto_connect", saved["gui"]["autoconnect"])
        if self.cfg.get("panel_buttons") == OLD_DEFAULT_BUTTONS:
            self.cfg["panel_buttons"] = DEFAULT_BUTTONS
        load_profiles(self.cfg)
        load_show(self.cfg)
        linux_keys(self.cfg)
        if "mask_side" not in saved.get("gui", {}):  # it used to sit opposite the one panel
            self.cfg["mask_side"] = "left" if self.cfg.get("panel") == "right" else "right"
        if self.cfg.get("palm_size") == 28:  # first guess, in raw units; Qt reports ~0.75 of that
            self.cfg["palm_size"] = 20
        self.calibration = saved.get("calibration")
        # one calibration per tablet model: the current one in "calibration", the others kept here
        self.calibrations = dict(saved.get("calibrations") or {})
        if self.calibration and "model" not in self.calibration:
            self.calibration["model"] = self.cfg.get("model") or devices.DEFAULT.key  # from before models had their own
        if self.calibration and not saved.get("gui", {}).get("onboarded"):
            self.cfg["onboarded"] = True  # an existing setup (calibrated before) needs no walkthrough
        if (self.calibration or {}).get("homography"):
            self.cfg["orientation"] = "as-calibrated"
        self.info = self.pen = None
        self.set_model(devices.MODELS.get(self.cfg.get("model"), devices.DEFAULT))
        self.worker = None
        self.light_now = None   # front light in percent while the tablet screen runs, once known
        self.battery = None     # {"pct", "status"} from the tablet screen, once it has said
        self.light_back = 85    # where a Light panel button goes back to from full
        self.companion = Companion(self)
        self.output_on = False
        self.cal = None  # {"mode", "taps"} while calibrating
        self.cal_result = None
        self.status = ("idle", "Waiting for the tablet")
        self.link = False
        self.ssh_port = False
        self.via = ""           # how the tablet answers: "usb", "wifi" or not at all
        self.wifi_knock = 0     # when to next knock at its Wi-Fi address
        self.wifi_up = False
        self.wifi_lost = 0      # since when its Wi-Fi address stopped answering
        self.wifi_search = None  # the thread looking for it at a new address
        self.wifi_search_at = 0
        self.wifi_go = 0        # Wi-Fi only connects on a button press: until when to keep trying
        self.manual_off = False  # user pressed Disconnect: don't auto-connect until replugged
        self.retry_at = 0
        self.peak = 0
        self.snap_last = None  # last snap or skip, for the UI
        self.keys = keys.Keys()
        self.mouse = keys.make_mouse()
        self.pan_space = False
        self.last_action = None
        self.touch = None       # the latest finger report from the tablet, for the live view
        self.kb_seen = {}         # hybrid key name -> [last time, held]: lights the key on the desktop picture
        self.gestures_seen = collections.deque(maxlen=64)  # [n, time, text]: what the sample image on Panel & gestures acts out
        self.gestures_n = 0
        self.trail_seen = 0     # the last pen report the page has had
        self.touch_out = None   # WindowsTouch, made when a profile first uses Windows touch
        self.touchpad = None    # touchpad.TouchPad, made when Hybrid's touchpad is first used
        self.scribe = None      # handwriting.Scribe, once the recognizer is up (hw_start)
        self.hw_why = "starting"  # "" = ready; none (no language installed) | missing | platform | starting
        self.hw_langs = []
        self.recognizer = None
        threading.Thread(target=self.hw_start, daemon=True).start()
        self.load_masks()
        self.load_traces()
        self.one_open()
        self.rate = RateMeter()
        self.mapper = None
        self.refresh_mapper()
        self._stop = threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    # ------------------------------------------------------------------ state for the UI

    def changed(self):
        try:
            self.on_change()
        except Exception:
            pass

    def set_status(self, kind, text):
        self.status = (kind, text)
        print(f"[{time.strftime('%H:%M:%S')}] {kind}: {text}", flush=True)
        self.changed()

    @property
    def connected(self):
        return bool(self.worker and self.worker.connected)

    def snapshot(self):
        c = self.calibration or {}
        mon = [{"index": i, "label": f"Display {i + 1}{' (main)' if i == 0 else ''}  {r[2] - r[0]}×{r[3] - r[1]}",
                "w": r[2] - r[0], "h": r[3] - r[1]}
               for i, r in enumerate(self.monitors)]
        cal = None
        if c:
            res = c.get("residual_mm") or []
            cal = {"points": len(c.get("targets", [])) or 4, "date": c.get("date", ""),
                   "landscape": bool(c.get("swap")), "residual_mm": res,
                   "worst": max(res) if res else None}
        calibrating = None
        if self.cal is not None:
            i = len(self.cal["taps"])
            calibrating = {"mode": self.cal["mode"], "index": i, "total": len(self.cal_targets(self.cal["mode"])),
                           "number": self.cal_number(self.cal["mode"], i), "prompt": self.cal_prompt(self.cal["mode"], i),
                           "targets": self.cal_targets(self.cal["mode"])}
        return {
            "cfg": self.cfg, "touch_mode": self.touch_mode(), "status": {"kind": self.status[0], "text": self.status[1]},
            "link": self.link, "ssh": self.ssh_port, "connected": self.connected, "via": self.via,
            "output": self.output_on, "screen": self.companion.running, "light": self.light_now,
            "battery": self.battery if self.connected else None,
            "device": self.pen and {"name": self.pen["name"], "kernel": self.info.get("release", ""),
                                    "tilt": "TILT_X" in self.pen["abs"]},
            "model": {"key": self.model.key, "name": self.model.name, "verified": self.model.verified,
                      "frontlight": self.model.frontlight, "developer_mode": self.model.developer_mode,
                      "px_per_mm": self.model.px_per_mm},
            "monitors": mon, "calibration": cal, "calibrating": calibrating, "cal_result": self.cal_result,
            "cal_modes": {k: v["label"] for k, v in CAL_MODES.items()},
            "rotations": list(ROTATIONS), "aspect": self.mapper.oriented_aspect(),
            "used": self.mapper.used_region(), "pressure_max": self.mapper.absinfo["PRESSURE"]["max"],
            "has_key": os.path.exists(APP_KEY),
            "pair": self.pair and {"fp": self.pair["fp"], "known": self.pair["known"], "host": self.pair["host"]},
            "paired_fp": key_fingerprint(self.cfg.get("host_key") or ""),
            "cfg_problem": self.cfg_problem, "cfg_kept": self.cfg_kept, "cfg_path": rt.CONFIG_PATH,
            "screen_log": list(self.companion.log)[-12:],
            "position": self.position(), "position_mismatch": self.position_mismatch(),
            "snap_last": self.snap_last, "last_action": self.last_action, "held_keys": sorted(self.keys.held),
            "view": self.view_size(), "panel_px": self.panel_px(), "panel_cols": self.model.panel_cols, "tab_px": TAB_PX,
            "key_names": sorted(keys.VK), "key_labels": keys.LABEL, "default_buttons": DEFAULT_BUTTONS,
            "os": "linux" if sys.platform.startswith("linux") else "windows" if sys.platform == "win32" else sys.platform,
            "session": os.environ.get("XDG_SESSION_TYPE", "") if sys.platform.startswith("linux") else "",
            "uinput_ok": __import__("linuxinput").available() if sys.platform.startswith("linux") else True,
            "default_buttons_right": DEFAULT_BUTTONS_RIGHT, "presets": {p["name"]: {"left": p["buttons"], "right": p["buttons_right"]} for p in PRESETS},
            "pen_rate": self.rate.last, "mask_ver": self.pmask.ver, "mask_pct": round(100 * self.pmask.coverage()),
            "gesture_list": self.gesture_list(), "trace_key": self.trace_key(), "mask_vers": {k: m.ver for k, m in self.masks.items()},
            "strip_px": self.panel_px(), "strip_side": self.strip_side(), "strip_shown": bool(self.strip_frac()), "trace_thumb_vers": self.trace_thumb_vers(), "tap_slots": TAP_SLOTS, "taps": clean_taps(self.cfg.get("taps")),
            "hw": {"why": self.hw_why, "langs": self.hw_langs, "lang": self.recognizer.lang if self.recognizer else "",
                   "stats": dict(self.scribe.stats) if self.scribe else None},
        }

    def live(self):
        out = {"pen": None}
        t, a = self.touch, self.last_action
        if t and (t["pts"] or time.time() - t["at"] < 0.5):
            out["touch"] = t
        if a and time.time() - a["at"] < 1.5:
            out["gesture"] = a["action"]
        now = time.time()
        out["gev"] = [[n, g] for n, at, g in list(self.gestures_seen) if now - at < 3]
        if self.cfg.get("input_mode") == "hybrid":  # keys held, or tapped in the last 0.4 s
            out["keys"] = [k for k, (at, held) in list(self.kb_seen.items()) if (held and k in self.keys.held) or now - at < 0.4]
            if self.touchpad:  # the pad's button areas, while held
                out["keys"] += ["pad" + n for n in sorted(self.touchpad.held)]
            if self.scribe and self.hw_on("any"):
                W, H = self.hw_size()
                out["hw"] = self.scribe.live(W, H)
        w = self.worker
        s = w.latest if w else None
        # the reports in between, thinned to what a picture needs: [p, q, pressure 0..1024 (0 = hover), tilt x, tilt y]
        pts, since = [], self.trail_seen
        if w is None or self.mapper is None:
            return out
        if w.n < since:
            since = 0
        for n, r in list(w.trail):
            if n <= since or not r.in_range:
                continue
            u, v = self.mapper.oriented(*self.mapper.uv(r.x, r.y))
            down = r.touch or r.pressure > 0
            tx_, ty_ = self.mapper.tilt_xy(r.tilt_x, r.tilt_y)
            pts.append([round(u, 5), round(v, 5), self.mapper.pressure(r.pressure) if down else 0, round(tx_, 1), round(ty_, 1)])
        self.trail_seen = w.n
        out["trail"] = pts[-600:]
        if s is None or not s.in_range or self.pen is None:
            return out
        p, q = self.mapper.oriented(*self.mapper.uv(s.x, s.y))
        touching = s.touch or s.pressure > 0
        pressure = self.mapper.pressure(s.pressure) if touching else 0
        tx, ty = self.mapper.tilt_xy(s.tilt_x, s.tilt_y)
        sx, sy = self.mapper.to_screen(s.x, s.y)
        if s.pressure > self.peak:
            self.peak = s.pressure
        return dict(out, pen={"p": p, "q": q, "touching": bool(touching), "eraser": bool(s.rubber), "raw": s.pressure,
                              "out": pressure, "tilt": [tx, ty], "screen": [sx, sy]}, peak=self.peak)

    # ------------------------------------------------------------------ settings

    def set(self, key, val):
        with self.lock:
            if key not in DEFAULTS:
                raise KeyError(key)
            if key in ("panel_buttons", "panel_buttons_right"):
                val = clean_buttons(val)
                profs = [dict(p) for p in self.cfg["panel_profiles"]]
                profs[self.cfg["panel_profile"]]["buttons" if key == "panel_buttons" else "buttons_right"] = val
                self.cfg["panel_profiles"] = profs
            if key == "panel_profiles":
                val = clean_profiles(val, self.cfg.get("panel_buttons"))
                self.cfg["panel_profile"] = min(self.cfg["panel_profile"], len(val) - 1)
                self.cfg["panel_buttons"] = val[self.cfg["panel_profile"]]["buttons"]
                self.cfg["panel_buttons_right"] = val[self.cfg["panel_profile"]]["buttons_right"]
            if key == "panel_profile":
                val = int(val) % len(self.cfg["panel_profiles"])
                self.cfg["panel_buttons"] = self.cfg["panel_profiles"][val]["buttons"]
                self.cfg["panel_buttons_right"] = self.cfg["panel_profiles"][val]["buttons_right"]
                self.keys.release_all()  # a held key belongs to the old layout's buttons
            if key == "taps":
                val = clean_taps(val)
            if key == "kb_top":
                val = clean_kb_top(val)
            if key in SHOW_KEYS.values() and val not in ("always", "hover"):
                val = "always"
            if key in FINGER_KEYS.values():
                val = bool(val)
            if key == "mask_show" and val == "hover":  # starts folded: its tab shows on hover
                self.cfg["mask_strip_open"] = False
            if key == "trace_show" and val == "hover":
                self.cfg["trace_strip_open"] = False
            if key in OPEN_KEYS and val:  # one kind of panel open at a time
                for k in OPEN_KEYS:
                    if k != key and not (k.startswith("panel_open") and key.startswith("panel_open")):
                        self.cfg[k] = False
            if key == "panel_show" and val == "hover":  # starts folded: the fold button shows on hover
                self.cfg["panel_open"] = self.cfg["panel_open_right"] = False
            if key == "rotate_keys":
                try:
                    val = "+".join(keys.parse(val))
                except ValueError:
                    val = DEFAULTS["rotate_keys"]
            if key == "swipe_step":
                val = max(40, min(400, int(val)))
            if key == "pressure_smooth":
                val = max(0.0, min(1.0, float(val)))
            if key == "input_mode":
                if val not in INPUT_MODES:
                    val = "tablet"
                self.keys.release_all()  # keys held on the keyboard screen end with it
                if self.touchpad:
                    self.touchpad.mute()
                    self.touchpad.release_holds()
            if key == "touchpad_speed":
                val = max(0.2, min(3.0, float(val)))
            if key == "hw_pad" and val not in ("pen", "write"):
                val = "write"
            if key in ("hw_enabled", "hw_write", "hw_gestures", "hw_space"):
                val = bool(val)
            if key == "hw_pause_ms":
                val = max(300, min(2500, int(val)))
            if key == "hw_lang":
                val = str(val or "")
            if key == "pad_gestures" and val not in ("mixed", "drawing", "windows"):
                val = "mixed"
            if key == "pad_scroll":
                if val not in ("up", "down", "pan"):
                    val = "down"
                if self.touchpad:
                    self.touchpad.mute()   # a drag under way ends with the setting that began it
            if key == "panel" and val not in PANEL_SIDES:
                val = "left"
            if key in ("mask_side", "trace_side") and val not in ("left", "right"):
                val = "right"
            if key == "paper" and val not in PAPERS:
                val = "plain"
            if key == "paper_mm":
                val = max(2.0, min(30.0, float(val)))
            if key in ("trace_opacity",):
                val = max(0.05, min(1.0, float(val)))
            if key == "trace_scale":
                val = max(0.05, min(20.0, float(val)))
            if key in ("trace_x", "trace_y"):
                val = float(val)
            if key == "mask_contrast":
                val = max(0.25, min(8.0, float(val)))
            if key == "mask_strength":
                val = max(0.0, min(2.0, float(val)))
            if key in ("view_pressure", "view_tilt", "view_hover"):
                val = bool(val)
            if key == "mask_mode" and val not in MASK_MODES:
                val = "fade"
            if key == "model":  # picked in the setup guide; the tablet itself says once it connects
                if val not in devices.MODELS:
                    val = devices.DEFAULT.key
                self.set_model(devices.MODELS[val])
            self.cfg[key] = val
            if key == "mask_invert":
                val = bool(val)
                self.cfg[key] = val
            if key in MASK_KEYS:
                entry = self.mask_entry()
                if entry is not None:
                    entry[MASK_KEYS[key]] = val
            if key in ("mask_contrast", "mask_invert"):
                self.pmask.set_contrast(self.cfg["mask_contrast"], self.cfg["mask_invert"])
            if key in TRACE_KEYS:
                self.trace_store()
            self.refresh_mapper()
            self.save()
        if key.startswith("hw_") or key == "input_mode":
            self.hw_apply()
        if key in ("companion_rot", "panel", "panel_open", "panel_open_right", "panel_show", "mask_show", "mask_panel", "mask_strip_open", "mask_side",
                   "panel_fingers", "mask_fingers", "trace_fingers",
                   "trace_panel", "trace_side", "trace_strip_open", "trace_show"):
            self.refresh_mapper()
        if key in ("area", "companion_rot", "trail_ms", "output", "snap", "panel", "panel_open", "panel_open_right", "panel_show", "mask_show",
                   "panel_fingers", "mask_fingers", "trace_fingers",
                   "panel_buttons", "panel_buttons_right", "mask_side", "gestures", "swipe_step", "palm_size", "panel_profiles", "panel_profile",
                   "paper", "paper_mm", "trace_file", "trace_opacity", "trace_scale", "trace_x", "trace_y",
                   "trace_adjust", "mask_on", "mask_invert", "mask_panel", "mask_strip_open",
                   "trace_panel", "trace_side", "trace_strip_open", "trace_show",
                   "taps", "input_mode", "kb_top", "swipe_type", "kb_highlight", "kb_ink", "hw_enabled", "hw_pad", "hw_write"):
            self.sync_companion()
        if key in ("cable_switch", "wifi"):
            self.companion.send(f"linger {self.linger_s()}")
        if key in ("mask_contrast", "mask_invert"):
            self.push_mask()
            self.push_strip()
        if key == "panel_profile" and self.companion.running:
            self.companion.send("unlatch")
        if key == "tilt" and self.worker and self.worker.translator and self.pen:
            self.worker.translator.has_tilt = bool(val) and "TILT_X" in self.pen["abs"]
        self.changed()

    # ---- for the desktop app's picture of the tablet screen
    def trace_key(self):
        """Names the tracing image's current file version, so the page knows to fetch it again."""
        path = self.cfg.get("trace_file") or ""
        try:
            st = os.stat(path)
        except OSError:
            return ""
        return f"{path}|{st.st_mtime}|{st.st_size}" if st.st_size <= TRACE_MAX_BYTES else ""

    def trace_image(self):
        """The tracing image as a data URL (as the tablet gets it: the file itself), or None."""
        path = self.cfg.get("trace_file") or ""
        if not self.trace_key():
            return None
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "gif": "gif", "bmp": "bmp", "webp": "webp"}.get(ext, "png")
        with open(path, "rb") as f:
            return f"data:image/{mime};base64," + base64.b64encode(f.read()).decode("ascii")

    def mask_thumbs(self):
        """Each mask's thumbnail for the tablet's mask strip, as data URLs by mask id."""
        # list(): masks are added and removed from the UI thread while this runs on another
        return {k: "data:image/png;base64," + base64.b64encode(m.thumb()).decode("ascii")
                for k, m in list(self.masks.items())}

    def view_size(self):
        """The tablet screen as it sits on the desk, in panel pixels (width, height)."""
        w, h = self.model.screen
        return (h, w) if self.companion_rotation() % 2 else (w, h)

    def panel_shown(self, side=None):
        """Is a shortcut panel on this side (either side if None) of the tablet screen?"""
        if not (self.companion.running and self.cal is None):
            return False
        p = self.cfg.get("panel", "left")
        return p != "off" if side is None else p in (side, "both")

    def panel_open(self, side):
        return bool(self.cfg.get("panel_open" if side == "left" else "panel_open_right", True))

    def panel_fingers_only(self):
        """Finger tap only: the panels stay shown, the pen draws through them."""
        return self.kind_fingers("keys")

    def panel_px(self):
        """Width of a tablet panel in panel pixels: half on a model with one button across."""
        return PANEL_PX if self.model.panel_cols == 2 else PANEL_PX // 2

    def panel_frac(self, side="left"):
        """Share of the tablet (across, as it sits) the open panel on this side takes, or 0."""
        if not self.panel_shown(side) or not self.panel_open(side) or self.panel_fingers_only() or self.hybrid():
            return 0.0  # Finger only: the panel keeps nothing from the pen
        return self.panel_px() / self.view_size()[0]

    def strip_side(self):
        return "left" if self.cfg.get("mask_side") == "left" else "right"

    def strip_avail(self):
        """Is the mask strip there at all (open, or folded to its corner tab)?"""
        return bool(self.cfg.get("mask_panel", False) and self.cfg.get("masks") and self.companion.running
                    and self.cal is None)

    def strip_frac(self):
        """Share of the tablet the open mask panel keeps from the pen, or 0."""
        if not self.strip_avail() or not self.cfg.get("mask_strip_open") or self.kind_fingers("mask"):
            return 0.0  # Finger only: the pen draws through it
        return self.panel_px() / self.view_size()[0]

    def trace_side(self):
        return "left" if self.cfg.get("trace_side") == "left" else "right"

    def trace_avail(self):
        """Is the tracing image panel there at all (open, or folded to its corner tab)?"""
        return bool(self.cfg.get("trace_panel", False) and self.cfg.get("traces") and self.companion.running
                    and self.cal is None)

    # The three kinds of panel: "keys" (shortcuts, one a side), "mask", "trace". A side's panels each
    # have a corner tab, in this order from the corner, and open in the same place, one at a time.
    def hybrid(self):
        return self.cfg.get("input_mode") == "hybrid" and self.companion.running

    def side_kinds(self, side):
        if self.hybrid():  # the hybrid screen covers the panels
            return []
        kinds = ["keys"] if self.panel_shown(side) else []
        if self.strip_avail() and self.strip_side() == side:
            kinds.append("mask")
        if self.trace_avail() and self.trace_side() == side:
            kinds.append("trace")
        return kinds

    def kind_open(self, kind, side):
        if kind == "keys":
            return self.panel_open(side)
        return bool(self.cfg.get("mask_strip_open" if kind == "mask" else "trace_strip_open"))

    def kind_show(self, kind):
        """A panel kind's Show button setting: always | hover."""
        return self.cfg.get(SHOW_KEYS[kind]) or "always"

    def kind_fingers(self, kind):
        """Finger tap only for a panel kind: the pen draws through the panel and its button."""
        return bool(self.cfg.get(FINGER_KEYS[kind]))

    def open_kind(self, side):
        """The kind of panel open on this side, or ""."""
        return next((k for k in self.side_kinds(side) if self.kind_open(k, side)), "")

    def one_open(self):
        """Settings from before the panels shared a place: fold all but one kind."""
        c = self.cfg
        if c.get("panel") != "off" and (c.get("panel_open") or c.get("panel_open_right")):
            c["mask_strip_open"] = c["trace_strip_open"] = False
        elif c.get("mask_strip_open"):
            c["trace_strip_open"] = False

    def side_reserved(self, side):
        """Share of the tablet on this side that its open panel keeps from the pen."""
        kind = self.open_kind(side)
        if not kind or self.kind_fingers(kind) or self.hybrid():
            return 0.0  # Finger only: the pen draws through the panel
        return self.panel_px() / self.view_size()[0]

    def effective_area(self):
        a = list(self.cfg["area"])
        a[0] = max(a[0], self.side_reserved("left"))
        a[2] = min(a[2], 1 - self.side_reserved("right"))
        if a[2] - a[0] < 0.1:
            a = list(self.cfg["area"])
        return a

    def mask_level(self, s):
        """How masked the pen's spot is, 0 (open) .. 255 (penmask.FULL and up: Windows doesn't get
        the pen)."""
        if not s.in_range or not self.mapper or self.cal is not None:
            return 0
        if not self.cfg.get("mask_on") or self.hybrid():  # the hybrid screen shows no mask
            return 0
        return self.pmask.level(*self.mapper.oriented(*self.mapper.uv(s.x, s.y)))

    def masked(self, s):
        return self.mask_level(s) >= penmask.FULL

    # ---- the mask library
    def mask_path(self, mid):
        return os.path.join(os.path.dirname(rt.CONFIG_PATH), f"penmask-{mid}.bin")

    def load_masks(self):
        """Every mask's file; carries over the single mask of earlier versions as "Mask 1"."""
        masks = [dict(m) for m in (self.cfg.get("masks") or []) if isinstance(m, dict) and m.get("id")]
        folder = os.path.dirname(rt.CONFIG_PATH)
        single, old = os.path.join(folder, "penmask.bin"), penmask.legacy(self.cfg.get("mask"))
        from_hex = None
        if not masks and (os.path.exists(single) or old is not None):
            masks = [{"id": "m1", "name": "Mask 1", "contrast": float(self.cfg.get("mask_contrast") or 1),
                      "mode": self.cfg.get("mask_mode", "fade")}]
            if os.path.exists(single):
                os.replace(single, self.mask_path("m1"))
            else:
                from_hex = old
            self.cfg["mask_active"] = "m1"
        self.cfg["mask"] = ""
        self.cfg["masks"] = masks
        self.masks = {m["id"]: penmask.Mask(self.mask_path(m["id"]), m.get("contrast", 1), bool(m.get("invert")))
                      for m in masks}
        if from_hex is not None:
            self.masks["m1"].set_raw(from_hex)
        self.blank = penmask.Mask()
        # there's no separate on / off any more: None in the list is off (a mask switched off before
        # this comes back as None)
        self.use_mask(self.cfg.get("mask_active", "") if self.cfg.get("mask_on") or from_hex is not None else "")
        self.cfg["mask_on"] = bool(self.cfg["mask_active"])

    def mask_src_path(self, mid):
        return os.path.join(os.path.dirname(rt.CONFIG_PATH), f"penmask-{mid}-src.png")

    def set_mask_source(self, data_url):
        """Keep the image the active mask was made from (a PNG data URL from the page), so moving and
        zooming it later starts from the image itself, as with the tracing image."""
        head, _, b64 = str(data_url).partition(",")
        data = base64.b64decode(b64)
        if not head.startswith("data:image/png") or not data.startswith(b"\x89PNG") or len(data) > 40_000_000:
            raise ValueError("not a PNG image")
        with self.lock:
            entry = self.mask_entry()
            if entry is None:
                return False
            path = self.mask_src_path(entry["id"])
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            os.replace(path + ".tmp", path)
            entry["src"] = True
            entry["place"] = {"s": 1.0, "ox": 0.0, "oy": 0.0}
            self.save()
        self.changed()
        return True

    def mask_source(self, mid=None):
        """The active mask's own image as a data URL, with where it sits: {url, s, ox, oy}, or None
        for a mask without one (made before images were kept, or cleared)."""
        entry = self.mask_entry(mid)
        if entry is None or not entry.get("src"):
            return None
        try:
            with open(self.mask_src_path(entry["id"]), "rb") as f:
                url = "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
        except OSError:
            return None
        place = entry.get("place") or {}
        return {"url": url, "s": float(place.get("s", 1)), "ox": float(place.get("ox", 0)), "oy": float(place.get("oy", 0))}

    def mask_entry(self, mid=None):
        mid = self.cfg.get("mask_active") if mid is None else mid
        return next((m for m in self.cfg["masks"] if m["id"] == mid), None)

    def use_mask(self, mid):
        """Make a mask the active one (its settings into mask_contrast / mask_mode / mask_invert), or none."""
        entry = self.mask_entry(mid)
        if entry is None:
            mid = ""
        self.cfg["mask_active"] = mid
        self.pmask = self.masks[mid] if mid else self.blank
        if entry is not None:
            self.cfg["mask_contrast"] = float(entry.get("contrast", 1))
            self.cfg["mask_mode"] = entry.get("mode", "fade") if entry.get("mode") in MASK_MODES else "fade"
            self.cfg["mask_invert"] = bool(entry.get("invert"))
            self.cfg["mask_strength"] = max(0.0, min(2.0, float(entry.get("strength", 1))))

    def pick_mask(self, mid):
        """Switch masks (from the page or the tablet strip); "" = none, which turns the mask off."""
        with self.lock:
            self.use_mask(mid)
            self.cfg["mask_on"] = bool(self.cfg["mask_active"])
            self.save()
        self.push_mask()
        self.sync_companion()
        self.changed()

    def new_mask(self, name=None):
        with self.lock:
            n = 1
            while any(m["id"] == f"m{n}" for m in self.cfg["masks"]):
                n += 1
            mid = f"m{n}"
            names = {m["name"] for m in self.cfg["masks"]}
            k, label = n, name or f"Mask {n}"
            while label in names:  # a name already taken gets a number (this looped for ever on a given name)
                k += 1
                label = f"{name} {k}" if name else f"Mask {k}"
            entry = {"id": mid, "name": label[:24], "contrast": 1.0, "mode": "fade", "invert": False, "strength": 1.0}
            self.cfg["masks"] = self.cfg["masks"] + [entry]
            self.masks[mid] = penmask.Mask(self.mask_path(mid))
            self.masks[mid].set_raw(bytes(penmask.N * penmask.N))  # a fresh file, even over an old one
        self.refresh_mapper()  # the strip may have just appeared
        self.pick_mask(mid)
        return mid

    def rename_mask(self, mid, name):
        with self.lock:
            entry = self.mask_entry(mid)
            if entry is None or not str(name).strip():
                return
            entry["name"] = str(name).strip()[:24]
            self.save()
        self.sync_companion()
        self.changed()

    def delete_mask(self, mid):
        with self.lock:
            if self.mask_entry(mid) is None:
                return
            self.cfg["masks"] = [m for m in self.cfg["masks"] if m["id"] != mid]
            self.masks.pop(mid, None)
            for path in (self.mask_path(mid), self.mask_src_path(mid)):
                try:
                    os.remove(path)
                except (OSError, TypeError):
                    pass
            nxt = self.cfg["masks"][0]["id"] if self.cfg["masks"] and self.cfg["mask_active"] == mid else None
        self.refresh_mapper()
        if nxt is not None or self.cfg["mask_active"] == mid:
            self.pick_mask(nxt or "")
        else:
            self.save()
            self.sync_companion()
            self.changed()

    def editable_mask(self):
        """The active mask, made first if there is none yet (importing means wanting one)."""
        if not self.cfg.get("mask_active"):
            self.new_mask()
        return self.pmask

    # ---- changes to the active mask, from the page or the tablet; each goes to the tablet as an image
    def set_mask(self, b64, place=None):
        """The active mask's cells; place = {s, ox, oy}: where its own image now sits."""
        self.editable_mask().set_b64(b64)
        entry = self.mask_entry()
        if place and entry is not None and entry.get("src"):
            entry["place"] = {k: round(min(20.0, max(-20.0, float(place.get(k, d)))), 4)
                              for k, d in (("s", 1), ("ox", 0), ("oy", 0))}
            entry["place"]["s"] = max(0.05, entry["place"]["s"])
            with self.lock:
                self.save()
        self.mask_changed()
        return self.pmask.ver

    def mask_op(self, name):
        self.editable_mask().op(name)
        entry = self.mask_entry()
        if entry is not None and entry.get("src"):
            entry["src"] = False  # the cells no longer come from the image
            with self.lock:
                self.save()
        self.mask_changed()

    # ---- the tracing images
    def trace_thumb_path(self, tid):
        return os.path.join(os.path.dirname(rt.CONFIG_PATH), f"trace-{tid}-thumb.png")

    def load_traces(self):
        """The tracing images; carries over the single image of earlier versions."""
        traces = [dict(t) for t in (self.cfg.get("traces") or []) if isinstance(t, dict) and t.get("id") and t.get("file")]
        old = self.cfg.get("trace_file")
        if not traces and old:
            traces = [{"id": "t1", "name": os.path.splitext(os.path.basename(old))[0][:24] or "Image 1", "file": old,
                       "opacity": float(self.cfg.get("trace_opacity") or 0.5), "scale": float(self.cfg.get("trace_scale") or 1),
                       "x": float(self.cfg.get("trace_x") or 0), "y": float(self.cfg.get("trace_y") or 0)}]
            self.cfg["trace_active"] = "t1"
        self.cfg["traces"] = traces
        self.use_trace(self.cfg.get("trace_active", ""))

    def trace_entry(self, tid=None):
        tid = self.cfg.get("trace_active") if tid is None else tid
        return next((t for t in (self.cfg.get("traces") or []) if t["id"] == tid), None)

    def use_trace(self, tid):
        """Make an image the one shown (its file and place into trace_file / trace_x ...), or none."""
        entry = self.trace_entry(tid)
        self.cfg["trace_active"] = tid if entry else ""
        self.cfg["trace_file"] = entry["file"] if entry else ""
        if entry is None:
            self.cfg["trace_adjust"] = False
            return
        self.cfg["trace_opacity"] = max(0.05, min(1.0, float(entry.get("opacity", 0.5))))
        self.cfg["trace_scale"] = max(0.05, min(20.0, float(entry.get("scale", 1))))
        self.cfg["trace_x"], self.cfg["trace_y"] = float(entry.get("x", 0)), float(entry.get("y", 0))

    def trace_store(self):
        """The shown image's place and strength, kept with it."""
        entry = self.trace_entry()
        if entry is not None:
            for key, name in TRACE_KEYS.items():
                entry[name] = self.cfg[key]

    def pick_trace(self, tid):
        """Switch tracing images (from the page or the tablet's panel); "" = none."""
        with self.lock:
            self.use_trace(tid)
            self.save()
        self.refresh_mapper()
        self.sync_companion()
        self.changed()

    def add_trace(self, path, name=None):
        with self.lock:
            n = 1
            while any(t["id"] == f"t{n}" for t in self.cfg["traces"]):
                n += 1
            tid = f"t{n}"
            name = (name or os.path.splitext(os.path.basename(path))[0] or f"Image {n}").strip()[:24]
            entry = {"id": tid, "name": name, "file": path, "opacity": float(self.cfg.get("trace_opacity") or 0.5),
                     "scale": 1.0, "x": 0.0, "y": 0.0}
            self.cfg["traces"] = self.cfg["traces"] + [entry]
        self.pick_trace(tid)
        return tid

    def rename_trace(self, tid, name):
        with self.lock:
            entry = self.trace_entry(tid)
            if entry is None or not str(name).strip():
                return
            entry["name"] = str(name).strip()[:24]
            self.save()
        self.push_tstrip()
        self.changed()

    def delete_trace(self, tid):
        with self.lock:
            if self.trace_entry(tid) is None:
                return
            self.cfg["traces"] = [t for t in self.cfg["traces"] if t["id"] != tid]
            try:
                os.remove(self.trace_thumb_path(tid))
            except OSError:
                pass
            active = self.cfg["trace_active"]
        self.pick_trace("" if active == tid else active)

    def set_trace_thumb(self, tid, data_url):
        """A small picture of the image for the tablet's panel; the page draws it, as a PNG data URL."""
        if self.trace_entry(tid) is None or not str(data_url).startswith("data:image/png;base64,"):
            return
        raw = base64.b64decode(str(data_url).split(",", 1)[1])
        if not raw.startswith(b"\x89PNG") or len(raw) > 400_000:
            return
        with open(self.trace_thumb_path(tid), "wb") as f:
            f.write(raw)
        self.push_tstrip()
        self.changed()

    def trace_thumb_vers(self):
        """Each image's thumbnail version (0: none yet), so the page knows what to draw or fetch."""
        out = {}
        for t in self.cfg.get("traces") or []:
            try:
                st = os.stat(self.trace_thumb_path(t["id"]))
                out[t["id"]] = int(st.st_mtime * 1000) % 10**9 or 1
            except OSError:
                out[t["id"]] = 0
        return out

    # ---- stickers (Ted): a picture each side of the touchpad in hybrid, landscape. The page turns
    # the file (JPEG, PNG or SVG) into a PNG that keeps its colour and transparency.
    STICKER_SIDES = ("left", "right")

    def sticker_path(self, side):
        return os.path.join(os.path.dirname(rt.CONFIG_PATH), f"sticker-{side}.png")

    def sticker_src_path(self, side):
        return os.path.join(os.path.dirname(rt.CONFIG_PATH), f"sticker-{side}-src.png")

    @staticmethod
    def _png(data_url):
        if not str(data_url).startswith("data:image/png;base64,"):
            return None
        raw = base64.b64decode(str(data_url).split(",", 1)[1])
        return raw if raw.startswith(b"\x89PNG") and len(raw) <= 8_000_000 else None

    STICKER_FX = {"brightness": (0, 200), "contrast": (0, 200), "saturation": (0, 200), "scale": (20, 200)}

    def set_sticker(self, side, data_url, src_url=None, fx=None):
        """The sticker as shown (contrast and saturation applied by the page); src_url, when given,
        is the picture as picked, kept so the sliders always start again from it."""
        if side not in self.STICKER_SIDES:
            return False
        raw = self._png(data_url)
        src = self._png(src_url) if src_url is not None else None
        if raw is None or (src_url is not None and src is None):
            return False
        if src is None and not os.path.exists(self.sticker_src_path(side)):
            try:  # a sticker from before the sliders: keep it as picked, so changes never pile up
                with open(self.sticker_path(side), "rb") as f:
                    src = f.read()
            except OSError:
                pass
        if src is not None:
            with open(self.sticker_src_path(side), "wb") as f:
                f.write(src)
        with open(self.sticker_path(side), "wb") as f:
            f.write(raw)
        with self.lock:
            st = dict(self.cfg.get("stickers") or {})
            st[side] = int(time.time() * 1000)
            self.cfg["stickers"] = st
            if isinstance(fx, dict):
                all_fx = dict(self.cfg.get("sticker_fx") or {})
                one = {}
                for k, (lo, hi) in self.STICKER_FX.items():
                    try:
                        one[k] = max(lo, min(hi, int(round(float(fx.get(k, 100))))))
                    except (TypeError, ValueError):
                        one[k] = 100
                all_fx[side] = one
                self.cfg["sticker_fx"] = all_fx
            self.save()
        self.push_stickers()
        self.changed()
        return True

    def clear_sticker(self, side):
        with self.lock:
            st = dict(self.cfg.get("stickers") or {})
            st.pop(side, None)
            self.cfg["stickers"] = st
            fx = dict(self.cfg.get("sticker_fx") or {})
            fx.pop(side, None)
            self.cfg["sticker_fx"] = fx
            self.save()
        for path in (self.sticker_path(side), self.sticker_src_path(side)):
            try:
                os.remove(path)
            except OSError:
                pass
        self.push_stickers()
        self.changed()

    def sticker_images(self):
        """The stickers as PNG data URLs by side, for the desktop picture."""
        out = {}
        for side in (self.cfg.get("stickers") or {}):
            try:
                with open(self.sticker_path(side), "rb") as f:
                    out[side] = "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
            except (OSError, TypeError):
                pass
        return out

    def sticker_source(self, side):
        """The picture as picked (a sticker from before the sliders: the sticker itself), or None."""
        if side not in self.STICKER_SIDES or side not in (self.cfg.get("stickers") or {}):
            return None
        for path in (self.sticker_src_path(side), self.sticker_path(side)):
            try:
                with open(path, "rb") as f:
                    return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
            except OSError:
                pass
        return None

    def push_stickers(self):
        """Copy each sticker to the tablet (once per version) and tell it where they are."""
        c = self.companion
        if not c.running or not c.tab:
            return
        out = {}
        for side, ver in (self.cfg.get("stickers") or {}).items():
            if side not in self.STICKER_SIDES:
                continue
            sent = c.sticker_sent.get(side)
            if not sent or sent[0] != ver:
                remote = f"{c.REMOTE}/sticker-{side}-{int(ver)}.png"
                try:
                    with open(self.sticker_path(side), "rb") as f:
                        c.tab.run(f"rm -f {c.REMOTE}/sticker-{side}-*.png; cat > {remote}", f.read())
                except Exception:
                    continue
                sent = c.sticker_sent[side] = (ver, remote)
            out[side] = sent[1]
        c.send("stickers " + json.dumps(out))
        fx = self.cfg.get("sticker_fx") or {}
        c.send("stickerscale " + json.dumps({side: (fx.get(side) or {}).get("scale", 100) / 100 for side in out}))

    def trace_thumbs(self):
        out = {}
        for t in list(self.cfg.get("traces") or []):
            try:
                with open(self.trace_thumb_path(t["id"]), "rb") as f:
                    out[t["id"]] = "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
            except OSError:
                pass
        return out

    def push_tstrip(self):
        """The tablet's tracing image panel: which side, and a thumbnail and name per image."""
        c = self.companion
        if not c.running or not c.tab:
            return
        c.send(f"tracestrip {int(self.trace_avail())} {self.trace_side()} {int(bool(self.cfg.get('trace_strip_open')))}")
        vers, out = self.trace_thumb_vers(), []
        for e in self.cfg.get("traces") or []:
            ver, sent = vers.get(e["id"], 0), c.tthumb_sent.get(e["id"])
            if ver and (not sent or sent[0] != ver):
                remote = f"{c.REMOTE}/tthumb-{e['id']}-{ver}.png"
                try:
                    with open(self.trace_thumb_path(e["id"]), "rb") as f:
                        c.tab.run(f"rm -f {c.REMOTE}/tthumb-{e['id']}-*.png; cat > {remote}", f.read())
                except Exception:
                    remote = ""
                sent = c.tthumb_sent[e["id"]] = (ver, remote)
            out.append({"id": e["id"], "name": e["name"], "thumb": sent[1] if ver and sent else ""})
        c.send("traces " + json.dumps({"active": self.cfg.get("trace_active", ""), "list": out}, separators=(",", ":")))

    def mask_changed(self):
        if not self.cfg.get("mask_on"):
            self.set("mask_on", True)  # making a mask means wanting it
        self.push_mask()
        self.push_strip()
        self.changed()

    def push_mask(self):
        """The active mask as an image on the tablet (black, alpha = how masked, contrast applied).
        Each mask's image stays there, so switching back to one needs no upload."""
        c = self.companion
        if not c.running or not c.tab:
            return
        mid, m = self.cfg.get("mask_active", ""), self.pmask
        if not mid:
            c.send("maskimg")
            return
        sent = c.mask_sent.get(mid)
        if not sent or sent[0] != m.ver:
            remote = f"{c.REMOTE}/mask-{mid}-{m.ver}.png"
            try:
                c.tab.run(f"rm -f {c.REMOTE}/mask-{mid}-*.png; cat > {remote}", m.png())
            except Exception as ex:
                c.send(f"toast Mask not sent: {ex}")
                return
            sent = c.mask_sent[mid] = (m.ver, remote)
        c.send(f"maskimg {sent[1]}")

    def push_strip(self):
        """The tablet's mask strip: which side, and a thumbnail and name per mask."""
        c = self.companion
        if not c.running or not c.tab:
            return
        c.send(f"maskstrip {int(self.strip_avail())} {self.strip_side()} {self.panel_px() / self.view_size()[0]:.4f} "
               f"{int(bool(self.cfg.get('mask_strip_open')))}")
        out = []
        for e in self.cfg["masks"]:
            m, sent = self.masks[e["id"]], c.thumb_sent.get(e["id"])
            if not sent or sent[0] != m.ver:
                remote = f"{c.REMOTE}/thumb-{e['id']}-{m.ver}.png"
                try:
                    c.tab.run(f"rm -f {c.REMOTE}/thumb-{e['id']}-*.png; cat > {remote}", m.thumb())
                except Exception:
                    remote = ""
                sent = c.thumb_sent[e["id"]] = (m.ver, remote)
            out.append({"id": e["id"], "name": e["name"], "thumb": sent[1]})
        c.send("masks " + json.dumps({"active": self.cfg.get("mask_active", ""), "list": out}, separators=(",", ":")))

    def mask_pressure(self, s, level):
        """The pen over a partly masked spot. fade: pressure scaled down by the shade (a mid grey
        halves it, so half the opacity or size in a pressure brush); gate: the shade is a pressure
        threshold, so it takes a firmer press to draw there, starting from nothing."""
        a = self.mapper.absinfo.get("PRESSURE") if self.mapper else None
        if not a or not level:
            return s
        k = float(self.cfg.get("mask_strength", 1.0))
        lo, span, f = a["min"], (a["max"] - a["min"]) or 1, min(1.0, k * level / 255)
        n = min(1.0, max(0.0, (s.pressure - lo) / span))
        if self.cfg.get("mask_mode") == "gate":
            n = 0.0 if n <= f else (n - f) / (1 - f) if f < 1 else 0.0
        else:
            n *= 1 - f
        return dataclasses.replace(s, pressure=int(round(lo + n * span)))

    def over_panel(self, s):
        """Is the pen above an open panel or a corner tab? Then it works those, not Windows."""
        if not s.in_range or not self.mapper:
            return False
        p, q = self.mapper.oriented(*self.mapper.uv(s.x, s.y))
        w, h = self.view_size()
        y = q * h
        if self.hybrid():  # the pen is a pen all over the hybrid screen
            return False
        if y >= h - TAB_PX and (1 - p) * w < TAB_PX:  # the mode tab, bottom right
            return True
        peek = getattr(self, "peek", ())
        for side in ("left", "right"):
            x = p * w if side == "left" else (1 - p) * w  # view pixels in from this side's edge
            kinds, opened = self.side_kinds(side), self.open_kind(side)
            if y < TAB_PX and 0 <= x < TAB_PX * len(kinds):
                kind = kinds[int(x // TAB_PX)]
                # Finger tap only: the pen never works that panel's tab. Pen hover: with every panel on
                # the side folded, the tab is only there while the tablet shows it ("peek")
                if not self.kind_fingers(kind) and not (self.kind_show(kind) == "hover" and not opened and side not in peek):
                    return True
            if opened and not self.kind_fingers(opened) and x < self.panel_px():
                return True
        return False

    def buttons(self):
        """Both panels' buttons as the tablet numbers them: 0-15 left, 16-31 right."""
        return (clean_buttons(self.cfg.get("panel_buttons") or DEFAULT_BUTTONS)
                + clean_buttons(self.cfg.get("panel_buttons_right") or DEFAULT_BUTTONS_RIGHT))

    def gesture_list(self):
        """The finger gestures as [gesture, what it does] rows: the tablet's gestures sheet and the
        desktop app's picture of it. Taps are listed only when they have keys."""
        mode = self.touch_mode()
        if not self.cfg.get("gestures", True) and mode not in NATIVE_TOUCH:
            return []
        if mode == "windows":
            rows = [["One finger", "Touch on the desktop" if sys.platform.startswith("linux") else "Touch in Windows"], ["Two fingers", "Scroll, pinch to zoom"]]
        elif mode == "touchpad":
            rows = [["One finger", "Move the cursor"], ["Tap", "Click"], ["Two-finger tap", "Right-click"],
                    ["Two fingers, drag", "Scroll"], ["Tap, then drag", "Hold the button down"]]
        else:
            rows = [["3 fingers, swipe left", "Undo"], ["3 fingers, swipe right", "Redo"],
                    ["2 fingers, drag", "Pan the canvas"], ["2 fingers, pinch", "Zoom"]]
            rows.append(["5 fingers, twist", "Rotate the canvas"])
            for slot, t in clean_taps(self.cfg.get("taps")).items():
                if t["keys"]:
                    rows.append([TAP_SLOTS[slot], t["t"] or keys.label(t["keys"])])
        rows.append(["5 fingers, swipe down", "Clear ink, refresh the screen"])
        return rows

    def companion_buttons(self):
        """The layout as the tablet draws it: title, second line, how a press behaves."""
        out = []
        for b in self.buttons():
            if b["kind"] == "light" and not self.model.frontlight:  # rM1 / rM2: no front light, so no Light button
                out.append({"t": "", "s": "", "kind": "none"})
                continue
            kind = {"shortcut": "tap", "clear": "local"}.get(b["kind"], b["kind"])
            sub = {"shortcut": keys.label(b["keys"]), "hold": "holds " + keys.label(b["keys"]),
                   "clear": "tablet ink", "trace": "image", "mask": "invert"}.get(b["kind"], "")
            out.append({"t": b["t"], "s": sub, "kind": kind})
        return out

    def pan_scale(self):
        """Screen pixels per tablet-screen pixel, so a two-finger drag moves the canvas 1:1."""
        if not self.mapper:
            return 1.0, 1.0
        w, h = self.view_size()
        a = self.mapper.area
        l, t, r, b = self.mapper.monitor
        axis, scale = self.mapper._fit_scale()
        sx = (r - l) / (max(0.05, a[2] - a[0]) * w) * (scale if axis == 0 else 1)
        sy = (b - t) / (max(0.05, a[3] - a[1]) * h) * (scale if axis == 1 else 1)
        return sx, sy

    def tablet_action(self, a):
        """A button or gesture on the tablet screen."""
        parts = a.split()
        if not parts:
            return
        name, arg = parts[0], parts[1] if len(parts) > 1 else ""
        if any(w.strip("+-").lower() in ("nan", "inf", "infinity") for p in parts[1:] for w in p.split(",")):
            return  # not a number any tablet screen sends; stored, it would break the settings file
        if name in KEYBOARD_ACTIONS and not self.hybrid():
            # Typing belongs to the Hybrid keyboard. In Tablet mode, or with the tablet screen not
            # running, nothing coming from the tablet may press keys of its own choosing.
            return
        if name in ("pan", "rotate", "tap", "undo", "redo", "zoomin", "zoomout", "inkcleared"):
            self.gestures_n += 1  # every step, moves too: the sample image follows them
            self.gestures_seen.append([self.gestures_n, time.time(), a])
        if name == "inkcleared":  # five fingers swiped down; the tablet cleared its own ink
            self.last_action = {"action": a, "at": time.time()}
            self.changed()
            return
        if name == "touch":  # many per second: not an action for the activity line
            self.on_touch(parts)
            return
        if name == "imode" and arg in INPUT_MODES:  # the tablet's mode tab
            self.set("input_mode", arg)
        elif name == "kbturn":  # the rotate button is gone (Ted, 2026-12-07): Hybrid follows the screen's orientation
            return
        elif name == "kbhl":  # the key-highlight toggle next to the mode tab
            with self.lock:
                self.cfg["kb_highlight"] = arg == "1"
                self.save()
            return
        elif name == "kbink":  # the show-strokes toggle next to those
            with self.lock:
                self.cfg["kb_ink"] = arg == "1"
                self.save()
            self.changed()
            return
        elif name == "kbwrite":  # the Write toggle: the pen writes text anywhere on the Hybrid screen
            if arg == "1" and self.scribe is None:
                self.companion.send("toast " + self.hw_reason())
            with self.lock:
                self.cfg["hw_write"] = arg == "1" and self.scribe is not None
                self.save()
            self.hw_apply()
            self.sync_companion()
            self.changed()
            return
        elif name == "kbswipe":  # the swipe-typing toggle next to it
            with self.lock:
                self.cfg["swipe_type"] = arg == "1"
                self.save()
            self.changed()
            return
        elif name == "padbtn":  # a finger on (1) or off (0) the left / right area under Hybrid's touchpad
            if len(parts) == 3 and arg in ("left", "right") and parts[2] in ("0", "1") and self.make_touchpad():
                self.touchpad.hold(arg, parts[2] == "1")
            return
        elif name == "key" and len(parts) == 3:  # the keyboard screen's Shift / Ctrl / Alt / Win: down 1, up 0
            self.kb_seen[arg] = [time.time(), parts[2] == "1"]
            try:
                (self.keys.down if parts[2] == "1" else lambda k: self.keys.up(k, mask=False))(arg)
            except ValueError:
                return
            return
        elif name == "swipe":  # a finger swiped across the letters: the path in key units
            self.on_swipe(parts[1] == "1", parts[2:])
            return
        elif name == "swipepick" and arg.isdigit():  # a suggestion tapped: it replaces the word just typed
            self.on_swipe_pick(int(arg))
            return
        elif name == "keytap":  # any other key on the keyboard screen (held modifiers stay held)
            self.kb_seen[arg] = [time.time(), False]
            self.swipe_space = False  # a tapped key: the next swiped word follows it directly
            if self.scribe:
                self.scribe.broke()  # and a written word gets no space before it
            custom = clean_kb_top(self.cfg.get("kb_top")).get(arg)   # an F-key replaced by a shortcut
            try:
                self.keys.combo(custom["keys"] if custom else arg)
            except ValueError:
                pass
            return
        elif name in ("press", "release") and arg.isdigit():
            btns = self.buttons()
            i = int(arg)
            if i >= len(btns):
                return
            b = btns[i]
            if b["kind"] == "shortcut" and name == "press":
                self.keys.combo(b["keys"])
            elif b["kind"] == "hold":
                (self.keys.down if name == "press" else self.keys.up)(b["keys"])
            else:
                return
        elif name == "pan":
            self.pan(parts[1:])
            if arg != "end":
                return  # moves are many; only the start and end show in the UI
        elif name == "rotate":
            self.rotate(parts[1:])
            if arg != "end":
                return
        elif name == "tap" and len(parts) == 3:
            t = clean_taps(self.cfg.get("taps")).get(f"{parts[1]}x{parts[2]}")
            if not t or not t["keys"]:
                return  # not assigned
            self.keys.combo(t["keys"])
            if self.companion.running:
                self.companion.send("toast " + (t["t"] or keys.label(t["keys"])))
        elif name in keys.SHORTCUTS:  # gestures
            self.keys.combo(keys.SHORTCUTS[name])
        elif name == "peek":  # Pen hover: a folded panel's fold button came up or went: "peek L R" (0|1 each)
            self.peek = {sd for sd, f in zip(("left", "right"), parts[1:3]) if f == "1"}
            return
        elif name == "panel":  # a fold tab: "panel left|right 0|1" (older tablet apps: "panel 0|1")
            side, flag = (arg, parts[2]) if len(parts) > 2 else ("left", arg)
            self.set("panel_open" if side == "left" else "panel_open_right", flag == "1")
        elif name == "trace" and len(parts) == 4:  # the image was moved / zoomed on the tablet
            with self.lock:
                self.cfg["trace_x"], self.cfg["trace_y"] = float(parts[1]), float(parts[2])
                self.cfg["trace_scale"] = max(0.05, min(20.0, float(parts[3])))
                self.trace_store()
                self.save()
        elif name == "maskpick" and len(parts) == 2:  # a tap in the tablet's mask strip, which then folds
            self.cfg["mask_strip_open"] = False
            self.refresh_mapper()
            self.pick_mask("" if parts[1] == "none" else parts[1])
        elif name == "paper" and len(parts) == 2 and parts[1] in PAPERS:  # the paper tile at the foot of the strip
            self.set("paper", parts[1])
        elif name == "maskstrip" and len(parts) == 2:  # its corner tab
            self.set("mask_strip_open", parts[1] == "1")
        elif name == "tracepick" and len(parts) == 2:  # a tap in the tablet's tracing image panel, which then folds
            self.cfg["trace_strip_open"] = False
            self.pick_trace("" if parts[1] == "none" else parts[1])
        elif name == "tracestrip" and len(parts) == 2:
            self.set("trace_strip_open", parts[1] == "1")
        elif name == "maskinvert":  # the strip's Invert tile or an Invert mask panel button
            if self.cfg.get("mask_active"):
                self.set("mask_invert", not self.cfg.get("mask_invert"))
                self.companion.send("toast Mask " + ("inverted" if self.cfg["mask_invert"] else "back to normal"))
            else:
                self.companion.send("toast No mask to invert")
        elif name == "traceadjust":
            self.set("trace_adjust", not self.cfg.get("trace_adjust"))
        elif name == "light":
            if not self.model.frontlight:
                self.companion.send(f"toast The {self.model.name} has no front light")
            else:  # a Light panel button: full, then back to the level before
                now = self.light_now if self.light_now is not None else self.cfg.get("light_level")
                full = now is not None and now >= 100
                self.set_light(self.light_back if full else 100)
                self.companion.send(f"toast Front light {self.light_now}%")
        elif name == "battery" and arg.isdigit():  # the tablet's battery, "battery PCT STATUS" (Ted, 2026-12-08)
            st = parts[2] if len(parts) > 2 and parts[2].replace("-", "").isalpha() else "unknown"
            self.battery = {"pct": max(0, min(100, int(arg))), "status": st[:20]}
            self.changed()
            return
        elif name == "lightset" and arg.isdigit():  # the light bar under the panel
            self.set_light(int(arg), from_tablet=True)
        elif name == "profile" and arg in ("next", "prev"):
            self.set("panel_profile", self.cfg["panel_profile"] + (1 if arg == "next" else -1))
        elif name == "pen":
            self.set_output(arg == "1")
        elif name == "snap":
            self.set("snap", arg == "1")
        else:
            return
        self.last_action = {"action": a, "at": time.time()}
        self.changed()

    def pan(self, args, scale=None):
        """Two-finger drag on the tablet: hold Space and drag with the mouse, like the hand tool.
        scale: screen pixels per unit of the offsets (the touchpad's are screen pixels already)."""
        if not args:
            return
        if args[0] == "begin":
            self.pan_space = "space" not in self.keys.held
            if self.pan_space:
                self.keys.down("space")
                time.sleep(0.03)  # let the app switch to the hand before the button goes down
            self.mouse.begin()
        elif args[0] == "end":
            self.mouse.end()
            if self.pan_space:
                time.sleep(0.02)
                self.keys.up("space")
            self.pan_space = False
        elif len(args) == 2:
            try:
                dx, dy = float(args[0]), float(args[1])
            except ValueError:
                return
            sx, sy = scale or self.pan_scale()
            self.mouse.move(int(round(dx * sx)), int(round(dy * sy)))

    ROT_RADIUS = 300  # most screen pixels from the window centre to where the rotate drag runs

    def rot_radius(self, cx, cy):
        """The drag runs a fifth of the screen's short side above the centre (at most ROT_RADIUS):
        a fixed 300 px reached the menus and toolbars on a 768 px tall screen."""
        for l, t, r, b in getattr(self, "monitors", None) or []:
            if l <= cx < r and t <= cy < b:
                return int(max(60, min(self.ROT_RADIUS, 0.2 * min(r - l, b - t))))
        return self.ROT_RADIUS

    def rotate(self, args):
        """Five-finger twist: hold the rotate key and drag around the window centre by the same
        angle (Photoshop's Rotate View, Krita's Shift+Space drag). The cursor goes back after."""
        if not args:
            return
        if args[0] == "begin":
            spec = self.cfg.get("rotate_keys") or "r"
            try:
                names = keys.parse(spec)
            except ValueError:
                names = ["r"]
            self.rot_pressed = [n for n in names if n not in self.keys.held]
            if self.rot_pressed:
                self.keys.down("+".join(self.rot_pressed))
                time.sleep(0.05)  # let the app switch tools before the button goes down
            self.rot_back = self.mouse._cursor()
            self.rot_c = keys.foreground_center()
            cx, cy = self.rot_c
            self.rot_r = self.rot_radius(cx, cy)
            self.mouse.begin_at(cx, cy - self.rot_r)
        elif args[0] == "end":
            if getattr(self, "rot_c", None) is None:
                return
            self.mouse.end()
            if self.rot_pressed:
                time.sleep(0.02)
                self.keys.up("+".join(self.rot_pressed))
            self.mouse.goto(*self.rot_back)
            self.rot_c = None
            self.rot_pressed = []
        else:
            if getattr(self, "rot_c", None) is None:
                return
            try:
                a = math.radians(float(args[0]) - 90)
            except ValueError:
                return
            cx, cy = self.rot_c
            r = getattr(self, "rot_r", self.ROT_RADIUS)
            x, y = cx + r * math.cos(a), cy + r * math.sin(a)
            sx, sy = self.mouse.start
            self.mouse.move(int(round(x - sx)), int(round(y - sy)))

    def snap_allowed(self, name):
        return shapes.app_allowed(name, str(self.cfg.get("snap_apps", "")).split(","))

    def on_snap(self, info, raws):
        """A stroke was snapped (raws = outline in digitizer units) or skipped (raws = None)."""
        self.snap_last = dict(info, at=time.time())
        if raws and self.companion.running and self.mapper:
            ax, ay = self.mapper.absinfo["X"], self.mapper.absinfo["Y"]
            fx = lambda v: (v - ax["min"]) / ((ax["max"] - ax["min"]) or 1)
            fy = lambda v: (v - ay["min"]) / ((ay["max"] - ay["min"]) or 1)
            pts = " ".join(f"{fx(x):.4f} {fy(y):.4f}" for x, y in raws[::2] + raws[-1:])
            self.companion.send(f"snap {info.get('pressure', 0.5):.2f} {pts}")
        self.changed()

    def save(self):
        with self.lock:  # every save, whoever calls it: two at once could interleave their writes
            if self.cfg_problem == "unreadable":
                return  # the unreadable file stays as it is until the user decides (cfg_answer)
            cfg = rt.load_config()
            if rt.config_state["problem"] == "unreadable":  # it went bad while the app was running
                self.cfg_kept = rt.set_aside_config()
                cfg = {}
            cfg["gui"] = {k: self.cfg[k] for k in DEFAULTS if k in self.cfg}
            if self.calibration is not None:
                cfg["calibration"] = self.calibration
            else:
                cfg.pop("calibration", None)  # e.g. a Move plugged in after a Paper Pro: kept in "calibrations"
            cfg["calibrations"] = self.calibrations
            try:
                rt.save_config(cfg)
            except OSError as ex:
                print("settings not saved:", ex, flush=True)

    def cfg_answer(self, fresh):
        """The answer to "the settings file can't be read": start afresh (the file is moved aside
        and kept) or, with fresh false, just dismiss the note that the backup was used."""
        with self.lock:
            if self.cfg_problem == "unreadable" and fresh:
                self.cfg_kept = rt.set_aside_config()
                self.cfg_problem = ""
                self.save()
            elif self.cfg_problem == "backup":
                self.cfg_problem = ""
        self.changed()

    def kb_turned(self):
        """Hybrid turned a quarter against the tablet screen. Never since 0.16.0 (Ted, 2026-12-07): Hybrid
        follows the screen's own orientation (companion_rot), so an upright keyboard needs the tablet
        set upright. The turned code paths stay for that reason only."""
        return False

    def build_mapper(self, absinfo):
        cal = self.calibration or {}
        area, turn = tuple(self.effective_area()), self.kb_turned()
        if turn:  # the same rectangle of the glass, in the held frame's axes (see Mapper.held)
            x0, y0, x1, y1 = area
            area = (y0, 1 - x1, y1, 1 - x0)
        mon = self.monitors[min(int(self.cfg["monitor"]), len(self.monitors) - 1)]
        fit = self.cfg["fit"]
        if self.hybrid():
            # Hybrid has its own Fit: Whole tablet unless Fill is chosen, never Stretch, landscape or
            # upright (Ted, 2026-12-05: upright, Stretch pulled every stroke 2.4 times wider).
            fit = "crop" if self.cfg.get("hybrid_fit") == "crop" else "letterbox"
        return rt.Mapper(absinfo=absinfo, monitor=mon, orientation=self.cfg["orientation"], fit=fit,
                         swap=cal.get("swap", False), flip_u=cal.get("flip_u", False), flip_v=cal.get("flip_v", False),
                         homography=cal.get("homography"), correction=cal.get("correction"), aspect=cal.get("aspect"),
                         pressure_gamma=float(self.cfg["gamma"]), pressure_threshold=float(self.cfg["threshold"]),
                         area=area, turn=turn, edge_lift=bool(self.cfg["edge_lift"]),
                         invert_tilt_y=(self.pen or {}).get("invert_tilt_y", True),
                         panel_aspect=self.model.aspect)

    def refresh_mapper(self):
        absinfo = (self.pen or {}).get("abs") or {"X": {"min": 0, "max": 11180}, "Y": {"min": 0, "max": 15340},
                                                  "PRESSURE": {"min": 0, "max": 4096}}
        self.mapper = self.build_mapper(absinfo)
        if self.worker and self.worker.translator:
            self.worker.translator.m = self.mapper  # takes effect on the next pen report
        if self.worker and self.worker.snapper:
            self.worker.snapper.m = self.mapper

    def reset_peak(self):
        self.peak = 0

    # ------------------------------------------------------------------ connection

    def _watch(self):
        """Plug-and-play: notice the USB link coming and going, connect when it appears."""
        while not self._stop.is_set():
            host = self.cfg["host"]
            if self.connected or (self.worker and self.worker.is_alive()):
                # The live session is proof enough; don't poke the tablet. A session still logging
                # in counts too: working the link out afresh here forgot that it was reached over
                # Wi-Fi ("Connect over Wi-Fi automatically" knocks only every 10 s), so a Wi-Fi
                # session was shown, and handled, as a cable one.
                link, ssh = True, True
                self.cable_watch(host)
            else:
                # 10.11.99.x is the tablet's USB network; any other address (SSH over Wi-Fi)
                # can only be found by knocking.
                link = usb_link(host) if host.startswith("10.11.99.") else port_open(host, 22)
                ssh = link and port_open(host, 22)
                self.via = "usb" if ssh else ""
                # Wi-Fi connects after Connect is pressed (wifi_go), or by itself with "Connect over
                # Wi-Fi automatically" (knocking more slowly: each knock starts an SSH process there)
                auto = (self.cfg.get("wifi_auto") and self.cfg["onboarded"] and not self.manual_off
                        and not self.wifi_go and time.time() >= self.retry_at)
                if auto and not ssh and self.cfg.get("wifi") and self.cfg.get("wifi_host") and time.time() >= self.wifi_knock:
                    self.wifi_knock = time.time() + 10
                    self.wifi_up = port_open(self.cfg["wifi_host"], 22, 0.5)
                    if self.wifi_up:
                        link = ssh = True
                        self.via = "wifi"
                        self.wifi_lost = 0
                    # no search for a moved tablet here: that scans the whole local network, and this
                    # branch runs unasked on whatever network the PC is on. Connect starts the search.
                elif not ssh and self.cfg.get("wifi") and self.cfg.get("wifi_host") and self.wifi_go:
                    if time.time() > self.wifi_go and not self.wifi_up:
                        self.wifi_go = 0
                        self.set_status("error", f"The tablet didn't answer on Wi-Fi (last seen at {self.cfg['wifi_host']}). "
                                        "Check it's awake and on the same network as this computer, then press Connect again.")
                    elif time.time() >= self.wifi_knock:  # each knock starts an SSH server process there
                        self.wifi_knock = time.time() + 3
                        self.wifi_up = port_open(self.cfg["wifi_host"], 22, 0.5)
                    if self.wifi_up:
                        link = ssh = True
                        self.via = "wifi"
                        self.wifi_lost = 0
                    else:
                        self.maybe_search_wifi()
            if (self.connected and self.via == "wifi" and self.cfg.get("cable_switch") and host.startswith("10.11.99.")
                    and usb_link(host) and port_open(host, 22)):
                # the cable went in during a Wi-Fi session: move to USB (the watch connects it next
                # round). The tablet screen stays up and the cable session joins it.
                print("cable in: switching from Wi-Fi to USB", flush=True)
                self.companion.handover()
                w, self.worker = self.worker, None
                if w:
                    w.shutdown()
                self.output_on = False
                self.cal = None
                self.via = ""
                self.wifi_up = False
                self.link = self.ssh_port = False   # so the watch sees the cable as new and connects it
                self._stop.wait(1.0)
                continue
            if (link, ssh) != (self.link, self.ssh_port):
                self.link, self.ssh_port = link, ssh
                if not link:
                    self.manual_off = False  # unplugged: the next plug-in connects again
                    self.retry_at = 0
                    self.pair = None  # the question was about that tablet
                    if not self.connected:
                        self.set_status("idle", "Waiting for the tablet: plug in the USB cable" + (
                            ", or press Connect to use Wi-Fi" if self.cfg.get("wifi") else ""))
                self.changed()
            if (ssh and self.cfg["onboarded"] and (self.cfg["auto_connect"] or self.via == "wifi" or self.cfg.get("cable_switch"))
                    and not self.manual_off and not self.pair
                    and time.time() >= self.retry_at and not (self.worker and self.worker.is_alive())):
                self.connect()
            self._stop.wait(1.0)

    def cable_watch(self, host):
        """During a Wi-Fi session: tell the tablet when the cable goes in or out (Ted, 2026-12-06).
        Asks this PC's routing table only. With Follow the cable a plugged-in cable takes the
        session over instead, and that session announces itself."""
        if self.via != "wifi" or not self.connected or not host.startswith("10.11.99."):
            self.cable_seen = None
            return
        cable, seen = usb_link(host), getattr(self, "cable_seen", None)
        self.cable_seen = cable
        if seen is None or cable == seen or (cable and self.cfg.get("cable_switch")):
            return
        self.companion.send("say Cable connected" if cable else "say Cable disconnected")

    LINGER = 30  # seconds; the PC looks for the tablet on Wi-Fi for 25 s after the cable is pulled

    def linger_s(self):
        """How long the tablet screen waits for a PC that went silent before it hands back to the
        notebook app. With Follow the cable and Wi-Fi set up, this PC comes back over the other
        link, and the screen stays for it."""
        follow = self.cfg.get("cable_switch") and self.cfg.get("wifi") and self.cfg.get("wifi_host")
        return self.LINGER if follow else 0

    def link_words(self):
        """What the tablet shows when its screen starts: how this session reaches it."""
        note, self.link_note = getattr(self, "link_note", ""), ""
        return note or ("Wi-Fi connected" if self.via == "wifi" else "Cable connected")

    def open_tablet(self):
        """Log in to the tablet. Wherever it answers, cable included, it must show the SSH key this
        app paired with: an address alone proves nothing (a VPN or another network can use the
        cable's 10.11.99.x range). A different key stops here and the page asks: Pair or Ignore."""
        errors = []
        wifi = self.via == "wifi"
        pinned = self.cfg.get("host_key") or ""
        if wifi and not pinned:
            raise PermissionError("Wi-Fi needs one cable connection first, to learn the tablet's SSH key")
        # The app's own key and, if one is set, the Key file. Never the user's other keys or the
        # SSH agent: offering those tells whatever answers which keys this user holds.
        keys = [k for k in (self.cfg["key"], APP_KEY if os.path.exists(APP_KEY) else None) if k]
        if not keys:
            raise PermissionError("no login key yet")
        import paramiko
        host = self.cfg["wifi_host"] if wifi else self.cfg["host"]
        first = ""
        if not pinned:
            # Never paired (or settings from before pairing existed). The cable's own address on a
            # USB adapter is taken as the tablet, once, and its key is pinned from here on.
            # Anything else has to be confirmed on the page.
            first = ssh_host_key(host) or ""
            if not first:
                raise TimeoutError("timed out")
            if not (host.startswith("10.11.99.") and usb_link(host) and usb_adapter(host) is not False):
                raise UnknownTablet(first, known=False)
        for key in keys:
            try:
                tab = rt.Tablet(host, self.cfg["user"], None, keyfile=key,
                                host_key=pinned or first, patient=wifi)
                info = tab.install_helper()
                if first:
                    with self.lock:
                        self.cfg.update(host_key=first, paired_at=time.strftime("%Y-%m-%d"))
                        self.save()
                    print("paired with the tablet on the cable:", key_fingerprint(first), flush=True)
                return tab, info
            except paramiko.BadHostKeyException as ex:
                if wifi:
                    raise
                raise UnknownTablet(f"{ex.key.get_name()} {ex.key.get_base64()}", known=True)
            except paramiko.AuthenticationException as ex:
                errors.append(ex)
            except paramiko.SSHException as ex:
                if "no authentication methods" in str(ex).lower() or "not a valid" in str(ex).lower():
                    errors.append(ex)
                else:
                    raise
        raise PermissionError("the tablet refused the login key")

    def pair_answer(self, accept):
        """The answer to "Different tablet on the cable". Pair: this tablet's key replaces the
        pinned one (Wi-Fi goes off: the address and the switch belonged to the other tablet).
        Ignore: nothing changes, and the app leaves the cable alone until it is plugged in again."""
        with self.lock:
            p, self.pair = self.pair, None
            if not p:
                return
            if accept:
                if not (self.via == "usb" and ssh_host_key(p["host"]) == p["key"]):
                    self.set_status("error", "The tablet on the cable changed before pairing. Unplug it and plug it in again.")
                    return
                self.cfg.update(host_key=p["key"], paired_at=time.strftime("%Y-%m-%d"), wifi=False, wifi_host="",
                                wifi_off_pending=False)
                self.save()
                print("paired with a different tablet:", p["fp"], flush=True)
            else:
                self.manual_off = True
                self.set_status("idle", "Ignored. That tablet is not paired. Unplug it, or press Connect to be asked again.")
        self.changed()
        if accept:
            self.connect()

    def forget_tablet(self):
        """Unpair: take this computer's key off the tablet (when it is connected), switch its SSH
        over Wi-Fi off, delete the key here and forget the tablet's own key and address."""
        removed = False
        tab = self.worker.tab if self.connected and self.worker else None
        pub = ""
        try:
            with open(APP_KEY + ".pub") as f:
                pub = " ".join(f.read().split()[:2])
        except OSError:
            pass
        if tab and pub:
            try:
                quoted = pub.replace("'", "")
                tab.run(f"f=/home/root/.ssh/authorized_keys; [ -f $f ] && grep -vF '{quoted}' $f > $f.new; "
                        f"[ -f $f.new ] && cat $f.new > $f && rm -f $f.new; " + self.SSH_WLAN.format("off") + " || true")
                removed = True
            except Exception as ex:
                print("forget: the key stays on the tablet:", ex, flush=True)
        self.disconnect()
        for path in (APP_KEY, APP_KEY + ".pub"):
            try:
                os.remove(path)
            except OSError:
                pass
        with self.lock:
            self.cfg.update(host_key="", paired_at="", wifi=False, wifi_host="", wifi_off_pending=False, onboarded=False)
            self.save()
        self.changed()
        return {"ok": True, "removed": removed,
                "text": "Forgotten. This computer's key is off the tablet and deleted here." if removed else
                        "Forgotten here. The tablet wasn't connected, so this computer's key is still in its "
                        "authorized_keys file; a factory reset or the next pairing replaces nothing there."}

    def explain(self, ex):
        msg = str(ex) or ex.__class__.__name__
        if ex.__class__.__name__ == "BadHostKeyException" or "not found in known_hosts" in msg:
            return ("Something at the tablet's Wi-Fi address answered with a different SSH key, so the app didn't "
                    "log in. If the tablet was reset, plug it in once to pair it again.")
        if isinstance(ex, UnknownTablet):
            return "Different tablet on the cable" if ex.known else "New tablet: confirm it to pair"
        if isinstance(ex, PermissionError):
            return "The tablet didn't accept this computer's key. Open Setup and repeat the password step."
        if isinstance(ex, (socket.timeout, TimeoutError, ConnectionRefusedError)) or "timed out" in msg:
            return "The tablet stopped answering. Check the cable and that the tablet is awake."
        return f"Connection problem: {msg}"

    def connect(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return
            if not self.ssh_port and self.cfg.get("wifi") and self.cfg.get("wifi_host"):
                # no cable: look for the tablet on Wi-Fi for a while; _watch connects when it answers
                self.manual_off = False
                self.wifi_go = time.time() + 25
                self.wifi_knock = self.wifi_lost = self.wifi_search_at = 0
                self.wifi_up = False
                self.set_status("connecting", "Looking for the tablet on Wi-Fi…")
                return
            self.manual_off = False
            self.retry_at = 0
            self.worker = Worker(self)
            self.worker.start()

    def disconnect(self):
        self.manual_off = True
        self.wifi_go = 0
        self.companion.stop()
        w, self.worker = self.worker, None
        if w:
            w.shutdown()
        self.output_on = False
        self.cal = None
        self.set_status("idle", "Disconnected. Press Connect, or unplug and plug in again.")

    def set_model(self, model):
        """The connected reMarkable: its screen, its size in mm and what it has (devices.py).
        Each model keeps its own calibration: a Paper Pro's doesn't fit a Move."""
        cal = getattr(self, "calibration", None)
        if cal and cal.get("model") != model.key:
            self.calibrations[cal["model"]] = cal
            self.calibration = None
        if not getattr(self, "calibration", None) and model.key in getattr(self, "calibrations", {}):
            self.calibration = self.calibrations.pop(model.key)
        if cal is not self.calibration and hasattr(self, "cfg"):  # swapped: the cursor direction goes with it
            pos = POSITIONS.get(self.position() or "")
            if (self.calibration or {}).get("homography"):
                self.cfg["orientation"] = "as-calibrated"
            elif pos:
                self.cfg["orientation"] = pos["orientation"]
        self.model = model
        rt.PANEL_MM = model.panel_mm  # calibration size and shapes work in the panel's mm

    def on_connected(self, info, pen):
        self.info, self.pen = info, pen
        model = devices.detect(info)
        self.set_model(model)
        if self.cfg.get("model") != model.key:
            self.cfg["model"] = model.key
            self.save()
        self.refresh_mapper()
        self.set_status("connected", "Connected over Wi-Fi" if self.via == "wifi" else "Connected")
        if self.via == "usb" and self.worker and self.worker.tab:
            threading.Thread(target=self.cable_chores, args=(self.worker.tab,), daemon=True).start()
        if self.cfg["auto_output"]:
            self.output_on = True
        if self.worker:  # the tablet screen is part of the app, not an option
            self.start_screen(self.worker)
        self.changed()

    HANDOVER = 4.0  # seconds between one tablet screen session ending and the next starting

    def start_screen(self, w):
        threading.Thread(target=self.screen_up, args=(w,), daemon=True).start()

    def screen_up(self, w, wait=time.sleep):
        """Start the tablet screen for session `w`. A session that begins right after another ended
        (the cable going into a Wi-Fi session, a quick Disconnect and Connect) waits out the
        hand-over instead of going without a screen: Companion.start refuses inside that gap, and
        it used to be asked once only, so the app said Connected while the tablet showed its
        notebooks (Ted, 2026-12-06). If the tablet says the old session still holds the screen,
        it is asked again."""
        for attempt in range(8):   # long enough for a screen nobody joined to give up (20 s) and hand back
            gap = self.HANDOVER - (time.time() - self.companion.started_at)
            if gap > 0:
                wait(gap + 0.1)
            if self.worker is not w or w.stop_flag.is_set() or not w.tab or self.companion.running:
                return
            try:
                self.companion.start(w.tab)
            except Exception as ex:
                self.set_status("connected", f"Connected, but the tablet screen didn't start: {ex}")
                return
            wait(3.0)  # run.sh answers a refusal within a second
            if not self.companion.refused:
                return
            print(f"tablet screen: the last session still held the screen, asking again ({attempt + 1})", flush=True)

    # ------------------------------------------------------------------ Wi-Fi

    WLAN_IP = "ip -4 -o addr show wlan0 2>/dev/null"
    SSH_WLAN = "command -v rm-ssh-over-wlan >/dev/null && rm-ssh-over-wlan {}"

    @staticmethod
    def wlan_ip(out):
        """The address in `ip -4 -o addr show wlan0` output, or ""."""
        for word in out.decode(errors="replace").split():
            if word.count(".") == 3 and "/" in word:
                return word.split("/")[0]
        return ""

    def maybe_search_wifi(self):
        """The tablet's Wi-Fi address has been silent a while: the router may have given it a new
        one. Look for it (by its pinned key) at most once a minute. Only called while a Connect
        press is waiting for the tablet (wifi_go), never from the automatic Wi-Fi knocking."""
        now = time.time()
        self.wifi_lost = self.wifi_lost or now
        if (now - self.wifi_lost < 2 or now < self.wifi_search_at or not self.cfg.get("host_key")
                or (self.wifi_search and self.wifi_search.is_alive())):
            return
        self.wifi_search_at = now + 60
        old, key = self.cfg["wifi_host"], self.cfg["host_key"]

        def run():
            ip = find_tablet(key, old)
            if ip and self.cfg.get("wifi") and self.cfg.get("wifi_host") == old:
                print(f"wifi: tablet moved from {old} to {ip}", flush=True)
                with self.lock:
                    self.cfg["wifi_host"] = ip
                    self.save()
                self.wifi_knock = self.wifi_lost = 0
                self.changed()
        self.wifi_search = threading.Thread(target=run, daemon=True)
        self.wifi_search.start()

    def cable_chores(self, tab):
        """On every cable connection: keep the tablet's Wi-Fi address current (or switch SSH over
        Wi-Fi off there, if that was asked while it was away). The tablet is the paired one: the
        login checked its key (open_tablet), and nothing here changes that pin."""
        try:
            changed = {}
            if tab.server_key() != self.cfg.get("host_key"):
                return
            if self.cfg.get("wifi_off_pending"):
                tab.run(self.SSH_WLAN.format("off"))
                changed["wifi_off_pending"] = False
            elif self.cfg.get("wifi"):
                ip = self.wlan_ip(tab.run(self.WLAN_IP)[1])
                if ip and ip != self.cfg.get("wifi_host"):
                    changed["wifi_host"] = ip
            if changed:
                with self.lock:
                    self.cfg.update(changed)
                    self.save()
                self.changed()
        except Exception as ex:
            print("cable chores:", ex, flush=True)

    def set_wifi(self, on):
        """Switch connecting over Wi-Fi on (over the cable: turns on the tablet's SSH over Wi-Fi with
        reMarkable's rm-ssh-over-wlan, learns its address and pins its key) or off."""
        tab = self.worker.tab if self.connected and self.worker else None
        if on:
            if not tab or self.via != "usb":
                return {"ok": False, "text": "Plug the tablet in with the cable first: Wi-Fi is switched on over it."}
            try:
                code, _, err = tab.run(self.SSH_WLAN.format("on") + " || true")
                ip = self.wlan_ip(tab.run(self.WLAN_IP)[1])
                key = tab.server_key()
            except Exception as ex:
                return {"ok": False, "text": self.explain(ex)}
            if not ip:
                return {"ok": False, "text": "The tablet isn't on Wi-Fi. Connect it to your network on the tablet, then try again."}
            with self.lock:
                self.cfg.update(wifi=True, wifi_host=ip, host_key=key, wifi_off_pending=False)
                self.save()
            self.changed()
            ok = any(port_open(ip, 22, 1.0) or time.sleep(1) for _ in range(5))
            return {"ok": True, "text": f"Wi-Fi is on. Unplug the cable, then press Connect over Wi-Fi on Home (the tablet is at {ip})." if ok else
                    f"Wi-Fi is on, but {ip} isn't answering from this computer yet. Is it on the same network?"}
        off_now = False
        if tab:
            try:
                tab.run(self.SSH_WLAN.format("off") + " || true")
                off_now = True
            except Exception:
                pass
        with self.lock:
            self.cfg.update(wifi=False, wifi_off_pending=not off_now)
            self.save()
        self.changed()
        if self.via == "wifi":
            threading.Thread(target=self.disconnect, daemon=True).start()
        return {"ok": True, "text": "Wi-Fi is off." if off_now else
                "Wi-Fi is off here. The tablet still takes Wi-Fi logins until it's next plugged in, when the app switches that off."}

    def on_disconnected(self, worker):
        if self.scribe:
            self.scribe.reset()
        if self.touchpad:
            self.touchpad.mute()  # the pad's own canvas drag ends here too
        self.mouse.end()
        self.keys.release_all()  # never leave Ctrl/Alt/Shift/Space (or a pan drag) held down
        if self.touchpad:
            self.touchpad.release_holds()  # nor a mouse button from the pad's button areas
        if worker is self.worker or self.worker is None:
            # not when a newer session has the screen already (the old one of a hand-over ending late)
            self.companion.chan = None
        if worker is self.worker:
            self.output_on = False
            self.cal = None
            host = self.cfg["host"]
            if self.via == "wifi" or (host.startswith("10.11.99.") and not usb_link(host)):
                self.link = self.ssh_port = self.wifi_up = False
                self.wifi_knock = time.time() + 3
            if self.via == "wifi":
                self.wifi_go = 0  # Wi-Fi reconnects on a button press (or by itself with wifi_auto)
            elif (self.via == "usb" and self.cfg.get("cable_switch") and self.cfg.get("wifi") and self.cfg.get("wifi_host")
                    and not self.link and not self.manual_off):
                # unplugged: carry on over Wi-Fi, as if Connect were pressed
                print("cable out: switching from USB to Wi-Fi", flush=True)
                self.link_note = "Cable out, Wi-Fi connected"   # what the Wi-Fi session will say on the tablet
                self.wifi_go = time.time() + 25
                self.wifi_knock = self.wifi_lost = self.wifi_search_at = 0
                self.wifi_up = False
                self.set_status("connecting", "Cable out: looking for the tablet on Wi-Fi…")
                self.changed()
                return
            if self.status[0] not in ("error", "ask") and not self.manual_off:
                self.set_status("idle", "Tablet disconnected" if self.link else
                                "Wi-Fi connection lost. The notebook app is back on the tablet." if self.via == "wifi" else
                                "Tablet unplugged. The notebook app is back on the tablet.")
        self.changed()

    def want_grab(self):
        """Grab the pen away from xochitl only while calibrating without the tablet screen (so
        taps don't open its menus). Never while the screen runs: xochitl is stopped then, and a
        grab would starve the screen's own pen reader. With the screen closed from the tablet
        (power button), the notebooks are meant to work, so the pen is left to them."""
        return self.cal is not None and not self.companion.running

    def make_pen(self):
        if sys.platform.startswith("linux"):
            import linuxinput
            if not linuxinput.available():
                self.output_on = False
                self.set_status("error", "No access to /dev/uinput, so the pen can't be created. "
                                "Settings → Pen device → Allow (asks for your password once).")
                return None
            try:
                return linuxinput.LinuxPen()
            except Exception as ex:
                self.output_on = False
                self.set_status("error", f"Couldn't create the virtual pen: {ex}")
                return None
        if sys.platform != "win32":
            return NullPen()
        try:
            return rt.WindowsPen(feedback=self.cfg["feedback"])
        except Exception as ex:
            self.output_on = False
            self.set_status("error", f"Windows refused to create the pen: {ex}")
            return None

    def set_output(self, on):
        self.output_on = bool(on) and self.connected
        self.sync_companion()
        self.changed()

    # ------------------------------------------------------------------ tablet screen

    def restart_screen(self):
        """Bring the tablet screen back after it was closed on the tablet (power button) or
        didn't start; it always starts by itself on connecting."""
        if self.worker and self.worker.tab:
            self.start_screen(self.worker)
        self.changed()

    # ------------------------------------------------------------------ front light

    def apply_light(self):
        """On screen start: set the saved level, or read the tablet's own one."""
        lvl = self.companion.light(self.cfg.get("light_level"))
        self.light_now = lvl
        if lvl is not None:
            self.companion.send(f"light {lvl}")
        self.changed()

    def set_light(self, pct, from_tablet=False):
        """Front light in percent. From the tablet, the screen app already set it itself."""
        pct = max(0, min(100, int(round(float(pct)))))
        if pct < 100:
            self.light_back = pct
        with self.lock:
            self.cfg["light_level"] = pct
            self.save()
        self.light_now = pct
        if not from_tablet and self.companion.running and self.model.frontlight:
            self.companion.send(f"light {pct}")
            threading.Thread(target=self.companion.light, args=(pct,), daemon=True).start()
        self.changed()

    def position(self):
        """The chosen desk position, or the one the calibration implies, or None."""
        for key, p in POSITIONS.items():
            if p["name"] == self.cfg.get("companion_rot"):
                return key
        if self.calibration:
            rot = self.calibrated_rotation()
            return next((k for k, p in POSITIONS.items() if p["rot"] == rot), None)
        return None

    def calibrated_rotation(self):
        c = self.calibration or {}
        key = (bool(c.get("swap")), bool(c.get("flip_u")), bool(c.get("flip_v")))
        return {(False, False, False): 0, (True, True, False): 3, (True, False, True): 1,
                (False, True, True): 2}.get(key)

    def position_mismatch(self):
        pos = self.position()
        if not pos or not (self.calibration or {}).get("homography"):
            return False
        return POSITIONS[pos]["rot"] != self.calibrated_rotation()

    def set_position(self, key):
        p = POSITIONS.get(key)
        if not p:
            return
        with self.lock:
            self.cfg["companion_rot"] = p["name"]
            if not (self.calibration or {}).get("homography"):
                self.cfg["orientation"] = p["orientation"]  # right direction even before calibrating
            self.refresh_mapper()
            self.save()
        self.sync_companion()
        self.changed()

    def companion_rotation(self):
        """Quarter turns for the tablet screen; 'Match calibration' reads it from how the
        calibrated frame sits on the digitizer (digitizer axes run with the panel's pixels)."""
        rot = ROTATIONS.get(self.cfg.get("companion_rot"))
        if rot is not None:
            return rot
        return self.calibrated_rotation() or 0

    def sync_companion(self):
        c = self.companion
        if not c.running:
            return
        self.refresh_mapper()  # the panel's share of the tablet depends on mode and rotation
        c.send(f"rot {self.companion_rotation()}")
        c.send(f"imode {self.cfg.get('input_mode', 'tablet')} {int(self.kb_turned())} {int(bool(self.cfg.get('kb_highlight')))} {int(bool(self.cfg.get('swipe_type', True)))} {int(bool(self.cfg.get('kb_ink')))} {int(self.hw_on('all'))} {int(self.hw_on('pad'))} {int(bool(self.cfg.get('hw_enabled')))}")
        c.send("kbtop " + json.dumps(kb_top_labels(self.cfg.get("kb_top"))))
        self.push_stickers()
        shown = self.panel_shown()
        if self.model.panel_cols != 2:  # sent only then, so the other models' tablet screen is as before
            c.send(f"cols {self.model.panel_cols}")
        c.send(f"panel {self.cfg.get('panel', 'left') if shown else 'off'} {self.panel_px() / self.view_size()[0]:.4f}")
        c.send(f"panelopen {int(self.panel_open('left'))} {int(self.panel_open('right'))}")
        self.peek = set()  # the tablet hides the fold buttons again on "panelshow"
        c.send(f"panelshow {self.kind_show('keys')} {self.kind_show('mask')} {self.kind_show('trace')}")
        c.send("fingersonly " + " ".join("1" if self.kind_fingers(k) else "0" for k in ("keys", "mask", "trace")))
        # In Windows touch and touchpad mode the tablet must keep passing fingers on: its own gestures
        # are off there anyway (nativeTouch), and "gestures 0" would mute every contact.
        native = self.touch_mode() in NATIVE_TOUCH
        c.send(f"gestures {int(bool(self.cfg.get('gestures', True)) or native)} {int(self.cfg.get('swipe_step', 100))} "
               f"{float(self.cfg.get('palm_size', 0))} {int(native)}")
        c.send("buttons " + json.dumps(self.companion_buttons(), separators=(",", ":")))
        c.send("gesturelist " + json.dumps(self.gesture_list(), separators=(",", ":")))
        profs = self.cfg["panel_profiles"]
        c.send(f"profile {self.cfg['panel_profile']} {len(profs)} {profs[self.cfg['panel_profile']]['name']}")
        c.send("area " + " ".join(f"{a:.4f}" for a in self.effective_area()))
        c.send(f"fade {int(self.cfg['trail_ms'])}")
        c.send(f"state pen {int(self.output_on)} snap {int(bool(self.cfg.get('snap')))}")
        c.send(f"linger {self.linger_s()}")
        if self.model.frontlight and self.light_now is not None:
            c.send(f"light {self.light_now}")
        c.send(f"paper {self.cfg.get('paper', 'plain')} {float(self.cfg.get('paper_mm', 5)) * self.model.px_per_mm:.1f}")
        try:
            remote = c.trace_remote(self.cfg.get("trace_file"), self.cfg.get("trace_active") or "x")
        except Exception as ex:
            remote = ""
            c.send(f"toast Tracing image not sent: {ex}")
        c.send(f"trace {float(self.cfg['trace_opacity']):.2f} {float(self.cfg['trace_scale']):.4f} "
               f"{float(self.cfg['trace_x']):.1f} {float(self.cfg['trace_y']):.1f} {remote}")
        c.send(f"traceadjust {int(bool(self.cfg.get('trace_adjust')) and bool(remote))}")
        c.send(f"mask {int(bool(self.cfg.get('mask_on')))} {int(bool(self.cfg.get('mask_invert')))}")
        self.push_mask()
        self.push_strip()
        self.push_tstrip()
        c.send("status Connected to PC. Pen " + ("on" if self.output_on else "off")
               + (", shapes on" if self.cfg.get("snap") else ""))
        if self.cal is not None:
            c.send("mode targets")
            c.send(f"next {self.cal_number(self.cal['mode'], len(self.cal['taps']))}")
        else:
            c.send("mode ink")

    # ------------------------------------------------------------------ calibration

    def cal_targets(self, mode):
        m = CAL_MODES[mode]
        if m["numbers"] is None:
            return rt.grid_targets(4, 0.0)
        grid = rt.grid_targets(9, m["inset"])
        return [grid[n - 1] for n in m["numbers"]]

    def cal_number(self, mode, i):
        nums = CAL_MODES[mode]["numbers"]
        return nums[i] if nums and i < len(nums) else 0

    def cal_prompt(self, mode, i):
        nums = CAL_MODES[mode]["numbers"]
        if nums:
            if i >= len(nums):
                return "Done"
            return f"Tap the centre of crosshair {nums[i]} ({TARGET_NAMES[nums[i] - 1]})"
        return f"Tap the {CORNER_NAMES[min(i, 3)]} corner of the screen"

    def start_calibration(self, mode):
        if mode not in CAL_MODES or not self.connected:
            return
        self.cal = {"mode": mode, "taps": []}
        self.cal_result = None
        self.sync_companion()
        self.changed()

    def cancel_calibration(self):
        self.cal = None
        self.sync_companion()
        self.changed()

    def on_tap(self, raw):
        cal = self.cal
        if cal is None:
            return
        cal["taps"].append(raw)
        targets = self.cal_targets(cal["mode"])
        if len(cal["taps"]) < len(targets):
            self.companion.send(f"next {self.cal_number(cal['mode'], len(cal['taps']))}")
            self.changed()
            return
        self.cal = None
        try:
            result = rt.grid_calibration(self.pen["abs"], cal["taps"][:len(targets)], targets)
        except ValueError as ex:
            self.cal_result = {"ok": False, "text": f"That didn't work: {ex}. Please try again."}
            self.sync_companion()
            self.changed()
            return
        result["device"] = self.pen["name"]
        result["model"] = self.model.key
        result["date"] = time.strftime("%Y-%m-%d %H:%M")
        self.calibration = result
        self.cfg["orientation"] = "as-calibrated"  # the taps already capture how the tablet sits
        res = result.get("residual_mm") or []
        worst = max(range(len(res)), key=lambda k: res[k]) if res else None
        text = "Calibrated."
        if worst is not None and res[worst] > 2.0:
            text += f" Point {worst + 1} was {res[worst]:.1f} mm off; probably a mis-tap, consider redoing it."
        self.cal_result = {"ok": True, "text": text}
        self.save()
        self.refresh_mapper()
        self.sync_companion()
        self.changed()

    # ------------------------------------------------------------------ setup (onboarding)

    def install_key(self, password):
        """One-time: log in with the tablet's password, add this computer's key, verify the key
        works, and pin the tablet's own SSH key (that is the pairing). The password is used once
        and never stored. It is only ever sent down the cable: the address must be the cable's
        and reached through a USB adapter, and the login goes to the very key that was seen
        first, so nothing else can take the password in between."""
        import paramiko
        host = self.cfg["host"]
        if not (host.startswith("10.11.99.") and usb_link(host)) or usb_adapter(host) is False:
            return {"ok": False, "text": "Plug the tablet in with its USB cable first. The password is only sent "
                                         "over the cable, never over Wi-Fi or another network."}
        seen = ssh_host_key(host)
        if not seen:
            return {"ok": False, "text": "The tablet stopped answering. Check the cable and that the tablet is awake."}
        pub = ensure_app_key()
        try:
            tab = rt.Tablet(host, self.cfg["user"], password, host_key=seen)
        except paramiko.AuthenticationException:
            return {"ok": False, "text": "The tablet didn't accept that password. Check it on the tablet "
                                         "(it's case-sensitive) and try again."}
        except Exception as ex:
            return {"ok": False, "text": self.explain(ex)}
        try:
            quoted = pub.replace("'", "")
            code, _, err = tab.run(
                "mkdir -p /home/root/.ssh && chmod 700 /home/root/.ssh && "
                "touch /home/root/.ssh/authorized_keys && "
                f"(grep -qxF '{quoted}' /home/root/.ssh/authorized_keys || "
                f"echo '{quoted}' >> /home/root/.ssh/authorized_keys) && "
                "chmod 600 /home/root/.ssh/authorized_keys")
        finally:
            tab.close()
        if code != 0:
            return {"ok": False, "text": f"Couldn't save the key on the tablet: {err.decode(errors='replace')}"}
        try:
            rt.Tablet(host, self.cfg["user"], None, keyfile=APP_KEY, host_key=seen).close()
        except Exception as ex:
            return {"ok": False, "text": f"The key was saved but the test login failed: {ex}"}
        with self.lock:
            if self.cfg.get("host_key") != seen:  # a new or different tablet: Wi-Fi details were the old one's
                self.cfg.update(host_key=seen, paired_at=time.strftime("%Y-%m-%d"), wifi=False, wifi_host="",
                                wifi_off_pending=False)
                self.save()
            self.pair = None
            self.retry_at = 0
        self.changed()
        return {"ok": True, "text": "This computer can now connect without a password."}

    def finish_onboarding(self):
        self.set("onboarded", True)

    def touch_mode(self):
        if self.cfg.get("input_mode") == "hybrid":
            return "touchpad"
        return self.cfg["panel_profiles"][self.cfg["panel_profile"]].get("touch", "shortcuts")

    def on_touch(self, parts):
        """'touch live|dead <palms> id p q ...' from the tablet: keep it for the live view and, in
        Windows-touch mode, pass the contacts on (dead = the pen or a palm took over: lift all)."""
        try:
            live, palms = parts[1] == "live", int(parts[2])
            pts = [(parts[i], float(parts[i + 1]), float(parts[i + 2])) for i in range(3, len(parts) - 2, 3)]
        except (IndexError, ValueError):
            return
        self.touch = {"live": live, "palms": palms, "pts": [[p, q] for _, p, q in pts], "at": time.time()}
        if self.touch_mode() == "touchpad" and self.mapper is not None:
            if self.touch_out:
                self.touch_out.lift_all()
            self.on_touchpad(live, pts)
            return
        if self.touchpad:
            self.touchpad.mute()
        if self.touch_mode() != "windows" or self.mapper is None:
            if self.touch_out:
                self.touch_out.lift_all()
            return
        if self.touch_out is None:
            try:
                if sys.platform == "win32":
                    self.touch_out = rt.WindowsTouch()
                else:
                    import linuxinput
                    self.touch_out = linuxinput.LinuxTouch()
            except OSError as ex:
                self.set_status("error", f"Touch input isn't available: {ex}")
                return
        if self.touch_out:
            self.touch_out.update({cid: self.mapper.frac_to_screen(p, q) for cid, p, q in pts} if live else {})

    # ------------------------------------------------------------------ handwriting (Hybrid)

    def hw_start(self):
        """Bring up the recognizer (a second or so on Windows) off the UI thread."""
        rec, why = handwriting.make_recognizer()
        self.recognizer = rec
        self.hw_langs = rec.languages() if rec else []
        if rec:
            self.scribe = handwriting.Scribe(self.hw_out())
            self.scribe.recognize = rec.recognize
        self.hw_why = why
        print(f"handwriting: {'ready, ' + ', '.join(self.hw_langs) if rec else 'off (' + why + ')'}", flush=True)
        self.hw_apply()
        if self.companion.running:
            self.sync_companion()
        self.changed()

    def hw_out(self):
        e = self

        class Out:
            def text(self, s):
                e.keys.text(s)

            def key(self, spec):
                e.keys.combo(spec)

            def clear(self, n):
                e.companion.send(f"hwclear {n}")

            def log(self, line):
                print(line, flush=True)
        return Out()

    def hw_reason(self):
        return {"none": "No handwriting language installed in Windows", "missing": "Handwriting engine missing",
                "platform": "No handwriting engine on this system yet", "starting": "Handwriting is starting"}.get(self.hw_why, "Handwriting is off")

    def hw_apply(self):
        """Settings -> the scribe and the recognizer's language."""
        sc, rec = self.scribe, self.recognizer
        if rec is not None:
            try:
                rec.use(self.cfg.get("hw_lang") or "")
            except Exception as ex:
                print("handwriting: language:", repr(ex), flush=True)
        if sc is None:
            return
        sc.pause_ms = int(self.cfg.get("hw_pause_ms") or 800)
        sc.gestures = bool(self.cfg.get("hw_gestures", True))
        sc.auto_space = bool(self.cfg.get("hw_space", True))
        if not self.hw_on("any"):
            sc.reset()

    def hw_on(self, which):
        """Handwriting in use: "pad" (pen on the pad writes), "all" (the Write toggle) or "any"."""
        if self.scribe is None or not self.hybrid() or not self.cfg.get("hw_enabled"):
            return False
        pad, allw = self.cfg.get("hw_pad", "write") == "write", bool(self.cfg.get("hw_write"))
        return {"pad": pad, "all": allw}.get(which, pad or allw)

    def hw_size(self):
        W, H = self.view_size()
        return (H, W) if self.kb_turned() else (W, H)

    def hw_frame(self, s):
        """The pen in pixels of the Hybrid frame as the tablet is held (the companion's imFrame)."""
        if not self.mapper:
            return None
        p, q = self.mapper.oriented(*self.mapper.uv(s.x, s.y))
        if self.kb_turned():  # see Mapper.held: the frame's top-left is the screen's top-right
            p, q = q, 1 - p
        W, H = self.hw_size()
        return p * W, q * H, W, H

    def hw_route(self, s):
        """True if this pen report belongs to handwriting (the PC must not get it as a pen)."""
        sc = self.scribe
        if sc is None:
            return False
        if not self.hw_on("any"):
            if sc.writing():
                sc.lift()
            return False
        if s.in_range and s.rubber:  # the eraser end is always the PC's eraser, over the pad too
            if sc.writing():
                sc.lift()
            self._hw_pass = False
            return False
        down = s.in_range and (s.touch or s.pressure > 0) and not s.rubber
        f = self.hw_frame(s) if s.in_range else None
        pmax = float(self.mapper.absinfo["PRESSURE"]["max"] or 4096)
        if sc.writing():  # a stroke that began in the writing area stays writing until the pen lifts
            if f and down:
                sc.feed(f[0], f[1], s.pressure / pmax, True)
            else:
                sc.lift()
            return True
        if self._hw_pass:  # a stroke that began outside it stays the PC's pen until the pen lifts
            if down:
                return False
            self._hw_pass = False
        if f is None:
            return False
        x, y, W, H = f
        if not self.hw_on("all"):
            px, py, pw, ph = handwriting.pad_rect(W, H)
            if not (px <= x < px + pw and py <= y < py + ph):
                self._hw_pass = down
                return False
        if down:
            sc.feed(x, y, s.pressure / pmax, True)
        return True  # hovering over the writing area: no cursor on the PC either

    def hw_tick(self):
        if self.scribe is not None:
            self.scribe.tick()

    def hw_settings(self):
        """Windows Settings > Time & language > Language, where handwriting languages are added."""
        if sys.platform == "win32":
            os.startfile("ms-settings:regionlanguage")

    # ------------------------------------------------------------------ swipe typing (hybrid keyboard)

    def swipe_decoder(self):
        d = getattr(self, "_swipe", None)
        if d is None:
            import swipetype
            d = self._swipe = swipetype.decoder()
            for w in self.cfg.get("swipe_words") or []:
                d.learn(w)
        return d

    def type_word(self, word, cap=False):
        for i, ch in enumerate(word):
            k = ch.lower()
            try:
                self.keys.combo(("shift+" + k) if ch.isupper() or (cap and i == 0) else k)
            except ValueError:
                pass

    def on_swipe(self, cap, pts):
        if self.cfg.get("swipe_type") is False:
            return
        try:
            path = [tuple(float(v) for v in p.split(",")) for p in pts]
        except ValueError:
            return
        cands = self.swipe_decoder().decode(path, n=4) if len(path) >= 2 else []
        if not cands:
            self.companion.send("swipecands")
            return
        if "shift" in self.keys.held:  # Shift (held or locked on the tablet) capitalises the word only
            self.keys.up("shift", mask=False)
            cap = True
        if self.scribe:
            self.scribe.broke()
        if getattr(self, "swipe_space", False):  # swiped words in a row get a space between them
            self.keys.combo("space")
        self.type_word(cands[0], cap)
        self.swipe_last = {"cands": cands, "typed": cands[0], "cap": cap}
        self.swipe_space = True
        self.companion.send("swipecands " + " ".join(cands))

    def on_swipe_pick(self, i):
        last = getattr(self, "swipe_last", None)
        if not last or not 0 <= i < len(last["cands"]):
            return
        word = last["cands"][i]
        if word != last["typed"]:
            for _ in last["typed"]:
                self.keys.combo("backspace")
            self.type_word(word, last["cap"])
            last["typed"] = word
        self.swipe_decoder().learn(word)
        with self.lock:
            learned = [w for w in (self.cfg.get("swipe_words") or []) if w != word.lower()]
            self.cfg["swipe_words"] = (learned + [word.lower()])[-2000:]
            self.save()
        self.swipe_space = True

    # Windows' own touchpad swipes: up Task view, down desktop, sideways the last app; in the
    # Windows set four fingers sideways switch virtual desktops, as on a laptop
    PAD_SWIPE = {"up": "win+tab", "down": "win+d", "left": "alt+tab", "right": "alt+tab"}
    PAD_DESKTOP = {"left": "ctrl+win+left", "right": "ctrl+win+right"}

    def pad_gesture(self, name):
        """A touchpad gesture (touchpad.TouchPad), by Panel & gestures > Hybrid > Gestures:
        mixed = 3 fingers undo / redo, 4 Windows' swipes; drawing = no Windows swipes;
        windows = 3 fingers Windows' swipes, 4 fingers sideways switch desktops. Pinch zooms in all.
        "pan ..." = two fingers dragging the canvas (Hybrid > Two fingers > Drag canvas)."""
        if name.startswith("pan"):
            self.pan(name.split()[1:], scale=(1.0, 1.0))
            return
        if name.startswith("swipe"):
            n, d = name[5], name.split()[1]
            g = self.cfg.get("pad_gestures", "mixed")
            spec = None
            if g == "windows":
                spec = self.PAD_DESKTOP.get(d) if n == "4" else None
                spec = spec or self.PAD_SWIPE.get(d)
            elif g == "mixed" and n == "4":
                spec = self.PAD_SWIPE.get(d)
            if spec:
                try:
                    self.keys.combo(spec)
                except ValueError:
                    pass
            return
        self.tablet_action(name)

    def make_touchpad(self):
        if self.touchpad is None:
            try:
                self.touchpad = touchpad.TouchPad(touchpad.make_pointer())
            except OSError as ex:
                self.set_status("error", f"Touchpad mode isn't available: {ex}")
                return False
        return True

    def on_touchpad(self, live, pts):
        if not self.make_touchpad():
            return
        self.touchpad.speed = float(self.cfg.get("touchpad_speed", 1.0))
        self.touchpad.flip = self.cfg.get("pad_scroll") == "down"
        self.touchpad.pan = self.cfg.get("pad_scroll") == "pan"
        self.touchpad.gesture = self.pad_gesture
        self.touchpad.steps3 = self.cfg.get("pad_gestures") != "windows"
        if not live:
            self.touchpad.mute()
            return
        self.touchpad.update({cid: self.mapper.frac_to_screen_f(p, q) for cid, p, q in pts})

    def shutdown(self):
        if self.touchpad:
            self.touchpad.close()
        if self.touch_out:
            self.touch_out.close()
        self.mouse.end()
        self.keys.release_all()
        self._stop.set()
        self.companion.stop()
        if self.worker:
            self.worker.shutdown()
