"""Window extras for app.py, Windows only: the tray icon, edge resizing for the frameless window,
and a named event that lets a second launch bring this copy back from the tray.

The tray icon is a WinForms NotifyIcon: pywebview already runs WinForms (through pythonnet), so it
needs no extra package. WinForms objects live on the UI thread; everything here that touches them
is marshalled there with Invoke / BeginInvoke.
"""
import ctypes
import os
import threading
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
ICON_ON = os.path.join(HERE, "icons", "redrawable.ico")
ICON_OFF = os.path.join(HERE, "icons", "redrawable-off.ico")
SHOW_EVENT = "Local\\ReDrawable.Show"

user32 = ctypes.windll.user32
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.OpenEventW.restype = wt.HANDLE
user32.GetDpiForWindow.restype = wt.UINT


# ------------------------------------------------------------------ bring back from the tray

def listen_for_show(callback):
    """Call callback() whenever another launch signals SHOW_EVENT (see signal_show)."""
    ev = kernel32.CreateEventW(None, False, False, SHOW_EVENT)
    if not ev:
        return

    def loop():
        while kernel32.WaitForSingleObject(ev, 0xFFFFFFFF) == 0:
            try:
                callback()
            except Exception as ex:
                print("show request failed:", repr(ex), flush=True)

    threading.Thread(target=loop, daemon=True, name="show-listener").start()


def signal_show():
    """From a second launch: ask the running copy to show its window. Returns False if none listens."""
    ev = (kernel32.OpenEventW(0x0002, False, SHOW_EVENT)  # EVENT_MODIFY_STATE
          or kernel32.OpenEventW(0x0002, False, "Local\\PaperTablet.Show"))  # a copy from before the rename
    if not ev:
        return False
    user32.AllowSetForegroundWindow(wt.DWORD(-1).value)  # ASFW_ANY: let it come to the front
    kernel32.SetEvent(ev)
    kernel32.CloseHandle(ev)
    return True


# ------------------------------------------------------------------ edge resizing

class Resizer:
    """Resizes the frameless window from grips along its edges in the page. The page reports
    which edge was pressed; each move then reads the real cursor (physical pixels), so it's
    right at any display scale. min_w/min_h are in design pixels, scaled per display."""

    def __init__(self, min_w, min_h):
        self.hwnd = None
        self.min = (min_w, min_h)
        self.drag = None
        self.lock = threading.Lock()

    def start(self, edge):
        with self.lock:
            self.drag = None
            if not self.hwnd or user32.IsZoomed(self.hwnd):
                return
            r, p = wt.RECT(), wt.POINT()
            user32.GetWindowRect(self.hwnd, ctypes.byref(r))
            user32.GetCursorPos(ctypes.byref(p))
            scale = (user32.GetDpiForWindow(self.hwnd) or 96) / 96.0
            self.drag = (edge, r.left, r.top, r.right, r.bottom, p.x, p.y,
                         int(self.min[0] * scale), int(self.min[1] * scale))

    def move(self):
        with self.lock:
            if not self.drag:
                return
            edge, left, top, right, bottom, x0, y0, mw, mh = self.drag
            p = wt.POINT()
            user32.GetCursorPos(ctypes.byref(p))
            dx, dy = p.x - x0, p.y - y0
            if "w" in edge:
                left = min(left + dx, right - mw)
            if "e" in edge:
                right = max(right + dx, left + mw)
            if "n" in edge:
                top = min(top + dy, bottom - mh)
            if "s" in edge:
                bottom = max(bottom + dy, top + mh)
            user32.SetWindowPos(self.hwnd, None, left, top, right - left, bottom - top,
                                0x0004 | 0x0010)  # SWP_NOZORDER | SWP_NOACTIVATE

    def end(self):
        self.move()
        self.drag = None


# ------------------------------------------------------------------ the tray menu's look

def windows_dark():
    """True if Windows' own menus are dark: Settings > Personalisation > Colours, the Windows mode
    (what the taskbar and its menus follow), or the app mode where that value is missing.
    None if neither can be read."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            for name in ("SystemUsesLightTheme", "AppsUseLightTheme"):
                try:
                    return int(winreg.QueryValueEx(key, name)[0]) == 0
                except OSError:
                    continue
    except OSError:
        pass
    return None


# Dark: read off Windows 11's own tray menu on Ted's PC (2026-12-06; its hover shade is a guess).
# Light: WinUI's flyout colours, not measured.
MENU_COLORS = {
    True: {"bg": "#232323", "hover": "#343434", "text": "#ffffff", "off": "#7d7d7d", "line": "#3b3b3b", "border": "#414141"},
    False: {"bg": "#f9f9f9", "hover": "#ebebeb", "text": "#1a1a1a", "off": "#9b9b9b", "line": "#dedede", "border": "#cfcfcf"},
}


class MenuStyle:
    """Makes a ContextMenuStrip look like Windows 11's own tray menus, dark or light as Windows is
    set (Ted, 2026-12-06: WinForms' own drawing came out pitch black next to them).

    WinForms offers no theme for this, so the renderer's events paint over what it drew: each event
    fires right after the renderer's own drawing of that part. The colours are read again every
    time the menu opens, so a change of Windows' mode shows at the next right-click. On Windows 11
    the corners are rounded by the system; older Windows gets a plain one-pixel border."""

    def __init__(self, menu):
        import System.Drawing as D
        import System.Drawing.Drawing2D as D2
        import System.Windows.Forms as WF
        self.D, self.D2, self.WF, self.menu = D, D2, WF, menu
        self.c, self.dark, self.rounded, self.told = {}, None, False, False
        try:
            self.scale = max(1.0, menu.DeviceDpi / 96.0)
        except Exception:
            self.scale = 1.0
        s = lambda n: int(round(n * self.scale))
        for it in menu.Items:
            if isinstance(it, WF.ToolStripMenuItem):
                it.Padding = WF.Padding(s(4), s(7), s(4), s(7))   # rows as tall as Windows' own (36 px)
        menu.Padding = WF.Padding(0, s(4), 0, s(4))
        if windows_build() >= 22000:
            menu.DropShadowEnabled = False   # the system's shadow follows the rounded corners; this one is square
        r = WF.ToolStripProfessionalRenderer()
        r.RoundedEdges = False
        r.RenderToolStripBackground += self._safe(self._background)
        r.RenderImageMargin += self._safe(self._background)
        r.RenderToolStripBorder += self._safe(self._border)
        r.RenderMenuItemBackground += self._safe(self._item)
        r.RenderItemCheck += self._safe(self._check)
        r.RenderItemText += self._safe(self._text)
        r.RenderSeparator += self._safe(self._separator)
        menu.Renderer = self.renderer = r
        menu.Opening += self._safe(lambda e: self.refresh())
        self.refresh()

    def _safe(self, fn):
        """A paint handler that can't take the UI thread down: an error is logged once, and that
        part of the menu keeps WinForms' own drawing."""
        def run(sender, e):
            try:
                fn(e)
            except Exception as ex:
                if not self.told:
                    self.told = True
                    print("tray menu drawing:", repr(ex), flush=True)
        return run

    def col(self, name):
        return self.D.ColorTranslator.FromHtml(self.c[name])

    def refresh(self, dark=None):
        """Take Windows' mode as it is now (dark = True / False forces one, for menu_preview)."""
        if dark is None:
            dark = windows_dark()
        if dark is None:
            dark = True
        self.dark, self.c = dark, MENU_COLORS[bool(dark)]
        self.menu.BackColor = self.col("bg")
        self.menu.ForeColor = self.col("text")
        for it in self.menu.Items:
            it.BackColor, it.ForeColor = self.col("bg"), self.col("text")
        self.rounded = self._round()
        self.menu.Invalidate()

    def _round(self):
        """Windows 11: rounded corners and the border from the system. False where that isn't there."""
        if windows_build() < 22000:
            return False
        try:
            hwnd, dwm = wt.HWND(self.menu.Handle.ToInt64()), ctypes.windll.dwmapi
            rgb = self.col("border")
            ok = dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4) == 0   # corner preference: round
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(ctypes.c_uint(rgb.R | rgb.G << 8 | rgb.B << 16)), 4)  # border colour
            return ok
        except Exception:
            return False

    def _fill(self, g, name, rect):
        b = self.D.SolidBrush(self.col(name))
        g.FillRectangle(b, rect)
        b.Dispose()

    def _background(self, e):
        self._fill(e.Graphics, "bg", e.AffectedBounds)

    def _border(self, e):
        # over WinForms' own border: the system draws the rounded one, else a plain line
        w, h = e.ToolStrip.Width, e.ToolStrip.Height
        p = self.D.Pen(self.col("bg" if self.rounded else "border"))
        e.Graphics.DrawRectangle(p, 0, 0, w - 1, h - 1)
        p.Dispose()

    def _item_back(self, g, item):
        """A row's ground: plain, or Windows' rounded highlight under the pointer."""
        D = self.D
        w, h = item.Width, item.Height
        self._fill(g, "bg", D.Rectangle(0, 0, w, h))
        if not (item.Selected and item.Enabled):
            return False
        s = self.scale
        x, y, rw, rh, r = 4 * s, 1 * s, w - 8 * s, h - 2 * s, 4 * s
        path = self.D2.GraphicsPath()
        x, y, rw, rh, r = float(x), float(y), float(rw), float(rh), float(r)
        path.AddArc(x, y, 2 * r, 2 * r, 180.0, 90.0)
        path.AddArc(x + rw - 2 * r, y, 2 * r, 2 * r, 270.0, 90.0)
        path.AddArc(x + rw - 2 * r, y + rh - 2 * r, 2 * r, 2 * r, 0.0, 90.0)
        path.AddArc(x, y + rh - 2 * r, 2 * r, 2 * r, 90.0, 90.0)
        path.CloseFigure()
        old = g.SmoothingMode
        g.SmoothingMode = self.D2.SmoothingMode.AntiAlias
        b = D.SolidBrush(self.col("hover"))
        g.FillPath(b, path)
        b.Dispose()
        path.Dispose()
        g.SmoothingMode = old
        return True

    def _item(self, e):
        self._item_back(e.Graphics, e.Item)

    def _check(self, e):
        # WinForms drew a blue box behind its tick: the row's ground again, then a plain tick
        g, D = e.Graphics, self.D
        self._item_back(g, e.Item)
        r = e.ImageRectangle
        k = min(r.Width, r.Height) / 16.0
        cx, cy = r.Left + r.Width / 2.0, r.Top + r.Height / 2.0
        from System import Array
        pts = Array[D.PointF]([D.PointF(float(cx + dx * k), float(cy + dy * k))
                               for dx, dy in ((-5.0, 0.5), (-1.5, 4.0), (5.5, -3.5))])
        pen = D.Pen(self.col("text" if e.Item.Enabled else "off"), float(max(1.0, 1.3 * k)))
        old = g.SmoothingMode
        g.SmoothingMode = self.D2.SmoothingMode.AntiAlias
        g.DrawLines(pen, pts)
        g.SmoothingMode = old
        pen.Dispose()

    def _text(self, e):
        # again in the menu's own colours: WinForms picks its greys from the classic system colours
        g, item = e.Graphics, e.Item
        hot = item.Selected and item.Enabled
        self._fill(g, "hover" if hot else "bg", e.TextRectangle)
        self.WF.TextRenderer.DrawText(g, e.Text, e.TextFont, e.TextRectangle,
                                      self.col("text" if item.Enabled else "off"),
                                      self.col("hover" if hot else "bg"), e.TextFormat)

    def _separator(self, e):
        g, w, h = e.Graphics, e.Item.Width, e.Item.Height
        self._fill(g, "bg", self.D.Rectangle(0, 0, w, h))
        p = self.D.Pen(self.col("line"))
        g.DrawLine(p, 0, h // 2, w, h // 2)
        p.Dispose()


def windows_build():
    try:
        import sys
        return sys.getwindowsversion().build
    except Exception:
        return 0


def menu_preview(path, dark=None, hot=1):
    """Check tool, not used by the app: draws the tray menu to a PNG at path without showing it
    (dark: True / False, None = as Windows is set; hot: the row drawn as under the pointer).
    The system's rounded corners don't show in it.  python -c "import winextras; winextras.menu_preview('m.png')" """
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Drawing as D
    import System.Windows.Forms as WF
    from System.Drawing.Imaging import ImageFormat
    menu = WF.ContextMenuStrip()
    for text in ("Open ReDrawable", "Disable pen input", "Hybrid mode", None, "Enable pen input", "Exit"):
        menu.Items.Add(WF.ToolStripSeparator() if text is None else WF.ToolStripMenuItem(text))
    menu.Items[0].Font = D.Font(menu.Items[0].Font, D.FontStyle.Bold)
    menu.Items[2].Checked = True
    menu.Items[4].Enabled = False
    style = MenuStyle(menu)
    style.refresh(dark)
    style.rounded = False
    menu.Handle   # makes the window, unseen
    size = menu.GetPreferredSize(D.Size.Empty)
    menu.Size = size
    menu.PerformLayout()
    selected = None
    if hot is not None:
        try:
            menu.Items[hot].Select()
            selected = bool(menu.Items[hot].Selected)
        except Exception as ex:
            selected = repr(ex)
    bmp = D.Bitmap(size.Width, size.Height)
    menu.DrawToBitmap(bmp, D.Rectangle(0, 0, size.Width, size.Height))
    bmp.Save(path, ImageFormat.Png)
    return {"size": (size.Width, size.Height), "dark": style.dark, "scale": style.scale, "error": style.told,
            "selected": selected, "rows": [it.Height for it in menu.Items]}


# ------------------------------------------------------------------ tray icon

class Tray:
    """Tray icon with Open, Enable/Disable pen input, Hybrid mode and Exit. The icon shows whether the
    pen is on. on_open runs on the UI thread; on_toggle, on_mode and on_exit run on their own threads."""

    def __init__(self, form, on_open, on_toggle, on_exit, on_mode=None):
        from System import Action
        self.Action = Action
        self.form = form
        self.on_open, self.on_toggle, self.on_exit = on_open, on_toggle, on_exit
        self.on_mode = on_mode
        self.state = None
        self.hwnd = None
        self.closed = False
        form.Invoke(Action(self._build))

    def _guard(self, fn):
        """fn wrapped for the UI thread: skipped once the tray is gone, and an error is logged rather
        than reaching WinForms, which would show its "Unhandled exception" dialog."""
        def run(*_):
            if self.closed:
                return
            try:
                fn()
            except Exception as ex:
                print("tray:", repr(ex), flush=True)
        return run

    def _later(self, fn):
        """Run fn on the UI thread without waiting (BeginInvoke)."""
        if not self.closed:
            try:
                self.form.BeginInvoke(self.Action(self._guard(fn)))
            except Exception:
                pass  # the window is already gone

    def _build(self):
        import System.Drawing as D
        import System.Windows.Forms as WF
        self.hwnd = self.form.Handle.ToInt64()
        small = WF.SystemInformation.SmallIconSize
        self.icons = {True: D.Icon(ICON_ON, small), False: D.Icon(ICON_OFF, small)}
        self.form.Icon = D.Icon(ICON_ON)  # the taskbar icon when run from source (pythonw's otherwise)

        def item(text, handler):
            it = WF.ToolStripMenuItem(text)
            it.Click += self._guard(handler)
            return it

        def later(fn):
            return lambda: threading.Thread(target=fn, daemon=True).start()

        self.open_item = item("Open ReDrawable", self.on_open)
        self.open_item.Font = D.Font(self.open_item.Font, D.FontStyle.Bold)
        self.pen_item = item("Disable pen input", later(self.on_toggle))
        self.mode_item = item("Hybrid mode", later(self.on_mode)) if self.on_mode else None
        menu = WF.ContextMenuStrip()
        for it in (self.open_item, self.pen_item, self.mode_item, WF.ToolStripSeparator(),
                   item("Exit", later(self.on_exit))):
            if it is not None:
                menu.Items.Add(it)
        try:   # Windows' own look, dark or light as Windows is set; WinForms' default if this fails
            self.menu_style = MenuStyle(menu)
        except Exception as ex:
            print("tray menu style:", repr(ex), flush=True)
        self.icon = WF.NotifyIcon()
        self.icon.ContextMenuStrip = menu
        self.icon.MouseClick += lambda s, e: self._guard(self.on_open)() if e.Button == WF.MouseButtons.Left else None
        self._apply((False, False, False))
        self.icon.Visible = True

    def _apply(self, state):
        connected, output, hybrid = state
        self.state = state
        on = connected and output
        self.icon.Icon = self.icons[on]
        self.icon.Text = ("ReDrawable: pen input on" if on else "ReDrawable: pen input off" if connected
                          else "ReDrawable: tablet not connected")
        self.pen_item.Text = "Disable pen input" if on else "Enable pen input"
        self.pen_item.Enabled = connected
        if self.mode_item:
            self.mode_item.Checked = hybrid

    def update(self, connected, output, hybrid=False):
        state = (bool(connected), bool(output), bool(hybrid))
        if state != self.state:
            self._later(lambda: self._apply(state))

    def balloon(self, title, text):
        import System.Windows.Forms as WF
        no_icon = getattr(WF.ToolTipIcon, "None")  # a Python keyword, so not WF.ToolTipIcon.None
        self._later(lambda: self.icon.ShowBalloonTip(4000, title, text, no_icon))

    def back_color(self, hex_color):
        """The window's own background, seen for a moment while it grows; follows the theme."""
        import System.Drawing as D
        self._later(lambda: setattr(self.form, "BackColor", D.ColorTranslator.FromHtml(hex_color)))

    def show_window(self):
        """Show, un-minimise and focus the window. UI thread only."""
        import System.Windows.Forms as WF
        self.form.Show()
        if self.form.WindowState == WF.FormWindowState.Minimized:
            self.form.WindowState = WF.FormWindowState.Normal
        self.form.Activate()
        user32.SetForegroundWindow(wt.HWND(self.hwnd))

    def call(self, fn):
        """Run fn on the UI thread and wait for it."""
        if not self.closed:
            self.form.Invoke(self.Action(self._guard(fn)))

    def dispose(self):
        """Remove the icon at once (otherwise it lingers until the mouse passes over it). UI thread.
        Anything still queued for the icon is skipped from here on."""
        if self.closed:
            return
        self.closed = True
        self.icon.Visible = False
        self.icon.Dispose()


def user_closing(form):
    """True if the window is closing because the user asked (close button, Alt+F4, taskbar), not
    because Windows is shutting down or signing out. WinForms keeps the reason in an internal
    property; if it can't be read, say False so the app closes normally."""
    try:
        import clr
        import System.Windows.Forms as WF
        from System.Reflection import BindingFlags
        prop = clr.GetClrType(WF.Form).GetProperty("CloseReason", BindingFlags.NonPublic | BindingFlags.Instance)
        return prop.GetValue(form) == WF.CloseReason.UserClosing
    except Exception as ex:
        print("close reason unknown:", repr(ex), flush=True)
        return False
