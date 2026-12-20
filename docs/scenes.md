# 切换场景与复现入场条件

需要保留角色和运行中的玩法，随距离加入或卸载周边场景时，参见[分区场景](partition.md)。

切换场景时，若境重新创建世界、玩法、物理、输入和声音。用 `c.scene(path, data)` 把下一幕需要的少量数据一起送过去，目标场景在 `start` 就可以读取。省略数据时传入空对象。用 `c.save` 和 `c.load` 处理退出游戏后仍要保留的存档。

下面用两个场景共用的 Lua 脚本演示。两个场景都要有 `keeper`。从中庭进入高塔时保留已点亮的三盏灯，按 R 可以重试当前场景。

```lua
return {
  start=function(c)
    local entry = c.arrival()
    c.state.lamps = entry.lamps or 0
    if entry.gate == "west" then
      c.set("keeper", {position={-3,0,2}})
    end
  end,
  update=function(c)
    if c.pressed("E") and c.state.lamps == 3 then
      c.scene("scenes/tower.json", {gate="west", lamps=c.state.lamps})
    elseif c.pressed("R") then
      c.reset()
    end
  end
}
```

C++ 用同名的 `Context::scene` 和 `Context::arrival`。

```cpp
// 离开中庭
c.scene("scenes/tower.json", {{"gate","west"}, {"lamps",3}});
// 塔楼的 start 里
const auto& entry = c.arrival();
if (entry.value("gate","") == "west") c.world.get("keeper").position = {-3,0,2};
```

- 请求在当前模拟步的 `afterPhysics` 之后生效。同一步内多次请求，以最后一次指定的目标和数据为准。目标场景的 `frame`、`time`、`worldTime` 重新计数。
- `arrival` 必须是 JSON 对象。根节点处深度是 0，最大深度 32，含容器在内最多 16384 个值。用相对资源路径、实体名和普通数值传参。所有数值必须有限。不要传递实体地址、连接或私密内容，诊断与回放可能包含这些数据。
- 入场数据独立于两个房间的 `state`。Lua 每次读取返回副本，C++ 返回当前场景持有的只读引用。重试、刷新和数据重载都保留最初的入场数据。显式 `scene(path)` 会清除它，即使目标还是当前场景。
- 每个房间都应能处理缺省值。直接在 Studio 中打开该场景时，前一个房间的玩法尚未运行。需要评估一段依赖玩家此前决策的流程时，从更早的场景开始回放。

## 直接重放高塔

在工程的 `tests/west.json` 保存一次确定的入场。

```json
{
  "scene": "scenes/tower.json",
  "arrival": {"gate": "west", "lamps": 3},
  "steps": [
    {"op":"assert","path":"/state/lamps","eqPath":"/arrival/lamps"},
    {"op":"advance","frames":48},
    {"op":"reset"},
    {"op":"assert","path":"/arrival/gate","eq":"west"}
  ]
}
```

```powershell
python ifscape.py inspect ../MyGame --script west.json --json
python ifscape.py study ../MyGame --script west.json --at 0,23,48 --select /arrival/gate
```

每条 `assert` 只用一个比较条件。`eq` 比较固定值，`eqPath` 按 JSON Pointer 读取同一帧的另一处值。上例检查高塔是否接收了上个场景传来的灯数。两处都存在并且值相等才通过，两个显式 `null` 也相等。报告的 `found` 和 `expectedFound` 分别表示两侧路径是否存在，失败且右侧存在时还会给出 `expectedValue`。

回放中的 `{"op":"scene","path":"scenes/tower.json","arrival":{"gate":"west"}}` 可直接换场。非空的入场数据出现在检查结果的 `/arrival` 下。[画面研读](study.md)保留这些数据，并在 A/B 对照时核验起点一致。记录过程中由玩法触发的转场会按原来的输入重新计算。
