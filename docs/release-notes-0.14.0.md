ReDrawable 0.14.0 for **Windows** and **Linux** (beta) adds a touchpad mode, makes Wi-Fi sessions much steadier, and fixes several problems that came up on first run.

## Downloads

**Windows**
- **`ReDrawable-Setup-0.14.0.exe`** installs for your user account. No admin rights are needed.
- **`ReDrawable-Portable-0.14.0.zip`**: unzip it anywhere and run it. Settings stay in its `data` folder.

Neither needs Python. Upgrading from 0.13.x keeps your settings.

**Linux (beta)**
- **`ReDrawable-0.14.0-x86_64.AppImage`**: `chmod +x` it and run it. On Arch / Omarchy you may need `fuse2` first.
- **`ReDrawable-0.14.0.flatpak`**: `flatpak install --user ./ReDrawable-0.14.0.flatpak`. It needs the GNOME 48 runtime from Flathub.

On first start, go to *Settings → Pen device → Allow*. It asks for your password once, so that the app can create its virtual pen.

## New

- **Touchpad finger mode.** *Panel & gestures → Finger mode* now offers *Touchpad* alongside *Shortcuts* and *Windows touch*, and the choice is saved with each profile. In this mode:
  - one finger moves the cursor and a tap clicks
  - a two-finger tap right-clicks and two fingers scroll
  - a tap followed by a drag holds the left button down
  - a *Touchpad speed* slider sets how far the cursor moves per finger movement.
- **Pressure smoothing.** A *Smoothing* slider under *Pen feel* evens out pressure steps on fast strokes and adds points where the pen jumps between reports. It is off by default. The higher you set it, the smoother the line, and the more pressure lags behind the pen.
- **Fast-stroke readout.** Under that slider, a readout shows the tablet's report rate, the rate reaching the PC, and how bunched up the reports arrive, so you can see whether the link keeps up when you draw fast.

## Changed

- **Wi-Fi no longer drops.** The tablet's Wi-Fi power saving can stall the link for 3–4 seconds at a time, and the app used to treat each stall as a lost connection. Now a pause of any length no longer ends a Wi-Fi session, and Wi-Fi power saving is turned off while connected and turned back on afterwards. A session ends when you press *Disconnect* or the tablet's power button. Cable sessions still notice a pulled cable within a few seconds.
- **Windows touch** works again when gestures are turned off in Finger mode. Previously, every finger contact was ignored.
- **Setup guide:**
  - *Back* and *Continue* stay on screen however short the window is, and only the page scrolls. Before, *Continue* was cut off in windows 700 px tall or less.
  - If the tablet already answers over the cable, developer mode is on, so the backup and reset steps are marked done and skipped.
  - Calibration is marked optional and no longer opens by itself.
- **Portable (Windows):** the launcher unblocks its own files when the zip came from the internet, checks that WebView2 is installed, and names the log file if the app fails to start.
- The log now says why each session ended.

## Notes

- Tested on a reMarkable Paper Pro with firmware 3.29, over the cable and over Wi-Fi. Paper Pro Move, reMarkable 2 and reMarkable 1 support is still in beta.
- The Windows builds aren't code-signed yet. SmartScreen may warn the first time: click *More info*, then *Run anyway*.
- `SHA256SUMS.txt` lists the checksum of every download.
