"""Count strict JSON parse outcomes and event types without modifying the feed."""

import argparse
import json
from collections import Counter
from pathlib import Path


def profile(path):
    counts = Counter()
    for line in path.open():
        counts["lines"] += 1
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            counts["invalid_json"] += 1
            continue
        if not isinstance(record, dict):
            counts["non_object"] += 1
            continue
        counts["objects"] += 1
        counts[f"type:{record.get('type')}"] += 1
        for key in ("registrationNumber", "updatedAt", "data"):
            if key not in record:
                counts[f"missing:{key}"] += 1
    return dict(sorted(counts.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=Path("data/feed.jsonl"))
    print(json.dumps(profile(parser.parse_args().path), indent=2))
