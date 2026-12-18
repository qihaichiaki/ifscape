"""Exercise path changes in a real, isolated workbench with synthetic F8 drafts."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from browser import browser, cli, page_for, require, scratch_dir, server, shot, write_json
from toolchain.projects.project import Project, VERSION


def click(page, action):
    page.locator(f'[data-action="{action}"]').first.click()


def sessions(env, *expected):
    visible = cli("studio", "sessions", env=env)["sessions"]
    require({r["session"] for r in visible} == {s.sid for s in expected}, "Incorrect live sessions")
    for s in expected:
        require(s.state()["copy"] == s.info["copy"], "Changed session identity")


def save(page, note, prior="", *, pending=None):
    page.locator("#note").fill(note)
    click(page, "review:save")
    if pending is not None:
        require(len(pending) == 1, "Expected an in-flight layout write on F8")
        pending[0].continue_()
        page.unroute("**/ui")
    page.wait_for_function("""last => {
        const id = document.querySelector('.receipt button')?.innerText;
        return id?.startsWith('fb-') && id !== last || document.querySelector('#toast.error:not([hidden])');
    }""", arg=prior)
    require(not page.locator("#toast.error").is_visible(), page.locator("#toast").inner_text())
    return page.locator(".receipt button").inner_text()


def check_store(running, folder, expected):
    listing = running.op("feedback.list")
    require(Path(listing["store"]) == folder and {x["id"] for x in listing["items"]} == set(expected),
            "Session switched feedback stores")
    require({p.name for p in folder.glob("*.iffeedback.json")} == {i + ".iffeedback.json" for i in expected},
            "Wrong files on disk")
    for identifier, note in expected.items():
        response = running.op("feedback.get", {"ref": identifier})
        require(response["record"]["note"] == note and not response.get("blocked"), "Feedback lookup failed")


def switch(page, running, home, target, out, previous):
    settings = home / ".ifscape.local.json"
    initial = settings.read_bytes()
    page.locator("#note").fill("模拟·保留草稿")
    click(page, "settings")
    click(page, "path:saves")
    destination = previous / "scenes/slots"
    page.locator("#pathInput").fill(str(destination))
    click(page, "previewPath")
    page.wait_for_selector("#effects .error")
    require(
        "重叠" in page.locator("#effects").inner_text()
        and page.get_by_text("应用设置", exact=True).count() == 0
        and settings.read_bytes() == initial
        and not destination.exists(),
        "Old library project not protected",
    )
    page.locator('#modal [data-action="settings"]').click()
    click(page, "path:data")
    field = page.locator("#pathInput")
    field.fill(str(target))
    target.mkdir()
    occupied = [target / k for k in ("feedback", "saves", "studio")]
    for file in occupied:
        file.write_bytes(b"marker")
    click(page, "previewPath")
    page.wait_for_selector("#effects .error")
    require(page.locator("#effects .error").count() == 3 and all(
        str(p) in page.locator("#effects").inner_text() for p in occupied), "Missing dependent conflict")
    require(page.get_by_text("应用设置", exact=True).count() == 0 and field.is_editable(), "Unsafe preview")
    for file in occupied:
        require(file.read_bytes() == b"marker", "Placeholder modified")
        file.unlink()
    click(page, "previewPath")
    apply = page.get_by_text("应用设置", exact=True)
    apply.wait_for()
    occupied[0].write_bytes(b"interrupted")
    apply.click()
    page.wait_for_selector("#effects .error")
    require(
        occupied[0].read_bytes() == b"interrupted"
        and settings.read_bytes() == initial
        and field.is_editable()
        and field.input_value() == str(target),
        "Apply lost draft or committed",
    )
    occupied[0].unlink()
    click(page, "previewPath")
    apply.click()
    page.wait_for_selector(".setting-grid")
    require(page.locator(".location-active").count() == 4, "Pending values not visible")
    for key in ("data", "feedback", "studio", "saves"):
        text = page.locator(f'[data-location="{key}"]').inner_text()
        suffix = "" if key == "data" else key
        require(str(home / "userdata" / suffix) in text and str(target / suffix) in text, "Ambiguous path display")
    click(page, "togglePaths")
    html = page.locator(".setting-grid").inner_html()
    require(str(home) not in html and str(target) not in html and
            not page.locator(".setting-grid button:enabled").count(), "Path leaked in hidden mode")
    shot(page, out / "pending-hidden.png")
    page.locator('#modal [data-action="dismiss"]').click()
    require(page.locator("#note").input_value() == "模拟·保留草稿", "Lost F8 draft")
    require(cli("paths", env=running.env)["revision"] == 3, "Failed attempts advanced settings")
    cli("validate", previous, env=running.env)


def run(web, game, build, home, out, reuse, jobs=None):
    old = home / "userdata"
    target = home / "新 数据根"
    custom = home / "单设 反馈"
    studio = home / "单设 工作台"
    with server(game.path, home, build_dir=build, use_build=reuse, jobs=jobs) as first:
        page, errors = page_for(web, first)
        env = first.env
        # Keep even the settings dialog's writability probes in this test library.
        cli("hub", "set-library", home / "old", "--revision", 0, env=env)
        previous = Path(cli("hub", "create", "旧库工程", env=env)["path"])
        cli("hub", "set-library", home / "new", "--revision", 1, env=env)
        sessions(env, first)
        # Change two independent preferences before switching directories.
        click(page, "settings")
        click(page, "shortcuts")
        page.locator('[data-bind="fly"]').click()
        page.keyboard.press("b")
        page.locator("#shortcutApply").click()
        page.wait_for_selector("#modal", state="hidden")
        first.op("layout", {**first.state(True)["layout"], "left": 287})
        first.op("step", {"frames": 12})
        # Reproduce a user pressing F8 and saving while the tabs are still opening.
        pending = []
        def hold_layout(route):
            if route.request.post_data_json.get("op") == "layout" and not pending:
                pending.append(route)
            else:
                route.continue_()
        page.route("**/ui", hold_layout)
        page.keyboard.press("F8")
        original = save(page, "模拟·原目录", pending=pending)
        original_file = old / "feedback" / (original + ".iffeedback.json")
        original_bytes = original_file.read_bytes()
        switch(page, first, home, target, out, previous)
        sessions(env, first)
        require(first.op("settings")["paths"]["feedback"]["pending"], "Missing pending location")
        page.reload()
        page.wait_for_selector("#note", timeout=45000)
        require(page.locator("#note").input_value() == "模拟·保留草稿", "Refresh lost draft")
        later = save(page, "模拟·换根后旧会话", original)
        original_store = {original: "模拟·原目录", later: "模拟·换根后旧会话"}
        check_store(first, old / "feedback", original_store)
        require(cli("feedback", "list", env=env)["count"] == 0, "A new command did not follow settings")
        with server(game.path, home, build_dir=build, use_build=True) as second:
            other, issues = page_for(web, second)
            sessions(env, first, second)
            require(not second.state()["shortcuts"]["bindings"] and second.state(True)["layout"]["left"] == 240,
                    "Preferences migrated unexpectedly")
            second.op("step", {"frames": 5})
            other.keyboard.press("F8")
            fresh = save(other, "模拟·换根后新会话")
            check_store(second, target / "feedback", {fresh: "模拟·换根后新会话"})
            require(second.op("feedback.get", {"ref": original}, code=1)["error"]["code"] == "feedback_not_found",
                    "Lookup silently crossed stores")
            click(page, "collaborate")
            page.wait_for_selector('[data-action="collaborate"]:not(.enabled)')
            sessions(env, second)
            require(first.cli("state", code=1)["error"]["code"] == "no_session", "Private session visible")
            cli("paths", "set", "feedback", custom, env=env)
            cli("paths", "set", "studio", studio, env=env)
            sessions(env, second)
            click(page, "collaborate")
            page.wait_for_selector('[data-action="collaborate"].enabled')
            sessions(env, first, second)
            check_store(first, old / "feedback", original_store)
            check_store(second, target / "feedback", {fresh: "模拟·换根后新会话"})
            other.close()
            require(not issues, issues)
        sessions(env, first)
        with server(game.path, home, build_dir=build, use_build=True) as third:
            sessions(env, first, third)
            settings = third.op("settings")["paths"]
            require(Path(settings["studio"]["active"]) == studio, "Studio override ignored")
            check_store(third, custom, {})
            third.op("resetLayout")
            require((studio / "layout.json").is_file(), "New preferences written elsewhere")
            for key in ("data", "feedback", "studio"):
                cli("paths", "reset", key, env=env)
            require(not first.op("settings")["paths"]["feedback"]["pending"], "Restore ignored")
            require(third.op("settings")["paths"]["studio"]["pending"], "Running session changed")
            sessions(env, first, third)
        require(not errors, errors)
        page.close()
    sessions(env)
    with server(game.path, home, build_dir=build, use_build=True) as reopened:
        check_store(reopened, old / "feedback", original_store)
        require(reopened.state()["shortcuts"]["bindings"] == {"fly": "KeyB"}
                and reopened.state(True)["layout"]["left"] == 287, "Personal preferences lost")
        require(original_file.read_bytes() == original_bytes, "Original changed")
    sessions(env)
    require(not list((home / ".ifscape-sessions").glob("*.json")), "Registration survived normal exit")
    with server(game.path, home, build_dir=build, use_build=True) as interrupted:
        interrupted.proc.terminate()
        interrupted.proc.wait(timeout=10)
    sessions(env)
    write_json(
        out / "locations.json",
        dict(
            ok=True,
            version=VERSION,
            browser=web.version,
            project=game.id,
            stamp=first.info["stamp"],
            previewConflicts=3,
            previousProjectProtected=True,
            rechecked=True,
            draftRetained=True,
            queuedLayout=True,
            oldNotes=2,
            newNotes=1,
            sessions=2,
            privateHidden=True,
            overrides=True,
            restored=True,
            staleIgnored=True,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True, help="A skyway project or copy")
    parser.add_argument("--build-dir", type=Path, help="Matching Web development player build")
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    project = Project.load(str(args.project))
    with tempfile.TemporaryDirectory(prefix="locations-", dir=scratch_dir()) as tmp, browser() as web:
        run(web, project, args.build_dir or project.build_dir("web", None, True), Path(tmp),
            args.reports, args.reuse, args.jobs)
    print("Studio path switching, live sessions, drafts, independent stores and restart passed")
