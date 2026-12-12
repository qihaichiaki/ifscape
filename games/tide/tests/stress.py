"""Print a seeded, input-only endurance replay for the CLI's --script -."""
from __future__ import annotations

import argparse
import json
import random
import sys

# Biased towards the next gate while still testing reversals and diagonal input.
PATTERNS = ("", "D", "D", "D", "D", "DW", "DS", "S", "W", "AS", "AW", "A")
TAPS = (("SPACE", .23), ("P", .035), ("ENTER", .035), ("R", .025))
# The visible corridor excludes the floor, ceiling and end stops. Adjust if the
# world in sea.json changes. Particle count must stay bounded after repeated play.
BOUNDS = (
    ("/entities/player/position/0", 29, 8550),
    ("/entities/player/position/1", 95, 625),
    ("/state/hearts", 0, 3),
    ("/state/pearls", 0, 9),
    ("/particles", 0, 300),
)


def sequence(seed: int) -> dict:
    random_input = random.Random(seed)
    steps = [{"op": "tap", "key": "ENTER"}]
    held = set()
    for segment in range(960):
        target = set(random_input.choice(PATTERNS))
        for key in sorted(held ^ target):
            steps.append({"op": "key", "key": key, "down": key in target})
        held = target
        for key, probability in TAPS:
            if random_input.random() < probability:
                steps.append({"op": "tap", "key": key})
        steps.append({"op": "advance", "frames": random_input.randint(8, 58)})
        if segment % 30 == 0:
            for path, minimum, maximum in BOUNDS:
                steps.append({"op": "assert", "path": path, "gte": minimum})
                steps.append({"op": "assert", "path": path, "lte": maximum})
    return {"steps": steps, "seed": 931}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7218, help="input generator seed")
    json.dump(sequence(parser.parse_args().seed), sys.stdout)
