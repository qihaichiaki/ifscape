"""Navigate a long mixed hierarchy in the real Windows Studio workspace."""

from dataclasses import replace
import json
from math import dist

from browser import require, shot, write_json
from editing import command, drag, inspect, point
from apps.studio.tests.test_prefab_instances import CHILD, GATE, ROOT_ID, make_gate
from toolchain.projects.project import read_object

ROOM = "scenes/gallery.json"
OTHER = "west/beam/lamp~1"


def gallery(game):
    scene = make_gate(replace(game, game={**game.game, "scene": ROOM}))
    data = read_object(scene)
    data["camera3d"] = {"eye": [0, 4.8, 10.5], "target": [0, 1, 0], "fov": 44}
    east, west = data["entities"]
    east.update(position=[25, 0, 0])
    west.update(position=[-25, 0, 0])
    data["entities"] = [
        {"id": "beacon", "position": [-2.1, 0.8, 0], "scale": [1.6] * 3, "mesh": {"model": "@cube"}},
        east,
        *(
            {"id": f"post{i:04}", "position": [50 + i, 1, 0], **({"properties": {"name": "立柱"}} if i % 2 else {})}
            for i in range(1024)
        ),
        west,
        {"id": "sphere", "position": [1.5, 0.7, 0.5], "scale": [1.4] * 3, "mesh": {"model": "@sphere"}},
    ]
    write_json(scene, data)


def navigate(page, run, reports):
    command(page, run, "scene.open", {"scene": ROOM})
    command(page, run, "view", {"mode": "scene", "camera": {}, "hidden": []})
    tree = page.locator(".treebody")
    search = page.locator("#find")

    def row(key):
        return tree.locator(f'[data-node="{key}"]')

    def primary(key):
        tree.locator(f'.primary-node[data-node="{key}"]').wait_for()
        require(
            row(key).evaluate("""e=>{
              const item=e.getBoundingClientRect(),box=e.closest('.treebody').getBoundingClientRect();
              return item.top>=box.top-1&&item.bottom<=box.bottom+1;
            }"""),
            f"Primary row {key} is clipped",
        )

    row(CHILD).wait_for()
    require(tree.locator("[data-node]").count() < 100, "The hierarchy mounted every row")
    row(ROOT_ID).locator(".fold").click()
    row(CHILD).wait_for(state="detached")
    search.fill(GATE)
    row(CHILD).wait_for()
    row(OTHER).wait_for()
    search.press("Escape")
    row(CHILD).wait_for(state="detached")
    command(page, run, "select", {"id": CHILD})
    primary(CHILD)
    page.locator('button[data-tab="inspector"]').click()
    axes = page.locator('input[data-path="/entities/east~101~1beam~1lamp~01/position"]')
    axes.first.wait_for()
    pose = axes.evaluate_all("fields=>fields.map(e=>e.valueAsNumber)")
    require(pose == [25, 3, 0], ("Lost child world pose", pose))
    tree.evaluate("e=>e.scrollTop=e.scrollHeight")
    row("sphere").wait_for()
    row(OTHER).click(modifiers=["Shift"])
    primary(OTHER)
    require(run.state()["selectedIds"] == [CHILD, OTHER], "Shared prefab instances lost distinct selection")

    # A narrow panel wraps the name above the ID. The 2K breakpoint also
    # changes ordinary row height, so no single estimate can address all rows.
    handle = page.locator("#split-left").bounding_box()
    drag(page, (handle["x"] + 1, handle["y"] + 30), (175, handle["y"] + 30))
    page.set_viewport_size({"width": 2100, "height": 920})
    search.fill("post")
    search.press("ArrowUp")
    tree.locator('[data-node="post1023"].match').wait_for()
    require(row("post1023").bounding_box()["height"] == 38, "Named row did not wrap")
    require(row("post1022").bounding_box()["height"] == 28, "Ordinary row missed display breakpoint")
    search.press("ArrowDown")
    tree.locator('[data-node="post0000"].match').wait_for()
    search.press("Escape")
    row("beacon").click()
    primary("beacon")
    axes = page.locator('input[data-path="/entities/beacon/position"]')
    axes.first.wait_for()
    pose = axes.evaluate_all("fields=>fields.map(e=>e.valueAsNumber)")
    require(pose == [-2.1, 0.8, 0], ("Lost root pose", pose))

    drag(page, point(page, 660, 300), point(page, 855, 420), modifier="Shift")
    primary("sphere")
    require(run.state()["selectedIds"] == ["beacon", "sphere"], "Marquee did not add the off-screen last row")
    shot(page, reports / "hierarchy.png")
    page.keyboard.down("Control")
    drag(page, point(page, 660, 300), point(page, 855, 420), modifier="Shift")
    page.keyboard.up("Control")
    primary("beacon")
    state = run.state()
    require(state["selectedIds"] == ["beacon"] and not state["dirty"], "Marquee subtraction changed the scene")
    remote_field(page, run, axes)
    expired_frame(page, run)


def remote_field(page, run, fields):
    """Look up an authored object, apply one remote edit and restore the original frame."""
    result = run.op("hierarchy", {"id": "beacon"})
    item = result["items"][0]
    original = item["editable"]["position"]
    moved = [original[0], 1.25, original[2]]
    changes = []
    patches, reads = [], []

    def stale_frame(route):
        data = route.request.post_data_json
        args = data.get("args", {})
        if data.get("op") == "player" and args.get("kind") == "snapshot":
            reads.append(args["id"])
        if data.get("op") != "player" or args.get("kind") != "mount" or not args.get("entityBase"):
            route.continue_()
            return
        response = route.fetch()
        raw = response.body()
        end = int(response.headers.get("ifscape-frame-offset", len(raw)))
        reply = json.loads(raw[:end])
        delta = reply.get("entityPatch")
        if delta:
            require(set(reply["final"]["entities"]) == {"beacon"}, "unexpected world patch")
            patches.append(reply["runtimeRef"])
            if len(patches) == 1:
                old = delta["base"].encode()
                # Keep the binary pixel offset intact, corrupt only the base token.
                raw = raw[:end].replace(old, b"x" * len(old), 1) + raw[end:]
        route.fulfill(response=response, body=raw)

    def collect(response):
        if response.url.endswith("/sync") and int(response.headers.get("content-length", 0)) > 200:
            state = response.json().get("state")
            if state and "editPatch" in state:
                changes.append((state["revision"], list(state["editPatch"]["values"]["entities"])))

    def sampled(response, revision):
        if not response.url.endswith("/sync"):
            return False
        data = response.request.post_data_json
        return data.get("revision") == revision and ("runtime" in data or "runtimeRef" in data)

    page.on("response", collect)
    page.route("**/ui", stale_frame)
    try:
        args = {"scene": result["scene"], "path": item["path"] + "/position", "value": moved}
        with page.expect_response(lambda reply: sampled(reply, result["revision"] + 1)):
            changed = command(page, run, "edit", args)
        position = inspect(run)["runtime"]["entities"]["beacon"]["position"]
        require(dist(position, moved) < 1e-5, ("Lost the remote move", position, moved))
        require(fields.nth(1).input_value() == "1.25", "Remote change did not reach the inspector")
        with page.expect_response(lambda reply: sampled(reply, changed["revision"] + 1)):
            restored = command(page, run, "undo")
        require(inspect(run)["content"] == result["content"], "Undo did not restore the original scene")
        require(float(fields.nth(1).input_value()) == original[1], "Inspector kept the previous position")
        require(changes == [(changed["revision"], ["beacon"]), (restored["revision"], ["beacon"])], changes)
        require(patches and reads == patches[:1], ("Expected one read-only frame recovery", patches, reads))
    finally:
        page.unroute("**/ui", stale_frame)
        page.remove_listener("response", collect)


def expired_frame(page, run):
    """Mimic a newer inspection invalidating the reference before the next heartbeat."""
    expired = []

    def replace_reference(route):
        data = route.request.post_data_json
        ref = data.get("runtimeRef", {})
        if ref.get("ticks") == 1 and not expired:
            require("runtime" not in data, "The viewport echoed an entire native world")
            expired.append(data["sample"])
            ref["id"] = "x" * len(ref["id"])
            route.continue_(post_data=json.dumps(data))
        else:
            route.continue_()

    def full(request):
        return request.url.endswith("/sync") and request.post_data_json.get("runtime", {}).get("ticks") == 1

    page.route("**/sync", replace_reference)
    try:
        with page.expect_request(full) as retry:
            page.keyboard.press("F7")
        data = retry.value.post_data_json
        require(expired == [data["sample"]] and "runtimeRef" not in data, "Retry did not use the original sample")
        require(data["runtime"]["entities"]["sphere"]["id"] == "sphere", "Retry lost the inspected entities")
        require(retry.value.response().json()["ok"], "The full snapshot was rejected")
    finally:
        page.unroute("**/sync", replace_reference)
    require(run.state()["ticks"] == 1, "A heartbeat retry advanced the game twice")
