"""Project creation options shared by the desktop Hub and CLI."""

from toolchain.projects.project import TEMPLATES, Problem, new_project


def options(command, *, hub=False):
    starters = command.add_mutually_exclusive_group()
    starters.add_argument(
        "--template",
        choices=TEMPLATES,
        help=(
            "installed scene, gameplay starter or art study"
            if hub
            else "defaults to basic3d in Lua kits, 2d in source builds"
        )
        + ". See hub templates for hardware requirements (optics requires Windows and a discrete DXR 1.1 GPU).",
    )
    starters.add_argument(
        "--from",
        dest="source",
        metavar="PATH",
        help="start from a trusted project directory or game.json with an independent save id",
    )
    command.add_argument("--without-art", action="store_true", help="omit art/ from the selected --from project")
    mode = command.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview", action="store_true", help="list copied inputs, exclusions and identity for --from without writing"
    )
    mode.add_argument("--expect", metavar="TOKEN", help="require the exact --from preview, including its new save id")
    ids = command.add_mutually_exclusive_group()
    ids.add_argument("--id", help="choose a specific internal game id")
    if not hub:
        ids.add_argument(
            "--auto-id", action="store_true", help="allocate a short independent save id, even for a valid folder id"
        )


def create(args, target=None):
    if args.source is not None:
        from toolchain.projects.fork import fork_project

        return fork_project(
            args.source,
            str(target) if target else args.target,
            args.title,
            args.id,
            without_art=args.without_art,
            preview=args.preview,
            expect=args.expect,
        )
    if args.without_art or args.preview or args.expect is not None:
        raise Problem("usage", "--preview, --expect and --without-art require --from PATH.")
    if target:
        from toolchain.projects.project import default_template

        template = args.template or default_template("basic2d")
        return new_project(str(target), template, args.id, args.title, auto_id=args.id is None)
    return new_project(args.target, args.template, args.id, args.title, auto_id=args.auto_id)
