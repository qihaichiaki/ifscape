"""Check timing and screenshots from the optional Vale diagnostic."""

from scripts.evidence import require


def check_vale(played, platform, baseline):
    """Require both the actual release frames and the matching host's reference stages."""
    stages = ("tide", "maple", "snow", "gate", "won")
    require(
        played.get("coverage") == "full"
        and not played.get("failure")
        and played["stages"].keys() == played["referenceStages"].keys() == set(stages)
        and played["reference"]["phase"] == "won",
        "Missing Vale release observations",
    )
    previous = 0
    for label, stage in enumerate(stages):
        observed, reference = played["stages"][stage], played["referenceStages"][stage]
        name = stage if stage != "won" else "victory"
        require(
            previous <= observed["beforeMs"] <= observed["atMs"] <= observed["confirmedMs"]
            and name + ".png" in played["captures"]
            and reference["file"] == ("reference-" + stage + ".png" if stage != "won" else "reference.png")
            and (stage != "won" or reference["sha256"] == played["reference"]["sha256"]),
            "Missing Vale stage timing or image: " + stage,
        )
        previous = observed["confirmedMs"]
        for row in (observed, reference):
            if stage == "won":
                require(row["view"] == "won" and row["finalPixels"] >= 650, "Missing Vale victory panel")
            elif stage == "gate":
                require(
                    row["view"] == "gate"
                    and row["order"] == [3, 1, 2]
                    and len(row["buttonPixels"]) == 3
                    and min(row["buttonPixels"]) >= 250
                    and len(row["gatePixels"]) == 3
                    and all(
                        len(pixels) == 3 and pixels[k - 1] == max(pixels) >= 70
                        for pixels, k in zip(row["gatePixels"], row["order"])
                    ),
                    "Wrong Vale echo order",
                )
            else:
                expected = sorted([3, 1, 2][: label + 1])
                require(
                    row["view"] == "hud"
                    and row["lights"] == expected
                    and len(row["donePixels"]) == len(row["bellPixels"]) == 3
                    and all(
                        (d >= 10 and b < 30) if k in expected else (d < 10 and b >= 60)
                        for k, (d, b) in enumerate(zip(row["donePixels"], row["bellPixels"]), 1)
                    ),
                    "Missing Vale bell: " + stage,
                )
    keys = ("ENTER", "W", "D", "E", "A", "E", "D", "W", "E", "S", "E", "3", "1", "2")
    holds = (3, 84, 240, 3, 480, 3, 240, 240, 3, 162, 3, 3, 3, 3)
    require(len(played["events"]) == 2 * len(keys), "Missing Vale key events")
    last = paused = tick = 0
    for i, (key, hold) in enumerate(zip(keys, holds)):
        down, up = played["events"][2 * i : 2 * i + 2]
        require(
            down["op"] == up["op"] == "key"
            and down["key"] == up["key"] == key
            and down["down"] is True
            and up["down"] is False
            and down["tick"] == tick
            and up["tick"] == tick + hold
            and last <= down["actualMs"] <= down["sentMs"] <= up["actualMs"] <= up["sentMs"]
            and paused <= down["captureMs"] == up["captureMs"] <= down["actualMs"],
            "Wrong Vale timing: " + key,
        )
        last, paused = up["sentMs"], up["captureMs"]
        tick += hold + (21 if key in ("W", "A", "S", "D") else 6)
    require(
        paused > 0
        and played["saved"]["journey"]["best"] > 0
        and played["saved"]["journey"]["muted"] is True
        and played["afterToggle"]["journey"] == {**played["saved"]["journey"], "muted": False},
        "Vale capture timing or save verification missing",
    )
    if platform == "windows":
        check_vale_timing(played["timing"], baseline, played["hostSha256"])


def check_vale_timing(timing, baseline, host_sha256):
    fixed, live = timing["fixed"], timing["live"]
    offsets = [case["offsets"] for case in live["cases"]]
    require(
        timing["host"] == "test"
        and timing["baselineSha256"] == baseline
        and timing["hostSha256"] == host_sha256
        and timing["runs"] == len(offsets) == live["won"] == 23
        and offsets == [case["offsets"] for case in fixed["cases"]]
        and offsets[:19] == [[d, 0, 0, 0, 0, 0] for d in range(-9, 10)]
        and len({tuple(row) for row in offsets}) == 23
        and all(len(row) == 6 and sum(abs(n) for n in row) >= 2 and max(map(abs, row)) == 1 for row in offsets[19:])
        and fixed["cases"][9]["phase"] == "won"
        and fixed["won"] == sum(c["phase"] == "won" for c in fixed["cases"])
        and all(c["phase"] == "won" and c["order"] == [3, 1, 2] and c["rescues"] == 0 for c in live["cases"]),
        "Incomplete Vale timing matrix",
    )
