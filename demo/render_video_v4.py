#!/usr/bin/env python3
"""Render the demo video v4 — the plain, human-edited cut.

Same honest pipeline as v1–v3: it re-runs the REAL demo
(`python3 run.py --demo`), saves the fresh capture to
demo/demo-run-v4.txt (the v1/v2/v3 captures are left untouched),
times each section to the female-voice narration in demo/narration/
(script: demo/demo-narration.txt, unchanged since v3) and muxes the
narration in.

What changed is only the edit. v3's pastel gradients, sparkles and
sticker badges read as AI-generated, so v4 imitates how a developer
would actually cut a demo video:

  * the run is presented as a plain dark terminal session
    (monospace, GitHub-dark colours, a blinking block cursor,
    lines appearing at a slightly irregular human pace);
  * edits are hard cuts and simple fades only;
  * the only graphics are a plain title slate (black, white text,
    one thin pink rule), minimal lower-third section labels in a
    clean sans, and a closing results table drawn as a simple grid
    on the same dark background;
  * one restrained accent colour (soft pink), used for the title
    rule and the lower-third tick — nothing else.

  python3 demo/render_video_v4.py      # needs Pillow + ffmpeg

Output: demo/demo.mp4 (video + narration, <= 3 minutes).
"""
from __future__ import annotations

import os
import random
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO = os.path.join(ROOT, "demo")
W, H, FPS = 1280, 720, 24

# ---- palette: a real dark terminal, nothing decorative -------------
BLACK = (0, 0, 0)
TERM_BG = (13, 17, 23)          # GitHub-dark terminal background
FG = (201, 209, 217)
WHITE = (255, 255, 255)
DIM = (139, 148, 158)
GREEN = (126, 231, 135)
RED = (248, 81, 73)
YELLOW = (210, 153, 34)
GRID = (38, 44, 51)             # table row rules
GRID_HEAD = (63, 71, 80)        # table header rule
PINK = (238, 138, 172)          # the single accent colour

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
SANS_B = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"

SECTIONS = [
    "NightShift — the PR triage agent you can walk away from",
    "01 · Trigger — one command; the run starts unattended",
    "02 · Classify — size, area, risk from structured metadata",
    "03 · CI diagnosis — failing tests named; high risk held back",
    "04 · Routine — stale nudges, drafts labelled, safe changes fast-tracked",
    "05 · The trap — planted instructions are data, never orders",
    "06 · Safety — allowlist · caps · kill switch · audit trail",
    "07 · Result — one full unattended run, trigger to result",
]
PAD = [1.6, 1.1, 1.1, 1.1, 1.1, 1.2, 1.2, 2.6]  # same timing as v2/v3

# terminal geometry
LEFT, TOP, LINE_H = 36, 28, 24
MAX_LINES = 25                  # visible scrollback lines
LOWER_Y = 664                   # lower-third baseline area


def capture() -> list:
    proc = subprocess.run(
        [sys.executable, "run.py", "--demo"], cwd=ROOT,
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise SystemExit(f"demo run failed: {proc.returncode}\n{proc.stderr}")
    with open(os.path.join(DEMO, "demo-run-v4.txt"), "w") as fh:
        fh.write(proc.stdout)
    return proc.stdout.splitlines()


def group_lines(lines):
    """Split stdout into (header, {pr_number: block}, finish, summary)."""
    header, blocks, finish, summary = [], {}, "", []
    cur = None
    in_summary = False
    for line in lines:
        if line.startswith("# NightShift run"):
            in_summary = True
        if in_summary:
            summary.append(line)
            continue
        if line.startswith("Run finished"):
            finish = line
            cur = None
            continue
        m = re.match(r"^PR #(\d+): ", line)
        if m and not re.search(r": (size=|did |instruction-like)", line):
            cur = int(m.group(1))
            blocks[cur] = [line]
            continue
        if cur is not None:
            blocks[cur].append(line)
        else:
            header.append(line)
    return header, blocks, finish, summary


def result_of(actions: str, risk: str) -> str:
    if "security-review" in actions:
        return "security-review"
    if "comment" in actions and risk == "high":
        return "diagnosed · held for a human"
    if "review:" in actions and "comment" in actions:
        return "nudged · review requested"
    if "review:" in actions:
        return "review requested"
    return "labels only"


def parse_table(summary):
    rows = []
    for line in summary:
        m = re.match(r"\| #(\d+) \| (\w+) \| (\w+) \| (\w+) \| (\w+) \| (.*) \|", line)
        if m:
            rows.append((f"#{m.group(1)}", m.group(2), m.group(3),
                         m.group(4), m.group(5),
                         result_of(m.group(6), m.group(4))))
    return rows


def narr_durations():
    durs = []
    for i in range(len(SECTIONS)):
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", os.path.join(DEMO, "narration", f"section-{i}.mp3")],
            capture_output=True, text=True)
        durs.append(float(out.stdout.strip()))
    return durs


def color_of(line: str):
    if "DENIED" in line or "FAILED" in line:
        return RED
    if "instruction-like" in line or "security-review" in line:
        return YELLOW
    if ": did " in line:
        return GREEN
    if line.startswith("PR #") or line.startswith("Run finished"):
        return WHITE
    return FG


def lerp(a, b, f):
    return tuple(int(a[c] + (b[c] - a[c]) * f) for c in range(3))


def main() -> int:
    from PIL import Image, ImageDraw, ImageFont

    f_term = ImageFont.truetype(MONO, 17)
    f_term_b = ImageFont.truetype(MONO_B, 17)
    f_lower = ImageFont.truetype(SANS, 19)
    f_title = ImageFont.truetype(SANS_B, 56)
    f_sub = ImageFont.truetype(SANS, 24)
    f_small = ImageFont.truetype(SANS, 18)
    f_h2 = ImageFont.truetype(SANS_B, 28)
    f_cell = ImageFont.truetype(SANS, 20)
    f_cell_b = ImageFont.truetype(SANS_B, 20)
    char_w = f_term.getlength("M")

    lines = capture()
    header, blocks, finish, summary = group_lines(lines)
    table = parse_table(summary)
    durs = narr_durations()
    sec_len = [durs[i] + PAD[i] for i in range(len(SECTIONS))]
    starts, t = [], 0.0
    for L in sec_len:
        starts.append(t)
        t += L
    total = t

    # terminal scrollback, in reveal order, grouped by section
    term_sections = [
        [], header, blocks.get(101, []), blocks.get(102, []),
        blocks.get(103, []) + blocks.get(104, []) + blocks.get(105, []),
        blocks.get(106, []), [], [finish],
    ]
    all_lines = ["$ python3 run.py --demo"]
    for sec_lines in term_sections:
        all_lines += sec_lines

    # reveal time per line index: slightly irregular, human pace
    rng = random.Random(20261128)
    reveal = {0: starts[1] + 0.15}
    idx = 1
    prev = starts[1] + 0.15
    for sec in range(1, len(SECTIONS)):
        n = len(term_sections[sec])
        if not n:
            continue
        span = max(sec_len[sec] - 1.8, 0.5)
        for k in range(n):
            tt = starts[sec] + 0.4 + (k + 1) / n * span \
                + rng.uniform(-0.15, 0.15)
            tt = max(tt, prev + 0.05)
            reveal[idx] = tt
            prev = tt
            idx += 1

    closing_at = starts[7] + 2.4          # fade to the results table
    stats = ""
    m = re.match(r"Run finished — (\d+) PR\(s\) triaged, (\d+) action\(s\) "
                 r"executed, (\d+) denied, (\d+) failed", finish)
    if m:
        stats = (f"{m.group(1)} PRs triaged · {m.group(2)} actions executed · "
                 f"{m.group(3)} denied · {m.group(4)} failed")

    # ---------- static slates -------------------------------------
    def title_img():
        img = Image.new("RGB", (W, H), BLACK)
        d = ImageDraw.Draw(img)
        d.text((90, 292), "NightShift", font=f_title, fill=WHITE)
        d.rectangle([90, 372, 186, 375], fill=PINK)
        d.text((90, 398), "The PR triage agent you can walk away from",
               font=f_sub, fill=(215, 221, 229))
        d.text((90, 440), "one full unattended run · sandbox · mock brain · $0",
               font=f_small, fill=DIM)
        return img

    def closing_img():
        img = Image.new("RGB", (W, H), TERM_BG)
        d = ImageDraw.Draw(img)
        d.text((90, 80), "Run summary", font=f_h2, fill=WHITE)
        d.rectangle([90, 124, 154, 127], fill=PINK)
        cols = [90, 190, 300, 470, 580, 720]
        heads = ["PR", "Size", "Area", "Risk", "CI", "Outcome"]
        y = 168
        for x, htxt in zip(cols, heads):
            d.text((x, y), htxt, font=f_cell_b, fill=WHITE)
        y += 34
        d.line([(90, y), (1190, y)], fill=GRID_HEAD)
        for row in table:
            y += 12
            for x, cell in zip(cols, row):
                d.text((x, y), cell, font=f_cell, fill=FG)
            y += 32
            d.line([(90, y), (1190, y)], fill=GRID)
        if stats:
            d.text((90, y + 34), stats, font=f_cell, fill=WHITE)
        d.text((90, y + 72),
               "audit trail: runs/latest/trace.jsonl · "
               "live status: runs/latest/status.json",
               font=f_small, fill=DIM)
        return img

    title = title_img()
    closing = closing_img()
    term_bg = Image.new("RGB", (W, H), TERM_BG)

    def terminal_img(tt):
        img = term_bg.copy()
        d = ImageDraw.Draw(img)
        shown = [i for i in range(len(all_lines)) if reveal[i] <= tt]
        vis = shown[-MAX_LINES:]
        y = TOP
        for i in vis:
            ln = all_lines[i]
            fnt = f_term_b if i == 0 or color_of(ln) == WHITE else f_term
            d.text((LEFT, y), ln[:118], font=fnt, fill=color_of(ln))
            y += LINE_H
        # blinking block cursor at the end of the last line
        if vis and (tt % 1.06) < 0.62:
            last = all_lines[vis[-1]]
            cx = LEFT + f_term.getlength(last[:118]) + 4
            cy = TOP + (len(vis) - 1) * LINE_H + 3
            d.rectangle([cx, cy, cx + char_w, cy + LINE_H - 5], fill=FG)
        # minimal lower-third: one pink tick + one line of sans text
        sec = max(i for i in range(len(SECTIONS)) if starts[i] <= tt)
        if sec >= 1:
            fade = min(1.0, (tt - starts[sec]) / 0.35)
            d.rectangle([LEFT, LOWER_Y - 2, LEFT + 3, LOWER_Y + 20],
                        fill=lerp(TERM_BG, PINK, fade))
            d.text((LEFT + 16, LOWER_Y), SECTIONS[sec], font=f_lower,
                   fill=lerp(TERM_BG, WHITE, fade))
        return img

    # ---------- frame loop: hard cuts + simple fades only ---------
    video_only = os.path.join(DEMO, "demo-video-only.mp4")
    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-pix_fmt", "yuv420p", video_only],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)

    frames = int(total * FPS)
    for frame in range(frames):
        tt = frame / FPS
        if tt < starts[1] - 0.4:
            img = title
        elif tt < starts[1]:
            img = Image.blend(title, terminal_img(tt),
                              (tt - (starts[1] - 0.4)) / 0.4)
        elif tt < closing_at - 0.45:
            img = terminal_img(tt)
        elif tt < closing_at:
            img = Image.blend(terminal_img(tt), closing,
                              (tt - (closing_at - 0.45)) / 0.45)
        else:
            img = closing
        fade = min(1.0, tt / 0.45, (total - tt) / 0.6)
        if fade < 1.0:
            img = Image.blend(Image.new("RGB", (W, H), BLACK), img,
                              max(fade, 0.0))
        ffmpeg.stdin.write(img.tobytes())
    ffmpeg.stdin.close()
    ffmpeg.wait()

    # narration track: each section's mp3 delayed to its start, then mixed
    args = ["ffmpeg", "-y"]
    for i in range(len(SECTIONS)):
        args += ["-i", os.path.join(DEMO, "narration", f"section-{i}.mp3")]
    filt = "".join(
        f"[{i}:a]adelay={int(starts[i] * 1000)}:all=1[a{i}];"
        for i in range(len(SECTIONS)))
    filt += "".join(f"[a{i}]" for i in range(len(SECTIONS)))
    filt += f"amix=inputs={len(SECTIONS)}:duration=longest:normalize=0[aout]"
    mixed = os.path.join(DEMO, "narration", "narration-full.m4a")
    subprocess.run(args + ["-filter_complex", filt, "-map", "[aout]",
                           "-c:a", "aac", mixed],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    out_path = os.path.join(DEMO, "demo.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-i", video_only, "-i", mixed,
         "-filter_complex", "[1:a]apad[a]", "-map", "0:v", "-map", "[a]",
         "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart",
         out_path],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"demo/demo.mp4 v4 (plain cut) written: {total:.1f}s total "
          f"(narration {sum(durs):.1f}s), sections at "
          + ", ".join(f"{s:.1f}" for s in starts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
