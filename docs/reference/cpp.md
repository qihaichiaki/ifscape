# C++ 游戏接口

平台移动、相对扫掠、动作输入、镜头、图集绘制、[二维布光](../tutorials/platformer.md#给已经画好的场景布光)和固定步事件见[二维角色与动画](../tutorials/platformer.md)。原生游戏可额外包含 [platform2d.hpp](../../engine/include/ifscape/platform2d.hpp)。

只用脚本也能实现完整玩法，详见 [Lua 接口](lua.md)。混合项目可以调用 `ctx.scripted()` 判断是否存在脚本实例。C++ 和脚本共享 `ctx.state`，每个脚本回调结束时可能整体替换 JSON。C++ 在下一次回调中需要重新取得子项引用。参考[潮汐花园](../../examples/tidal)。

实际签名、默认值与单位见 [ifscape.hpp](../../engine/include/ifscape/ifscape.hpp)。可运行的最小用法见 [星点收集](../../templates/2d/src/game.cpp) 与 [投影点灯](../../templates/3d/src/game.cpp)。项目结构、场景格式、可见字段见 [数据约定](contract.md)。

## 入口和时序

在游戏的 `src/` 中定义一次 `ifscape::createGame()`。下面是可以替换新项目 `src/game.cpp` 的最小交互逻辑。它允许通过按键或按钮累加次数，适合验证输入与断言链路。模板原有场景依然会自动绘制，原有玩法测试需随之替换。将本节的 JSON 存到这个新工程的 `tests/` 目录，用 `python ifscape.py test 工程目录` 核对空格是否只计一次。若要给计数器加上动画，接着做[钟摆教程](../tutorials/assets.md)。

```cpp
#include <ifscape/ifscape.hpp>

namespace ifscape {
class Counter final : public Game {
    Rect box(Context& c) const {
        return c.screen().anchor({.5f, 1}, {300, 64}, {0, -54});
    }
    void start(Context& c) override {
        c.state["count"] = 0;
    }
    void update(Context& c, float) override {
        if (c.input.pressed("SPACE") || c.clicked(box(c))) {
            int next = c.state.at("count").get<int>() + 1;
            c.state["count"] = next;
            c.post("counted", next);
        }
        if (c.input.pressed("R")) c.reset();
    }
    void draw(Context& c) override {
        const Rect button = box(c);
        c.ui.button(button, "点击或按空格  " + std::to_string(c.state.at("count").get<int>()),
                    24, button.contains(c.input.mouse), hex("#17616b"));
    }
};
std::unique_ptr<Game> createGame() { return std::make_unique<Counter>(); }
}
```

```json
{"steps":[{"op":"tap","key":"SPACE"},{"op":"assert","path":"/state/count","eq":1}]}
```

| 时机 | 约定 |
|---|---|
| `start(c)` | 配置和场景已读入，随机种子已设置。可创建实体、提交音乐、恢复存档。返回后校验层级并同步物理。首次射线查询放在 update |
| `update(c,dt)` | 每秒 60 步，每步先清空上一帧事件，再递增 `frame` 并设置 `time=frame/60`。读输入、写速度、处理玩法暂停 |
| 物理、动画、粒子 | 当 `!c.frozen` 时执行。同步刚体，推进物理，写回位置、速度与接触，推进精灵、模型时间和粒子 |
| `afterPhysics(c,dt)` | 此时读本步碰撞，更新任务、跟随相机和可观测数据。冻结时仍调用，接触可能来自上次物理更新 |
| 帧尾 | 消费输入边沿，处理延迟的切场、重置或重载。新会话从第 0 帧开始 |
| `draw(c)` | 按需提交 UI，可能重复调用，载入时也会调用以检查资源。保持幂等，不改玩法状态、不抽取随机数、不播声音。无窗口逻辑测试跳过它 |
| `stop(c)` | 成功换场和关闭时释放游戏自有对象。候选场景可能在启动时被放弃，外部资源应由对象析构负责 |

`c.frozen` 仅控制自动模拟，若希望计时也冻结，请在游戏中维护单独的计时字段。调试器的 `pause` 停止自动推进，`step` 和 `tap` 仍可执行。`c.quit()` 请求结束。`c.reset()` 重用本场缓存，`c.reload()` 重新读取资源，`c.scene("scenes/night.json")` 选择另一个场景。不要把游戏对象地址或实体引用带到新场景。

## 世界与物理

- `World::get(id)` 要求实体存在，`find(id)` 可返回空。`create(id, prefab)` 可按场景内平铺的预制体创建。`destroy(id)` 连同子树销毁，遍历时先收集要删的 ID。`id` 作为索引保持稳定。
- `position`、`rotation`、`scale` 都是局部三元组。角度以度计。`world.matrix(id)` 逐父级左乘得到世界矩阵。`world.validate()` 检查父子关系、摄像机、刚体和图集。`World::fromJson`、`world.toJson()` 可往返场景。序列化输出包含展开的实体，游戏对象成员和物理引擎内部缓存不随场景保存。
- 2D 的位置与速度以像素、像素每秒计。Box2D 使用 64 像素每米。3D 以米、米每秒计。刚体只放根节点，不能在同一实体同时使用两种物理。将用于造型的缩放、转身、飘浮放到子实体。碰撞体按 `size` 全尺寸，中心为根位置加 `offset`。
- 例如 `c.world.get("pilot").body2d->velocity = {180, 0};`。类型为 `static`、`kinematic` 或 `dynamic`。传送直接设置位置，必要时一并清零速度。`sensor` 检测重叠而不推开。用 `c.touching(a,b)` 或遍历 `c.contacts`。运行时创建、删除或调整的碰撞体在下一次未冻结的物理步同步。修改 `gravityScale`、世界重力或移动静态传感器会唤醒相应的 2D 动态体。物理根、尺寸、材料、有限值等约束同样适用于动态修改。`Entity::instance` 由世界在创建时分配，限当前世界内部使用，勿手动覆盖。销毁再建立同 ID 实体不会接续旧刚体的自旋。
- `c.raycast(origin, direction, distance, ignoreId)` 返回可空的最近 3D 命中，跳过触发器及指定实体。命中含 `id/point/normal/distance`。`c.project(p)` 的 XY 为屏幕设计坐标，Z 在 0 到 1 时位于深度范围内，仍需检查 XY。`screenToWorld`、`worldToScreen` 使用 2D 摄像机。

## 内容、输入和 UI

- `Sprite` 使用 `first+frame` 选图集单元，`fps>0` 且帧数大于 1 时自动播放。手动切换动画片段时同步调整 `first/frames/frame/time`。`Mesh::play("run",true,1.2f)` 在名称改变时重置时间。再次从头播放同名动作需设置 `time=0`。见 [素材指南](../tutorials/assets.md)。
- `held/pressed/released` 分别查询持续、按下、松开。`mouseHeld/mousePressed/mouseReleased` 默认左键。`input.mouse` 是设计位置，`delta` 是本步累计移动，`drag("RIGHT")` 只计右键按下期间，`wheel` 是滚动增量。用 `c.clicked(rect)` 判断左键按下，和绘制共用一个布局函数。也可调用 `c.input.mousePressedIn(rect,"RIGHT")`。命中按同一帧内每个真实按下点计算，移动、松开不会改写此前的点击。悬停和连续指向仍使用 `mouse`。
- `c.screen().inset(24,24)` 生成安全区域。`anchor({1,0},{96,44},{-8,8})` 把按钮放在右上，`column(i,n,gap)`、`row(i,n,gap)` 从 0 开始分栏或分行。`ui.rect/image/text/button/bar` 按提交顺序覆盖。文字坐标为行顶，颜色用直通 alpha，`hex("#ffca7d",.9f)`。`ui.image` 的 UV 为归一化的左、上、宽、高。窗口缩放时画面等比适配。
- `c.emit(p)` 复制一粒 `Particle`。设置 `in3D` 选择世界米制或 2D 世界像素。可写速度、加速度、旋转、寿命、末端颜色与大小。默认软圆纹理，同时最多 16,384 粒。
- `c.audio.music(file,volume,loop[,fadeSeconds])`、`stopMusic([fadeSeconds])`、`play(file,volume,pan[,playbackRate])`、`volume(master)` 和 `spatial(file,source,listener,volume,range)`。短音效倍率为 0.25～4，默认 1，同时改变音高和时长。换曲渐变使用 0～60 秒的线性增益，同步淡出旧曲并淡入新曲。省略或传零立即生效。旧的第三方音频实现可继续使用原速和瞬时切换。空间音效按距离线性衰减，X 差形成声像，适用于一次性反馈。浏览器等玩家按键或点击后启声。
- `bool c.playOnce(group,file,volume=1,pan=0,playbackRate=1)` 每个模拟步只将同组首个请求送入 `audio.play`。组名 1～256 字节，区分大小写。成功提交返回 true，重复返回 false。`update` 和 `afterPhysics` 共享分组。新步和新会话清空，普通 `play` 可自由叠加。两端使用[线性声道平衡](../tutorials/platformer.md#短音效的变化)。

## 可观测性和存储

`c.state` 放当前关卡、阶段、目标、计数等可断言字段。`c.config` 是本会话参数。`c.world.properties` 和实体的 `properties` 存放场景扩展。`c.post(type,data)` 写入当前帧的 `events`，需要跨帧保留的事件结果应另存。`log/warn` 记录诊断。`c.random(low,high)` 由种子驱动，跨平台比较时给每次调用明确的求值顺序。

用 `c.readJson("assets/rules.json")` 读取缓存的项目文件。`c.load("journey", fallback)` 与 `c.save("journey", value)` 以项目 ID 隔离 JSON 存档。键名限 1 至 128 个 ASCII 字母、数字、下划线和连字符。Windows 默认写关联引擎根目录或独立玩家目录中的 `userdata/saves/<id>/save-<key>.json`，详见[文件位置](../manual/locations.md)，Web 使用同源 `localStorage` 的 `ifscape:<id>:<key>`。存档失败可查 `warnings`，读取后仍需检查字段类型。自动回放、录制和 Windows 开发会话隔离存档。详见 [实时调试](../manual/live.md)。
