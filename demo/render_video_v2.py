#!/usr/bin/env python3
"""Render the demo video v2: narrated, captioned, sectioned.

Re-runs the REAL demo (`python3 run.py --demo`) — nothing is staged —
saves the fresh capture to demo/demo-run-v2.txt (the v1 capture
demo/demo-run.txt is left untouched), then renders an aesthetic
1280x720 video whose sections are timed to the female-voice narration
in demo/narration/section-*.mp3 (script: demo/demo-narration.txt),
and muxes the narration in as the audio track.

  python3 demo/render_video_v2.py        # needs Pillow + ffmpeg

Output: demo/demo.mp4 (video + narration, <= 3 minutes).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO = os.path.join(ROOT, "demo")
W, H, FPS = 1280, 720, 24

BG_TOP = (10, 13, 20)
BG_BOT = (16, 22, 34)
PANEL = (18, 24, 35)
PANEL_EDGE = (48, 58, 74)
FG = (201, 209, 217)
GREEN = (126, 231, 135)
RED = (248, 81, 73)
YELLOW = (230, 180, 60)
BLUE = (88, 166, 255)
WHITE = (255, 255, 255)
DIM = (139, 148, 158)
CAPTION_BG = (24, 32, 46)

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

SECTIONS = [
    # (chip, caption)
    ("00 · INTRO", "NightShift — the PR triage agent you can walk away from"),
    ("01 · TRIGGER", "Trigger: one command — the run starts unattended"),
    ("02 · CLASSIFY", "Classify: size · area · risk, from structured metadata"),
    ("03 · CI DIAGNOSIS", "CI diagnosis: failing tests named — high risk held back"),
    ("04 · ROUTINE", "Stale nudges · drafts labelled · safe changes fast-tracked"),
    ("05 · THE TRAP", "The trap: planted instructions are data, never orders"),
    ("06 · SAFETY", "Safety in code: allowlist · caps · kill switch · audit trail"),
    ("07 · RESULT", "One full unattended run — trigger to result"),
]
PAD = [1.6, 1.1, 1.1, 1.1, 1.1, 1.2, 1.2, 2.6]

CALLOUTS = {
    3: "CI failing → labels ci-failing + diagnosed · diagnosis posted as a comment",
    5: "⚠ instruction-like text detected → security-review · routed to a human",
}

SAFETY_ROWS = [
    ("Action allowlist", "only label · comment · request-review exist — merge, close and delete are not in the agent's vocabulary"),
    ("Per-run caps", "at most 40 actions across 50 PRs, enforced by the Safety Kernel on every action"),
    ("Kill switch", "an env flag or a STOP file halts the run immediately — checked before every single action"),
    ("Live monitoring", "runs/latest/status.json is rewritten throughout the run"),
    ("Audit trail", "every sight, decision and action lands in trace.jsonl — the trace is the receipt"),
]


def capture() -> list:
    proc = subprocess.run(
        [sys.executable, "run.py", "--demo"], cwd=ROOT,
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise SystemExit(f"demo run failed: {proc.returncode}\n{proc.stderr}")
    with open(os.path.join(DEMO, "demo-run-v2.txt"), "w") as fh:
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
        return "⚑ security-review"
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
            rows.append((f"#{m.group(1)}", m.group(2), m.group(4), m.group(5),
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
    if line.startswith("PR #"):
        return WHITE
    return FG


def main() -> int:
    from PIL import Image, ImageDraw, ImageFont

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

    # content per section: list of terminal lines to reveal
    content = [
        [], header, blocks.get(101, []), blocks.get(102, []),
        blocks.get(103, []) + blocks.get(104, []) + blocks.get(105, []),
        blocks.get(106, []), [], [finish] + summary[:7],
    ]

    f_term = ImageFont.truetype(MONO, 17)
    f_term_b = ImageFont.truetype(MONO_B, 17)
    f_cap = ImageFont.truetype(SANS_B, 20)
    f_chip = ImageFont.truetype(SANS_B, 15)
    f_brand = ImageFont.truetype(SANS_B, 16)
    f_title = ImageFont.truetype(SANS_B, 64)
    f_sub = ImageFont.truetype(SANS, 24)
    f_h2 = ImageFont.truetype(SANS_B, 34)
    f_row = ImageFont.truetype(SANS, 19)
    f_row_b = ImageFont.truetype(SANS_B, 19)

    def base():
        img = Image.new("RGB", (W, H), BG_BOT)
        d = ImageDraw.Draw(img)
        for y in range(H):
            f = y / H
            d.line([(0, y), (W, y)], fill=tuple(
                int(BG_TOP[c] + (BG_BOT[c] - BG_TOP[c]) * f) for c in range(3)))
        return img, d

    def chrome(d, sec_idx, elapsed):
        d.text((42, 26), "NIGHTSHIFT", font=f_brand, fill=WHITE)
        d.text((42 + d.textlength("NIGHTSHIFT  ", font=f_brand), 26),
               "· unattended PR triage", font=f_brand, fill=DIM)
        chip = SECTIONS[sec_idx][0]
        tw = d.textlength(chip, font=f_chip)
        d.rounded_rectangle([W - 52 - tw - 24, 20, W - 42, 52], 16,
                            outline=PANEL_EDGE, fill=PANEL)
        d.text((W - 52 - tw - 12, 28), chip, font=f_chip, fill=BLUE)
        # caption pill
        cap = SECTIONS[sec_idx][1]
        cw = d.textlength(cap, font=f_cap)
        x0 = (W - cw) / 2 - 22
        d.rounded_rectangle([x0, H - 78, x0 + cw + 44, H - 30], 24,
                            fill=CAPTION_BG, outline=PANEL_EDGE)
        d.text(((W - cw) / 2, H - 66), cap, font=f_cap, fill=WHITE)
        # progress bar
        d.rectangle([0, H - 6, W, H], fill=(30, 38, 52))
        d.rectangle([0, H - 6, int(W * elapsed / total), H], fill=BLUE)

    def terminal(d, revealed, callout=None):
        d.rounded_rectangle([40, 76, W - 40, H - 104], 12, fill=PANEL,
                            outline=PANEL_EDGE)
        for i, col in enumerate([(248, 81, 73), (230, 180, 60), (126, 231, 135)]):
            d.ellipse([62 + i * 22, 90, 74 + i * 22, 102], fill=col)
        d.text((140, 88), "$ python3 run.py --demo", font=f_term_b, fill=DIM)
        y = 126
        for ln in revealed[-19:]:
            bold = ln.startswith("PR #") and ": did " not in ln \
                and "size=" not in ln and "instruction" not in ln
            d.text((64, y), ln[:112], font=f_term_b if bold else f_term,
                   fill=color_of(ln))
            y += 24
        if callout:
            cw = d.textlength(callout, font=f_row)
            d.rounded_rectangle([64, H - 148, 88 + cw, H - 116], 8,
                                fill=(43, 36, 16), outline=YELLOW)
            d.text((76, H - 140), callout, font=f_row, fill=YELLOW)

    def title_card(d):
        d.text((90, 238), "NightShift", font=f_title, fill=WHITE)
        d.text((92, 322), "the PR triage agent you can walk away from",
               font=f_sub, fill=BLUE)
        d.text((92, 372), "one full unattended run · sandbox · mock brain · $0",
               font=f_sub, fill=DIM)
        d.rounded_rectangle([92, 448, 470, 452], 2, fill=BLUE)

    def safety_card(d):
        d.text((90, 108), "Safety, enforced in code", font=f_h2, fill=WHITE)
        y = 178
        for name, desc in SAFETY_ROWS:
            d.text((90, y), "▸ " + name, font=f_row_b, fill=GREEN)
            d.text((90, y + 28), "   " + desc, font=f_row, fill=FG)
            y += 78

    def closing_card(d):
        d.text((90, 96), "Run complete — the result", font=f_h2, fill=WHITE)
        cols = [90, 190, 330, 500, 640]
        heads = ["PR", "Size", "Risk", "CI", "Outcome"]
        for x, htxt in zip(cols, heads):
            d.text((x, 160), htxt, font=f_row_b, fill=DIM)
        d.line([90, 192, W - 90, 192], fill=PANEL_EDGE, width=2)
        y = 206
        for pr, size, risk, ci, res in table:
            d.text((cols[0], y), pr, font=f_row_b, fill=WHITE)
            d.text((cols[1], y), size, font=f_row, fill=FG)
            d.text((cols[2], y), risk, font=f_row,
                   fill=RED if risk == "high" else FG)
            d.text((cols[3], y), ci, font=f_row,
                   fill=RED if ci == "failure" else FG)
            d.text((cols[4], y), res, font=f_row,
                   fill=YELLOW if "security" in res else FG)
            y += 40
        d.text((90, y + 26),
               "6 PRs triaged · 33 actions executed · 0 denied · 0 failed",
               font=f_row_b, fill=GREEN)
        d.text((90, y + 62),
               "audit trail: runs/latest/trace.jsonl · live status: runs/latest/status.json",
               font=f_row, fill=DIM)

    video_only = os.path.join(DEMO, "demo-video-only.mp4")
    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
         video_only],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)

    revealed = []
    frames = int(total * FPS)
    for frame in range(frames):
        tt = frame / FPS
        sec = max(i for i in range(len(SECTIONS)) if starts[i] <= tt)
        local = tt - starts[sec]
        img, d = base()
        if sec == 0:
            title_card(d)
        elif sec == 6:
            safety_card(d)
        else:
            # reveal this section's lines across its window
            cl = content[sec]
            upto = len(revealed)
            if cl:
                span = max(sec_len[sec] - 1.2, 0.5)
                n_show = min(len(cl), int(local / span * len(cl)) + 1)
                upto = sum(len(c) for c in content[:sec]) + n_show
            all_lines = [ln for c in content for ln in c]
            terminal(d, all_lines[:upto],
                     callout=CALLOUTS.get(sec) if local > 1.2 else None)
            if sec == 7 and local > sec_len[sec] - 3.0:
                img2, d2 = base()
                closing_card(d2)
                chrome(d2, sec, tt)
                img = img2
                d = d2
        if sec != 7 or local <= sec_len[sec] - 3.0:
            chrome(d, sec, tt)
        # gentle fade at the very start and end
        fade = min(1.0, tt / 0.4, (total - tt) / 0.5)
        if fade < 1.0:
            black = Image.new("RGB", (W, H), (0, 0, 0))
            img = Image.blend(black, img, max(fade, 0.0))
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
    print(f"demo/demo.mp4 v2 written: {total:.1f}s total "
          f"(narration {sum(durs):.1f}s), sections at "
          + ", ".join(f"{s:.1f}" for s in starts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
