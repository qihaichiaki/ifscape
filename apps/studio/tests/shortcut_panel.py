"""Edit keyboard and mouse shortcuts in a real 3D workbench, then reopen it."""
from pathlib import Path
import argparse
import tempfile

from browser import browser, cli, page_for, require, scratch_dir, server, shot, write_json
from editing import drag, inspect, point, press
from navigation import flight, moving, still, SAMPLE
from toolchain.projects.project import Project, VERSION


def panel(page):
    page.locator('[data-action="settings"]').click()
    page.locator('#modal [data-action="shortcuts"]').click()
    page.wait_for_selector('#shortcutSearch')


def apply(page):
    page.locator('#shortcutApply').click()
    page.wait_for_selector('#modal', state='hidden')


def remap(page, running, out):
    def change(action, binding):
        page.locator(f'[data-bind="{action}"]').click()
        page.keyboard.press(binding)

    initial = inspect(running)
    require(initial['dimension'] == '3d', 'Use a 3D project')
    for width, height in ((760, 580), (1280, 720), (1600, 900)):
        page.set_viewport_size(dict(width=width, height=height))
        page.wait_for_function("""() => {
            const el = document.querySelector('#viewbar [data-action="fly"]');
            const box = el.getBoundingClientRect();
            return box.width > 0 && el.contains(document.elementFromPoint(
                box.left+box.width/2, box.top+box.height/2));
        }""")
    # The browser may already handle this gesture. No camera command needs it.
    a = point(page, 550, 344)
    drag(page, a, (a[0]+56, a[1]-31), 'right')
    require(inspect(running)['editorCamera'] == initial['editorCamera'], 'Right drag moved camera')
    press(page, 'fly')
    flight(page, True)
    press(page, 'fly')
    flight(page, False)
    panel(page)
    shot(page, out/'settings.png')
    page.set_viewport_size(dict(width=760, height=580))
    require(page.locator('#shortcutApply').is_visible(), 'Missing apply button')
    page.locator('#shortcutSearch').fill('飞行')
    require(page.locator('[data-bind="fly"]').is_visible(), 'Missing filtered command')
    page.locator('#shortcutSearch').fill('')
    page.set_viewport_size(dict(width=1600, height=900))
    change('fly', 'Escape')
    require(page.locator('[data-bind="fly"]').inner_text() == 'V', 'Escape changed binding')
    change('fly', 'w')
    require(page.locator('#shortcutApply').is_disabled() and page.locator('.shortcut-row.invalid').count() >= 2,
            'Conflict did not stop save')
    change('fly', 'b')
    change('fly.forward', 'i')
    change('tool:move', '1')
    page.locator('#shortcutSearch').fill('转动视角')
    target = page.locator('[data-bind="look"]')
    target.click()
    target.click(button='middle')
    require(target.inner_text() == '中键', 'Middle drag not recorded')
    page.locator('#shortcutSearch').fill('')
    shot(page, out/'custom.png')
    apply(page)
    saved = inspect(running)
    expected = {'fly':'KeyB', 'fly.forward':'KeyI', 'tool:move':'Digit1', 'look':'Mouse1'}
    require(saved['shortcuts']['bindings'] == expected, saved['shortcuts'])
    require(not saved['dirty'] and initial['stamp'] == saved['stamp'], 'Shortcut edits changed project')
    return expected


def reopen(page, running, expected, out):
    require(inspect(running)['shortcuts']['bindings'] == expected, 'Lost personal settings')
    require('B' in page.locator('[data-action="fly"]').inner_text(), 'Stale fly hint')
    page.locator('#scene').focus()
    page.keyboard.press('v')
    flight(page, False)
    page.keyboard.press('b')
    flight(page, True)
    page.keyboard.down('w')
    still(page)
    page.keyboard.up('w')
    prev = page.evaluate(SAMPLE)
    page.keyboard.down('i')
    moving(page, prev)
    page.keyboard.up('i')
    x, y = point(page, 500, 380)
    before = page.evaluate(SAMPLE)
    drag(page, (x, y), (x+60, y-18), 'middle')
    require(before != page.evaluate(SAMPLE), 'Remapped look inactive')
    shot(page, out/'reopened.png')
    page.keyboard.press('b')
    flight(page, False)
    page.keyboard.press('e')
    page.wait_for_selector('[data-action="tool:rotate"].on')
    page.keyboard.press('1')
    page.wait_for_selector('[data-action="tool:move"].on')
    panel(page)
    page.locator('#shortcutLegacy').click()
    apply(page)
    before = page.evaluate(SAMPLE)
    drag(page, (x, y), (x+48, y+35), 'right')
    require(before != page.evaluate(SAMPLE), 'Optional legacy mouse scheme did not work')
    panel(page)
    page.locator('#shortcutDefaults').click()
    apply(page)
    state = inspect(running)
    require(not state['shortcuts']['bindings'] and not state['dirty'], 'Reset changed content')
    page.keyboard.press('v')
    flight(page, True)
    page.keyboard.press('Escape')
    flight(page, False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--build-dir', type=Path)
    parser.add_argument('--jobs', type=int)
    parser.add_argument('--reports', type=Path, required=True)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    game = Project.load(str(args.project))
    target = args.build_dir or game.build_dir('web', None, True)
    with browser() as web, tempfile.TemporaryDirectory(prefix='shortcut-panel-', dir=scratch_dir()) as root:
        for retry in [False, True]:
            with server(game.path, Path(root), build_dir=target, use_build=args.reuse or retry,
                        jobs=args.jobs) as running:
                page, errors = page_for(web, running)
                if not retry:
                    cli("paths", "set", "games", Path(root) / "games", env=running.env)
                    stamp = running.info['stamp']
                    bindings = remap(page, running, args.reports)
                else:
                    require(running.info["stamp"] == stamp, "Different project after restart")
                    reopen(page, running, bindings, args.reports)
                require(not errors, errors)
                page.close()
        write_json(args.reports/'bindings.json', dict(ok=True, browser=web.version, reopened=bindings,
                   version=VERSION, project=game.id, stamp=stamp,
                   rightDragIgnored=True, legacyOptIn=True, restored=True, conflicts=True))
        print('Binding capture, conflict, persistence, navigation, legacy and reset passed')
