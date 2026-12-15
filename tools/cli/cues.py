"""Align verified sound requests. Mirror Studio's local audio-diff.js contract."""
from collections import Counter
from itertools import zip_longest


def _groups(events):
    groups, counts = {}, Counter()
    session = 0
    for event in events:
        if event["kind"] == "reset":
            session += 1
        key = session, event["kind"], event.get("file")
        counts[event["tick"]] += 1
        groups.setdefault(key, []).append((event, counts[event["tick"]]))
    return groups, counts


def _pairs(a, b):
    # A shared timestamp is an anchor. Only pair unmatched occurrences in
    # order between successive anchors, never across a reset or another file.
    i = j = x = y = 0
    while x < len(a) and y < len(b):
        delta = a[x][0]["tick"] - b[y][0]["tick"]
        if delta < 0:
            x += 1
        elif delta > 0:
            y += 1
        else:
            yield from zip_longest(a[i:x], b[j:y])
            yield a[x], b[y]
            i = x = x+1
            j = y = y+1
    yield from zip_longest(a[i:], b[j:])


def cue_changes(original, proposal, start, end):
    left, nx = _groups(original)
    right, ny = _groups(proposal)
    rows = []
    within = 0
    for key in dict.fromkeys([*left, *right]):
        for x,y in _pairs(left.get(key, []), right.get(key, [])):
            a, b = x and x[0], y and y[0]
            fields = []
            row = {"original":a, "proposal":b, "fields":fields,
                   "change":"modified" if a and b else "added" if b else "removed"}
            if a and b:
                fields.extend(k for k in sorted(a.keys() | b.keys()) if a.get(k)!=b.get(k))
                if a["tick"]==b["tick"] and nx[a["tick"]]==ny[b["tick"]] and x[1]!=y[1]:
                    fields.append("order")
                    row.update(originalOrder=x[1], proposalOrder=y[1])
                if not fields:
                    continue
            times = [cue["tick"] for cue in (a,b) if cue]
            inside = any(start <= t <= end for t in times)
            within += inside
            rows.append((not inside, min(times), row))
    rows.sort(key=lambda item:item[:2])
    return {"total":len(rows), "within":within, "truncated":len(rows)>64,
            "rows":[item[2] for item in rows[:64]]}
