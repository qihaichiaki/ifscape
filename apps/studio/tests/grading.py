"""Grade the paused harbor and compare actual player pixels on both hosts."""

from browser import require, shot, write_json
from editing import command, inspect, point
from apps.studio.tests.test_grading import WARM, ROTATE

COMPARE = """amount=>{
  const get=id=>{
    const c=document.querySelector(id);
    return c.getContext('2d').getImageData(0,0,c.width,c.height).data;
  };
  const before=get('#lightBefore'),after=get('#lightAfter');
  let peak=0,changed=0;
  for(let i=0;i<before.length;i+=4){
    if(after[i]!==before[i]||after[i+1]!==before[i+1]||after[i+2]!==before[i+2])changed++;
    for(let j=0;j<3;j++){
      const expected=before[i+j]*(1-amount)+before[i+(j+2)%3]*amount;
      peak=Math.max(peak,Math.abs(after[i+j]-expected));
    }
  }
  return {peak,changed,pixels:before.length/4};
}"""


def exercise(page, run, game, reports):
    initial = inspect(run)
    original = (game.path / WARM).read_bytes()
    rows = run.op("lighting", {"only": "looks", "query": "srgb"})
    require(rows["total"] == 2, rows)
    keys = [
        {"at": 0, "environment": {"look": WARM, "filmic": True, "contrast": 0.5, "lookStrength": 0}},
        {"at": 1, "environment": {"look": ROTATE, "filmic": False, "contrast": 1.5, "lookStrength": 1}},
    ]
    sample = run.op("sequence.sample", {"keys": keys, "at": 0.5})["result"]["environment"]
    require(sample["look"] == WARM and sample["filmic"], "Incorrect discrete grading keys")
    require(sample["lookStrength"] == 0.5 and sample["contrast"] == 1, "Incorrect numeric grading interpolation")

    def field(name):
        return page.locator(f'[data-light="{name}"]')

    def ready():
        page.wait_for_selector('#lightFrame[aria-busy="false"]')
        require(not page.locator(".lighting-notice.error").count(), page.locator(".lighting-notice").inner_text())

    page.locator('[data-action="filter:look"]').click()
    page.locator(f'[data-action="asset:{WARM}"]').click()
    ready()
    require(field("look").input_value() == WARM and "9³" in page.locator("#lookDetail").inner_text(), "Wrong LUT")
    require(page.locator("#lightSplit").get_attribute("aria-pressed") == "true", "No before/after")
    page.locator('[data-grade="1"]').click()
    field("exposure").fill("0.4")
    field("lookStrength").fill("0.8")
    ready()
    page.locator("#gradePick").click()
    page.mouse.click(*point(page, 493, 374, "#lightFrame"))
    page.wait_for_selector("#gradePin")
    before = page.locator("#gradeBefore").inner_text()
    require(before != page.locator("#gradeAfter").inner_text(), "Preset or table did not change colors")
    shot(page, reports / "grading.png")
    page.locator("#gradeOnly").check()
    field("look").select_option(ROTATE)
    field("fxaa").uncheck()
    field("lookStrength").fill("1")
    ready()
    source = page.locator("#gradeBefore").inner_text()
    trial = page.locator("#gradeAfter").inner_text()
    rotated = "#" + source[5:] + source[1:5]
    require(
        source != before and all(abs(int(rotated[i : i + 2], 16) - int(trial[i : i + 2], 16)) <= 1 for i in (1, 3, 5)),
        "Wrong pinned pixel",
    )
    results = {}
    for amount in (1, 0.5, 0):
        field("lookStrength").fill(str(amount))
        ready()
        sample = page.evaluate(COMPARE, amount)
        results[str(amount)] = sample
        require(sample["peak"] <= (1 if amount else 0), sample)
        require(sample["changed"] > sample["pixels"] // 3 if amount else not sample["changed"], sample)
        if not amount:
            page.locator(".lighting-fields").evaluate("e=>e.scrollTop=0")
            shot(page, reports / "bypass.png")
    write_json(reports / "grading.json", results)

    field("contrast").fill("2.1")
    page.wait_for_selector(".lighting-notice.error")
    require(page.locator("#lightApply").is_disabled(), "Invalid contrast accepted")
    field("contrast").fill("1.25")
    field("lookStrength").fill("1")
    ready()
    changed = page.locator("#gradeBefore").inner_text()
    require(changed != source and page.evaluate(COMPARE, 1)["peak"] <= 1, "Stale comparison reference")
    page.locator(".lighting-fields").evaluate("e=>e.scrollTop=0")
    shot(page, reports / "table.png")

    page.locator("#gradeOnly").uncheck()
    ready()
    require(page.locator("#gradeBefore").inner_text() == before, "Original pixels did not return")
    field("look").select_option("")
    ready()
    require(page.locator("#gradeOnly").is_disabled(), "Empty lookup still active")
    field("look").select_option(WARM)
    field("lookStrength").fill("0.8")
    ready()
    require(inspect(run)["content"] == initial["content"], "Preview changed scene data")
    page.locator("#lightApply").click()
    page.wait_for_selector("#modal", state="hidden")
    state = inspect(run)
    env = state["runtime"]["environment"]
    require(env["filmic"] and env["look"] == WARM and abs(env["lookStrength"] - 0.8) < 1e-6, "Lost scene grade")
    current = run.op("lighting")["runtime"]["color"]
    require(current["edge"] == 9 and current["space"] == "srgb", current)
    require(all(v["path"].startswith("/environment/") for v in state["changes"]), "Accidental lens or entity edit")
    command(page, run, "undo")
    require(inspect(run)["content"] == initial["content"], "Grading was not one edit")
    require((game.path / WARM).read_bytes() == original, "LUT changed on disk")
    page.locator('[data-action="filter:all"]').click()
