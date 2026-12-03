ReDrawable 0.15.0 adds **Hybrid mode**: the tablet becomes a keyboard and touchpad for your fingers, while the pen keeps drawing over the whole screen. It runs on **Windows** and **Linux** (beta).

## Downloads

**Windows**
- **`ReDrawable-Setup-0.15.0.exe`** installs for your user account. No admin rights are needed.
- **`ReDrawable-Portable-0.15.0.zip`**: unzip it anywhere and run it. Settings stay in its `data` folder.

Neither needs Python. Upgrading from 0.14.x keeps your settings.

**Linux (beta)**
- **`ReDrawable-0.15.0-x86_64.AppImage`**: `chmod +x` it and run it. On Arch / Omarchy you may need `fuse2` first.
- **`ReDrawable-0.15.0.flatpak`**: `flatpak install --user ./ReDrawable-0.15.0.flatpak`. It needs the GNOME 48 runtime from Flathub.

On first start, go to *Settings → Pen device → Allow*. It asks for your password once, so that the app can create its virtual pen.

## New

- **Hybrid mode.** Tap the mode tab at the tablet's bottom right to switch between Tablet and Hybrid. Hybrid shows a full keyboard with a touchpad below it in landscape, or a touchpad above the keys upright (the rotate key turns it).
  - Keys fire when your finger lifts, so resting fingers type nothing. Shift, Ctrl, Alt and Win go down at once; a quick tap on one locks it for the next key.
  - The top row has Esc, F1–F12, Print Screen, Insert and Delete. Each F-key can send a shortcut of your own instead (*Panel & gestures → Hybrid → Top row*).
  - Media keys on the left edge: volume up and down (hold to keep stepping), mute, play/pause.
  - A key-highlight toggle at the bottom right shows pressed keys in black.
- **Swipe typing (English).** Slide a finger across the letters to type a word. Suggestions replace the top row for a few seconds; tap one to swap the word. Words you pick are learned. Switch it off in the app or with the button on the tablet. When it's off, finger gestures work over the keys too.
- **Touchpad gestures.** Two fingers scroll or pinch to zoom. Pick a gesture set under *Panel & gestures → Hybrid → Gestures*:
  - *Mixed* (default): three fingers sideways undo and redo step by step; four fingers up for Task view, down for the desktop, sideways to switch apps.
  - *Drawing*: undo and redo only.
  - *Windows*: three fingers act as Windows' own swipes, and four fingers sideways switch desktops.
- **Scroll direction.** *Swipe up scrolls up* or *Swipe up scrolls down*, for the touchpad mode too.
- **Stickers.** Put a picture each side of the touchpad (landscape). JPEG, PNG or SVG, in colour, with transparency kept.
- **Live view.** In Hybrid, the desktop app's tablet picture shows the keyboard, the keys you press and your fingers.
- **Wi-Fi options** under *Settings → App*:
  - *Connect over Wi-Fi automatically*, without pressing Connect.
  - *Switch with the cable*: plugging the cable in moves a Wi-Fi session to USB, and pulling it out carries on over Wi-Fi.

## Changed

- The shortcut panel shows the ReDrawable name beside its icon, and the icon is drawn without a box.
- The desktop app drops headings that repeat their tab's name, and Home's tablet picture takes the room they used.
- Tooltips no longer break words like "Wi-Fi" or "Ctrl+Z" across lines.

## Notes

- Tested on a reMarkable Paper Pro with firmware 3.29. Hybrid mode has been tried on the Paper Pro only; reMarkable 2 and 1 keep Tablet mode.
- Swipe typing uses word lists from SCOWL and word counts from Google Books Ngrams (CC BY 3.0); see `pc/swipe/`.
- The Windows builds aren't code-signed yet. SmartScreen may warn the first time: click *More info*, then *Run anyway*.
- `SHA256SUMS.txt` lists the checksum of every download.
