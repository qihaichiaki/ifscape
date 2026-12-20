"""Plan, apply or reverse a verified resource move without executing game code."""

import argparse
from itertools import islice

from toolchain.build.identity import fingerprint
from toolchain.projects.project import Problem, Project
from .relocate_paths import Inputs
from .relocate_refs import references
from .relocate_store import commit, history, read_receipt


def register(actions):
    p = actions.add_parser("move", help="Preview a checked asset rename, relocation or undo", allow_abbrev=False)
    p.add_argument("project", help="Project directory or ID")
    p.add_argument("source", nargs="?", help="Mounted assets/ file or directory")
    p.add_argument("target", nargs="?", help="New project-relative assets/ path")
    p.add_argument("--undo", metavar="RECEIPT", help="Restore the exact originals of a completed move")
    p.add_argument("--apply", metavar="PLAN_HASH", help="Apply this exact preview, otherwise write nothing")
    p.add_argument("--full", action="store_true", help="Include all paths and reference locations")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


class Plan:
    def __init__(self, project, source=None, target=None, *, undo=None):
        if (undo is None and (not source or not target)) or (undo is not None and (source or target)):
            raise Problem("usage", "Supply SOURCE TARGET or --undo RECEIPT.")
        self.inputs = inputs = Inputs(project)
        self.undo = undo
        if undo is None:
            self.moves = inputs.moves(source, target)
        else:
            self.saved = read_receipt(inputs, undo)
            self.moves = {v: k for k, v in self.saved["moves"].items()}
            inputs.verify_moves(self.moves)
        self.edits, self.blocked = references(inputs, self.moves)
        if undo is not None:
            self._reverse()
        for name in self.edits:
            inputs.checked(name, writable=True)
        self.hash = fingerprint(
            {
                "schema": "ifscape.asset-move/1",
                "project": project.id,
                "copy": project.copy_id,
                "inputs": inputs.hashes,
                "moves": self.moves,
                "edits": self.edits,
                "blockers": self.blocked,
                "undo": undo,
                "history": str(history(inputs)),
            }
        )

    def _reverse(self):
        # Unrelated edits may coexist with an undo. A new dependency on a
        # moved file must not be stranded or silently rewritten by it.
        reverse = {
            self.saved["moves"].get(file, file): [
                {**row, "before": row["after"], "after": row["before"]} for row in rows
            ]
            for file, rows in self.saved["edits"].items()
        }
        for file, changes in self.edits.items():
            old = {(row["at"], row["before"]) for row in reverse.get(file, [])}
            for row in changes:
                if (row["at"], row["before"]) not in old:
                    self.blocked.append({"file": file, **row, "message": "New reference since this move."})
        if (
            reverse.keys() - self.edits.keys() - self.moves.keys()
            or self.moves.keys() | reverse.keys() != self.saved["after"].keys()
            or {self.moves.get(k, k) for k in self.saved["after"]} != self.saved["before"].keys()
        ):
            raise Problem("bad_receipt", "Move receipt does not match the project reference graph.")
        self.edits = reverse

    def report(self, *, full=False):
        def rows(items):
            return list(items if full else islice(items, 20))

        moves = ({"from": name, "to": dest} for name, dest in self.moves.items())
        edits = ({"file": name, **row} for name, changes in self.edits.items() for row in changes)
        out = dict(
            schema="ifscape.asset-move/1",
            action="move",
            project=self.inputs.project.id,
            preview=True,
            planHash=self.hash,
            counts={
                "moves": len(self.moves),
                "references": sum(map(len, self.edits.values())),
                "blockers": len(self.blocked),
            },
            moves=rows(moves),
            references=rows(edits),
            blockers=rows(self.blocked),
        )
        if self.undo:
            out["undo"] = self.undo
        if not full and max(out["counts"].values()) > 20:
            out["truncated"] = True
        if self.blocked:
            out.update(ok=False, error={"code": "move_blocked", "message": "Resolve the reported references first."})
        return out

    def apply(self, token):
        if token != self.hash:
            raise Problem("stale_plan", "This preview is out of date. Preview again before applying.")
        if self.blocked:
            raise Problem("move_blocked", "Resolve the reported references first.", blockers=self.blocked[:20])
        return commit(self)


def dispatch(args):
    plan = Plan(Project.load(args.project), args.source, args.target, undo=args.undo)
    out = plan.report(full=args.full)
    if args.apply is not None:
        out.update(plan.apply(args.apply), preview=False)
    return out
