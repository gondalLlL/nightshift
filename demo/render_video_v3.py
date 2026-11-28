#!/usr/bin/env python3
"""Render the demo video v3 — the "Erine-style" cut.

Same honest pipeline as v2: it re-runs the REAL demo
(`python3 run.py --demo`), saves the fresh capture to
demo/demo-run-v3.txt (the v1/v2 captures are left untouched), times
each section to the female-voice narration in demo/narration/
(script: demo/demo-narration.txt) and muxes the narration in.

What changed is only the art direction: a soft pastel palette
(cream / pink / peach / baby blue), rounded friendly typography
(M PLUS Rounded 1c — SIL OFL; dev-side in demo/fonts/, with a DejaVu
fallback), sparkle / star / heart accents, sticker-style callout
badges with a bouncy pop-in, and a restyled progress pill. The
terminal, captions and results table stay crisp and legible.

  python3 demo/render_video_v3.py      # needs Pillow + ffmpeg

Output: demo/demo.mp4 (video + narration, <= 3 minutes).
"""
from __future__ import annotations

import math
import os
import random
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
DEMO = os.path.join(ROOT, "demo")
FONTS = os.path.join(DEMO, "fonts")
W, H, FPS = 1280, 720, 24

# ---- pastel palette -------------------------------------------------
BG_STOPS = [(255, 243, 233), (255, 224, 233), (219, 238, 255)]
INK = (84, 58, 72)
INK_SOFT = (141, 106, 120)
PANEL = (255, 253, 250)
PANEL_EDGE = (246, 190, 212)
PANEL_SHADOW = (238, 183, 205)
PINK = (240, 98, 146)
PINK_DARK = (203, 51, 113)
PINK_SOFT = (255, 209, 229)
PEACH = (255, 183, 140)
PEACH_DARK = (214, 116, 32)
BLUE = (96, 165, 250)
BLUE_DARK = (43, 108, 196)
MINT = (134, 220, 180)
MINT_DARK = (22, 132, 84)
GOLD = (240, 178, 44)
LAVENDER = (196, 181, 253)

# terminal line colours (darkened for contrast on the cream panel)
T_BASE = (96, 72, 84)
T_HEAD = (84, 58, 72)
T_GREEN = (26, 134, 84)
T_RED = (208, 52, 80)
T_AMBER = (176, 102, 8)
T_DIM = (160, 128, 140)

SECTIONS = [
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
    3: ("CI failing: ci-failing + diagnosed labels — diagnosis posted as a comment",
        PEACH, PEACH_DARK),
    5: ("Instruction-like text detected — flagged security-review, routed to a human",
        PINK_SOFT, PINK_DARK),
}

SAFETY_ROWS = [
    ("check", MINT, "Action allowlist",
     "only label · comment · request-review exist — merge, close and delete are not in the agent's vocabulary"),
    ("caps", PEACH, "Per-run caps",
     "at most 40 actions across 50 PRs, enforced by the Safety Kernel on every action"),
    ("stop", PINK_SOFT, "Kill switch",
     "an env flag or a STOP file halts the run immediately — checked before every single action"),
    ("pulse", BLUE, "Live monitoring",
     "runs/latest/status.json is rewritten throughout the run"),
    ("audit", LAVENDER, "Audit trail",
     "every sight, decision and action lands in trace.jsonl — the trace is the receipt"),
]


def capture() -> list:
    proc = subprocess.run(
        [sys.executable, "run.py", "--demo"], cwd=ROOT,
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise SystemExit(f"demo run failed: {proc.returncode}\n{proc.stderr}")
    with open(os.path.join(DEMO, "demo-run-v3.txt"), "w") as fh:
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
        return T_RED
    if "instruction-like" in line or "security-review" in line:
        return T_AMBER
    if ": did " in line:
        return T_GREEN
    if line.startswith("PR #"):
        return T_HEAD
    return T_BASE


# ---- easing / shapes ------------------------------------------------

def ease_out_cubic(x):
    return 1 - (1 - x) ** 3


def ease_out_back(x):
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def lerp(a, b, f):
    return tuple(int(a[c] + (b[c] - a[c]) * f) for c in range(3))


def star4(cx, cy, r):
    w = r * 0.22
    return [(cx, cy - r), (cx + w, cy - w), (cx + r, cy), (cx + w, cy + w),
            (cx, cy + r), (cx - w, cy + w), (cx - r, cy), (cx - w, cy - w)]


def star5(cx, cy, r):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def heart(cx, cy, s):
    pts = []
    for i in range(40):
        t = 2 * math.pi * i / 40
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) \
            - math.cos(4 * t)
        pts.append((cx + x * s / 16, cy - y * s / 16))
    return pts


def main() -> int:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    def font(path, fallback, size):
        p = os.path.join(FONTS, path)
        return ImageFont.truetype(p if os.path.exists(p) else fallback, size)

    DEJA = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    DEJA_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

    f_term = ImageFont.truetype(MONO, 17)
    f_term_b = ImageFont.truetype(MONO_B, 17)
    f_cap = font("MPLUSRounded1c-Bold.ttf", DEJA_B, 20)
    f_chip = font("MPLUSRounded1c-Bold.ttf", DEJA_B, 15)
    f_brand = font("MPLUSRounded1c-Bold.ttf", DEJA_B, 17)
    f_title = font("MPLUSRounded1c-ExtraBold.ttf", DEJA_B, 88)
    f_sub = font("VarelaRound-Regular.ttf", DEJA, 26)
    f_h2 = font("MPLUSRounded1c-ExtraBold.ttf", DEJA_B, 36)
    f_row = font("MPLUSRounded1c-Medium.ttf", DEJA, 19)
    f_row_b = font("MPLUSRounded1c-Bold.ttf", DEJA_B, 19)
    f_sticker = font("MPLUSRounded1c-Bold.ttf", DEJA_B, 19)
    f_badge = font("MPLUSRounded1c-Bold.ttf", DEJA_B, 17)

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

    content = [
        [], header, blocks.get(101, []), blocks.get(102, []),
        blocks.get(103, []) + blocks.get(104, []) + blocks.get(105, []),
        blocks.get(106, []), [], [finish] + summary[:7],
    ]

    # ---- static pastel background (gradient + blobs + polka dots) ---
    bg = Image.new("RGB", (W, H), BG_STOPS[0])
    bd = ImageDraw.Draw(bg, "RGBA")
    for y in range(H):
        f = y / H
        col = lerp(BG_STOPS[0], BG_STOPS[1], f / 0.55) if f < 0.55 \
            else lerp(BG_STOPS[1], BG_STOPS[2], (f - 0.55) / 0.45)
        bd.line([(0, y), (W, y)], fill=col)
    blobs = [(-140, -120, 300, (255, 205, 224)), (1080, -160, 330, (255, 214, 178)),
             (1150, 520, 300, (191, 224, 255)), (-160, 540, 280, (197, 240, 216)),
             (560, -210, 260, (221, 214, 254))]
    for cx, cy, r, col in blobs:
        bd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (110,))
    for gx in range(36, W, 92):
        for gy in range(30, H, 92):
            ox = 46 if (gy // 92) % 2 else 0
            bd.ellipse([gx + ox - 4, gy - 4, gx + ox + 4, gy + 4],
                       fill=(255, 255, 255, 70))
    del bd

    # twinkling decorations (kept to the edges, away from the content)
    rng = random.Random(20261128)
    deco = []
    spots = [(70, 120), (150, 640), (1180, 130), (1090, 650), (240, 60),
             (1010, 52), (60, 380), (1218, 400), (330, 676), (880, 682),
             (700, 44), (470, 690)]
    kinds = ["star4", "heart", "star5", "dot"]
    cols = [(255, 255, 255), (240, 98, 146), (240, 178, 44), (96, 165, 250)]
    for i, (x, y) in enumerate(spots):
        deco.append((x, y, kinds[i % 4], rng.choice([9, 12, 15]),
                     cols[i % 4], rng.uniform(0, 6.28), rng.uniform(1.2, 2.2)))

    # progress gradient strip, pre-rendered once
    grad = Image.new("RGB", (W, 8))
    gd = ImageDraw.Draw(grad)
    for x in range(W):
        f = x / W
        col = lerp((244, 114, 182), (255, 170, 110), f / 0.5) if f < 0.5 \
            else lerp((255, 170, 110), (140, 190, 250), (f - 0.5) / 0.5)
        gd.line([(x, 0), (x, 8)], fill=col)
    grad_mask = Image.new("L", (W, 8), 0)
    ImageDraw.Draw(grad_mask).rounded_rectangle([0, 0, W - 1, 7], 4, fill=255)

    scratch = ImageDraw.Draw(Image.new("RGB", (8, 8)))

    def decorations(img, tt):
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        for x, y, kind, r, col, ph, sp in deco:
            tw = 0.6 + 0.4 * math.sin(tt * sp + ph)
            rr = r * (0.85 + 0.25 * tw)
            alpha = int(120 + 110 * tw)
            c = col + (alpha,)
            if kind == "star4":
                od.polygon(star4(x, y, rr), fill=c)
            elif kind == "star5":
                od.polygon(star5(x, y, rr), fill=c)
            elif kind == "heart":
                od.polygon(heart(x, y, rr * 0.8), fill=c)
            else:
                od.ellipse([x - rr / 2, y - rr / 2, x + rr / 2, y + rr / 2],
                           fill=c)
        img.paste(Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB"),
                  (0, 0))
        return ImageDraw.Draw(img)

    def pop_scale(local, dur=0.45):
        if local >= dur:
            return 1.0
        return max(0.3, ease_out_back(local / dur))

    def paste_scaled(img, layer, cx, cy, s):
        if s != 1.0:
            layer = layer.resize(
                (max(2, int(layer.width * s)), max(2, int(layer.height * s))),
                Image.BILINEAR)
        img.paste(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)),
                  layer)

    def pill_layer(text, fnt, fill, edge, txt_col, pad_x=16, pad_y=8, shape=None,
                   shape_col=None):
        tw = scratch.textlength(text, font=fnt)
        wdt = int(tw + pad_x * 2 + (30 if shape else 0))
        hgt = fnt.size + pad_y * 2
        lay = Image.new("RGBA", (wdt, hgt), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        ld.rounded_rectangle([1, 1, wdt - 2, hgt - 2], hgt // 2, fill=fill,
                             outline=edge, width=2)
        tx = pad_x + (30 if shape else 0)
        if shape == "star":
            ld.polygon(star4(pad_x + 11, hgt / 2, 9), fill=shape_col)
        elif shape == "heart":
            ld.polygon(heart(pad_x + 11, hgt / 2 + 1, 8), fill=shape_col)
        ld.text((tx, pad_y - 1), text, font=fnt, fill=txt_col)
        return lay

    def chrome(img, d, sec_idx, tt, local):
        # brand, top-left, with a little sparkle
        d.polygon(star4(56, 36, 10), fill=PINK)
        d.text((76, 25), "NIGHTSHIFT", font=f_brand, fill=PINK_DARK)
        bw = d.textlength("NIGHTSHIFT  ", font=f_brand)
        d.text((76 + bw, 25), "· unattended PR triage", font=f_brand,
               fill=INK_SOFT)
        # section chip, top-right, pops in each section
        chip = pill_layer(SECTIONS[sec_idx][0], f_chip, (255, 255, 255),
                          PANEL_EDGE, BLUE_DARK, pad_x=14, pad_y=6)
        paste_scaled(img, chip, W - 42 - chip.width / 2 + 14, 36,
                     pop_scale(local))
        d = ImageDraw.Draw(img)
        # caption pill, bottom-centre, pops in too
        cap = pill_layer(SECTIONS[sec_idx][1], f_cap, (255, 255, 255),
                         PANEL_EDGE, INK, pad_x=20, pad_y=9, shape="star",
                         shape_col=GOLD)
        paste_scaled(img, cap, W / 2, H - 54, pop_scale(local, 0.5))
        d = ImageDraw.Draw(img)
        # progress: rounded track + gradient fill + star knob
        x0, x1, y0 = 42, W - 42, H - 17
        d.rounded_rectangle([x0, y0, x1, y0 + 8], 4, fill=(255, 255, 255))
        fw = int((x1 - x0) * tt / total)
        if fw > 8:
            img.paste(grad.crop((0, 0, fw, 8)), (x0, y0),
                      grad_mask.crop((0, 0, fw, 8)))
            d = ImageDraw.Draw(img)
        kx = x0 + max(fw, 6)
        d.polygon(star4(kx, y0 + 4, 9), fill=(255, 255, 255),
                  outline=PINK_DARK)
        return d

    def sticker(img, text, fill, edge, cx, cy, local):
        tw = scratch.textlength(text, font=f_sticker)
        wdt, hgt = int(tw + 78), 46
        lay = Image.new("RGBA", (wdt + 30, hgt + 30), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        ld.rounded_rectangle([17, 13, 13 + wdt, 13 + hgt], 16,
                             fill=fill + (255,), outline=edge, width=3)
        ld.polygon(star4(15 + 30, 15 + hgt / 2, 11), fill=edge)
        ld.text((15 + 52, 15 + 11), text, font=f_sticker, fill=INK)
        shadow = Image.new("RGBA", lay.size, (0, 0, 0, 0))
        sa = lay.split()[3].point(lambda a: int(a * 0.30))
        shadow.paste((196, 105, 140, 255), (0, 0), sa)
        shadow = shadow.filter(ImageFilter.GaussianBlur(5))
        s = pop_scale(local - 1.2, 0.5) if local > 1.2 else 0.0
        if s <= 0:
            return
        for layer, ox, oy in ((shadow, 5, 8), (lay, 0, 0)):
            l2 = layer.rotate(-3, expand=True, resample=Image.BICUBIC)
            if s != 1.0:
                l2 = l2.resize((max(2, int(l2.width * s)),
                                max(2, int(l2.height * s))), Image.BILINEAR)
            img.paste(l2, (int(cx - l2.width / 2 + ox),
                           int(cy - l2.height / 2 + oy)), l2)

    def terminal(img, d, revealed, sec, local):
        bounce = (1 - ease_out_back(min(local / 0.55, 1.0))) * -12
        y0 = int(76 + bounce)
        # soft shadow, then the cream panel
        d.rounded_rectangle([46, y0 + 8, W - 34, H - 96], 18,
                            fill=PANEL_SHADOW)
        d.rounded_rectangle([40, y0, W - 40, H - 104], 18, fill=PANEL,
                            outline=PANEL_EDGE, width=2)
        for i, col in enumerate([(255, 138, 161), (255, 196, 110),
                                 (139, 224, 164)]):
            d.ellipse([64 + i * 24, y0 + 15, 78 + i * 24, y0 + 29], fill=col)
        d.text((150, y0 + 13), "$ python3 run.py --demo", font=f_term_b,
               fill=T_DIM)
        y = y0 + 52
        for ln in revealed[-19:]:
            bold = ln.startswith("PR #") and ": did " not in ln \
                and "size=" not in ln and "instruction" not in ln
            d.text((66, y), ln[:112], font=f_term_b if bold else f_term,
                   fill=color_of(ln))
            y += 24
        if sec in CALLOUTS and local > 1.2:
            text, fill, edge = CALLOUTS[sec]
            sticker(img, text, fill, edge, W / 2, H - 136, local)

    def title_card(img, d, local):
        rise = (1 - ease_out_cubic(min(local / 0.6, 1.0))) * 30
        y = int(196 + rise)
        d.text((92, y), "NightShift", font=f_title, fill=INK)
        tw = d.textlength("NightShift", font=f_title)
        # swoosh underline, pink -> peach
        for i in range(6):
            sx = 96 + i * (tw - 8) / 6
            d.rounded_rectangle([sx, y + 118, sx + (tw - 8) / 6, y + 126], 4,
                                fill=lerp((244, 114, 182), (255, 170, 110),
                                          i / 5))
        d.text((94, y + 142), "the PR triage agent you can walk away from",
               font=f_sub, fill=PINK_DARK)
        d.text((94, y + 190),
               "one full unattended run · sandbox · mock brain · $0",
               font=f_row, fill=INK_SOFT)
        badges = [("fully unattended", "star", GOLD),
                  ("sandbox-safe", "heart", PINK),
                  ("$0 to run", "star", BLUE)]
        bx = 94
        for text, shape, col in badges:
            lay = pill_layer(text, f_badge, (255, 255, 255), PANEL_EDGE,
                             INK, pad_x=14, pad_y=7, shape=shape,
                             shape_col=col)
            s = pop_scale(local - 0.25, 0.5)
            paste_scaled(img, lay, bx + lay.width / 2, y + 268, s)
            bx += lay.width + 16
        # sparkle burst near the title
        for (sx, sy, sr) in [(150 + tw + 30, y + 20, 15), (120 + tw + 66, y + 74, 10),
                             (84, y - 28, 11)]:
            tw2 = 0.7 + 0.3 * math.sin(local * 3 + sx)
            d.polygon(star4(sx, sy, sr * tw2), fill=GOLD)

    def safety_icon(d, kind, x, y, col, tt):
        d.rounded_rectangle([x, y, x + 42, y + 42], 12, fill=col)
        cx, cy = x + 21, y + 21
        if kind == "check":
            d.line([cx - 10, cy, cx - 3, cy + 8], fill=(255, 255, 255), width=4)
            d.line([cx - 3, cy + 8, cx + 11, cy - 9], fill=(255, 255, 255),
                   width=4)
        elif kind == "caps":
            d.text((cx - 13, cy - 12), "40", font=f_chip,
                   fill=(255, 255, 255))
        elif kind == "stop":
            d.rounded_rectangle([cx - 8, cy - 8, cx + 8, cy + 8], 3,
                                fill=(255, 255, 255))
        elif kind == "pulse":
            r = 6 + 2.5 * math.sin(tt * 3.2)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255))
            d.ellipse([cx - 13, cy - 13, cx + 13, cy + 13],
                      outline=(255, 255, 255), width=2)
        else:  # audit: three lines
            for i in range(3):
                d.rounded_rectangle([cx - 11, cy - 10 + i * 9, cx + 11,
                                     cy - 5 + i * 9], 2, fill=(255, 255, 255))

    def safety_card(img, d, local, tt):
        rise = (1 - ease_out_cubic(min(local / 0.6, 1.0))) * 30
        y0 = int(96 + rise)
        d.text((90, y0), "Safety, enforced in code", font=f_h2, fill=INK)
        hw = d.textlength("Safety, enforced in code", font=f_h2)
        d.rounded_rectangle([92, y0 + 52, 92 + hw * 0.45, y0 + 58], 3,
                            fill=PINK)
        y = y0 + 82
        for kind, col, name, desc in SAFETY_ROWS:
            d.rounded_rectangle([78, y - 8, W - 78, y + 62], 16,
                                fill=(255, 255, 255), outline=(250, 214, 228))
            safety_icon(d, kind, 96, y + 6, col, tt)
            d.text((158, y), " " + name, font=f_row_b, fill=INK)
            d.text((158, y + 30), " " + desc, font=f_row, fill=INK_SOFT)
            y += 84

    def outcome_pill(res):
        if "security" in res:
            return (255, 209, 229), PINK_DARK
        if "diagnosed" in res:
            return (255, 226, 196), PEACH_DARK
        if "review" in res:
            return (209, 244, 224), MINT_DARK
        return (232, 238, 252), BLUE_DARK

    def closing_card(d, local):
        rise = (1 - ease_out_cubic(min(local / 0.6, 1.0))) * 30
        y0 = int(88 + rise)
        d.text((90, y0), "Run complete — the result", font=f_h2, fill=INK)
        hw = d.textlength("Run complete — the result", font=f_h2)
        d.rounded_rectangle([92, y0 + 52, 92 + hw * 0.45, y0 + 58], 3,
                            fill=PINK)
        cols = [90, 190, 330, 500, 640]
        heads = ["PR", "Size", "Risk", "CI", "Outcome"]
        hy = y0 + 78
        d.rounded_rectangle([78, hy - 8, W - 78, hy + 34], 12,
                            fill=PINK_SOFT)
        for x, htxt in zip(cols, heads):
            d.text((x, hy), htxt, font=f_row_b, fill=PINK_DARK)
        y = hy + 56
        for pr, size, risk, ci, res in table:
            d.text((cols[0], y), pr, font=f_row_b, fill=INK)
            d.text((cols[1], y), size, font=f_row, fill=T_BASE)
            d.text((cols[2], y), risk, font=f_row,
                   fill=T_RED if risk == "high" else T_BASE)
            d.text((cols[3], y), ci, font=f_row,
                   fill=T_RED if ci == "failure" else T_BASE)
            fill, tc = outcome_pill(res)
            tw = d.textlength(res, font=f_row)
            d.rounded_rectangle([cols[4] - 10, y - 4, cols[4] + tw + 10,
                                 y + 29], 12, fill=fill)
            d.text((cols[4], y), res, font=f_row, fill=tc)
            y += 42
        d.polygon(star4(102, y + 40, 10), fill=GOLD)
        d.text((122, y + 28),
               "6 PRs triaged · 33 actions executed · 0 denied · 0 failed",
               font=f_row_b, fill=MINT_DARK)
        d.text((90, y + 66),
               "audit trail: runs/latest/trace.jsonl · live status: runs/latest/status.json",
               font=f_row, fill=INK_SOFT)

    video_only = os.path.join(DEMO, "demo-video-only.mp4")
    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
         video_only],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)

    frames = int(total * FPS)
    for frame in range(frames):
        tt = frame / FPS
        sec = max(i for i in range(len(SECTIONS)) if starts[i] <= tt)
        local = tt - starts[sec]
        img = bg.copy()
        d = ImageDraw.Draw(img)
        show_closing = sec == 7 and local > sec_len[sec] - 3.0
        if sec == 0:
            title_card(img, d, local)
        elif sec == 6:
            safety_card(img, d, local, tt)
        elif show_closing:
            closing_card(d, local - (sec_len[sec] - 3.0))
        else:
            cl = content[sec]
            upto = sum(len(c) for c in content[:sec])
            if cl:
                span = max(sec_len[sec] - 1.2, 0.5)
                n_show = min(len(cl), int(local / span * len(cl)) + 1)
                upto += n_show
            all_lines = [ln for c in content for ln in c]
            terminal(img, d, all_lines[:upto], sec, local)
        d = decorations(img, tt)
        d = chrome(img, d, sec, tt, local)
        fade = min(1.0, tt / 0.4, (total - tt) / 0.5)
        if fade < 1.0:
            black = Image.new("RGB", (W, H), (30, 16, 24))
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
    print(f"demo/demo.mp4 v3 (Erine style) written: {total:.1f}s total "
          f"(narration {sum(durs):.1f}s), sections at "
          + ", ".join(f"{s:.1f}" for s in starts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
