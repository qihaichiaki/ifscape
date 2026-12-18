"""Emit a reproducible camera, glide, recovery and load test for ifscape run --script -."""
from __future__ import annotations

import argparse
import json
import random
import sys


def sequence(seed: int) -> dict:
    rng = random.Random(seed)
    steps = [{"op": "tap", "key": "ENTER"}]
    held = set()
    bounds = {"/entities/player/position/0": (-80, 80), "/entities/player/position/2": (-80, 80),
              "/state/wind": (0, 1.01), "/state/feathers": (0, 9), "/particles": (0, 512),
              "/state/bells": (0, 3)}
    for i in range(800):
        action = set(rng.choice(("W", "WA", "W", "WD", "D", "SA", "A", "SD", "S", "")))
        if rng.random() < .45:
            action.add("SPACE")
        if rng.random() < .18:
            action.add(rng.choice(("Z", "X")))
        for key in sorted(held ^ action):
            steps.append({"op": "key", "key": key, "down": key in action})
        held = action
        if i % 17 == 0:
            steps.append({"op": "mouse", "x": 610, "y": 310, "wheel": rng.choice((-2, 2))})
        if i % 31 == 0:
            steps.append({"op": "tap", "key": "C"})
        if i % 47 == 0:
            steps.append({"op": "tap", "key": "TAB"})
        if i % 9 == 0:
            steps.append({"op": "tap", "key": "E"})
        if i % 75 == 0:
            steps.extend([{"op": "tap", "key": "ESCAPE"}, {"op": "tap", "key": "ENTER"}])
        steps.append({"op": "advance", "frames": rng.randint(18, 60)})
        if i % 25 == 0:
            for pointer, (lo, hi) in bounds.items():
                steps += [{"op": "assert", "path": pointer, "gte": lo},
                          {"op": "assert", "path": pointer, "lte": hi}]
    steps.append({"op": "assert", "path": "/state/rescues", "gt": 0})
    steps.append({"op": "assert", "path": "/state/phase", "eq": "playing"})
    return {"seed": 81427, "steps": steps}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=5441)
    json.dump(sequence(parser.parse_args().seed), sys.stdout)
