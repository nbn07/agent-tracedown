"""Fix the Who&When development/test split for paper A (only the S8 trust rule is tuned on dev).

    python realworld/whowhen/make_split.py            # writes realworld/whowhen/split-20261104.json

Each subset is shuffled with a fixed seed and cut in half (stratified by subset). Commit the
output before making any new judge call; the file records the SHA-256 of the case files it read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261104)
    ap.add_argument("--out")
    a = ap.parse_args()
    out = {"seed": a.seed, "method": "per subset: sort ids, random.Random(seed).shuffle, first half = dev",
           "files": {}, "split": {}}
    for subset in ("algorithm", "hand"):
        path = os.path.join(DATA, f"whowhen-{subset}.jsonl")
        raw = open(path, "rb").read()
        out["files"][os.path.basename(path)] = hashlib.sha256(raw).hexdigest()
        ids = sorted(json.loads(line)["id"] for line in raw.decode().splitlines() if line.strip())
        random.Random(a.seed).shuffle(ids)
        half = len(ids) // 2 + len(ids) % 2
        out["split"][subset] = {"dev": sorted(ids[:half]), "test": sorted(ids[half:])}
        print(f"{subset}: {len(ids)} logs -> dev {half}, test {len(ids) - half}")
    path = a.out or os.path.join(HERE, f"split-{a.seed}.json")
    json.dump(out, open(path, "w"), indent=1)
    print("wrote", path)


if __name__ == "__main__":
    main()
