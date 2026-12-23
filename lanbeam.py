#!/usr/bin/env python3
"""lanbeam - share a file or folder over LAN with a QR code.

Zero dependencies. Python 3.9+.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import html
import http.server
import io
import mimetypes
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import zipfile
from pathlib import Path

VERSION = "0.1.0"


# ------------------------- QR (minimal, byte mode, ECC L) -------------------------
# Minimal QR Code generator for short ASCII/UTF-8 text (versions 1-9, ECC level L).
# Enough for LAN URLs. Based on the QR standard (ISO/IEC 18004) essentials.

def _qr_make_matrix(data: str):
    """Return a list[list[int]] QR matrix (0/1) or None if too long."""
    data_bytes = data.encode("utf-8")
    for version in range(1, 10):
        cap = _CAP_L[version]
        if len(data_bytes) <= cap:
            return _encode_version(version, data_bytes)
    return None


# capacities for byte mode, ECC L, versions 1..9
_CAP_L = {1: 17, 2: 32, 3: 53, 4: 78, 5: 106, 6: 134, 7: 154, 8: 192, 9: 230}
# ECC codewords per block for L
_ECC_L = {1: 7, 2: 10, 3: 15, 4: 20, 5: 26, 6: 18, 7: 20, 8: 24, 9: 30}
# number of blocks (group1 count, group1 data cw, group2 count, group2 data cw) for L
_BLOCKS_L = {
    1: (1, 19, 0, 0),
    2: (1, 34, 0, 0),
    3: (1, 55, 0, 0),
    4: (1, 80, 0, 0),
    5: (1, 108, 0, 0),
    6: (2, 68, 0, 0),
    7: (2, 78, 0, 0),
    8: (2, 97, 0, 0),
    9: (2, 116, 0, 0),
}
# alignment pattern centers (version -> list) ; version 1 has none
_ALIGN = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
}


def _encode_version(version, data_bytes: bytes):
    size = 17 + version * 4
    # data codewords count
    g1c, g1d, g2c, g2d = _BLOCKS_L[version]
    total_data = g1c * g1d + g2c * g2d

    # bit buffer
    bits = []
    def put(val, length):
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    # mode: byte = 0100
    put(0b0100, 4)
    # character count
    count_len = 8 if version <= 9 else 16
    put(len(data_bytes), count_len)
    for b in data_bytes:
        put(b, 8)
    # terminator
    term = min(4, total_data * 8 - len(bits))
    put(0, term)
    # pad to byte
    while len(bits) % 8:
        bits.append(0)
    # pad bytes
    pad = [0xEC, 0x11]
    i = 0
    while len(bits) < total_data * 8:
        put(pad[i % 2], 8)
        i += 1

    data_cw = [0] * total_data
    for j in range(total_data):
        v = 0
        for k in range(8):
            v = (v << 1) | bits[j * 8 + k]
        data_cw[j] = v

    # split blocks
    blocks = []
    off = 0
    for _ in range(g1c):
        blocks.append(data_cw[off:off + g1d]); off += g1d
    for _ in range(g2c):
        blocks.append(data_cw[off:off + g2d]); off += g2d

    ecc_count = _ECC_L[version]
    ecc_blocks = [_rs_compute(block, ecc_count) for block in blocks]

    # interleave
    result = []
    max_data = max(len(b) for b in blocks)
    for j in range(max_data):
        for b in blocks:
            if j < len(b):
                result.append(b[j])
    for j in range(ecc_count):
        for b in ecc_blocks:
            result.append(b[j])

    # remainder bits
    remainder = {1:0,2:7,3:7,4:7,5:7,6:7,7:0,8:0,9:0}[version]

    # place modules
    grid = [[None] * size for _ in range(size)]  # None = unset
    is_func = [[False] * size for _ in range(size)]

    def set_func(r, c, val):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            is_func[r][c] = True

    def place_finder(r, c):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r + dr, c + dc
                if not (0 <= rr < size and 0 <= cc < size):
                    continue
                if 0 <= dr <= 6 and (dc == 0 or dc == 6):
                    val = 1
                elif 0 <= dc <= 6 and (dr == 0 or dr == 6):
                    val = 1
                elif 2 <= dr <= 4 and 2 <= dc <= 4:
                    val = 1
                else:
                    val = 0
                set_func(rr, cc, val)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # separators already handled by finder border (val 0). ensure separator area
    # timing
    for i in range(8, size - 8):
        val = i % 2 == 0
        set_func(6, i, 1 if val else 0)
        set_func(i, 6, 1 if val else 0)

    # alignment
    centers = _ALIGN[version]
    for r in centers:
        for c in centers:
            # skip if overlaps finder
            if is_func[r][c]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    if max(abs(dr), abs(dc)) != 1:  # center and border
                        val = 1 if max(abs(dr), abs(dc)) in (0, 2) else 0
                        set_func(r + dr, c + dc, val)

    # dark module
    set_func(size - 8, 8, 1)

    # reserve format info areas
    for i in range(9):
        if not is_func[8][i]:
            set_func(8, i, 0); is_func[8][i] = True; grid[8][i] = None; is_func[8][i] = False
        if not is_func[i][8]:
            set_func(i, 8, 0); is_func[i][8] = True; grid[i][8] = None; is_func[i][8] = False
    for i in range(8):
        # top-right
        rr, cc = 8, size - 1 - i
        grid[rr][cc] = None
        # bottom-left
        rr, cc = size - 1 - i, 8
        grid[rr][cc] = None
    # mark format as reserved (not function data, but reserved)
    reserved = [[False] * size for _ in range(size)]
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True
    # version info for >=7
    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            bit = (vbits >> i) & 1
            r1 = size - 11 + i % 3
            c1 = i // 3
            r2 = i // 3
            c2 = size - 11 + i % 3
            set_func(r1, c1, bit)
            set_func(r2, c2, bit)

    # place data bits
    bit_idx = 0
    total_bits = len(result) * 8 + remainder
    # iterate columns right-to-left in pairs
    c = size - 1
    direction = -1  # -1 up, +1 down
    row = size - 1
    while c > 0:
        if c == 6:
            c -= 1
        for i in range(size):
            r = row + (i * direction)
            for dc in (0, -1):
                cc = c + dc
                if cc < 0 or cc >= size:
                    continue
                if is_func[r][cc] or reserved[r][cc]:
                    continue
                if bit_idx < len(result) * 8:
                    byte = result[bit_idx // 8]
                    bit = (byte >> (7 - (bit_idx % 8))) & 1
                elif bit_idx < total_bits:
                    bit = 0
                else:
                    bit = None
                grid[r][cc] = bit
                bit_idx += 1
        c -= 2
        direction *= -1
        row = 0 if direction == 1 else size - 1

    # fill remaining unset as 0
    for r in range(size):
        for c in range(size):
            if grid[r][c] is None and not is_func[r][c]:
                grid[r][c] = 0

    # mask selection (try 0-7, pick lowest penalty)
    best = None
    best_score = None
    for mask in range(8):
        masked = _apply_mask(grid, is_func, reserved, size, mask)
        _write_format(masked, size, mask, 0)  # ECC L = 01 -> bits 01? Actually L=01
        score = _penalty(masked, size)
        if best_score is None or score < best_score:
            best_score = score
            best = masked
    return best


def _apply_mask(grid, is_func, reserved, size, mask):
    out = [row[:] for row in grid]
    for r in range(size):
        for c in range(size):
            if is_func[r][c] or reserved[r][c]:
                continue
            if out[r][c] is None:
                out[r][c] = 0
            if _mask_bit(mask, r, c):
                out[r][c] ^= 1
    return out


def _mask_bit(mask, r, c):
    if mask == 0: return (r + c) % 2 == 0
    if mask == 1: return r % 2 == 0
    if mask == 2: return c % 3 == 0
    if mask == 3: return (r + c) % 3 == 0
    if mask == 4: return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5: return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    if mask == 7: return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0
    return False


def _format_bits(mask, ecc_level_bits=0b01):  # L = 01
    data = (ecc_level_bits << 3) | mask
    # BCH(15,5)
    rem = _bch(data << 10, 0x537, 10)
    bits = ((data << 10) | rem) ^ 0x5412
    return bits


def _bch(value, poly, poly_len):
    # get msb position of value
    vlen = value.bit_length()
    for i in range(vlen - poly_len, -1, -1):
        if (value >> (i + poly_len)) & 1:
            value ^= poly << i
    return value


def _write_format(grid, size, mask, ecc):
    bits = _format_bits(mask, 0b01)
    # around top-left
    positions1 = [(8,0),(8,1),(8,2),(8,3),(8,4),(8,5),(8,7),(8,8),(7,8),(5,8),(4,8),(3,8),(2,8),(1,8),(0,8)]
    for i, (r, c) in enumerate(positions1):
        grid[r][c] = (bits >> (14 - i)) & 1
    # other two edges
    positions2 = [(8, size-1),(8,size-2),(8,size-3),(8,size-4),(8,size-5),(8,size-6),(8,size-7),(size-7,8),(size-6,8),(size-5,8),(size-4,8),(size-3,8),(size-2,8),(size-1,8)]
    for i, (r, c) in enumerate(positions2):
        grid[r][c] = (bits >> (14 - i)) & 1


def _version_bits(version):
    # BCH(18,6) with poly 0x1f25
    rem = version << 12
    poly = 0x1f25
    for i in range(rem.bit_length() - 12, -1, -1):
        if (rem >> (i + 12)) & 1:
            rem ^= poly << i
    return (version << 12) | rem


def _penalty(grid, size):
    # normalize None -> 0 defensively
    g = [[(0 if v is None else v) for v in row] for row in grid]
    score = 0
    # rule 1: runs
    for r in range(size):
        run = 1
        for c in range(1, size):
            if g[r][c] == g[r][c-1]:
                run += 1
            else:
                if run >= 5: score += 3 + (run - 5)
                run = 1
        if run >= 5: score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if g[r][c] == g[r-1][c]:
                run += 1
            else:
                if run >= 5: score += 3 + (run - 5)
                run = 1
        if run >= 5: score += 3 + (run - 5)
    # rule 2: 2x2
    for r in range(size-1):
        for c in range(size-1):
            v = g[r][c]
            if v == g[r][c+1] == g[r+1][c] == g[r+1][c+1]:
                score += 3
    # rule 3: finder-like
    pat1 = [1,0,1,1,1,0,1,0,0,0,0]
    pat2 = [0,0,0,0,1,0,1,1,1,0,1]
    for r in range(size):
        row = g[r]
        for c in range(size - 10):
            seg = row[c:c+11]
            if seg == pat1 or seg == pat2: score += 40
    for c in range(size):
        col = [g[r][c] for r in range(size)]
        for r in range(size - 10):
            seg = col[r:r+11]
            if seg == pat1 or seg == pat2: score += 40
    # rule 4: dark ratio
    dark = sum(sum(row) for row in g)
    total = size * size
    k = abs(dark * 20 - total * 10) // total
    score += k * 10
    return score


# GF(256) for Reed-Solomon
def _gf_init():
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11d
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log

_GF_EXP, _GF_LOG = _gf_init()

def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]

def _rs_poly(nsym):
    g = [1]
    for i in range(nsym):
        ng = [0] * (len(g) + 1)
        for j, v in enumerate(g):
            ng[j] ^= v
            ng[j+1] ^= _gf_mul(v, _GF_EXP[i])
        g = ng
    return g

def _rs_compute(data, nsym):
    gen = _rs_poly(nsym)
    res = [0] * nsym
    for d in data:
        factor = d ^ res[0]
        res = res[1:] + [0]
        for i, g in enumerate(gen[1:]):
            res[i] ^= _gf_mul(g, factor)
    return res


def qr_to_text(matrix, border=2):
    """Render QR matrix as ASCII (widely compatible in Windows terminals)."""
    if not matrix:
        return None
    size = len(matrix)
    w = size + border * 2

    def get(r, c):
        rr = r - border
        cc = c - border
        if 0 <= rr < size and 0 <= cc < size:
            return matrix[rr][cc]
        return 0  # white

    # Use "##" per module for better square proportions in most consoles.
    lines = []
    for r in range(w):
        row = []
        for c in range(w):
            row.append("##" if get(r, c) else "  ")
        lines.append("  " + "".join(row))
    return "\n".join(lines)

def get_lan_ip():
    # best-effort LAN IP without sending data
    ips = get_all_lan_ips()
    # prefer 192.168/10./172. private ranges
    for ip in ips:
        if ip.startswith("192.168.") or ip.startswith("10.") or ip.startswith("172."):
            return ip
    return ips[0] if ips else "127.0.0.1"


def get_all_lan_ips():
    results = []
    # UDP trick (no packets sent)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            results.append(ip)
    except Exception:
        pass
    # hostname lookup
    try:
        host = socket.gethostname()
        _, _, addrs = socket.gethostbyname_ex(host)
        for ip in addrs:
            if ip and not ip.startswith("127.") and ip not in results:
                results.append(ip)
    except Exception:
        pass
    if not results:
        results.append("127.0.0.1")
    return results


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit == "B":
                return f"{n} {unit}"
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def make_zip(folder: Path) -> Path:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip", prefix="lanbeam-")
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(folder):
            for name in files:
                full = Path(root) / name
                rel = full.relative_to(folder.parent)
                z.write(full, arcname=str(rel))
    return Path(tmp.name)


class Share:
    def __init__(self, path: Path, name: str | None = None, pin: str | None = None):
        self.path = path
        self.is_dir = path.is_dir()
        self.pin = pin
        self.token = secrets.token_urlsafe(16)
        self.temp_zip: Path | None = None
        if self.is_dir:
            self.download_name = (name or path.name) + ".zip"
            self.content_type = "application/zip"
        else:
            self.download_name = name or path.name
            self.content_type = mimetypes.guess_type(self.download_name)[0] or "application/octet-stream"

    def prepare(self):
        if self.is_dir:
            print("  Zipping folder...")
            self.temp_zip = make_zip(self.path)
            self.file_path = self.temp_zip
        else:
            self.file_path = self.path
        self.size = self.file_path.stat().st_size

    def cleanup(self):
        if self.temp_zip and self.temp_zip.exists():
            with contextlib.suppress(Exception):
                self.temp_zip.unlink()

    def check_pin(self, provided: str | None) -> bool:
        if not self.pin:
            return True
        return provided == self.pin


HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>lanbeam — download</title>
  <style>
    :root { --bg:#0b1020; --card:#141a2e; --muted:#9aa4bf; --text:#eef2ff; --accent:#7c6cff; --accent2:#4dd0e1; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
           background: radial-gradient(1200px 600px at 20% -10%, #2a1f5e 0%, transparent 60%),
                       radial-gradient(900px 500px at 100% 0%, #123b4a 0%, transparent 60%), var(--bg);
           color:var(--text); min-height:100vh; display:flex; align-items:center; justify-content:center; padding:24px; }
    .card { width:100%; max-width:520px; background:linear-gradient(180deg, rgba(255,255,255,.04), rgba(255,255,255,.01));
            border:1px solid rgba(255,255,255,.08); border-radius:24px; padding:32px; box-shadow:0 20px 60px rgba(0,0,0,.35); }
    .badge { display:inline-block; padding:6px 12px; border-radius:999px; background:rgba(124,108,255,.18); color:#c9c2ff;
             font-size:12px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; margin-bottom:18px; }
    h1 { margin:0 0 8px; font-size:28px; line-height:1.2; word-break:break-word; }
    .meta { color:var(--muted); margin:0 0 24px; font-size:15px; }
    .filebox { background:rgba(0,0,0,.25); border:1px solid rgba(255,255,255,.06); border-radius:16px; padding:16px 18px; margin-bottom:22px; }
    .name { font-weight:600; word-break:break-word; }
    .size { color:var(--muted); font-size:14px; margin-top:6px; }
    .btn { display:block; width:100%; text-align:center; text-decoration:none; padding:16px 20px; border-radius:14px;
           font-size:16px; font-weight:700; color:white; background:linear-gradient(135deg, var(--accent), #5a8bff);
           box-shadow:0 8px 24px rgba(124,108,255,.35); border:0; cursor:pointer; }
    .btn:hover { filter:brightness(1.06); }
    .note { margin-top:18px; color:#8d96ad; font-size:13px; text-align:center; }
    .pin { width:100%; padding:14px 16px; border-radius:12px; border:1px solid rgba(255,255,255,.14); background:rgba(0,0,0,.25);
           color:white; font-size:16px; margin-bottom:12px; }
    .err { color:#ff8a8a; font-size:14px; margin-bottom:12px; }
    footer { margin-top:22px; text-align:center; color:#6f7891; font-size:12px; }
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">lanbeam</div>
    <h1>Ready to download</h1>
    <p class="meta">Shared over your local network. Direct transfer, no cloud.</p>
    <div class="filebox">
      <div class="name">__NAME__</div>
      <div class="size">__SIZE__</div>
    </div>
    __BODY__
    <footer>lanbeam • local file drop</footer>
  </div>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "lanbeam/0.1"
    sys_version = ""

    def log_message(self, fmt, *args):
        msg = fmt % args
        # keep logs minimal
        if "GET /download" in msg or "GET / " in msg or "GET /?":
            pass
        sys.stdout.write(f"  [{self.log_date_time_string()}] {self.address_string()} {msg}\n")
        sys.stdout.flush()

    def _send_html(self, status: int, body: str):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _page(self, inner: str, error: str = ""):
        share: Share = self.server.share  # type: ignore
        err_html = f'<div class="err">{html.escape(error)}</div>' if error else ""
        body = err_html + inner
        page = (HTML_PAGE
                .replace("__NAME__", html.escape(share.download_name))
                .replace("__SIZE__", human_size(share.size))
                .replace("__BODY__", body))
        return page

    def _authed(self, params) -> bool:
        share: Share = self.server.share  # type: ignore
        return share.check_pin(params.get("pin", [""])[0] if share.pin else None)

    def do_GET(self):
        share: Share = self.server.share  # type: ignore
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/":
            if share.pin and not self._authed(params):
                inner = """<form method="get" action="/dl">
  <input class="pin" type="password" name="pin" placeholder="Enter PIN" inputmode="numeric" autocomplete="off" />
  <button class="btn" type="submit">Unlock &amp; Download</button>
</form>
<p class="note">This share is protected with a PIN.</p>"""
                self._send_html(200, self._page(inner))
                return
            # show download button
            pin_field = ""
            if share.pin:
                pin = html.escape(params.get("pin", [""])[0])
                pin_field = f'<input type="hidden" name="pin" value="{pin}"/>'
            inner = f"""<form method="get" action="/dl">
  {pin_field}
  <button class="btn" type="submit">Download</button>
</form>
<p class="note">Keep this tab open until the transfer finishes.</p>"""
            self._send_html(200, self._page(inner))
            return

        if parsed.path == "/dl":
            if share.pin and not self._authed(params):
                inner = """<form method="get" action="/dl">
  <input class="pin" type="password" name="pin" placeholder="Enter PIN" inputmode="numeric" autocomplete="off" />
  <button class="btn" type="submit">Unlock &amp; Download</button>
</form>
<p class="note">This share is protected with a PIN.</p>"""
                self._send_html(403, self._page(inner, "Wrong PIN."))
                return
            self._serve_file()
            return

        if parsed.path == "/health":
            data = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_html(404, self._page('<p class="note">Not found.</p>'))

    def _serve_file(self):
        share: Share = self.server.share  # type: ignore
        path = share.file_path
        size = share.size
        name = share.download_name
        # RFC 5987 filename*
        safe = name.encode("ascii", "ignore").decode() or "download"
        quoted = urllib.parse.quote(name)
        self.send_response(200)
        self.send_header("Content-Type", share.content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f"attachment; filename=\"{safe}\"; filename*=UTF-8''{quoted}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024 * 256)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
        self.server.download_count = getattr(self.server, "download_count", 0) + 1  # type: ignore
        sys.stdout.write(f"  ✓ Download completed ({self.server.download_count})\n")  # type: ignore
        sys.stdout.flush()


class QuietThreadingHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

def parse_args():
    p = argparse.ArgumentParser(prog="lanbeam", description="Share a file or folder over LAN with a QR code. Zero dependencies.")
    p.add_argument("path", nargs="?", help="File or folder to share (omit to open interactive menu)")
    p.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    p.add_argument("--pin", default=None, help="Require a PIN to download")
    p.add_argument("--expire", type=float, default=None, metavar="MIN", help="Auto-stop after MIN minutes")
    p.add_argument("--host", default=None, help="Bind/advertise a specific host IP")
    p.add_argument("--no-qr", action="store_true", help="Do not print QR code")
    p.add_argument("--name", default=None, help="Download name (default: original name)")
    p.add_argument("--menu", action="store_true", help="Force interactive menu")
    p.add_argument("--version", action="version", version=f"lanbeam {VERSION}")
    return p.parse_args()


def _clear_screen():
    try:
        os.system("cls" if os.name == "nt" else "clear")
    except Exception:
        pass


def _pick_path_interactive() -> Path | None:
    print()
    print("  lanbeam — LAN file drop")
    print("  =======================")
    print()
    print("  [1] Share a file")
    print("  [2] Share a folder")
    print("  [3] Show my LAN address")
    print("  [0] Exit")
    print()
    choice = input("  Select option: ").strip()

    if choice == "0":
        return None
    if choice == "3":
        print()
        print(f"  Your LAN IP: {get_lan_ip()}")
        print()
        input("  Press Enter to return to menu...")
        return "MENU"  # type: ignore
    if choice not in ("1", "2"):
        print("  Invalid choice.")
        time.sleep(1)
        return "MENU"  # type: ignore

    print()
    print("  Tip: drag & drop the file/folder here, or paste a path.")
    raw = input("  Path: ").strip()
    # Windows drag&drop may add quotes
    if (raw.startswith('"') and raw.endswith('"')) or (raw.startswith("'") and raw.endswith("'")):
        raw = raw[1:-1]
    raw = raw.strip()
    if not raw:
        print("  No path provided.")
        time.sleep(1)
        return "MENU"  # type: ignore

    p = Path(raw).expanduser().resolve()
    if not p.exists():
        print(f"  Not found: {p}")
        input("  Press Enter to return to menu...")
        return "MENU"  # type: ignore
    if choice == "1" and not p.is_file():
        print("  That is not a file.")
        input("  Press Enter to return to menu...")
        return "MENU"  # type: ignore
    if choice == "2" and not p.is_dir():
        print("  That is not a folder.")
        input("  Press Enter to return to menu...")
        return "MENU"  # type: ignore
    return p


def interactive_menu(default_port=8000):
    """Simple interactive menu for users who don't want to type commands."""
    while True:
        _clear_screen()
        target = _pick_path_interactive()
        if target is None:
            return None
        if target == "MENU":
            continue

        print()
        print("  Settings (press Enter for defaults)")
        pin = input("  PIN (empty = none): ").strip() or None

        expire_raw = input("  Auto-stop minutes (empty = no): ").strip()
        expire = None
        if expire_raw:
            try:
                expire = float(expire_raw.replace(",", "."))
                if expire <= 0:
                    expire = None
            except ValueError:
                print("  Invalid number, ignoring expiry.")
                expire = None

        port_raw = input(f"  Port [{default_port}]: ").strip()
        port = default_port
        if port_raw:
            try:
                port = int(port_raw)
            except ValueError:
                print("  Invalid port, using default.")
                port = default_port

        return {
            "path": target,
            "pin": pin,
            "expire": expire,
            "port": port,
            "host": None,
            "name": None,
            "no_qr": False,
        }


def run_share(target: Path, *, pin=None, expire=None, port=8000, host=None, name=None, no_qr=False):
    share = Share(target, name=name, pin=pin)
    share.prepare()

    host_ip = host or get_lan_ip()
    bind_host = "0.0.0.0"

    server = QuietThreadingHTTPServer((bind_host, port), Handler)
    server.share = share  # type: ignore
    server.download_count = 0  # type: ignore

    url = f"http://{host_ip}:{port}/"
    local_url = f"http://127.0.0.1:{port}/"
    all_ips = get_all_lan_ips()

    print()
    print("  lanbeam — LAN file drop")
    print()
    kind = "Folder (zip)" if share.is_dir else "File"
    print(f"  {kind:8}: {share.download_name} ({human_size(share.size)})")
    print(f"  Open on this PC: {local_url}")
    print(f"  Open on phone :  {url}")
    if len(all_ips) > 1:
        print("  Other LAN IPs :  " + ", ".join(all_ips))
    if expire:
        print(f"  Expires : in {expire:g} min")
    if pin:
        print(f"  PIN     : {pin}")
    print()
    print("  If phone can't open: check same Wi-Fi, disable VPN, allow Python in firewall.")
    print()

    if not no_qr:
        matrix = _qr_make_matrix(url)
        qr = qr_to_text(matrix)
        if qr:
            print("  Scan to download (QR):")
            print(qr)
        else:
            print("  (QR unavailable for this URL length)")
        print()

    # Open local page automatically for convenience
    with contextlib.suppress(Exception):
        webbrowser.open(local_url)

    print("  Press Ctrl+C to stop sharing and return.")
    print()

    def serve():
        with server:
            server.serve_forever(poll_interval=0.3)

    t = threading.Thread(target=serve, daemon=True)
    t.start()

    expired = {"v": False}

    if expire:
        def _expire():
            expired["v"] = True
            print("\n  Time expired. Stopping...")
            with contextlib.suppress(Exception):
                server.shutdown()
        timer = threading.Timer(expire * 60, _expire)
        timer.daemon = True
        timer.start()
    else:
        timer = None

    try:
        while t.is_alive():
            t.join(timeout=0.5)
    except KeyboardInterrupt:
        print("\n  Stopping...")
    finally:
        if timer:
            with contextlib.suppress(Exception):
                timer.cancel()
        with contextlib.suppress(Exception):
            server.shutdown()
        share.cleanup()
        print("  Share stopped.")


def main():
    args = parse_args()

    # Interactive menu when no path given or --menu
    if args.menu or not args.path:
        while True:
            cfg = interactive_menu(default_port=args.port)
            if not cfg:
                print("  Bye.")
                return
            run_share(
                cfg["path"],
                pin=cfg["pin"] or args.pin,
                expire=cfg["expire"] if cfg["expire"] is not None else args.expire,
                port=cfg["port"],
                host=cfg["host"] or args.host,
                name=cfg["name"] or args.name,
                no_qr=cfg["no_qr"] or args.no_qr,
            )
            print()
            again = input("  Share another file? [Y/n]: ").strip().lower()
            if again == "n":
                print("  Bye.")
                return
            # loop back to menu
        return

    target = Path(args.path).expanduser().resolve()
    if not target.exists():
        print(f"Error: not found: {target}", file=sys.stderr)
        sys.exit(1)

    run_share(
        target,
        pin=args.pin,
        expire=args.expire,
        port=args.port,
        host=args.host,
        name=args.name,
        no_qr=args.no_qr,
    )


if __name__ == "__main__":
    main()
