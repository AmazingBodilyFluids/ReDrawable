ReDrawable 0.14.0 adds a touchpad mode and pressure smoothing, makes Wi-Fi sessions stay up, and smooths out first-time setup. Most of it comes from a Paper Pro Move tester's feedback. It runs on **Windows** and **Linux** (beta).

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

- **Touchpad finger mode.** Find it under *Panel & gestures → Gestures → Finger mode → Touchpad*, next to Shortcuts and Windows touch. Like other finger settings, it's saved with each panel profile.
  - One finger moves the cursor.
  - A tap clicks, and a two-finger tap right-clicks.
  - Two fingers drag to scroll.
  - Tap, then drag, to hold the button down.
  - A *Touchpad speed* slider sets how far the cursor goes.
- **Pressure smoothing.** A *Smoothing* slider under *Calibrate → Pressure*, off by default. It evens out pressure steps on fast strokes and adds points between reports that land far apart.
- **Pen rate readout.** Under the slider, a line shows:
  - how often the tablet reports, and how often those reports reach the PC;
  - how many reports arrive together;
  - the longest wait between them while you draw.

## Fixed

- **Windows touch / Touchscreen works again.** Since 0.12.0, choosing it switched Finger gestures off, and with gestures off the tablet muted every finger.
- **Wi-Fi sessions no longer drop every few minutes.** The tablet's Wi-Fi power saving pauses the link for a few seconds at a time, and the app took each pause for a lost connection. Over Wi-Fi the app now waits through these pauses, and it turns the tablet's Wi-Fi power saving off for the session. A session ends only when you press Disconnect or the tablet's power button. USB connections behave as before.
- **Setup guide: Continue no longer disappears** on smaller windows or with display scaling. Only the page content scrolls. The calibration window had the same problem and is fixed too.

## Changed

- **Setup guide:**
  - If developer mode is already on, the guide notices once the tablet is plugged in, and skips the backup and reset steps.
  - Calibration is marked optional and no longer opens by itself. The pen works without it.
- **Portable build:**
  - On first start it clears Windows' "downloaded from the internet" mark from its own files. This mark could stop it from starting when the zip was unpacked with Windows' built-in unzip.
  - It tells you if Microsoft Edge WebView2 is missing.
  - If the app fails to start, it says where the log is.

## Notes

- Tested on a reMarkable Paper Pro with firmware 3.29. Paper Pro Move support is still in beta testing. reMarkable 2 and 1 support is beta and has not been tried on real hardware.
- The Windows builds aren't code-signed yet. SmartScreen may warn the first time: click *More info*, then *Run anyway*.
- `SHA256SUMS.txt` lists the checksum of every download.
