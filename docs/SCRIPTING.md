# 用 Lua 写玩法

新项目可以直接用 `lua` 模板。已有 C++ 项目在 `game.json` 中加 `"script": "assets/scripts/main.lua"`，按需分配工作。两种方式都保留原来的场景、固定步、资源、输入与回放。Windows 和桌面 Web 都由引擎内的同一版 Lua 解释源码，无需另装 Lua。

- [节拍接力](../templates/lua/)展示最短的可测分支。
- [平台动作](../templates/platformer/README.md)从 `--template platformer` 开始，自带横向卷轴、起跳和冲刺，以及四条按键回放。
- [云笺驿站](../games/skyway/)用 Lua 完成二维移动、投递、风环和界面。
- [潮汐花园](../games/tidal/)由 C++ 负责三维交互与表现，由 Lua 计算潮汐规则和关卡状态。
- [完整接口与配额](SCRIPT_API.md)列出了可调用的函数、数据类型、输入和屏幕坐标约定。

## 修改一条规则

在仓库根目录按 [AGENTS](../AGENTS.md) 设置本批 `$job` 和 `$reports`。以下示例使用新的临时项目，原模板不变。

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
| `reload` | 重新准备全部媒体与逻辑，生命周期同上。用户存档的作用域见[实时调试](LIVE.md) |

在 `/script/files` 查看实际依赖的 SHA-256，在 `/state` 观察业务状态。按约定把对象相关的业务值放在 `state.entities[id]`，以便拾取时展示。不要把重要进度只存在私有闭包里。

候选文件语法错误、缺模块、循环引用、初始化异常、启动绘制或资源预检失败时，错误信息包含文件和行号或失败位置。旧会话仍可操作。修正文件后再重载。Windows 开发挂载中的错误源码仍留在磁盘，Web 的候选被拒绝时文件也回退。

已接收的会话在后续更新或绘制抛错时，玩家暂停推进，保留 `/script/fault` 和错误日志。修正后可以重新加载并恢复运行。若某次 Web 控制返回 `ok: false` 且 `reload.accepted: true`，说明提交已完成，错误发生在后续呈现阶段。此时内存中的文件仍对应新脚本。已执行的游戏操作无法逐步撤销。配额用于开发诊断，项目需可信。

## 复测

```powershell
python -B tests/scripting.py --work "$job/pulse" --reports "$reports/alpha" --jobs 8 --runs 5 --cycles 50 --frames 3000
```

该测试生成全脚本模板与同一逻辑的 C++ 对照，比较固定步、同键同种子、错误恢复、原进程中的生效帧、画面与依赖。分档项目各有 10、100、1,000 个平铺模块，先加载全部依赖，随后每次只改最后一个返回值。资源测试使用临时副本。先前生成的同一批玩家可用 `--no-build` 复查。

```powershell
foreach ($game in 'skyway','tidal') {
  foreach ($platform in 'windows','web') {
    python ifscape.py test $game -p $platform --build-dir "$job/build/$game/$platform" --report "$reports/$game/$platform/test.json" --json
    if ($LASTEXITCODE) { throw "Test failed for $game $platform" }
  }
}
python -B tests/script_examples.py --build "$job/build" --reports "$reports/alpha/examples" --runs 3
python -B tests/experiments.py --build "$job/build" --reports "$reports/experiments" --runs 3
```

## Alpha 开发自测

同[构建测量](ITERATION.md)主机。模板改一处依赖，原进程暂停，连续五轮中位数如下。往返包含写入或传输、校验、切换及读取状态。最后一列再加上相同的 48 步输入与同步 PNG。第 47 帧两版画面相同，第 48 帧得分从 2 变为 3，未充能分支仍为 1。EXE、JS、Wasm 的内容和修改时间均不变。

| 平台 | 内核耗时（毫秒） | 往返（毫秒） | 到第 48 帧图片（毫秒） |
|---|---:|---:|---:|
| Windows | 1.90 | 42.10 | 146.93 |
| Web | 0.80 | 5.07 | 65.24 |

- 两端各连续切换 50 次，切换结束后 VM 堆占用分别稳定在 41,529 和 37,161 字节，关闭后均归零。10、100、1,000 个模块的重载往返分别约为 Windows 26、42、147 毫秒，Web 3、6、22 毫秒。每次重建整组依赖。Web 此处只提交已挂载文件的内存补丁，不含 HTTP 整包刷新。
- 同逻辑固定步，不渲染，预热 120 步后跑 3,000 步，五轮取每步均值的中位数。Windows C++ 和 Lua 分别为 0.53 与 22.60 微秒，Web 为 2.03 与 50.07 微秒。这里包含实体访问和状态转换，不能外推至任意脚本。两种工程都链接同一份引擎和 Lua 库，模板 EXE 均约 2.26 MiB，Wasm 约 1.65 MiB。
- 两个可玩示例各三轮。《云笺驿站》第 55 步位置才发生差异，首站从第 62 步的金戳变成第 70 步的普通投递。《潮汐花园》按 1 后传播掩码从 19 变为 3，棋盘从 22 变为 6。关键状态、种子与输入逐项跨端比较。恢复后核对同平台画面，允许单通道差至多 1，整图平均差不超过 0.0001。实测花园原生 UI 边缘有极少量 1 级误差。

## v0.2.0 交付复测

以上为 Alpha 阶段数据。采用受测提交 `d1fd49a` 和同一台主机重新测量。下表是五轮中位数，单位为毫秒。小模板从保存规则到取得变化当帧图片，两端均低于 500 毫秒的参考值。《云笺驿站》计到第 62 步，另取第 70 步确认投递。《潮汐花园》计到第 24 步。

| 平台 | 模板内核替换 | 模板往返 | 模板到图 | 云笺驿站到图 | 潮汐花园到图 | 千模块往返 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Windows | 1.95 | 42.13 | 147.41 | 255.08 | 211.84 | 165.33 |
| Web | 0.70 | 4.89 | 65.12 | 133.64 | 160.73 | 23.41 |

两端模板跨平台核对 1,443 个值，差异为 0。各做 50 次连续切换，Lua 堆占用与 Alpha 相同。两款游戏的原有程序文件未重写。恢复原规则时，《云笺驿站》同端画面完全一致，《潮汐花园》两端均有过单通道相差 1 级的像素，整帧平均差最高约 0.0000022。实际耗时受渲染与截图路径影响。Web 表内使用当前页面内存中的脚本补丁，不能据此估算网络传输与重新打开网页的时间。

## 两项技术验证

《云笺驿站》在累计步 36 和 107 都会出现第 36 帧。只回填 `/state` 无法恢复实体和隐藏的局部变量。交付复测中，自开局重放到累计步 371 的三轮中位数，Windows 与 Web 分别约为 83、70 毫秒，连同取图约为 172、171 毫秒。成本随前缀长度和每步工作量增长。未实现任意时刻无损倒带。

双实例对照时保留 A，在 B 改脚本、回到第 0 帧并重放到第 62 步。交付复测中，Windows 与 Web 从修改到得到新状态约为 65、67 毫秒，连同取图约为 153、217 毫秒。两项实验共 40 对重复画面，这一批的 RGBA 全部一致。批次的边缘采样容差和单独运行时的严格模式见[测试流程](TESTING.md)。第 62 步时，两个 Windows 进程的工作集分别约为 94、93 MiB，Web 两个 Wasm 堆的容量各为 64 MiB，另有浏览器和 GPU 开销。此方法需要两份运行资源，未实现原地无损切换逻辑。
