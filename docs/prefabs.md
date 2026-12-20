# 可复用的场景预制件

一个预制件可以同时描述模型、碰撞根、子灯、声源和附着物。Studio、静态校验与运行时读取同一组声明。给孩子命名，脚本按路径查找。增删其他孩子时路径保持不变。

## 做一组码头灯

将下面的文件保存在工程的 `assets/kits/beacon.prefab.json`。

```json
{
  "mesh": { "model": "@cube" },
  "body3d": { "type": "static", "size": [1, 1, 1] },
  "children": {
    "lamp": {
      "position": [0, 1.1, 0],
      "light": { "color": "#ffbe67", "range": 5, "intensity": 12 },
      "children": {
        "shade": { "position": [0, 0.35, 0], "scale": [0.7, 0.1, 0.7], "mesh": { "model": "@cube" } }
      }
    }
  }
}
```

可以在多个场景引用同一文件。将下列内容保存在 `scenes/pier.json`。脚本仍由工程的 `game.json` 指定。

```json
{
  "name": "pier",
  "camera3d": { "eye": [0, 3, 7], "target": [0, 0.6, 0] },
  "prefabs": {
    "beacon": { "source": "assets/kits/beacon.prefab.json" },
    "cool": {
      "source": "assets/kits/beacon.prefab.json",
      "children": { "lamp": { "light": { "color": "#529aff" } } }
    }
  },
  "entities": [
    { "id": "west", "prefab": "beacon", "position": [-2, 0, 0] },
    { "id": "east", "prefab": "cool", "position": [2, 0, 0],
      "children": { "lamp": { "light": { "range": 7 }, "children": { "shade": null } } } }
  ]
}
```

`east/lamp` 的颜色来自场景里的 `cool`，范围来自东侧实例，强度来自公共文件。西侧保留 `west/lamp/shade`。东侧罩子被移除。可让普通实体通过 `parent` 挂到某盏灯下，删除根时所有后代都会销毁。渲染与碰撞沿用普通实体语义，子级的可见性字段独立，物理刚体只能设置在没有父级的根上。

## 查询、提取与定位

```powershell
$p = '..\MyGame'
python ifscape.py asset prefab $p --scene scenes/pier.json --json
python ifscape.py asset prefab $p --scene scenes/pier.json --entity east/lamp --json
python ifscape.py asset prefab $p --scene scenes/pier.json --name cool --json
python ifscape.py asset prefab $p --scene scenes/pier.json --entity west --out assets/kits/wharf.prefab.json --json
python ifscape.py validate $p --json
```

- 默认只列出当前场景的预制件、实例数、节点数与引用文件。省略 `--scene` 使用游戏入口场景。`--entity` 返回生效字段、从基础文件到实例的 `origins`、新旧 ID 映射以及可直接保存的 `template`。`--name` 查看指定预制件。
- `--out` 仅创建新的工程内文件，保持原场景和素材不变。输出包含已经合并的字段与全部后代，原始嵌套来源由这份新快照替代。根的 ID 和父级由新实例指定。默认去掉根的局部位置、旋转，`--keep-placement` 可保留。根缩放、局部动画和材质字段会保留。
- 普通实体作为子级时使用原 ID 最后一段。相同父级下出现同名会中止。用 `idMap` 核对新 ID，自行调整玩法中的字符串引用。提取时不执行游戏脚本。运行中才生成的实体要在游戏代码里查找。
- [画面研读](study.md) 的 `--entity west/lamp/shade` 会在构建与源码吻合时提供同样的来源链。来源是声明位置，脚本可在运行中继续修改。路径中的 `#` 后面是 JSON Pointer。用 [asset audit](asset-audit.md) 追踪模型、贴图或声音被哪些文件引用。

## 运行时

```lua
local copy = c.create("dock.7", "beacon", {
    position = {0, 0, 4}, children = { lamp = { light = { intensity = 18 } } }
})
local point = c.worldPoint("dock.7/lamp", {0, 0, 0})
c.light3D("dock.7/lamp", {intensity=6})
c.destroy("dock.7")
```

```cpp
auto& root = world.create("dock.7", "beacon", {{"position", {0,0,4}}});
auto p = world.worldPoint(root.id + "/lamp", {0,0,0});
world.destroy(root.id);
```

加载场景时解析源文件。后续生成使用内存中的配方，重名、无效组件或未知子级会撤销本次插入。重名回滚不破坏原有实体。手工调用 `World::fromJson` 读取外部文件时，第二个参数传入按工程相对路径读取 JSON 对象的函数。通过 `World::toJson()` 得到的世界已包含展开的配方和普通实体，可再次加载。模型等二进制资源仍需随工程提供。

## 声明约定

- `source` 限工程内 `assets/*.prefab.json`，所有路径自工程根起算。文件可引用另一份文件，也可以在 `children` 中组合多个文件。连同文件引用最多 32 层，每个配方解析最多 4096 个节点，循环会报错。
- 覆盖按字段合并，数组整体替换，JSON 的 `null` 移除指定字段。配方中给子节点指定新 `source` 会先用新来源整体替换该节点，再应用同层覆盖。在实例里只能改已有子节点，可用 `null` 移除。这样拼写错误不会悄悄多出实体。
- 子级的 `id`、`parent` 自动生成，子名不能含斜杠、反斜杠或空字符，也不能是空串、`.` 或 `..`。需要多块静态碰撞时可在根使用[三角网格碰撞](mesh3d.md)。独立运动刚体仍需各自位于世界根。
- 复测可用 `python -B -m tests cli.prefabs prefabs core`，覆盖中文文件、来源追踪、覆盖冲突、批量创建与销毁、跨平台回放和资源释放。
