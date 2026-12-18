# 用 Lua 写玩法

新项目可以直接用 `lua` 模板。已有 C++ 项目在 `game.json` 中加 `"script": "assets/scripts/main.lua"`，按需分配工作。两种方式都保留原来的场景、固定步、资源、输入与回放。Windows 和桌面 Web 都由引擎内的同一版 Lua 解释源码，无需另装 Lua。

- [节拍接力](../../templates/lua)展示最短的可测分支。
- [平台动作](../../templates/platformer/README.md)从 `--template platformer` 开始，自带横向卷轴、起跳和冲刺，以及四条按键回放。
- [云笺驿站](../../examples/skyway)用 Lua 完成二维移动、投递、风环和界面。
- [潮汐花园](../../examples/tidal)由 C++ 负责三维交互与表现，由 Lua 计算潮汐规则和关卡状态。
- [完整接口与配额](../reference/lua.md)列出了可调用的函数、数据类型、输入和屏幕坐标约定。

## 修改一条规则

在仓库根目录按[测试准备](../getting-started/source.md#scratch)设置 `$job` 和 `$reports`。以下示例使用新的临时项目，原模板不变。

```powershell
$g = Join-Path $job 'relay'
$b = Join-Path $job 'build/relay/windows'
$w = Join-Path $job 'build/relay/web'
python ifscape.py new $g --template lua --id relay --title "节拍接力"
python ifscape.py validate $g --json
python ifscape.py test $g --build-dir $b --report "$reports/relay/windows/test.json" --json
python ifscape.py test $g -p web --build-dir $w --report "$reports/relay/web/test.json" --json
python ifscape.py live $g --start --paused --build-dir $b --select /script --json
$trial = '{"steps":[{"op":"key","key":"RIGHT","down":true},{"op":"key","key":"SPACE","down":true},{"op":"step","frames":48}]}'
$trial | python ifscape.py live $g --build-dir $b --script - --select /frame --select /state/score --json
```

第 47 步还没过门，第 48 步应为 2 分。将项目下 `assets/scripts/rules.lua` 的 `then return 2` 改为 `then return 3`，保存后在同一 PowerShell 里执行下面的命令。

```powershell
'{"steps":[{"op":"reloadData"}]}' | python ifscape.py live $g --build-dir $b --script - --select /script/files --select /generation --json
$trial | python ifscape.py live $g --build-dir $b --script - --select /frame --select /state/score --json
python ifscape.py live $g --build-dir $b --close --json
```

现在第 48 步为 3 分。Windows 的开发挂载直接读取工程文件。在普通运行窗口中也可按 F5 完整重载。F5 作为一条游戏输入在当前步末处理，控制命令 `reloadData` 不额外推进一步。

## 在原浏览器页面试改

用 `python ifscape.py run $g -p web --build-dir $w` 启动本地服务器。要反复测试，保留同一页面，在另一个终端使用相同的绝对路径运行 `python ifscape.py build $g -p web --build-dir $w --json`。只改脚本时更新 `game.data`，`work.targets.links` 应为空。页面控制台执行 `await ifscape.refresh()`。也能直接在内存里试改已有文件。

```js
const path = 'assets/scripts/rules.lua'
const old = Module.FS.readFile('/data/'+path, {encoding:'utf8'})
ifscape.control({op:'pause',value:true})
ifscape.patch(path, old.replace(/then return [23]/,'then return 4'), 'reloadData')
ifscape.control({steps:[
  {op:'key',key:'RIGHT',down:true}, {op:'key',key:'SPACE',down:true}, {op:'step',frames:48}
]}).final.state
```

`patch` 和 `patchFiles` 不保存源码。浏览器刷新会从已构建的包启动，丢弃会话、暂停、内存试改与未下载的录制。新增模块、新增字形在更新数据包后通过 `refresh()` 生效。不要把 Web 页面上的 F5 当作跨平台控制命令。

## 生命周期与回退

同一回调先执行 C++ 再执行 Lua。没有游戏 C++ 时，构建工具链接通用宿主。纯 C++ 继续实现 `createGame`，可通过 `ctx.scripted()` 查询是否挂载脚本。每个回调从当前 `state` 和 `config` 读取值。模拟回调结束后将合法的 JSON 状态写回。不要跨步保存 `ctx` 或实体快照。通过 `ctx.set` 提交变更。绘制代码独立初始化模块并使用只读状态，可能多次执行或被跳过。

| 操作 | 生效范围 |
| --- | --- |
| `set /config/stride` | 模板在下一次移动时读取。脚本只读配置，控制命令可以修改 |
| `set /config/target` | 模板已在 start 复制到 `state.target`。本局可直接改 `/state/target`。永久修改请编辑 game.json 再重载 |
| `reset` | 按当前种子和已接收的文档缓存重开当前场景。重建脚本与状态，临时 set 不保留 |
| `reloadData` | 当前场景、种子、暂停和录制延续。重读配置、场景、脚本及依赖，成功后场景帧归零并增加 generation。媒体变化会触发更完整的准备 |
| `reload` | 重新准备全部媒体与逻辑，生命周期同上。用户存档的作用域见[实时调试](../manual/live.md) |

在 `/script/files` 查看实际依赖的 SHA-256，在 `/state` 观察业务状态。按约定把对象相关的业务值放在 `state.entities[id]`，以便拾取时展示。不要把重要进度只存在私有闭包里。

候选文件语法错误、缺模块、循环引用、初始化异常、启动绘制或资源预检失败时，错误信息包含文件和行号或失败位置。旧会话仍可操作。修正文件后再重载。Windows 开发挂载中的错误源码仍留在磁盘，Web 的候选被拒绝时文件也回退。

已接收的会话在后续更新或绘制抛错时，玩家暂停推进，保留 `/script/fault` 和错误日志。修正后可以重新加载并恢复运行。若某次 Web 控制返回 `ok: false` 且 `reload.accepted: true`，说明提交已完成，错误发生在后续呈现阶段。此时内存中的文件仍对应新脚本。已执行的游戏操作无法逐步撤销。配额用于开发诊断，项目需可信。

## 复测

```powershell
python -B tests/integration/scripting.py --work "$job/pulse" --reports "$reports/alpha" --jobs 8 --runs 5 --cycles 50 --frames 3000
```

该测试生成全脚本模板与同一逻辑的 C++ 对照，比较固定步、同键同种子、错误恢复、原进程中的生效帧、画面与依赖。分档项目各有 10、100、1,000 个平铺模块，先加载全部依赖，随后每次只改最后一个返回值。资源测试使用临时副本。先前生成的同一批玩家可用 `--no-build` 复查。

```powershell
foreach ($game in 'skyway','tidal') {
  foreach ($platform in 'windows','web') {
    python ifscape.py test $game -p $platform --build-dir "$job/build/$game/$platform" --report "$reports/$game/$platform/test.json" --json
    if ($LASTEXITCODE) { throw "Test failed for $game $platform" }
  }
}
python -B tests/integration/script_examples.py --build "$job/build" --reports "$reports/alpha/examples" --runs 3
python -B tests/performance/experiments.py --build "$job/build" --reports "$reports/experiments" --runs 3
```

第一项检查两份示例的规则修改，第二项测量从开局重放和同时运行两份实例的成本。看结果时，区分修改后首次出现的状态变化和将该帧绘制成 PNG 的时间。具体方法见源码包的 `docs/development/iteration.md`。
