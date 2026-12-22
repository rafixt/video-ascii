#!/usr/bin/env python3
"""
ASCII Eyes - Termux dot/symbol video player with draw-in intro.

Play a video inside Termux as dots and symbols.

Just change VIDEO_PATH below, or pass the path on the command line:
    python termux_dot_video.py /sdcard/Download/video.mp4

Install once in Termux:
    pkg update
    pkg install python ffmpeg
    termux-setup-storage

Stop with Ctrl + C
"""

import argparse
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time

# ============================ SETTINGS ============================

# Path to your video
VIDEO_PATH = "/sdcard/Download/video.mp4"

# "braille" = picture made of tiny dots
# "ascii"   = picture made of symbols like . : ; + * # @
MODE = "braille"

WIDTH = 0            # 0 = full Termux screen; or set 80, 100, ...
FPS = 24             # max frame rate; 0 = the video's own FPS
COLOR = False        # True = coloured dots/symbols
INVERT = False       # try True for white-background videos
CONTRAST = 1.15      # 1.0 = normal, higher = more contrast
THRESHOLD = 128      # dot threshold; lower = more dots, higher = fewer
DITHER = True        # True = grey areas become scattered-dot shading
LOOP = False         # True = restart when the video ends
PLAY_AUDIO = False   # True = also play audio via ffplay (rough sync)
INTRO = 5.0          # seconds for the draw-in intro (0 = off)
AUTO_CROP = True     # automatically crop black bars around the video
HIDE_BLACKOUTS = True  # hold the last frame during black flashes
INK = (240, 220, 205)  # dot colour when COLOR=False; None = terminal colour

ASCII_CHARS = " .:-=+*#%@"   # symbols from light to dense

# =====================================================================

# Bit values of the 2x4 dots in a Braille cell
BRAILLE_BITS = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)

# 4x4 Bayer matrix, turns grey into scattered dots
BAYER = (
    (0, 8, 2, 10),
    (12, 4, 14, 6),
    (3, 11, 1, 9),
    (15, 7, 13, 5),
)

RESET = "\033[0m"
_color_cache = {}

def color_escape(r, g, b):
    """Quantise a colour and build its ANSI escape (cached)."""
    key = (min(255, r // 24 * 24 + 12),
           min(255, g // 24 * 24 + 12),
           min(255, b // 24 * 24 + 12))
    esc = _color_cache.get(key)
    if esc is None:
        esc = f"\033[38;2;{key[0]};{key[1]};{key[2]}m"
        _color_cache[key] = esc
    return esc

def make_lut(invert, contrast):
    """Precompute contrast/invert for every brightness value."""
    lut = []
    for v in range(256):
        x = (v - 128) * contrast + 128
        if invert:
            x = 255 - x
        lut.append(max(0, min(255, int(x))))
    return lut

def probe_video(path):
    """Read video width, height, fps. Falls back to 16:9."""
    width, height, fps = 16, 9, 0.0
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries",
             "stream=width,height,avg_frame_rate,r_frame_rate"
             ":stream_side_data=rotation",
             "-of", "json", path],
            capture_output=True, text=True, timeout=15,
        )
        stream = json.loads(out.stdout)["streams"][0]
        width = int(stream["width"])
        height = int(stream["height"])
        for side in stream.get("side_data_list", []):
            if abs(int(side.get("rotation", 0))) in (90, 270):
                width, height = height, width
        for key in ("avg_frame_rate", "r_frame_rate"):
            num, _, den = str(stream.get(key, "0/1")).partition("/")
            if float(den or 1) > 0 and float(num) > 0:
                fps = float(num) / float(den or 1)
                break
    except Exception:
        pass
    return width, height, fps

def detect_crop(path, video_w, video_h):
    """Find a crop that removes black bars, or None."""
    try:
        out = subprocess.run(
            ["ffmpeg", "-v", "info", "-i", path,
             "-vf", "fps=2,cropdetect=limit=24:round=2",
             "-t", "10", "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
        found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", out.stderr)
        if not found:
            return None
        w, h, x, y = (int(v) for v in collections.Counter(found).most_common(1)[0][0])
        # No crop needed for a full frame; ignore suspiciously small crops
        if (w, h) == (video_w, video_h):
            return None
        if w < video_w * 0.4 or h < video_h * 0.4:
            return None
        return w, h, x, y
    except Exception:
        return None

def fit_terminal(video_w, video_h, wanted_width):
    """Fit the video into the terminal, keeping aspect ratio."""
    term = shutil.get_terminal_size((80, 24))
    aspect = video_w / video_h if video_h else 16 / 9
    # A character is about twice as tall as wide, hence the 2
    max_cols = max(10, term.columns - 2)
    max_rows = max(5, term.lines - 2)
    cols = wanted_width or max_cols
    cols = max(10, min(cols, max_cols))
    rows = int(cols / (2 * aspect))
    if rows > max_rows:
        rows = max_rows
        cols = int(rows * 2 * aspect)
    return max(10, cols), max(5, rows)

def render_braille(frame, cols, rows, lut, threshold, dither, color,
                   reveal=1.0, mask=None):
    pw = cols * 2
    lines = []
    bias = threshold - 128
    for cy in range(rows):
        parts = []
        last_esc = None
        for cx in range(cols):
            if mask is not None and mask[cy][cx] > reveal:
                parts.append("\u2800")
                continue
            bits = 0
            r_sum = g_sum = b_sum = lit = 0
            for dy in range(4):
                y = cy * 4 + dy
                row_base = y * pw
                for dx in range(2):
                    x = cx * 2 + dx
                    i = (row_base + x) * 3
                    r, g, b = frame[i], frame[i + 1], frame[i + 2]
                    lum = lut[(r * 299 + g * 587 + b * 114) // 1000]
                    if dither:
                        limit = (BAYER[y & 3][x & 3] + 0.5) * 16 + bias
                    else:
                        limit = threshold
                    if lum > limit:
                        bits |= BRAILLE_BITS[dy][dx]
                        r_sum += r
                        g_sum += g
                        b_sum += b
                        lit += 1
            if color and lit:
                esc = color_escape(r_sum // lit, g_sum // lit, b_sum // lit)
                if esc != last_esc:
                    parts.append(esc)
                    last_esc = esc
            parts.append(chr(0x2800 + bits))
        if color:
            parts.append(RESET)
        lines.append("".join(parts))
    return "\r\n".join(lines)

def render_ascii(frame, cols, rows, lut, color, reveal=1.0, mask=None):
    chars = ASCII_CHARS
    last = len(chars) - 1
    lines = []
    for y in range(rows):
        parts = []
        last_esc = None
        row_base = y * cols
        for x in range(cols):
            if mask is not None and mask[y][x] > reveal:
                parts.append(" ")
                continue
            i = (row_base + x) * 3
            r, g, b = frame[i], frame[i + 1], frame[i + 2]
            lum = lut[(r * 299 + g * 587 + b * 114) // 1000]
            ch = chars[lum * last // 255]
            if color and ch != " ":
                esc = color_escape(r, g, b)
                if esc != last_esc:
                    parts.append(esc)
                    last_esc = esc
            parts.append(ch)
        if color:
            parts.append(RESET)
        lines.append("".join(parts))
    return "\r\n".join(lines)

def read_exact(stream, size):
    """Read exactly size bytes from the pipe; None at end."""
    buf = bytearray()
    while len(buf) < size:
        chunk = stream.read(size - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)

def play_once(path, args):
    video_w, video_h, src_fps = probe_video(path)
    fps = args.fps or src_fps or 24
    if src_fps:
        fps = min(fps, src_fps)
    fps = max(1.0, min(fps, 60.0))

    crop = detect_crop(path, video_w, video_h) if args.crop else None
    if crop:
        video_w, video_h = crop[0], crop[1]

    cols, rows = fit_terminal(video_w, video_h, args.width)
    # Centre the picture on tall phone screens instead of
    # sticking it to the top with empty space underneath.
    _term = shutil.get_terminal_size((80, 24))
    pad_top = max(0, (_term.lines - rows) // 2)
    pad_left = max(0, (_term.columns - cols) // 2)
    if args.mode == "braille":
        pw, ph = cols * 2, rows * 4
    else:
        pw, ph = cols, rows
    frame_size = pw * ph * 3
    lut = make_lut(args.invert, CONTRAST)

    # During the intro each cell appears at a random moment
    rng = random.Random(7)
    mask = [[rng.random() for _ in range(cols)] for _ in range(rows)]

    filters = []
    if crop:
        filters.append(f"crop={crop[0]}:{crop[1]}:{crop[2]}:{crop[3]}")
    filters.append(f"fps={fps:.3f}")
    filters.append(f"scale={pw}:{ph}:flags=area")
    cmd = [
        "ffmpeg", "-v", "error", "-i", path, "-an",
        "-vf", ",".join(filters),
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)

    audio = None
    if args.audio and shutil.which("ffplay"):
        audio = subprocess.Popen(
            ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    out = sys.stdout.buffer
    is_tty = sys.stdout.isatty()
    frames = 0
    prev_frame = None
    try:
        if is_tty:
            # Alternate screen + hidden cursor, keeps scrollback clean
            out.write(b"\033[?1049h\033[?25l\033[H")
            out.flush()
        start = None
        while True:
            frame = read_exact(proc.stdout, frame_size)
            if frame is None:
                break
            if start is None:
                # ffmpeg startup time does not count as video time
                start = time.monotonic()

            # If behind schedule, skip frames to resync
            now = time.monotonic()
            while now - (start + frames / fps) > 1.5 / fps:
                frames += 1
                frame = read_exact(proc.stdout, frame_size)
                if frame is None:
                    break
                now = time.monotonic()
            if frame is None:
                break

            # Hold the previous frame on a fully black frame
            if HIDE_BLACKOUTS and prev_frame is not None:
                sample = frame[::3000]
                if sum(sample) / len(sample) < 10:
                    frame = prev_frame
            prev_frame = frame

            reveal = 1.0
            if args.intro > 0:
                reveal = min(1.0, (frames / fps) / args.intro)
            if args.mode == "braille":
                text = render_braille(frame, cols, rows, lut,
                                      args.threshold, DITHER, args.color,
                                      reveal, mask)
            else:
                text = render_ascii(frame, cols, rows, lut, args.color,
                                    reveal, mask)
            if not args.color and INK and is_tty:
                text = color_escape(*INK) + text + RESET

            if pad_top or pad_left:
                text = "\r\n" * pad_top + "\r\n".join(
                    " " * pad_left + line for line in text.split("\r\n"))
            if is_tty:
                # Erase to the end of each line and below the frame,
                # so no old dots remain - without clearing the whole
                # screen, which made the picture flicker/jump.
                text = text.replace("\r\n", "\033[K\r\n") + "\033[K\033[J"
                out.write(b"\033[H")
            out.write(text.encode("utf-8"))
            if is_tty:
                draw_signature(out)
            if not is_tty:
                out.write(b"\n")
            out.flush()
            frames += 1

            if args.frames and frames >= args.frames:
                break

            delay = start + frames / fps - time.monotonic()
            if delay > 0:
                time.sleep(delay)
    finally:
        if is_tty:
            out.write(b"\033[?25h\033[?1049l")   # restore cursor + previous screen
            out.flush()
        # Close the pipe first or ffmpeg can block while writing
        try:
            proc.stdout.close()
        except Exception:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if audio:
            audio.terminate()

    if frames == 0:
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        print("Could not read any frame from the video.", file=sys.stderr)
        if err:
            print(err, file=sys.stderr)
        return False
    return True


def draw_signature(out):
    """White RAFIxT box in the bottom-right corner."""
    term = shutil.get_terminal_size((80, 24))
    box = ["╭──────────╮", "│  RAFIxT  │", "╰──────────╯"]
    x = max(1, term.columns - len(box[0]))
    y = max(1, term.lines - 3)
    seq = "".join(
        f"\033[{y + i};{x}H\033[38;2;255;255;255m{line}"
        for i, line in enumerate(box))
    out.write((seq + "\033[0m").encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(
        description="Play a video in Termux as dots/symbols")
    parser.add_argument("video", nargs="?", default=VIDEO_PATH,
                        help="video path (defaults to VIDEO_PATH in the code)")
    parser.add_argument("--mode", choices=("braille", "ascii"), default=MODE)
    parser.add_argument("--width", type=int, default=WIDTH)
    parser.add_argument("--fps", type=float, default=FPS)
    parser.add_argument("--threshold", type=int, default=THRESHOLD)
    parser.add_argument("--color", action=argparse.BooleanOptionalAction,
                        default=COLOR)
    parser.add_argument("--invert", action=argparse.BooleanOptionalAction,
                        default=INVERT)
    parser.add_argument("--loop", action=argparse.BooleanOptionalAction,
                        default=LOOP)
    parser.add_argument("--audio", action=argparse.BooleanOptionalAction,
                        default=PLAY_AUDIO)
    parser.add_argument("--intro", type=float, default=INTRO,
                        help="seconds for the draw-in intro (0 = off)")
    parser.add_argument("--crop", action=argparse.BooleanOptionalAction,
                        default=AUTO_CROP,
                        help="automatically crop black bars")
    parser.add_argument("--frames", type=int, default=0,
                        help="show only this many frames (for testing)")
    args = parser.parse_args()

    path = os.path.expandvars(os.path.expanduser(args.video))

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("ffmpeg not found. In Termux run:\n"
              "    pkg install python ffmpeg", file=sys.stderr)
        return 1

    if not os.path.isfile(path):
        print(f"Video not found: {path}\n"
              "Fix VIDEO_PATH at the top of the code, or run:\n"
              "    python termux_dot_video.py /sdcard/Download/video.mp4\n"
              "If phone storage is not visible, first run: termux-setup-storage",
              file=sys.stderr)
        return 1

    try:
        while True:
            if not play_once(path, args):
                return 1
            if not args.loop:
                break
    except KeyboardInterrupt:
        pass
    return 0

if __name__ == "__main__":
    sys.exit(main())
