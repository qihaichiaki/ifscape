"""Top-level command behavior and replay report layout."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import time

from toolchain.workspace.locations import location, protect_generated
from toolchain.projects.project import (
    ROOT,
    VERSION,
    Problem,
    Project,
    build,
    projects,
    read_object,
    recording_path,
    write_json,
)
from toolchain.inspection.replay import compose, lookup, needs_render
from toolchain.inspection import navigation
from toolchain.workspace.workspace import policy


def _interactive(args, project: Project, binary: Path, emit):
    if args.platform == "windows":
        exe = binary / (project.id + ".exe")
        command = [str(exe), "--project", str(project.path), "--engine", str(ROOT / "engine")]
        info = {"executable": str(exe)}
        if args.renderer:
            command += ["--renderer", args.renderer]
            info["requestedRenderer"] = args.renderer
        if args.feedback:
            command += ["--feedback", str(Path(args.feedback).resolve())]
        if args.record:
            info["recording"] = recording_path(args.record)
            command += ["--record", info["recording"]]
        if args.detach:
            player = subprocess.Popen(command, cwd=binary, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {**info, "pid": player.pid}
        result = subprocess.run(command, cwd=binary, stdout=sys.stderr)
        return {**info, "ok": result.returncode == 0, "exitCode": result.returncode}
    return _serve(args, binary, emit, project=project.id)


def _serve(args, binary, emit, *, protected=(), **details):
    import webbrowser

    from toolchain.sessions.web import serve
    from toolchain.sessions.web_preview import PageLease, preview

    persistent = getattr(args, "persistent", False)
    if persistent and args.serve_seconds is not None:
        raise Problem("usage", "Use --persistent or --serve-seconds, not both.")
    lease = None if persistent or args.serve_seconds is not None else PageLease()
    host = (preview(binary, args.port, lease, protected=protected) if lease
            else serve(binary, args.port, protected=protected))
    with host as url:
        try:
            opened = not args.no_open and webbrowser.open(url)
        except (webbrowser.Error, OSError):
            opened = False
        emit({"ok": True, **details, "platform": "web", "url": url,
              "opened": bool(opened), "stop": "Ctrl+C",
              **({"remedy": "浏览器未能打开，请复制本机地址访问。"} if not args.no_open and not opened else {}),
              "lifetime": "page" if lease else "persistent" if persistent else "timed",
              **({"firstPageSeconds": lease.first, "graceSeconds": lease.grace} if lease else {})})
        try:
            if lease:
                lease.wait()
            elif args.serve_seconds is not None:
                time.sleep(args.serve_seconds)
            else:
                while True:
                    time.sleep(60)
        except KeyboardInterrupt:
            pass
    return None


def _scripts(args, project):
    if args.script:
        files = [Path("-") if args.script == "-" else project.script(args.script)]
    elif args.command == "test":
        rules = policy()
        folder = rules.guard(project.path / "tests")
        files = [rules.guard(path) for path in sorted(folder.glob("*.json"))]
        if not files:
            raise Problem("no_tests", "No tests/*.json files. Use --script to specify a replay.")
    else:
        files = [None]
    programs = [(file, compose(project, args, file)) for file in files]
    if args.headless and any(needs_render(script) for _, script in programs):
        raise Problem("needs_render", "Capture, paced playback and rendered benchmarks cannot use --headless.")
    return programs


def _summary(report, path: Path):
    summary = {
        key: report[key]
        for key in (
            "ok",
            "script",
            "host",
            "device",
            "elapsedMs",
            "captures",
            "benchmark",
            "errors",
            "error",
            "exitCode",
            "browser",
            "released",
        )
        if key in report
    }
    summary["report"] = str(path)
    summary["frame"] = (report.get("final") or {}).get("frame")
    assertions = report.get("assertions") or []
    summary["assertionCount"] = len(assertions)
    if not report["ok"]:
        summary["assertions"] = assertions
    return summary


def _plan(args, project, programs):
    from toolchain.sessions.runner import capture_paths, check_outputs

    root = location("reports") / "local" / project.workspace / (args.platform + ("-dev" if args.dev else ""))
    report = Path(args.report).expanduser().resolve() if args.report else root / f"{args.command}.json"
    if report.suffix.lower() != ".json":
        raise Problem("bad_report", "--report expects a .json filename")
    out = Path(args.out).expanduser().resolve() if args.out else report.parent / args.command
    screenshot = None
    if args.command == "screenshot" and out.suffix.lower() == ".png":
        screenshot, out = out, out.parent
    is_suite = args.command == "test"
    actions, targets = [], [report] if is_suite else []
    if getattr(args, "timeline", None):
        view = Path(args.timeline).expanduser().absolute()
        if view.suffix.lower() != ".html" or view.exists():
            raise Problem("usage", "--timeline requires a new .html path.", file=str(view))
        targets.append(view)
    nav_file = None
    if getattr(args, "nav_out", None) is not None:
        nav_file = navigation.destination(project, args.nav_out)
        targets.append(nav_file)
        steps = programs[0][1]["steps"]
        if not any(step["op"] == "navBake3D" for step in steps):
            steps.append({"op": "navBake3D"})
    for file, script in programs:
        case_name = "stdin.json" if file == Path("-") else file.name if file else "command.json"
        result_path = report.parent / (report.stem + "-cases") / case_name if is_suite else report
        folder = out / Path(case_name).stem if is_suite else out
        targets.append(result_path)
        targets.extend(capture_paths(script, folder, screenshot).values())
        actions.append((file, script, result_path, folder))
    protect_generated(*targets)
    check_outputs(targets, (file for file, _ in programs if file and file != Path("-")))
    return report, screenshot, actions, nav_file


def _automate(args, project, binary, plan):
    from toolchain.sessions.runner import execute

    report, screenshot, actions, nav_file = plan
    is_suite = args.command == "test"
    cases = []
    details = {"command": args.command, "project": project.id, "platform": args.platform}
    for file, script, result_path, folder in actions:
        try:
            data = execute(
                project, args.platform, binary, script, folder,
                timeout=args.timeout, render=args.render, screenshot=screenshot,
            )
        except Problem as exc:
            if not is_suite:
                raise
            data = {"ok": False, "errors": [str(exc)], "error": {"code": exc.code, **exc.details}}
        data.update(details, script=str(file) if file else None)
        if "pose" in data.get("trace", {}):
            from toolchain.inspection import pose

            data["pose"] = pose.summarize(data["trace"])
        elif data["ok"] and "pose" in script.get("trace", {}):
            raise Problem("no_pose", "This host has no pose trace support. Rebuild the development player.")
        if "clothFit" in data.get("trace", {}):
            from toolchain.inspection.cloth_fit import summarize

            data["clothFit"] = summarize(data["trace"])
        elif data["ok"] and "clothFit" in script.get("trace", {}):
            raise Problem("no_cloth_fit", "Rebuild the development player to measure garment intersections.")
        if getattr(args,"until",None) is not None:
            data["prefixOnly"] = True
            data["until"] = args.until
        if args.command == "benchmark" and args.profile and data["ok"]:
            from toolchain.inspection import frame_profile

            frame_profile.analyze(data, args.budget_ms)
            if args.timeline:
                view = Path(args.timeline).expanduser().absolute()
                frame_profile.viewer(view, data)
                data["benchmark"]["timeline"] = str(view)
        write_json(result_path, data)
        case = _summary(data, result_path)
        if not is_suite:
            if args.command == "inspect":
                if getattr(args, "mix_audio", False) and data["ok"] and "audioMix" not in data:
                    raise Problem("no_audio_mix", "The host returned no offline mix. Rebuild this project before measuring.")
                case.update({k:data[k] for k in ("trace","audioEvents","audioOverflow","audioMix","pace","prefixOnly","until") if k in data})
                if "pose" in data:
                    case["pose"] = pose.brief(data["pose"])
                if "clothFit" in data:
                    case["clothFit"] = data["clothFit"]
                if ("pose" in data or "clothFit" in data) and not data["trace"]["paths"] and not args.trace_all:
                    case.pop("trace")
                if args.select and data["ok"]:
                    try:
                        case["selected"] = {path: lookup(data["final"], path) for path in args.select}
                    except Problem as exc:
                        exc.details["report"] = str(result_path)
                        raise
                elif "navigation" not in data and not any(
                    k in case for k in ("trace", "audioEvents", "audioMix", "pose", "clothFit")
                ):
                    case["final"] = data.get("final")
                if data["ok"] and (nav_file is not None or "navigation" in data):
                    case["navigation"] = navigation.summary(data, nav_file)
            if args.command == "benchmark" and data["ok"] and not data.get("benchmark"):
                raise Problem("no_benchmark", "The player did not return benchmark measurements.")
            return case
        cases.append(case)
    passed = sum(c["ok"] for c in cases)
    suite = {**details, "ok": passed == len(cases), "passed": passed, "failed": len(cases) - passed,
             "cases": cases, "report": str(report)}
    write_json(report, suite)
    return suite


def dispatch(args, emit):
    if args.command == "list":
        return projects()
    if args.command == "serve":
        rules = policy()
        site = rules.guard_project(args.directory)
        if not rules.guard_project(site / "index.html").is_file():
            raise Problem("missing_site", "Extract a Web package or choose a directory with index.html.",
                          directory=str(site))
        return _serve(args, site, emit, protected=rules.protected(), directory=str(site))
    if args.project and args.directory:
        raise Problem("usage", "Specify the project once, either as an argument or with --project.")
    project = Project.load(args.project or args.directory)
    if args.command == "validate":
        from toolchain.projects.validate import validate

        return {"project": project.id, "path": str(project.path), **validate(project)}
    interactive = args.command == "run" and not (args.script or args.frames is not None or args.headless
                                                 or args.scene or args.seed is not None or args.settings)
    if args.command == "run":
        if args.feedback and not (interactive and args.dev and args.platform=="windows"):
            raise Problem("usage", "Use --feedback with interactive run --dev on Windows.")
        if args.record and (not interactive or args.platform != "windows"):
            raise Problem("usage", "--record writes an interactive Windows session. For Web, append ?record=1 to the URL.")
        if args.detach and (not interactive or args.platform != "windows"):
            raise Problem("usage", "--detach is for interactive Windows games.")
        if ((args.no_open or args.port or args.serve_seconds or getattr(args, "persistent", False))
                and (not interactive or args.platform != "web")):
            raise Problem("usage", "--no-open, --port, --persistent and --serve-seconds are for interactive Web games.")
        if interactive and (args.report or args.out):
            raise Problem("usage", "Provide --frames or --script to run with --report or --out.")
    if args.command == "benchmark" and (args.profile or args.timeline or args.budget_ms is not None):
        if args.platform != "windows" or args.headless or args.frames > 12000:
            raise Problem("usage", "--profile requires Windows rendering and at most 12000 measured frames.")
        if args.budget_ms is not None and not 0 < args.budget_ms < float("inf"):
            raise Problem("usage", "--budget-ms requires a finite positive time in milliseconds.")
        args.profile = True
        args.render = True
    if getattr(args, "renderer", None):
        if args.platform != "windows" or getattr(args, "headless", False):
            raise Problem("usage", "--renderer requires Windows rendering.")
        args.render = True
    plan = None
    if args.command == "timing":
        from toolchain.inspection import timing
        plan = timing.plan(args, project)
    elif args.command == "bake":
        from toolchain.assets import capture
        plan = capture.plan(args, project)
    elif args.command == "study":
        from toolchain.inspection import study

        plan = study.plan(args, project)
    elif args.command not in ("build", "package") and not interactive:
        plan = _plan(args, project, _scripts(args, project))
    tests = getattr(args, "tests", False)
    if args.no_build and args.jobs is not None:
        raise Problem("usage", "--jobs cannot be combined with --no-build.")
    if tests and (args.platform != "windows" or args.no_build):
        raise Problem("usage", "--tests requires a Windows build and cannot be combined with --no-build.")
    if args.command == "package" and args.directory_only and (args.platform != "windows" or not args.dest):
        raise Problem("usage", "Use --directory-only with --platform windows and an explicit --dest.")
    release = (args.command == "package" and not (args.dev or args.test_host)) or getattr(args, "release", False)
    directory = project.build_dir(args.platform, args.build_dir, args.dev, release)
    build_start = time.perf_counter()
    imports = getattr(args, "imports", None)
    if args.command == "package" and imports and not args.no_build:
        # Refuse stale authoring inputs before a potentially expensive compile.
        # For --no-build the package's live asset hashes are available directly.
        from toolchain.assets.import_audit import ImportAudit

        imports = ImportAudit(project, imports)
        imports.require()
    if args.command == "package" and args.no_build:
        from toolchain.projects.project import owned_output

        # No player will run. package() derives and verifies the allowed
        # payload from the live sources and hashes every byte it publishes.
        binary = owned_output(project, args.platform, directory, dev=args.dev, release=release)
    else:
        binary = build(
            project,
            args.platform,
            directory,
            clean=args.clean,
            no_build=args.no_build,
            quiet=args.json,
            jobs=args.jobs,
            tests=tests,
            dev=args.dev,
            release=release,
        )
    base = {"project": project.id, "platform": args.platform, "dev": args.dev,
            "profile": "release" if release else "dev" if args.dev else "test"}
    if args.command == "build":
        return {**base, "buildDir": str(directory), "bin": str(binary), "coreTestsRun": tests,
                "work": None if args.no_build else read_object(directory / ".ifscape-work.json")}
    if args.command == "package":
        from toolchain.build.package import package

        build_ms = round((time.perf_counter() - build_start) * 1000, 2)
        default = location("build") / "test-hosts" if args.test_host else location("dist") / f"v{VERSION}"
        dest = Path(args.dest).expanduser() if args.dest else default
        delivery = package(
            project,
            args.platform,
            binary,
            dest,
            dev=args.dev,
            test_host=args.test_host,
            zip_only=args.zip_only,
            directory_only=args.directory_only,
            imports=imports,
        )
        delivery["work"]["buildMs"] = build_ms
        return delivery
    if args.command == "timing":
        result = timing.measure(args, project, binary, plan)
    elif args.command == "bake":
        result = capture.measure(args, project, binary, plan)
    elif args.command == "study":
        result = study.measure(args, project, binary, plan)
    elif interactive:
        result = _interactive(args, project, binary, emit)
    else:
        result = _automate(args, project, binary, plan)
    return {**base, **result} if result is not None else None
