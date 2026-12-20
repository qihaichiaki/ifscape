# 追踪关节、落脚与动画切换

在第三人称运动工程运行下面的命令。工作包使用 `.\Ifscape.Cli.exe`，源码使用 `python -B ifscape.py`。

```powershell
.\Ifscape.Cli.exe inspect $game --script course.json --pose actor --report gait.json
.\Ifscape.Cli.exe inspect $game --script layers.json --pose actor --joint ball_l --joint calf_l --report jumps.json
```

第一条命令可回答脚步标记发出时鞋底离地多远。第二条命令只跟踪左脚尖和左膝，可定位起跳与落地的突变。追加 `--json` 方便脚本消费。可换成自己的回放，或用 `--frames 120` 采集当前场景两秒。没有固定步时返回 `noSamples`。开发工作包无需 Studio、图形窗口或额外 Python 环境。正式玩家程序不含采样器。

## 先读摘要，再回看原始帧

`pose` 的版本为 `ifscape.pose/1`。终端默认显示首 8 条切换、首 4 条标记和各类峰值。完整列表、每个节点的统计和 `trace.rows[].pose` 都保存在命令返回的报告路径。用 `--trace-all` 或同时指定 `--trace /state/speed` 可直接输出逐步数据。对已打开的开发玩家，`live` 执行同样的步骤和参数，直接返回完整数据。暂停时要用 `step`。

| 问题 | 读哪些字段 |
| --- | --- |
| 采样完整吗 | `coverage`、`observed`、`missing` 和 `truncated`。未找到实体、实体没有 glTF 模型分别计数，指定关节不存在或重名则报错。 |
| 事件响在落脚时吗 | `markerCount` 是观测到的动画标记总数，`markerContacts` 是能配到同名探点组并估算间隙的个数，`markerNear` 是其中间隙不超过 0.035 米的个数。逐项查看 `markers[].name/tag/gap/point`，再配合 `--track-audio` 核对实际声音。 |
| 踩到了什么 | 查看 `markers[].contact`。有接触时，`point` 是本步末的世界落点，`localPoint` 可随 `id` 指向的支撑物移动。`normal`、`probe`、`gap` 分别给出世界法线、最近探点和垂直间隙。三角网格可查 `material` 和 `triangle`，分层地表还给出主层 `surface` 和权重 `layers`。 |
| 哪个点悬空、穿地或滑动 | `contacts[组名].lowest.gap` 记录有符号最小垂直间距，负值表示低于表面。`slide` 汇总相邻两步都贴近同一支撑面的同一探点，其地面投影在支撑物坐标中移动的米数。按两步中较大的离地间距选择最低探点，避免把脚跟到脚尖的切换记成滑动。 |
| 滑动集中在鞋跟还是前掌 | `contacts[组名].slide.byPoint` 按每一对采样选中的探点拆分 `count`、`total`、`mean`、`p95`、`peak`，距离单位为米。用 `total` 看累计滑动，用 `mean` 看每个承重采样间隔的平均值，`peak.tick` 可定位最严重的一次。`peak.gap` 为区间两端较大的离地间隙。每个区间只计入一个点，未被选中的点省略。测量包含离地不超过 35 毫米的摆动脚，需结合间隙和动作相位判断是否承重。 |
| 关节在哪一帧突变 | `peakTravel` 是最大单次位移。三个连续采样位置的位移向量之差的长度为 `change`，`peakChange` 给出最大值、节点与末步。每个关节都有 `count/p95/peak`。所有距离单位为米，已去除角色根平移和转向。 |
| 与过渡有关吗 | `transitions` 列出实际进入的规则、打断、时长、混合方式及该段过渡的 `peakChange`。[动作匹配](motion_matching3d.md)的 `duration` 记录淡入秒数，直接进入时为 0。片段总长在 `matching.duration` 中单独读取。逐步数据含片段、时间、混合轨、上身层、图状态、相位和权重。图暂停时 `evaluated=false`，不会重复登记上一步的事件。 |

用 `tick` 在相同回放里定位。场景重载会重置 `frame`，同时增加 `generation`。例如报告提示第 129 步时，可只看附近几步并补三张实机图。

```powershell
.\Ifscape.Cli.exe inspect $game --script course.json --pose actor --trace-start 125 --trace-end 132 --trace-all --render --capture-at 127,129,131 --out captures
```

保持固定采样间隔再比较两次结果。采集带姿态时始终保留相同行。默认最多 2048 行，经 `--trace-limit` 最多 8192 行，行数据上限 4 MiB。截断后查看 `trace.firstOmitted`。换代、模型切换、采样中断都不跨段计算。用 `--trace-every` 降采样会遗漏事件，且间隔大于一步时无法估算事件间隙。

`markers[].gap` 表示标记发生时刻的插值估算，`markers[].contact.gap` 来自本步末的已解姿势。即使没有上一步，也能记录当前接触。采样器复用探点的诊断射线，只在标记与探点组同名时，按[默认落点条件](footing3d.md#在脚步事件发生时查询落点)选择最近表面。没有符合条件的探点时省略 `contact`。回放射线始于探点上方 0.25 米，`contact.distance` 从该处量起。低矮遮挡、不同碰撞掩码或自定义坡度和间距会使结果与游戏调用不同。

## 其他骨架和自定义接触点

[角色预制件](actor.md) 默认根据 `properties.locomotion` 选取髋、膝、踝、脚尖、骨盆和受击节点，用角色自身的脚跟、前掌、脚尖偏移检查两只脚。普通 glTF 可用 `--joint` 指定名称或 `"#节点序号"`。若仅需片段和过渡，可以不选关节。

左右手腕同名时，可写 `--joint "#12" --joint "#27"`。编号取自当前文件的 glTF `nodes` 数组，从 0 开始。探点、`c.socket` 和姿势约束也按这套规则定位，只能选默认场景中的节点。重新导出模型后需核对序号。使用单独制作的远景骨架时，优先采用各版本共有的唯一名称。

也可直接把探点写进回放。以下例子保留角色左脚的一点和自选关节。每个 `offset` 是该 glTF 节点局部坐标。组名与动画标记的 `tag` 一致时，采用标记的步内 `fraction` 插值前后两帧同地面的间距，保留标记相位 `eventPhase` 和最终图相位 `phase`。

```json
{
  "trace": {
    "pose": {
      "entity": "actor",
      "joints": ["calf_l", "foot_l"],
      "mask": 1,
      "probes": {"ball_l": {"tip": {"node":"ball_l", "offset":[0,0.064,-0.015]}}}
    }
  },
  "steps": [{"op":"advance","frames":60}]
}
```

`joints` 最多 32 个不同的节点，`probes` 合计最多 16 点。指定时覆盖各自的自动选择，空数组或空字典可分别关闭。命令行 `--pose` 替换文件内完整的姿态配置。每点从上方 0.25 米向下探测 0.75 米，排除自身并筛选朝上的碰撞面。默认沿用 `config.motion.mask`，没有时检查所有层。无命中时只保留 `world`。可逆变换才有可用的 `anchor` 或关节 `local` 坐标。

贴近地面也可能处在摆动、制动或足尖离地阶段。仅靠几个探点无法推断支撑力、完整鞋底穿插或声卡播放延迟。膝盖快速抬升、转身和击打也会出现较大的 `change`。这些值用来找值得复查的帧，需结合控制器和画面判断。
