"""The wake-word matcher against the C1 near misses and C2 real wakes as text (data/wake-corpus/c-set, data only)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from basil.voice.stt import basil_spelled  # noqa: E402
from basil.voice.wakeword import WakeWordMatcher  # noqa: E402

m = WakeWordMatcher()
show = int(sys.argv[1]) if len(sys.argv) > 1 else 10
for name, want in (("C1.jsonl", False), ("C2.jsonl", True)):
    rows = [json.loads(line) for line in open(ROOT / "data/wake-corpus/c-set" / name, encoding="utf-8-sig") if line.strip()]
    rows = [r for r in rows if isinstance(r.get("text"), str) and (want or r.get("expected") == "no_wake")]
    wrong = [r["text"] for r in rows if m.match(basil_spelled(r["text"]))[0] != want]
    print(f"{name}: {len(wrong)} wrong of {len(rows)}")
    for t in wrong[:show]:
        print("   ", t[:100])
