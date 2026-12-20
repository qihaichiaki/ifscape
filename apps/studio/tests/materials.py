"""Editor exercise with procedurally generated fabric, trim, glow, maps and a different far LOD."""

import argparse
from io import BytesIO
import math
from pathlib import Path

from browser import ROOT, browser, page_for, require, server, shot, write_json
from editing import command, inspect, save, same
from fixtures import build_player
from apps.studio.examples import copy_game
from toolchain.projects.project import read_object

# Includes a surrogate pair and a literal backslash followed by "u".
FAR = r'远景🌙\u9732\mesh "A"'
BONE = r"骨骼🌙\u7fbd\joint"
CLIP = r"摇曳🌙\u9732\clip"


def fixture(work):
    import numpy as np
    from PIL import Image
    from toolchain.assets import SurfaceMesh, BinaryScene, Rig

    game = copy_game(ROOT / "templates/basic3d", work / "game")
    folder = game.path / "assets" / "silks"
    folder.mkdir(parents=True)
    y, x = np.mgrid[:128, :128] / 128
    motif = np.abs(np.sin(math.tau * x) + 0.5 * np.cos(math.tau * y))
    ink = np.where((motif < 0.11)[:, :, None], (255, 185, 73), (23, 85, 133))
    Image.fromarray(ink.astype("uint8")).save(folder / "wave.png")
    Image.new("RGB", (8, 8), (128, 128, 255)).save(folder / "flat.jpg")
    packed = np.stack([245 - np.cos(math.tau * x) * 10, 60 + 155 * y, 135 + 114 * np.sin(x * math.tau)], axis=2)
    Image.fromarray(packed.astype("uint8")).save(folder / "pbr.jpeg")
    # A GLB with an embedded base and packed metal/rough image. Actual AO
    # comes from a different image and must remain visible until overridden.
    grain = (np.sin(x * math.tau * 16) * np.sin(y * math.tau * 16) > 0).astype("uint8")
    weave = np.where(
        (np.mod(abs(x - 0.5) + abs(y - 0.5), 0.25) < 0.041)[:, :, None], (225, 181, 91), (33, 150, 139)
    ).astype("uint8")
    woven = BytesIO()
    Image.fromarray(weave + 19 * grain[:, :, None]).save(woven, format="PNG")
    Image.fromarray((180 + 75 * grain).astype("uint8")).save(folder / "silk-ao.png")

    def banner(file, slot, n):
        mesh = SurfaceMesh("wind-chime")
        mesh.mat = slot
        fabric = []
        for j in range(n + 1):
            v = j / n
            fabric.append(
                [
                    (u, 3.16 - v * (2.25 + 0.45 * (1 - abs(u))), 0.09 * math.sin(u * 8 - v * 2) * v)
                    for u in np.linspace(-1, 1, n + 1)
                ]
            )
        mesh.grid(fabric, "ffffff", uv_scale=(1, 1), reverse=True)
        mesh.mat = "brass"
        for x in (-1.16, 1.16):
            mesh.sweep([(x, 0, 0), (x, 3.21, 0)], [0.064, 0.035], "d7a261", reference=(1, 0, 0))
            for h, r in [(3.22, 0.14), (3, 0.07), (0.15, 0.17)]:
                mesh.ellipsoid((x, h, 0), (r, r * 1.5, r), "ffcc80")
        mesh.sweep([(-1.33, 3.18, 0), (1.33, 3.18, 0)], 0.057, "d7a261", caps=True)
        ring = [(0.43 * math.cos(a), 3.68 + 0.43 * math.sin(a), 0) for a in np.linspace(0, math.tau, 42)]
        mesh.sweep(ring, 0.038, "ffcb70", reference=(0, 0, 1))
        mesh.mat = "pearl"
        mesh.ellipsoid((0, 3.68, 0), (0.18, 0.28, 0.18), "fff8c8")
        settings = {
            slot: {
                "roughness": 0.79,
                "doubleSided": True,
                "ifscape": {"sway": 0.15, "pin": True},
                "texture": woven.getvalue(),
                "orm": (folder / "pbr.jpeg").read_bytes(),
            },
            "pearl": {"roughness": 0.13, "emissive": [1.5, 0.5, 0.17]},
        }
        rig = Rig()
        root = rig.bone(BONE, (0, 0, 0))
        rig.channel(CLIP, root, "rotation", [0, 0.5, 1], [(0, 0, 0), (0, 2, 0), (0, 0, 0)])
        glb = BinaryScene(mesh, materials=settings, rig=rig)
        doc = glb.doc
        material = next(m for m in doc["materials"] if m["name"] == slot)
        material["occlusionTexture"] = {"index": len(doc["textures"]), "strength": 0.65}
        doc["textures"].append({"source": len(doc["images"])})
        doc["images"].append({"uri": "silk-ao.png"})
        (folder / file).write_bytes(glb.bytes())

    banner("banner.glb", "silk/01~A", 24)
    banner("far.glb", FAR, 4)
    source = game.path / game.game["scene"]
    data = read_object(source)
    data["camera3d"] = {"eye": [0, 2.35, 7.2], "target": [0, 2, 0], "fov": 41}
    data["environment"].update(
        {
            "sky": "#24436c",
            "horizon": "#7c96ad",
            "ambient": "#809eb9",
            "wind": [0.8, 0.08],
            "samples": 2,
            "clouds": 0.28,
            "bloom": 0.19,
        }
    )
    data["prefabs"] = {
        "banner": {
            "mesh": {
                "model": "assets/silks/banner.glb",
                "lodModel": "assets/silks/far.glb",
                "lodDistance": 13,
                "animation": CLIP,
            }
        }
    }
    data["entities"] = [
        {
            "id": "ground",
            "position": [0, -0.2, 0],
            "scale": [25, 0.4, 14],
            "mesh": {"model": "@cube", "color": "#5b7c7f"},
        },
        {"id": "main", "prefab": "banner"},
        {
            "id": "side",
            "prefab": "banner",
            "position": [-3.45, 0, -1.6],
            "rotation": [0, 32, 0],
            "mesh": {"materials": {"*": {"color": "#55bbdd", "roughness": 0.35}}},
        },
        {
            "id": "right",
            "prefab": "banner",
            "position": [3.45, 0, -1.6],
            "rotation": [0, -32, 0],
            "mesh": {"materials": {"silk/01~A": {"color": "#ee7941", "uvScale": [2, 2]}}},
        },
    ]
    write_json(source, data)
    script = 'return {start = function(ctx) ctx.state = {socket=ctx.socket("main", [=[' + BONE + "]=]).position} end,\n"
    (game.path / game.game["script"]).write_text(script + "update = function(ctx) end}\n", encoding="utf-8")
    return game


def camera_and_pick(page, run):
    frame = next((f for f in page.frames if "/game/" in f.url), None)
    state = inspect(run)

    def request(**params):
        if frame:
            return frame.evaluate("a=>ifscape.control({op:'observe',...a})", params)
        return page.evaluate(
            """async options=>{
          const {api}=await import('./ui.js');
          try{return await api('ui',options);}
          catch(error){if(error.info?.code==='player_error')return {ok:false};throw error;}
        }""",
            {
                "v": 1,
                "op": "player",
                "session": state["session"],
                "copy": state["copy"],
                "args": {"kind": "observe", "stamp": state["stamp"], "content": state["content"], "query": params},
            },
        )

    def snapshot():
        return frame.evaluate("()=>ifscape.inspect()") if frame else inspect(run)["runtime"]

    initial = snapshot()
    require(initial["entities"]["main"]["mesh"]["animation"] == CLIP, "Escaped animation name")
    require(initial["state"]["socket"] == [0, 0, 0], "Escaped bone name")
    names = run.op("materials", {"id": "main"})
    source = names["surfaces"]["assets/silks/banner.glb"]
    require(source[0]["name"] == "silk/01~A" and source[0]["ifscape"]["pin"], source)
    hit = request(point=[640, 360])["pick"]
    require(hit["id"] == "main" and hit["surface"]["material"] == "silk/01~A", hit)
    distant = request(point=[640, 360], camera3d={"eye": [0, 2.35, 16], "target": [0, 2, 0], "fov": 41})
    far = distant["pick"]["surface"]
    require(far["material"] == FAR and far["usedModel"] == "assets/silks/far.glb", far)
    faded = request(
        point=[640, 360],
        camera3d={"eye": [0, 2.35, 16], "target": [0, 2, 0], "fov": 41},
        previews=[{"id": "main", "materials": {FAR: {"color": "#ffffff00"}}}],
    )
    require(faded["ok"] and faded["pick"]["id"] != "main", faded)
    hidden = request(point=[640, 360], previews=[{"id": "main", "materials": {"silk/01~A": {"color": "#ffffff00"}}}])
    require(hidden["ok"] and hidden["pick"]["id"] != "main", hidden)
    require(request(point=[640, 360])["pick"] == hit, "Material persisted after preview")
    for params in (
        {"timeOffset": -1},
        {"timeOffset": 61},
        {"environment": {"samples": 3}},
        {"previews": [{"id": "main", "materials": {"*": {"roughness": 2}}}]},
        {"previews": [{"id": "main", "materials": {"*": {"x": 1}}}]},
        {"previews": [{"id": "main", "materials": {"": {}}}]},
    ):
        require(not request(**params)["ok"], params)
    same(initial, snapshot(), "Observer touched game")


def materials(page, run, game, reports):
    from editing import point

    def action(name):
        page.locator("#" + name).click()

    def tab(name):
        page.locator(f'[data-light-tab="{name}"]').click()

    def field(key):
        return page.locator(f'[data-mat="{key}"]')

    def start():
        page.locator('[data-action="materials"]').click()
        page.wait_for_selector("#matSlot")

    def apply():
        action("lightApply")
        page.wait_for_selector("#modal", state="hidden")
        return inspect(run)

    def pick(x, y, slot):
        rect = page.locator("#lightFrame").bounding_box()
        page.keyboard.down("Alt")
        page.mouse.click(rect["x"] + rect["width"] * x / 1280, rect["y"] + rect["height"] * y / 720)
        page.keyboard.up("Alt")
        page.wait_for_function("name=>document.querySelector('#matSlot').value===name", arg=slot)

    def choose(key, file):
        page.click(f'[data-open-map="{key}"]')
        page.fill(".map-search input", file)
        page.wait_for_function("()=>document.querySelectorAll('.texture-grid button').length===1")
        page.click(f'[data-choose-map="assets/silks/{file}"]')
        page.wait_for_selector(".map-hero img")
        page.click("[data-back]")

    main = "silk/01~A"
    source = game.path / game.game["scene"]
    original = source.read_bytes()
    before = inspect(run)
    page.keyboard.press("Control+f")
    page.locator("#find").fill(main)
    require(page.locator("[data-node]").count() == 3, "Cannot find instances by embedded material")
    page.locator("#find").press("Escape")
    page.mouse.click(*point(page, 640, 360))
    page.wait_for_selector('[data-node="main"].primary-node')
    page.wait_for_selector(".picked-surface img")
    shot(page, reports / "surface.png")
    # A stationary click in the centre lies underneath the move handle.
    for x, y, name in ((481, 211, "brass"), (640, 137, "pearl"), (640, 360, main)):
        page.mouse.click(*point(page, x, y))
        page.wait_for_function(
            """name=>document.querySelector('[data-action="materials"]').textContent.includes(name)""", arg=name
        )
    require(not inspect(run)["dirty"], "Picking an already selected mesh moved it")
    page.click('[data-action="materials:maps"]')
    page.wait_for_selector('[data-open-map="albedo"] img')
    page.wait_for_selector('[data-open-map="occlusion"] img')
    require("silk-ao.png" in page.inner_text('[data-open-map="occlusion"]'), "Lost separate AO")
    page.click('[data-open-map="orm"]')
    page.wait_for_selector(".map-hero img")
    packed = page.locator(".map-hero img").get_attribute("src")
    page.click('[data-channel="g"]')
    page.wait_for_selector(".map-hero img")
    require(page.locator(".map-hero img").get_attribute("src") != packed, "No single-channel preview")
    page.wait_for_selector('#lightFrame[aria-busy="false"]')
    shot(page, reports / "channel.png")
    page.keyboard.press("Escape")
    page.wait_for_selector('[data-open-map="orm"]')
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    start()
    require(page.locator("#matSlot").input_value() == main, "Inspector lost GPU pick")
    action("matFlash")
    page.wait_for_function("document.querySelector('.lighting-notice').textContent.includes('照亮')")
    require(page.locator("#lightApply").is_disabled(), "Locator created a draft")
    page.wait_for_selector("#matFlash:not(.on)")
    field("roughness").fill("0.24")
    page.wait_for_selector("#lightApply:not(:disabled)")
    field("metallic").fill("1.2")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Invalid material can apply")
    field("metallic").fill("0.17")
    pick(481, 211, "brass")
    pick(640, 137, "pearl")
    tab("glow")
    field("power").fill("3.5")
    pick(640, 360, main)
    tab("maps")
    choose("albedo", "wave.png")
    choose("normal", "flat.jpg")
    choose("orm", "pbr.jpeg")
    require(not page.locator('[data-open-map="occlusion"]').count(), "Override has not taken over AO")
    field("uvScale").nth(0).fill("1.8")
    field("uvScale").nth(1).fill("2.25")
    page.wait_for_selector("#lightApply:not(:disabled)")
    shot(page, reports / "maps.png")
    tab("illustration")
    field("shading").select_option("cel")
    field("shadeThreshold").fill("-0.12")
    field("inkWidth").fill("1.6")
    field("inkAlpha").fill("0.55")
    choose("shadeMap", "wave.png")
    page.wait_for_selector("#lightApply:not(:disabled)")
    shot(page, reports / "illustration.png")
    tab("motion")
    require(field("pin").is_checked(), "Embedded wind anchor was lost")
    field("scroll").nth(0).fill("0.2")
    field("sway").fill("0.65")
    action("matCopy")
    action("trialPlay")
    page.wait_for_function("Number(document.getElementById('trialTime').value)>.45")
    action("trialPlay")
    action("lightSplit")
    page.wait_for_selector("#lightFrame.paired")
    page.wait_for_selector("#lightApply:not(:disabled)")
    shot(page, reports / "wave.png")
    require(inspect(run)["runtime"] == before["runtime"], "Motion preview advanced the game")
    action("trialZero")
    page.wait_for_selector("#lightApply:not(:disabled)")
    page.evaluate("""()=>{
        window.readPixels=id=>{
          const c=document.getElementById(id);
          return c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        };
        window.testImage=readPixels('lightAfter');
        const original=readPixels('lightBefore');
        if(!testImage.some((v,i)=>Math.abs(v-original[i])>32))throw Error('Empty comparison');
    }""")
    draft = apply()
    fields = draft["document"]["values"]["entities"]["main"]["mesh"]["materials"]
    require(len(draft["changes"]) == 2 and draft["changes"][0]["path"].endswith("/silk~101~0A"), draft["changes"])
    require(fields[main]["pin"] and fields[main]["uvScale"] == [1.8, 2.25], fields[main])
    require(fields[main]["shading"] == "cel" and fields[main]["shadeThreshold"] == -0.12 and
            fields[main]["inkWidth"] == 1.6 and fields[main]["inkColor"][3] == 0.55 and
            fields[main]["shadeMap"] == "assets/silks/wave.png", fields[main])
    require(fields["pearl"]["emission"] == [3.5, 3.5, 3.5], fields["pearl"])
    same_image = page.evaluate("()=>readPixels('scenePixels').every((v,i)=>v===testImage[i])")
    require(same_image and source.read_bytes() == original, "Applied frame differs or trial wrote to source")
    save(page, run)
    require(read_object(source)["entities"][1]["mesh"]["materials"] == fields, "Saved slots differ")

    command(page, run, "select", {"id": "ground"})
    start()
    action("matPaste")
    copied = apply()["document"]["values"]["entities"]["ground"]["mesh"]["materials"]["*"]
    require(copied == fields[main], copied)
    command(page, run, "undo")
    command(page, run, "select", {"id": "main"})
    start()
    page.locator("#matSlot").select_option(main)
    action("matRemove")
    removed = apply()
    require(main not in removed["runtime"]["entities"]["main"]["mesh"]["materials"], "Failed to remove slot")
    command(page, run, "undo")
    command(page, run, "undo")
    save(page, run)
    require(source.read_bytes() == original, "Undo after saving lost original bytes")

    command(page, run, "select", {"ids": ["side", "right", "main"]})
    start()
    page.locator("#matSlot").select_option(main)
    field("roughness").fill("0.25")
    page.locator("#matBatch").check()
    page.wait_for_selector("#lightApply:not(:disabled)")
    shot(page, reports / "batch.png")
    batch = apply()
    require(len(batch["changes"]) == 3, batch["changes"])
    doc = batch["document"]["values"]["entities"]
    slots = {k: doc[k]["mesh"]["materials"][main] for k in ("main", "side", "right")}
    require(all(v["roughness"] == 0.25 for v in slots.values()), slots)
    require(slots["main"]["pin"] and slots["side"] == {"roughness": 0.25, "color": "#55bbdd"}, slots)
    require(slots["right"]["uvScale"] == [2, 2] and slots["right"]["color"] == "#ee7941", slots)
    command(page, run, "undo")
    require(not inspect(run)["dirty"], "Batch material changes did not share a single undo")

    command(page, run, "select", {"id": "main"})
    start()
    page.locator('[data-look="1"]').click()
    command(page, run, "view", {"grid": False})
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Stale material trial still writable")
    page.keyboard.press("Escape")
    page.wait_for_selector("#modal", state="hidden")
    page.locator('#viewbar [data-action="lighting"]').click()
    tab("air")
    page.locator('[data-light="windX"]').fill("-0.8")
    page.locator('[data-light="windZ"]').fill("1.2")
    page.locator('[data-light="cloudBands"]').fill("0.64")
    tab("grade")
    page.locator('[data-light="samples"]').select_option("4")
    env = apply()["runtime"]["environment"]
    require(env["samples"] == 4 and abs(env["wind"][0] + 0.8) < 1e-5, env["wind"])
    require(abs(env["cloudBands"] - 0.64) < 1e-5, env["cloudBands"])
    command(page, run, "undo")
    require(source.read_bytes() == original, "Preview modified source")


def broken_reference(page, run, out):
    """The startup script depends on a socket of 'main'. Deletion must stay recoverable."""
    before = inspect(run)
    command(page, run, "select", {"id": "main"})
    page.keyboard.press("Delete")
    page.wait_for_selector(".remove-list")
    page.locator('[data-action="confirmRemove"]').click()
    page.wait_for_selector("#mountWarning")
    page.wait_for_timeout(360)
    draft = run.state()
    require("main" in draft["previewError"] and draft["runtimeContent"] != draft["content"], draft["previewError"])
    reply = run.op("save", {"stamp": draft["stamp"], "content": draft["content"]}, code=1)
    require(reply["error"]["code"] == "preview_failed", reply)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#busy[hidden]", state="attached", timeout=45000)
    page.wait_for_selector("#mountWarning")
    shot(page, out / "recovered-error.png")
    page.locator('#mountWarning [data-action="undo"]').click()
    page.wait_for_selector("#mountWarning", state="hidden")
    current = inspect(run)
    require(not current["previewError"] and current["content"] == before["content"], "Cannot undo a rejected deletion")
    require("main" in current["runtime"]["entities"], "Socket owner disappeared after recovery")


def feedback(page, run, out):
    from interval import mark

    command(page, run, "view", {"mode": "game"})
    page.keyboard.press("F5")
    page.wait_for_selector("#studio.playing")
    page.wait_for_timeout(350)
    page.keyboard.press("F8")
    page.wait_for_selector("#note")
    if page.is_visible("#pixelTool"):
        import pixel_probe

        pixel_probe.review(page, run, out)
    mark(page, "point", [640, 360])
    page.wait_for_selector(".annotation")
    require("silk/01~A" in page.locator(".annotation").inner_text(), "Missing slot in F8")
    frozen = inspect(run)
    command(page, run, "seek", {"tick": 0})
    command(page, run, "seek", {"tick": frozen["ticks"]})
    same(frozen["runtime"], inspect(run)["runtime"], "F8 state changed after seeking")
    saved = command(page, run, "feedback.save", {"note": "验证材质取样。"})
    packet = read_object(Path(saved["result"]["file"]))
    hit = packet["interval"]["markers"][0]["hit"]
    require(hit["surface"]["material"] == "silk/01~A", "Saved feedback lost material")
    shot(page, out / "material-at-hit.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--target", choices=("web", "windows"), default="windows")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.reports.mkdir(parents=True)
    game = fixture(args.work)
    if args.target == "windows":
        import finishes

        finishes.fixture(game, BONE)
    build = build_player(game, args.work, args.target, jobs=args.jobs)
    home = args.work / "home"
    home.mkdir()
    with server(game.path, home, build_dir=build, use_build=True, target=args.target) as run, browser() as web:
        page, errors = page_for(web, run)
        try:
            camera_and_pick(page, run)
            materials(page, run, game, args.reports)
            if args.target == "windows":
                finishes.exercise(page, run, game, args.reports, build)
            broken_reference(page, run, args.reports)
            feedback(page, run, args.reports)
        except Exception:
            shot(page, args.reports / "failure.png")
            print(errors)
            raise
        require(not errors, errors)
        page.close()
    print("Studio material authoring passed")


if __name__ == "__main__":
    main()
