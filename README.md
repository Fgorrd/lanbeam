# lanbeam

> Send a file or folder from your PC to your phone over Wi‑Fi — with one command and a QR code. No cloud, no accounts, no dependencies.

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-333?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)

**lanbeam** starts a tiny local web server, shows a QR code in your terminal, and lets any device on the same network download your file (or a zipped folder) through a clean browser page. When you're done, hit `Ctrl+C`.

## Why

- AirDrop is Apple-only. Messengers compress files. Cloud uploads are slow and private.
- Sometimes you just want: *"give this file to my phone right now"*.

## Features

- ✅ **Easy menu** — run it with no commands and pick what to share
- ✅ **One command mode** — `python lanbeam.py photo.jpg`
- ✅ **QR code in terminal** — scan and download (no typing URLs)
- ✅ **Files and folders** — folders are zipped on the fly
- ✅ **Zero dependencies** — pure Python stdlib, works on 3.9+
- ✅ **No cloud / no tracking** — everything stays on your LAN
- ✅ **Optional PIN & expiry** — protect shares on shared networks
- ✅ **Nice download page** — works great on phones
- ✅ **Cross-platform** — Windows, macOS, Linux

## Quick start (no commands)

### Windows (easiest)
1. Download this repo (Code → Download ZIP) and unzip it
2. Double-click **`Start-Lanbeam.bat`**
3. Choose file/folder, press Enter for defaults, scan QR

> You only need Python 3.9+ installed.

### Menu mode (any OS)
```bash
python lanbeam.py
```
This opens an interactive menu where you can choose a file/folder and set PIN/expiry/port.

## Command mode (optional)

```bash
# share a file
python lanbeam.py vacation.jpg

# share a folder (auto-zipped)
python lanbeam.py ./my-project

# custom port, PIN protection, auto-expire in 15 minutes
python lanbeam.py report.pdf --port 9000 --pin 4321 --expire 15
```

You'll see something like:

```text
  lanbeam — LAN file drop

  Sharing : vacation.jpg (3.2 MB)
  Address : http://192.168.1.10:8000
  Expires : in 15 min
  PIN     : 4321

  Scan to download:
  █████████████████████████
  ███ ▄▄▄▄▄ █▀▄█ ▄▄▄▄▄ ███
  ███ █   █ █▄▀█ █   █ ███
  ███ █▄▄▄█ █ ▀█ █▄▄▄█ ███
  █████████████████████████

  Press Ctrl+C to stop.
```

Open the link (or scan the QR) on your phone — tap **Download**.

## Install

No install required — it's a single file:

```bash
curl -O https://raw.githubusercontent.com/Fgorrd/lanbeam/main/lanbeam.py
python lanbeam.py
```

Or clone:

```bash
git clone https://github.com/Fgorrd/lanbeam.git
cd lanbeam
python lanbeam.py
```

Or install as a command:

```bash
pip install .
lanbeam
```

## Options

```text
usage: lanbeam.py [-h] [--port PORT] [--pin PIN] [--expire MIN] [--host HOST] [--no-qr] [--name NAME] [--menu] [path]

positional arguments:
  path           File or folder to share (omit to open interactive menu)

options:
  --port PORT    Port to listen on (default: 8000)
  --pin PIN      Require a PIN to download
  --expire MIN   Auto-stop after MIN minutes
  --host HOST    Bind/advertise a specific host IP
  --no-qr        Do not print QR code
  --name NAME    Download name (default: original name)
  --menu         Force interactive menu
```

## How it works

1. Picks your LAN IP and binds a tiny HTTP server.
2. Generates a QR code (built-in, no external libs) pointing to that URL.
3. Serves a small HTML download page and the file stream.
4. (Folder mode) streams a ZIP archive generated on the fly into a temp file.

Everything is standard library: `http.server`, `socket`, `zipfile`, and an embedded QR generator.

## Notes

- Your phone and PC must be on the same network (Wi‑Fi/LAN). For internet access you'd need port forwarding/tunnel (out of scope).
- This is a simple convenience tool, not a hardened public file server. Use `--pin` and `--expire` on shared networks.
- Large folders are zipped to a temp file before serving (to know the size).

## License

[MIT](LICENSE)
