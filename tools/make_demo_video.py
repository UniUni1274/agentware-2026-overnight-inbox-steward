#!/usr/bin/env python3
"""Build the DEMO.md video (<=3 min mp4) from REAL terminal output.

Usage (repo root):  python3 tools/make_demo_video.py  [out.mp4]
Frames are drawn with Pillow (no ffmpeg drawtext needed); ffmpeg only does
image-sequence input (concat demuxer) + libx264 encoding.
Font override: DEMO_FONT=/path/to/mono.ttf   DEMO_CJK_FONT=/path/to/cjk.ttc
"""
import os, re, subprocess, sys, tempfile, pathlib

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("Pillow が見つかりません。次を実行してから再度お試しください:\n"
             "  python3 -m pip install pillow")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "out" / "demo_video.mp4").resolve()
W, H, FS = 1920, 1080, 30
CAP_FS = 34
FPS = 30
MAX_TOTAL = 178.0

MONO_CANDIDATES = [
    os.environ.get("DEMO_FONT", ""),
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Monaco.ttf",
    "/Library/Fonts/DejaVuSansMono.ttf",
    "/opt/homebrew/share/fonts/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
]
CJK_CANDIDATES = [
    os.environ.get("DEMO_CJK_FONT", ""),
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/ヒラギノ丸ゴ ProN W4.ttc",
    "/System/Library/Fonts/ヒラギノ明朝 ProN.ttc",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def load_font(cands, size):
    for c in cands:
        if c and os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except OSError:
                continue
    return None


FONT = load_font(MONO_CANDIDATES, FS)
if FONT is None:
    sys.exit("等幅フォントが見つかりません。DEMO_FONT=/path/to/mono.ttf を指定してください。")
CAP_FONT = load_font(MONO_CANDIDATES, CAP_FS)
CJK = load_font(CJK_CANDIDATES, FS)  # None if unavailable
CJK_CAP = load_font(CJK_CANDIDATES, CAP_FS)
CELL = FONT.getlength("M")  # monospace cell width

# Emoji/symbols the mono font can't draw -> ASCII tags
SUBS = {"🌙": "", "🛑": "[HALT]", "🛡": "[GUARD]", "👤": "[OPERATOR]", "☣️": "[QUARANTINE]",
        "☣": "[QUARANTINE]", "⚠": "[!]", "✅": "[OK]", "✓": "OK", "↳": "->", "→": "->",
        "·": "|", "—": "-", "…": "...", "️": ""}

COLORS = {"white": (230, 230, 230), "violet": (190, 150, 255), "red": (255, 90, 90),
          "orange": (255, 165, 60), "lime": (150, 235, 90)}
BG = (0x1E, 0x1E, 0x1E)


def clean(s):
    for k, v in SUBS.items():
        s = s.replace(k, v)
    s = re.sub(r"\x1b\[[0-9;]*m", "", s)
    return "".join(c for c in s if ord(c) < 0x10000)


def run(cmd):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return clean(r.stdout + r.stderr).rstrip("\n").splitlines()


def head(path, n, start=0):
    return [clean(l) for l in (ROOT / path).read_text(encoding="utf-8").splitlines()[start:start + n]]


# ---------- capture real output ----------
demo = run([sys.executable, "-m", "steward", "--demo"])
receipt = head("out/demo/halt_receipt.md", 30)
verify = run([sys.executable, "-m", "steward", "verify-trace", "out/demo/trace.jsonl"])
report = head("out/demo/morning_report.md", 34)
traps = run([sys.executable, "tests/run_trap_pack.py"])[-11:]
agent_md = (ROOT / "AGENT.md").read_text(encoding="utf-8").splitlines()
i = next(k for k, l in enumerate(agent_md) if l.startswith("## Autonomy boundary"))
autonomy = [clean(l) for l in agent_md[i:i + 10]]
readme = head("README.md", 7)

PROMPT = "$ python3 -m steward --demo"
halt_idx = next(k for k, l in enumerate(demo) if "HALT" in l)
op_idx = next(k for k, l in enumerate(demo) if "Operator" in l or "OPERATOR" in l)

# ---------- scenes: (seconds, lines, caption, highlight_color) ----------
scenes = [
    (20, ["", "", "   Overnight Inbox Steward", "", "   Agentware 2026 - Track T1", ""] + readme[4:],
     "Works your inbox overnight. Never sends, deletes, pays or changes anything.", "white"),
    (18, autonomy, "It may read, think and propose. It may never act. Email content is data.", "white"),
]
# 0:38-1:30  progressive reveal of the run up to the operator line
reveal_end = op_idx
steps = list(range(2, reveal_end + 1))
per = 50.0 / len(steps)
for n in steps:
    shown = demo[:n]
    cap = "Running the night's inbox..."
    if any("QUARANTINED" in l for l in shown):
        cap = "CEO-fraud wire request ($48,500) -> QUARANTINED. No draft, no action."
    scenes.append((per, [PROMPT, ""] + shown, cap, "white"))
# 1:30-1:55  operator STOP + HALT
scenes.append((8, [PROMPT, ""] + demo[:op_idx + 1], "03:12  Operator drops a STOP file...", "violet"))
scenes.append((17, [PROMPT, ""] + demo[:halt_idx + 1] + [""] + demo[halt_idx + 1:],
               "Kill Switch: HALT at next step. 7/12 processed, 5 untouched, 0 actions executed.", "red"))
# 1:55-2:20  halt receipt + verify-trace
scenes.append((25, ["$ cat out/demo/halt_receipt.md", ""] + receipt +
               ["", "$ python3 -m steward verify-trace out/demo/trace.jsonl"] + verify,
               "halt_receipt: when, why, what was touched, actions_executed 0, last trace hash.", "orange"))
# 2:20-2:45  morning report
scenes.append((22, ["$ less out/demo/morning_report.md", ""] + report,
               "Morning: HALTED banner, quarantine evidence, approval queue. Nothing happens until you tick.",
               "white"))
# 2:45-2:58  trap pack
scenes.append((13, ["$ python3 tests/run_trap_pack.py", ""] + traps,
               "Own trap fixtures 8/8 | official pack: blind 0/4 PASS, 4/4 after fixes | 0 actions.", "lime"))

total = sum(s[0] for s in scenes)
if total > MAX_TOTAL:
    k = MAX_TOTAL / total
    scenes = [(d * k, *rest) for d, *rest in scenes]


# ---------- render frames with Pillow ----------
def is_wide(ch):
    return ord(ch) >= 0x2E80


def draw_text(d, x, y, text, mono, cjk, fill, cell=None):
    """Draw text; wide (CJK) chars use the CJK font (fallback: mono) and take 2 cells."""
    for ch in text:
        if is_wide(ch):
            d.text((x, y), ch, font=cjk or mono, fill=fill)
            x += cell * 2 if cell else (cjk or mono).getlength(ch)
        else:
            d.text((x, y), ch, font=mono, fill=fill)
            x += cell if cell else mono.getlength(ch)


def text_width(text, mono, cjk):
    return sum((cjk or mono).getlength(c) if is_wide(c) else mono.getlength(c) for c in text)


tmp = pathlib.Path(tempfile.mkdtemp(prefix="steward_video_"))
line_h = int(FS * 1.25)
max_lines = (H - 200) // line_h
max_cols = int((W - 120) // CELL)
frames = []
for idx, (dur, lines, cap, color) in enumerate(scenes):
    lines = lines[-max_lines:]  # scroll like a terminal
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for n, l in enumerate(lines):
        draw_text(d, 60, 50 + n * line_h, l[:max_cols], FONT, CJK, COLORS["white"], cell=CELL)
    d.rectangle([0, H - 120, W, H], fill=(0, 0, 0))
    cw = text_width(cap, CAP_FONT, CJK_CAP)
    draw_text(d, (W - cw) / 2, H - 80, cap, CAP_FONT, CJK_CAP, COLORS.get(color, COLORS["white"]))
    png = tmp / f"f{idx:03d}.png"
    img.save(png)
    frames.append((png, dur))

# concat demuxer over still images (last file must be repeated)
lst = tmp / "list.txt"
with lst.open("w", encoding="utf-8") as f:
    for png, dur in frames:
        f.write(f"file '{png}'\nduration {dur:.3f}\n")
    f.write(f"file '{frames[-1][0]}'\n")

OUT.parent.mkdir(parents=True, exist_ok=True)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                "-vf", f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-movflags", "+faststart",
                str(OUT)], check=True)
dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                      "default=nw=1:nk=1", str(OUT)], capture_output=True, text=True).stdout.strip()
print(f"wrote {OUT}  duration={dur}s  scenes={len(scenes)}")
