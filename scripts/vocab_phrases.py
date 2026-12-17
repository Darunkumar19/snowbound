"""Print Transcribe custom-vocabulary phrases (one per line) from the graph's Devanagari aliases.

Transcribe phrase lists do not allow spaces inside a phrase; words are joined with hyphens.
Only Devanagari aliases are used for hi-IN. Have a native speaker check them first.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from snowbound_core.graph import DEFAULT_GRAPH_PATH, long_path  # noqa: E402

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def main() -> None:
    with open(long_path(DEFAULT_GRAPH_PATH), encoding="utf-8") as fh:
        g = json.load(fh)
    phrases = set()
    for item in g["edges"] + g["machines"]:
        for alias in item.get("aliases", []):
            if DEVANAGARI.search(alias):
                phrases.add("-".join(alias.split()))
    sys.stdout.reconfigure(encoding="utf-8")
    for p in sorted(phrases):
        print(p)


if __name__ == "__main__":
    main()
