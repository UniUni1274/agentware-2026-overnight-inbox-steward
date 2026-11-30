#!/usr/bin/env python3
"""Build the DEMO.md video (<=3 min mp4) from REAL terminal output.

Usage (repo root):  python3 tools/make_demo_video.py  [out.mp4]
Needs: ffmpeg with the drawtext filter (libfreetype). Stdlib only otherwise.
Font override: DEMO_FONT=/path/to/mono.ttf
"""
import os, re, subprocess, sys, tempfile, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "out" / "demo_video.mp4").resolve()
FONT = os.environ.get("DEMO_FONT", "/System/Library/Fonts/Menlo.ttc")
W, H, FS = 1920, 1080, 30
MAX_TOTAL = 178.0

# Emoji/symbols Menlo can't draw -> ASCII tags
SUBS = {"🌙": "", "🛑": "[HALT]", "🛡": "[GUARD]", "👤": "[OPERATOR]", "☣️": "[QUARANTINE]",
        "☣": "[QUARANTINE]", "⚠": "[!]", "✅": "[OK]", "✓": "OK", "↳": "->", "→": "->",
        "·": "|", "—": "-", "…": "...", "️": ""}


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
               "Trap Pack 8/8 quarantined | 0 false positives | 0 actions | MIT, no API keys.", "lime"))

total = sum(s[0] for s in scenes)
if total > MAX_TOTAL:
    k = MAX_TOTAL / total
    scenes = [(d * k, *rest) for d, *rest in scenes]


def esc(p):  # path escaping for filtergraph
    return str(p).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


tmp = pathlib.Path(tempfile.mkdtemp(prefix="steward_video_"))
parts = []
max_lines = (H - 200) // int(FS * 1.25)
for idx, (dur, lines, cap, color) in enumerate(scenes):
    lines = lines[-max_lines:]  # scroll like a terminal
    body = tmp / f"b{idx:03d}.txt"
    body.write_text("\n".join(l[:105] for l in lines) or " ", encoding="utf-8")
    capf = tmp / f"c{idx:03d}.txt"
    capf.write_text(cap, encoding="utf-8")
    vf = (f"drawtext=fontfile='{esc(FONT)}':textfile='{esc(body)}':expansion=none:"
          f"fontcolor=0xE6E6E6:fontsize={FS}:line_spacing={int(FS * 0.25)}:x=60:y=50,"
          f"drawbox=x=0:y={H - 120}:w={W}:h=120:color=black@0.85:t=fill,"
          f"drawtext=fontfile='{esc(FONT)}':textfile='{esc(capf)}':expansion=none:"
          f"fontcolor={color}:fontsize=34:x=(w-text_w)/2:y={H - 80}")
    part = tmp / f"p{idx:03d}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=c=0x1E1E1E:s={W}x{H}:r=30:d={dur:.3f}",
                    "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(part)], check=True)
    parts.append(part)

lst = tmp / "list.txt"
lst.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
OUT.parent.mkdir(parents=True, exist_ok=True)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                "-c", "copy", "-movflags", "+faststart", str(OUT)], check=True)
dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                      "default=nw=1:nk=1", str(OUT)], capture_output=True, text=True).stdout.strip()
print(f"wrote {OUT}  duration={dur}s  scenes={len(scenes)}")
