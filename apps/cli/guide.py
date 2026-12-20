"""Short, offline, provenance-bearing answers for game authors and agents."""

from toolchain.projects.project import Problem


def register(command):
    from apps.cli.app import _integer

    p = command("guide", "Search the offline Lua, scene, command and example reference")
    p.add_argument("words", nargs="*", help="terms or symbol, e.g. 角色 落脚 or c.footing3D")
    p.add_argument("--kind", choices=("lua", "scene", "cli", "doc"), help="restrict the search to one section")
    p.add_argument("--target", choices=("windows", "web"), default="windows", help="player target (default windows)")
    p.add_argument("--project", metavar="PATH", help="include this project's entry points and build route")
    p.add_argument("--limit", type=_integer(1, 8), default=4, help="result count (1..8, default 4)")
    p.add_argument("--offset", type=_integer(0), default=0, help="next result offset")
    action = p.add_mutually_exclusive_group()
    action.add_argument("--detail", metavar="ID", help='look up an exact result id, e.g. "cli:asset partition"')
    action.add_argument("--check", action="store_true", help="verify the guide against the active tools and sources")
    p.add_argument("--example", type=_integer(1), metavar="N", help="select example N on a detail card, starting at 1")


def dispatch(args):
    if (args.detail is not None or args.check) and (args.words or args.kind or args.offset):
        raise Problem("usage", "Use search terms, --kind and --offset only on a guide search.")
    if args.example and args.detail is None:
        raise Problem("usage", "Select an example with guide --detail ID --example N.")
    if args.check and args.project:
        raise Problem("usage", "guide --check verifies the engine. Use --project with a search or --detail.")
    if len(" ".join(args.words)) > 256 or len(args.detail or "") > 128:
        raise Problem("usage", "Use at most 256 search characters or a 128-character guide id.")

    from apps.cli.app import _parse, parser
    from toolchain.reference.search import answer

    return answer(args, parser_factory=parser, parse_argv=_parse)
