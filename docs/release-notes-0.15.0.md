ReDrawable 0.15.0 adds **Hybrid mode**: the tablet becomes a keyboard and touchpad for your fingers, while the pen keeps working over the whole screen. It also tightens how the app trusts the tablet it connects to. It runs on **Windows** and **Linux** (beta).

## Downloads

**Windows**
- **`ReDrawable-Setup-0.15.0.exe`** installs for your user account. No admin rights are needed.
- **`ReDrawable-Portable-0.15.0.zip`**: unzip it anywhere and run it. Settings stay in its `data` folder.

Neither needs Python. Upgrading from 0.14.x keeps your settings.

**Linux (beta)**
- **`ReDrawable-0.15.0-x86_64.AppImage`**: `chmod +x` it and run it. On Arch / Omarchy you may need `fuse2` first.
- **`ReDrawable-0.15.0.flatpak`**: `flatpak install --user ./ReDrawable-0.15.0.flatpak`. It needs the GNOME 48 runtime from Flathub.

On first start, go to *Settings → Pen device → Allow*. It asks for your password once, so that the app can create its virtual pen.

## New: Hybrid mode

Tap the mode tab at the tablet's bottom right to switch between Tablet and Hybrid, or use the Tablet / Hybrid switch in the desktop app's status bar or the tray menu. Hybrid shows a full keyboard with a touchpad below it in landscape, or a touchpad above the keys upright.

- **Keyboard.** Keys fire when your finger lifts, so resting fingers type nothing. Shift, Ctrl, Alt and Win go down at once; a quick tap on one locks it for the next key.
- **Top row.** Esc, F1–F12, Print Screen, Insert and Delete. Each F-key can send a shortcut of your own instead (*Panel & gestures → Hybrid → Top row*), with a title of up to three lines.
- **Touchpad.** One finger moves the cursor, a tap clicks, a two-finger tap right-clicks, a pinch zooms. Under the pad are a **left and a right button**: rest a finger there to hold the button while another finger drags.
- **Two fingers** (*Panel & gestures → Hybrid*): scroll, in either direction, or **Drag canvas**, which holds Space and drags like Tablet mode's two-finger drag. Drag canvas is for drawing apps; elsewhere it types a space.
- **Gestures.** *Mixed* (default): three fingers sideways undo and redo step by step; four fingers up for Task view, down for the desktop, sideways to switch apps. *Drawing*: undo and redo only. *Windows*: three fingers act as Windows' own swipes, and four fingers sideways switch desktops. Gestures start on the touchpad only, never over the keys.
- **Touchpad speed** sets how far the cursor goes for a finger's travel. At 1.0× it goes as far as the pen would over the same distance.
- **Swipe typing (English).** Slide a finger across the letters to type a word. Suggestions replace the top row for a few seconds; tap one to swap the word. Words you pick are learned.
- **Bottom row buttons**, left of the mode tab: rotate the screen (landscape or upright), show the pen's strokes on the tablet, swipe typing, and key highlight. Media keys sit on the left edge: volume up and down (hold to keep stepping), mute, play/pause.
- **The pen** follows the way the screen is turned. Hybrid has its own *Fit* (*Calibrate*): *Whole tablet* by default, or *Fill*. *Stretch* is not offered there, because it warps strokes.
- **Resting arm.** The mode tab and the rotate button only react to a deliberate tap: one fingertip, nothing else touching, the pen away, lifted within about half a second.
- **Stickers.** Put a picture each side of the touchpad (landscape). JPEG, PNG or SVG, in colour, with transparency kept.
- **Live view.** In Hybrid, the desktop app's tablet picture shows the keyboard, the keys you press and your fingers.

## New: everything else

- **Pairing.** The app now remembers the tablet's identity on the cable too, not only over Wi-Fi. If a different device answers at the tablet's address, the app stops before logging in and asks whether to pair with it. *Settings → Tablet* shows the paired tablet and its key fingerprint, with a Forget button.
- **Wi-Fi options** under *Settings → App*: *Connect over Wi-Fi automatically*, and *Follow the cable*: plugging the cable in moves a Wi-Fi session to USB, and pulling it out carries on over Wi-Fi. The tablet screen stays up while the session moves, so the notebook app does not come back in between. After the cable is pulled the tablet waits up to 30 seconds for the PC to return over Wi-Fi.
- **Wi-Fi rest.** If the PC goes quiet for ten minutes during a Wi-Fi session, the tablet turns its light off and saves power until the PC is back.
- **Panels.** Each panel kind (Shortcuts, Mask, Tracing) has a *Show button* setting (Always or Pen hover) and a separate *Finger tap only* switch. *Edit* opens a panel for editing even while it is switched off.
- **Messages on the tablet** show as a pill at the bottom edge when no open panel can show them.
- **Connection messages on the tablet.** It says *Cable connected* or *Wi-Fi connected* when a session starts or moves to the other link, *Cable connected* / *Cable disconnected* when the cable goes in or out during a Wi-Fi session, *Cable disconnected* after the cable is pulled, and *Wi-Fi connection lost* while the PC cannot be heard over Wi-Fi.
- **Licences.** Every package carries `LICENSE` and `THIRD-PARTY-NOTICES.md`, also shown under *Settings → About → Licences*.

## Changed

- **Touchpad finger mode is gone from Tablet mode.** Hybrid's touchpad replaces it. A profile that used it goes back to Shortcuts.
- The app signs in to the tablet with its own key only. It no longer tries the keys in your `.ssh` folder. If it asks for the tablet's password once after upgrading, that is why.
- Keys, swipes and mouse buttons sent by the tablet are accepted only while Hybrid is on.
- Settings are saved to a temporary file and swapped in, with the previous version kept as a backup, so a crash or power cut during a save no longer resets them.
- The shortcut editor is a card beside the panel, sized by its contents.
- *Stretch* (*Calibrate → Fit*) carries a warning that strokes come out slightly warped.
- The Windows tray menu follows Windows' dark or light mode.
- Fixed: with *Connect over Wi-Fi automatically*, a Wi-Fi session was labelled USB in the status bar, with the cable's address in its tooltip.
- The status bar's tooltip is two lines (address and pen rate, then the kernel), and a tooltip with a long word grows to hold it.
- Button titles hold up to 32 characters and shrink to fit in up to three lines.
- The shortcut panel shows the ReDrawable name beside its icon. Tooltips also appear on keyboard focus and no longer break words like "Wi-Fi" or "Ctrl+Z" across lines.
- The builds download pinned, checksum-verified parts, and a release can only be published from the exact commit it was built from.

## Notes

- Tested on a reMarkable Paper Pro with firmware 3.30, on Windows 11. The reMarkable 2 and 1 programs now include Hybrid mode, but nobody has run it on those tablets yet.
- Not yet tried on hardware in this version: the pairing question for a changed tablet, the Wi-Fi rest, and the Linux builds.
- Swipe typing uses word lists from SCOWL and word counts from Google Books Ngrams (CC BY 3.0); see `pc/swipe/`.
- The Windows builds are not code-signed. SmartScreen may warn the first time: click *More info*, then *Run anyway*.
- `SHA256SUMS.txt` lists the checksum of every download.
