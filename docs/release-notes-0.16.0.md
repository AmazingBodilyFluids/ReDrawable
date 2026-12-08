ReDrawable 0.16.0 adds **handwriting** to Hybrid mode (experimental): write with the pen and the PC types the words. It runs on **Windows** and **Linux** (beta). Handwriting is Windows only for now.

## Downloads

**Windows**
- **`ReDrawable-Setup-0.16.0.exe`** installs for your user account. No admin rights are needed.
- **`ReDrawable-Portable-0.16.0.zip`**: unzip it anywhere and run it. Settings stay in its `data` folder.

Neither needs Python. Upgrading from 0.15.x keeps your settings.

**Linux (beta)**
- **`ReDrawable-0.16.0-x86_64.AppImage`**: `chmod +x` it and run it. On Arch / Omarchy you may need `fuse2` first.
- **`ReDrawable-0.16.0.flatpak`**: `flatpak install --user ./ReDrawable-0.16.0.flatpak`. It needs the GNOME 48 runtime from Flathub.

On first start, go to *Settings → Pen device → Allow*. It asks for your password once, so that the app can create its virtual pen.

## New: handwriting (Windows, experimental)

- **Off by default.** Turn on *Use handwriting* in *Panel & gestures → Hybrid → Handwriting*. The write button only shows on the tablet while it is on.
- **Write on the touchpad.** In Hybrid, the pen writes on the touchpad and the PC types the words into whatever has focus. The ink stays on the tablet until the words are typed, then goes.
- **Write anywhere.** The new write button in the tablet's bottom row (or *Write anywhere* in the app) turns the whole screen into a writing area. Turn it off and the pen is a pen again.
- **Pen on pad** (*Panel & gestures → Hybrid → Handwriting*): *Write* (default) or *Pen*, as before.
- **Language.** Uses the handwriting engines installed with Windows' language packs; pick one, or follow Windows. *Add languages* opens Windows' language settings.
- **Type after** sets how long the pen rests before the words are typed (0.8 s by default).
- **Pen gestures**: a scribble over a written word deletes it, a line right to left is Backspace, left to right a space, and down-then-left is Enter.
- **Auto space** puts a space between words written one after another. A key typed in between stops it.
- Recognition runs on the PC, offline. The ink is never saved.
- A stroke that starts on the keys stays the PC's pen until you lift it, even across the touchpad, and the eraser end is always the PC's eraser.

## New: everything else

- **Sticker sliders.** Each sticker has its own *Brightness*, *Contrast*, *Saturation* and *Scale*. They always start again from the picture as you picked it. *Scale* goes from 20% to 200%: above 100% the sticker covers part of the keys and touchpad, which still work under it.
- **Bottom row**, left to right: write (with handwriting on), pen strokes, swipe typing, key highlight, mode.
- **Hybrid follows the tablet's orientation.** The rotate button is gone.
- **Front light in Hybrid:** swipe a finger up or down along the right edge under the keyboard. A slim arc gauge shows the level while you swipe and goes a moment after you lift. Fingers only: the pen and the palm don't change it.
- **Tablet battery:** the desktop app's footer shows the tablet's battery level, with a coloured icon (green, amber below 40%, red at 15% and below). The tablet says *Tablet battery low* at 15% and again at 5% while it isn't charging.
- **The mode button shows where a tap takes you:** a keyboard in Tablet mode, a pen in Hybrid.
- **Right-side panels sit above the mode button** in Tablet mode, so an open panel is never covered by it.
- **Linux AppImage:** no longer bundles its own OpenGL dispatch libraries, which made it crash at start on Arch / Omarchy ("No provider of glViewport found"). The system's OpenGL is used instead.

## Notes

- Tested on a reMarkable Paper Pro with firmware 3.30, on Windows 11.
- On Linux the Handwriting pane says no engine is available yet. A Linux recognizer is planned for a later version.
- The reMarkable 2 and 1 programs are unchanged in this version: no handwriting and no sticker scale above 100% there.
- The Windows builds are not code-signed. SmartScreen may warn the first time: click *More info*, then *Run anyway*.
- `SHA256SUMS.txt` lists the checksum of every download.
