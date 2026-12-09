<h1 align="center">📦 Drop Extract</h1>

<p align="center">
  <b>Drop your zips, rars and 7z files in. They queue up and extract one by one, wherever you want.</b><br>
  A simple Linux desktop app powered by 7-Zip. No terminal needed.
</p>

<p align="center">
  <img src="screenshots/dark.png" width="640" alt="Drop Extract, dark theme">
</p>

## Features

- **Drag and drop queue.** Drop files or whole folders. Archives line up and extract one at a time.
- **Pick where they go.** Choose any folder, or extract next to each archive. Each archive keeps the destination it was dropped with, and you can change it per item.
- **Own folder per archive**, so nothing spills into your Downloads.
- **Handles all the common formats:** ZIP, RAR, 7Z, TAR (gz/bz2/xz/zst), ISO, CAB and everything else 7-Zip reads.
- **Split archives just work.** `x.part1.rar`, `x.7z.001` and friends: drop them all and only the first part is queued.
- **Passwords.** Asks when an archive is encrypted, asks again if the password is wrong, and cleans up after failed tries.
- **Delete when done.** Optionally moves finished archives, including all their parts, to the trash.
- **If a file already exists**, choose to overwrite it, skip it, or keep both.
- **Pause, cancel, retry, reorder** ("extract next") from the queue.
- **Dolphin right-click menu:** *Extract with Drop Extract*. Files go into the already open window.
- **Matches your desktop.** Follows your light or dark theme and your system accent colour.

<p align="center">
  <img src="screenshots/light.png" width="520" alt="Drop Extract, light theme">
</p>

## Install

```bash
git clone https://github.com/aarick2006-pixel/drop-extract.git
cd drop-extract
bash install.sh
```

The installer sets up PyQt6 and 7-Zip with your package manager (pacman, apt, dnf or zypper). It then adds **Drop Extract** to your app menu, and on KDE it also adds the Dolphin right-click action.

To remove it: `bash install.sh --uninstall`

### Run without installing

```bash
python3 drop_extract.py            # needs PyQt6 + 7-Zip
python3 drop_extract.py file.rar   # start with files queued
```

## Requirements

- Linux with Python 3.9+
- PyQt6
- 7-Zip (`7z`, `7zz` or `7za`). RAR support comes from your distro's 7-Zip package (Arch's `7zip` includes it).
- `tar` for compressed tarballs, which is already on every distro

## Tips

- Double-click a finished item to open its folder.
- Right-click or use **⋯** on an item to change its destination, extract it next, retry it, or see why it failed.
- Settings (destination and toggles) are remembered between launches.

## License

[MIT](LICENSE)
