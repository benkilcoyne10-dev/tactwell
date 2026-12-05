"""The wake-word matcher against the R6 corpus as text (data/wake-corpus/r-set/R6-corpus.jsonl, data only): how many
near misses it would wake on and how many real wakes it would miss. Text only: hearing errors are on top of this."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from basil.voice.stt import basil_spelled  # noqa: E402
from basil.voice.wakeword import WakeWordMatcher  # noqa: E402

rows = [json.loads(line) for line in open(Path(__file__).resolve().parents[1] / "data/wake-corpus/r-set/R6-corpus.jsonl",
                                           encoding="utf-8")]
m = WakeWordMatcher()
for lang in ("en", "es"):
    for label in ("near_miss", "wake"):
        rs = [r for r in rows if r["lang"] == lang and r["label"] == label]
        if not rs:
            continue
        woke = [r for r in rs if m.match(basil_spelled(r["text"]))[0]]
        wrong = woke if label == "near_miss" else [r for r in rs if r not in woke]
        print(f"{lang} {label}: {len(rs)} lines, wrong {len(wrong)}")
        for r in wrong[: int(sys.argv[1]) if len(sys.argv) > 1 else 8]:
            print("   ", r["text"][:90])
