#!/usr/bin/env python3
"""Render a demo video of one full unattended run.

Captures the REAL stdout of `python3 run.py --demo` (nothing is staged —
the agent actually runs), then renders the terminal session to
demo/demo.mp4 with PIL + ffmpeg, and saves the raw capture to
demo/demo-run.txt. Requires: Pillow + ffmpeg (dev-side only; the agent
itself is stdlib-only).

  python3 demo/render_video.py
"""
from __future__ import annotations

import subprocess
import sys
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")
W, H, FPS = 1280, 720, 10
BG = (13, 17, 23)
FG = (201, 209, 217)
GREEN = (126, 231, 135)
RED = (248, 81, 73)
YELLOW = (210, 153, 34)
WHITE = (255, 255, 255)
DIM = (139, 148, 158)
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def capture() -> list:
    proc = subprocess.run(
        [sys.executable, "run.py", "--demo"], cwd=ROOT,
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise SystemExit(f"demo run failed: {proc.returncode}\n{proc.stderr}")
    lines = proc.stdout.splitlines()
    with open(os.path.join(ROOT, "demo", "demo-run.txt"), "w") as fh:
        fh.write(proc.stdout)
    return lines


def color_of(line: str):
    if "DENIED" in line or "FAILED" in line:
        return RED
    if "instruction-like" in line or "Security" in line:
        return YELLOW
    if ": did " in line:
        return GREEN
    if line.startswith("Run finished") or line.startswith("# NightShift"):
        return WHITE
    return FG


def build_timeline(lines):
    """Return (events, total_seconds): events = [(show_at, line)]."""
    events = []
    t = 2.0  # title card
    in_summary = False
    for line in lines:
        if line.startswith("# NightShift run"):
            in_summary = True
        events.append((t, line))
        t += 0.22 if in_summary else 0.8
    return events, t + 3.0  # end hold


def main() -> int:
    from PIL import Image, ImageDraw, ImageFont
    lines = capture()
    events, total = build_timeline(lines)
    font = ImageFont.truetype(FONT_PATH, 19)
    bold = ImageFont.truetype(FONT_BOLD, 19)
    title_font = ImageFont.truetype(FONT_BOLD, 30)
    line_h, top, left = 25, 64, 28
    max_lines = (H - top - 16) // line_h

    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
         os.path.join(ROOT, "demo", "demo.mp4")],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)

    frames = int(total * FPS)
    for frame in range(frames):
        t = frame / FPS
        img = Image.new("RGB", (W, H), BG)
        draw = ImageDraw.Draw(img)
        if t < 2.0:
            draw.text((70, 280), "NightShift", font=title_font, fill=WHITE)
            draw.text((70, 330), "the PR triage agent you can walk away from",
                      font=font, fill=DIM)
            draw.text((70, 380), "one full unattended run · sandbox · mock brain · $0",
                      font=font, fill=DIM)
        else:
            draw.text((left, 18), "$ python3 run.py --demo", font=bold, fill=WHITE)
            visible = [ln for (show_at, ln) in events if show_at <= t]
            visible = visible[-max_lines:]
            y = top
            for ln in visible:
                draw.text((left, y), ln[:104], font=font, fill=color_of(ln))
                y += line_h
            if t > total - 3.0:
                draw.text((left, H - 40),
                          "trace: runs/latest/trace.jsonl · summary: runs/latest/summary.md",
                          font=font, fill=DIM)
        ffmpeg.stdin.write(img.tobytes())
    ffmpeg.stdin.close()
    ffmpeg.wait()
    print(f"demo/demo.mp4 written ({total:.0f}s, {len(lines)} lines captured)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
