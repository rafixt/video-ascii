# Termux Video ASCII 🎬

Play a video inside Termux as tiny **dots** and **symbols**.
No OpenCV, no pygame — just Python and ffmpeg.

> Termux adaptations inspired by the ASCII eyes / Colour-eye / Colourful ASCII
> projects in [Biswajit Sahoo's (@neutron.py) Py-animation](https://github.com/Biswajit-sahoo-code/Py-animation).
> The original idea and credit belong to the original author.

## Files

| File | What it does |
|---|---|
| `ascii_eyes.py` | Video as Braille dots, with a 5-second draw-in intro (dots appear at random moments) |
| `colour_eye.py` | Video as coloured ASCII symbols (`. :-=+*#%@`), with audio |
| `colourful_ascii_hd.py` | Coloured dots at higher FPS — shrink the font for HD-like detail |

All three automatically crop black bars, hold the last frame during black
flashes, fit the terminal size, and handle portrait and landscape video.

## Install (once)

```bash
pkg update
pkg install python ffmpeg
termux-setup-storage
```

## How to run

Set `VIDEO_PATH` at the top of the file, then:

```bash
python ascii_eyes.py
```

Or pass the path directly:

```bash
python ascii_eyes.py /sdcard/Download/video.mp4
python colour_eye.py /sdcard/DCIM/Camera/eye.mp4
python colourful_ascii_hd.py /sdcard/Download/video.mp4
```

Stop with **Ctrl + C**.

## Options

```bash
python ascii_eyes.py video.mp4 --mode ascii    # symbols instead of dots
python ascii_eyes.py video.mp4 --color         # coloured dots
python ascii_eyes.py video.mp4 --loop          # repeat forever
python ascii_eyes.py video.mp4 --audio         # play sound too
python ascii_eyes.py video.mp4 --invert        # for white-background videos
python ascii_eyes.py video.mp4 --intro 0       # disable the draw-in intro
python ascii_eyes.py video.mp4 --width 80      # fixed width in characters
python ascii_eyes.py video.mp4 --threshold 90  # more dots (lower = more)
```

You can also edit the settings block at the top of each file
(`VIDEO_PATH`, `MODE`, `COLOR`, `INTRO`, `CONTRAST`, ...).

## Tips

- Shrink the Termux font (pinch to zoom out) — more characters on screen
  means a sharper picture.
- High-contrast videos (like an eye close-up) look best.
- Too dark or too bright? Lower or raise `--threshold`.
- If the video is not found, run `termux-setup-storage` first and allow access.

## Credits

- Original projects: [Py-animation](https://github.com/Biswajit-sahoo-code/Py-animation) by Biswajit Sahoo (@neutron.py)
- Termux versions rewritten with ffmpeg + pure Python so they run on a phone.
