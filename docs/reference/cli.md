# 若境命令行指南

在仓库根目录打开 PowerShell，运行 `python ifscape.py --help` 查看命令列表，或运行 `python ifscape.py inspect --help` 查看单个命令的参数。安装要求见[从源码开始](../getting-started/source.md)，数据格式和全部回放操作见[工程、场景与回放](contract.md)。示例中的 `$job` 和 `$reports` 是单独的[测试目录](../getting-started/source.md#scratch)。

## 本机目录

`python ifscape.py paths --json` 列出每个用途的绝对路径、来源和可写性。用 `paths set data 目录 --preview` 查看影响，`paths reset feedback` 可让单设的反馈目录重新跟随数据根。更改设置不迁移文件。换机前先看[本机数据与保护](../manual/locations.md)。

## 从中心到工作台

工作包使用同目录的 `Ifscape.Cli.exe`。源码使用 `python ifscape.py`。先核对[工程范围](../manual/workspace.md)和本机排除设置，再开始发现。默认工作区取游戏目录。`--root` 可临时选择其他目录，排除范围仍生效。

```powershell
python ifscape.py hub settings --json
python ifscape.py hub list --json
$new = python ifscape.py hub create '月落 星港' --template basic2d --json | ConvertFrom-Json
if (!$new.ok) { throw $new.error.message }
python ifscape.py studio open $new.path
python ifscape.py hub library --json
```

| 调用 | 行为 |
|---|---|
| `hub create 名称 [--parent 父目录]` | 用作品名创建独立文件夹，默认 `basic2d`。3D 选 `basic3d`，四种玩法示例也可用。返回 `path`、`id`、`copy` 并记入最近列表。CLI 单独执行 `studio open`。 |
| `new 目录 --template basic3d` | 基础模板默认自动 ID。玩法示例按合法目录名确定 ID，中文或空格目录自动分配。用 `--auto-id` 强制分配，或 `--id` 明确指定，两者互斥。 |
| `hub library` | 返回桌面工程库，包含工作区工程、内置游戏和最近显式选择的外部工程。失效的最近记录含 `error`。 |
| `hub verify` | 核对当前工作包关键文件与整个 Studio 组件的 SHA-256。成功给出修订号、检查数量与耗时。缺件或本地修改返回 `installation_changed` 与逐文件原因。源码仓库没有本机安装清单。 |
| `hub live [--project ID或副本或路径] [--build-dir 目录]` | [只读检查 Windows 调试实例](../manual/live.md)，核对进程身份和当前工作集。操作仍由原任务通过 `live` 发起。 |
| `hub budget [--project ID或副本或路径] [--memory-mib N]` | 合计本安装已核对的网页服务与 Windows 调试进程工作集。传入正整数预算可查看 `status` 与缺测项，详见[内存预算](../manual/live.md)。 |
| `hub remember 路径`、`hub forget 路径` | 添加或移除最近记录，工程和工作区发现结果不变。`hub cover 路径` 读可选 PNG 封面。 |
| `hub set-library 目录 --revision N` | 改新建父目录。版本取 `hub settings` 的 `settingsRevision`，旧值会被拒绝。 |

自动 ID 只在创建时写入。ID 使用拉丁字母、常用汉字读音首字母或模板短名，再附短随机后缀。多音字以实际值为准。改名和移动时保留 `game.json` 的 `id`。移动后副本编号改变，新位置使用独立构建目录。同 ID 副本可能共享存档，请在隔离数据位置测试。遇到 `exists` 可选择新名称或从原目录打开，`protected_path` 和 `excluded` 需改选允许的位置。

## Studio 协作

```powershell
python ifscape.py studio open skyway --collaborate
# 另开终端
python ifscape.py studio sessions --json
python ifscape.py studio state --session $sid --copy $copy --full --select /runtime/config --select /metrics --json
python ifscape.py studio project skyway --op document --select /values/config --json
```

`$sid` 和 `$copy` 分别取所选工程的 `session` 和 `copy`。所有操作和错误携带协议版本。会话中写入前读取 `revision` 并传 `--base`。从 `studio op --session $sid --op describe` 获取可执行操作。另见[编辑与复验](../../apps/studio/README.md)和[反馈交接](feedback.md)。关闭工作台后可以单独使用构建、回放、诊断与打包命令。

## 先跑一轮

```powershell
python ifscape.py list
python ifscape.py new comet --template 2d --title "星光航行"
python ifscape.py validate comet --json
python ifscape.py build comet --tests --jobs 4
python ifscape.py test comet --no-build --json
python ifscape.py inspect comet --no-build --frames 15 --select /state --select /frame
python ifscape.py screenshot comet --no-build --out .local/reports/local/comet.png
python ifscape.py run comet --no-build
```

`new comet` 在 `games/comet` 生成完整项目。2D 模板通过方向键或 WASD 收集星点，3D 模板通过数字键或鼠标点灯。项目 ID 为小写字母开头的 1 到 48 位字母、数字或下划线，排除 Windows 设备名。创建目录已存在时会停止，保留原文件。若短名称已被内置示例使用（例如 `new skyway`），会返回 `id_conflict`。换个名字，或指定独立的完整目录。

也可把游戏放在引擎仓库之外，路径含空格时使用引号。后续命令接受 ID、目录或 `game.json` 路径，均可写成 `--project PATH`。省略项目时使用当前目录。`list` 枚举 `examples/` 和当前游戏目录的直接子工程。查看整个工作区用 `hub list`。交接时优先给[完整路径](../manual/limitations.md#management-review)。

```powershell
python ifscape.py new "D:\games\灯塔 01" --id beacon --template 3d --title "灯塔"
python ifscape.py test "D:\games\灯塔 01" --platform web --json
```

## 选择命令

| 命令 | 输出与用途 |
|---|---|
| `list` | 查看已有项目、入口场景和回放文件 |
| `feedback` | 本地反馈的 `list`、`show`、`import`、`replay`、`propose`。见[完整交接](feedback.md) |
| `hub` | [工作区与安装](../manual/workspace.md)、工程库、存储统计、新建、最近记录和开发环境 |
| `new` | 创建 `basic2d`、`basic3d` 或 `2d`、`3d`、[`lua`](../tutorials/scripting.md)、[`platformer`](../tutorials/platformer.md) 示例。此命令默认 `2d` |
| `validate` | 静态检查 JSON、引用、父子循环、组件、图集、部分文件头与回放格式，也会核对 glTF/GLB 依赖、缓冲区范围、三角形和骨骼数量。`issues` 含文件和字段路径。要确认实际解码和动态创建的对象，还需运行游戏 |
| `build` | 构建可运行目录。仅 Windows 支持 `--tests` 一并执行引擎核心测试 |
| `run` | 进入交互游戏。Windows 默认等待游戏退出，`--detach` 返回进程号。带 `--script` 或 `--frames` 时执行有限步回放后退出 |
| `inspect` | 输出状态 `final`。使用可重复的 `--select` 仅返回指定字段 `selected` |
| `timing` | [比较按键时点](#比较按键时点)。从一条回放提取输入，把一次按键提前或推后，在相同的模拟步上观察差异 |
| `test` | 按文件名排序逐个执行 `tests/*.json`，每个用例使用独立进程或新浏览器。`--script` 只运行指定文件 |
| `screenshot` | 在回放和附加帧完成后读取渲染结果。`--out` 可为 PNG 路径或目录，`--name` 指定目录内的文件主名 |
| `benchmark` | 默认预热 60 帧后计时 600 帧。用 `--render` 测渲染路径，用 `--warmup` 与 `--frames` 调整采样 |
| `studio` | 打开真实工程、查询授权会话、编辑、观察、标注及对照提案，详见 [Studio](../../apps/studio/README.md) |
| `package` | 生成本地分发目录、ZIP 和 SHA-256 文件清单。`--dest` 指定它们的父目录 |
| `live` | 启动、查询、单步控制或关闭同一 Windows 开发会话，详见 [实时调试](../manual/live.md) |
| `asset` | `model` 检查 glTF / GLB，`unpack` 提取 GLB，`atlas` 合成带回放参数的精灵图集，详见 [美术指南](../tutorials/assets.md) |
| `compare` | 对比两份完整状态报告、同名快照、原始 JSON 或 RGB 截图。差异超出容差时返回 1 |
| `serve` | 在本机预览带 `index.html` 的目录，默认打开 Web 合集。随页面退出，固定托管加 `--persistent` |
| `session` | 与 Hub 共用[网页试玩](../manual/sessions.md)。按工程副本启动、查询、移交或停止，支持临时测试、人工试玩和常驻 |

## 构建与迭代

- 默认 `--platform windows`，另可选 `--platform web`。两个目标共用数据、C++ 和 Lua 代码，默认测试构建分别写到 `.local/build/<工程副本>/<platform>/bin`。外置副本的子目录含路径摘要。
- `run skyway --dev` 启用[游戏内反馈](../manual/feedback.md)。`build`、`package`、`live` 和运行类命令的 `--dev` 使用单独的 `<platform>-dev` 构建，打包名为 `<id>-dev-<platform>`。测试、共创和正式构建各用自己的自定义目录。Windows 交互运行可加 `--feedback 文件.iffeedback.json`。Web 在 F8 面板点「打开反馈包」，在地址后加 `?paused=1` 可停在开局。
- `feedback replay` 与 `feedback propose` 使用匹配的测试宿主。包括 `--no-build` 在内会校验源码、逻辑入口、资源和实际可执行文件。普通构建会记录输入，在程序被换掉、构建凭据丢失或检测到旧时间戳的源文件改动时，可能执行一次完整重编。建议将游戏代码及其头文件收在项目 `src/`，外部间接引用的源码不在项目版本清单内。
- 运行、回放、截图和打包会先增量构建。`--no-build` 直接复用已生成的二进制和暂存数据。改了资源后应重新构建，再用脚本验证。遇到 `stale_build` 时去掉 `--no-build`，在同一目录正常构建。检测到引擎换版或移动时会刷新已确认归属的 CMake 缓存，CMake 3.24 以前可改用空的 `--build-dir`。同一引擎版本内 `--no-build` 不检查源码新旧。原生交互 `run` 直接读取项目目录与引擎资源，开发中可按 F5 重载。
- `--jobs N` 限制编译并行度。`--build-dir DIR` 指定独立构建目录。`--clean` 仅重建归属当前项目和平台的构建目录。来源标记与项目不符时，请选择另一空目录。
- 普通日常目录共享 `.local/build/.engine/<平台>/`。非默认目录和 `--clean` 建立独立缓存，便于对照。一次干净重建后该目录沿用自己的副本。相同平台并行验证请分配独立目录，避免同时更新同一套库。
- `build --json` 的 `work` 记录本轮工作。`engine` 是共享引擎检查，仅在使用时出现。`targets` 给出目标对象数、库和链接产物。`resources` 给出复制、删除数量，字形重扫及图集生成情况，`dataPacked` 表示是否重写 Web 资源包。长文件列表仅列前 20 项。内部阶段计时不含 Python 启动和退出，完整计时见源码包的 `docs/development/iteration.md`。
- Web 资源调整后执行 `build <项目> -p web`，保持原 HTTP 服务器运行，在原页面调用 `await ifscape.refresh()`。只改 JSON、纹理或字形时无需重新链接 Wasm。修改网页外壳、程序或设计窗口尺寸后请刷新整个页面。
- `run --platform web` 和 `serve` 在本机提供网页，`--no-open` 仅表示自行打开浏览器。默认等待首个页面 45 秒，最后一页离开 6 秒后退出。用 `--port 0` 选择临时端口，用 `--persistent` 原样托管到 Ctrl+C，或用 `--serve-seconds 30` 原样托管 30 秒。普通玩家包与磁盘文件保持原样。
- 与 Hub 共用实例时，运行 `session start <工程目录> --mode test --owner qa01 --json`，再访问返回的 `session.url`。用 `session list --owner qa01 --json` 核对状态。移交、停止与端口冲突处理见[网页试玩](../manual/sessions.md)。
- Web 回放使用 Playwright 和本地 Chrome 或 Edge。可用进程环境变量 `IFSCAPE_BROWSER` 指定 Chromium 可执行文件。普通玩家打开静态 Web 包无需 Playwright。

## 把游玩过程变成回归用例

游戏关闭后可直接把新录制的文件交给命令行。录制会隔离存档，请为每次游玩选一个新文件名。

```powershell
python ifscape.py run tide --record .local/reports/local/first-trip.json
python ifscape.py inspect tide --script .local/reports/local/first-trip.json --select /state --json
python ifscape.py screenshot tide -p web --script .local/reports/local/first-trip.json --out .local/reports/local/trip.png
```

用开发或测试宿主打开浏览器游戏页时给 URL 加 `?record=1`，按 F9 下载截至当前帧的输入。将下载的 JSON 传给 `--script` 就能在 Windows 复现。手工在末尾添加 `assert`，再把脚本放入项目 `tests/` 即可长期回归。录制范围和局限见 [实时调试](../manual/live.md)。

## 回放、观察与截图

将以下内容以 UTF-8 无 BOM 保存到 `games/comet/tests/fly.json`。脚本从固定种子启动，按住向右方向键 75 帧，然后释放并再走一步，检查收集进度。

```json
{
  "seed": 31415,
  "steps": [
    {"op":"key","key":"RIGHT","down":true},
    {"op":"advance","frames":75},
    {"op":"key","key":"RIGHT","down":false},
    {"op":"step","frames":1},
    {"op":"assert","path":"/state/score","eq":2}
  ]
}
```

```powershell
python ifscape.py test comet --script fly.json --headless --json
python ifscape.py inspect comet --script fly.json --select /state/score --select /entities/pilot/position/0 --json
python ifscape.py screenshot comet --script fly.json --platform web --out .local/reports/local/fly-web.png
python ifscape.py benchmark comet --frames 300 --warmup 30 --render --json
```

- 临时试验可用 `--script -` 从标准输入读取 UTF-8 回放，无需创建文件。例如 `'{"steps":[{"op":"tap","key":"D"}]}' | python ifscape.py inspect comet --script - --select /frame --json`。
- `--script` 依次在当前目录、项目目录和项目 `tests/` 中定位。脚本文件保持原样。`--scene main` 等同于 `--scene scenes/main.json`，`--seed` 覆盖脚本随机种子。
- `--script` 读取 JSON 输入回放。Lua 玩法入口在项目 `game.json` 的 `script` 字段指定。用 `--select /script/files` 查已载入模块和散列，用 `--select /state` 查玩法状态。
- `--set /config/speed=180` 等参数在回放第一步前执行，右侧必须为合法 JSON。该设置不会改写磁盘文件。`--frames N` 在回放后额外推进 N 帧，若要在中间留图请插入 `capture` 步骤。
- Windows 无截图的普通测试默认无窗口。`--headless` 遇到截图或渲染基准时直接报错。Web 回放始终在真实浏览器中运行。`--timeout` 以秒指定单次回放超时，默认 120。
- `inspect --select` 使用 JSON Pointer，数组索引从 0 开始，键中的 `/` 与 `~` 分别转义为 `~1` 与 `~0`。找不到目标字段时返回失败，完整原始状态仍可在报告中查看。

## 追踪一段操作

本节和后续演示用的 `tests/fixtures/platform2d` 随源码包提供。工作包用户可以用自己的工程和对应回放，按实际玩法字段调整观察路径。

`inspect` 和 Windows [live](../manual/live.md) 都能在执行原输入时按固定步读取 JSON Pointer。无需改写原录制或插入整帧快照。

```powershell
$game = (Resolve-Path tests/fixtures/platform2d).Path
python -B ifscape.py inspect $game --script last.json --trace /state/hero/grace --trace /state/jumpInput/pressed --trace /state/hero/reason --trace /events --track-audio --trace-start 4 --trace-end 8 --report "$reports/jump.json" --json
```

- `trace.rows` 默认只保留首个样本、所选值变化和场景代次变化。选中 `/events` 时，连续相同的非空事件也逐步保留。每行有请求内累计模拟步 `tick`、当前场景的 `frame`、`generation` 和 `values`。用完整路径读值。暂时不存在的路径省略，已有的空值保留 `null`。
- 第一次实际推进后记作 1。暂停时被跳过的 `advance` 不计步，`step` 仍计步，`tap` 一般占两步。只在步后采样。重开不会归零请求计数，单独的 `set`、`reset` 和输入边缘等到下一步才进入样本。要看未消费的边缘可就地用 `snapshot`。步后的 `/input` 是当前按住状态，游戏应把本步消费的边缘、原因等写入 `/state` 或 `/events`。
- `--trace-start`、`--trace-end` 均含端点。`--trace-every N` 从起点每 N 步采样，可能跳过短事件。`--trace-all` 保留所有样本。最多 32 个不同路径，每个最多 1024 个 UTF-8 字节。默认 2048 行，`--trace-limit` 最多 8192 行，另有约 4 MiB 行数据上限。超限后 `truncated=true`、`firstOmitted` 标出第一处遗漏，模拟照常完成。`ticks` 统计模拟总步数，`sampled` 统计实际采样数。
- `--track-audio` 另列 `audioEvents`、`audioOverflow`。它记录发声请求，含第 0 步的启动事件，独立于采样范围。声音是否真正播放仍需检查输出。以上任一诊断开启时默认省略终端的 `final`，可并用 `--select` 查看末态。完整 `inspect` 报告仍含末态。
- 比较两次追踪可用 `compare A.json B.json --raw --select /trace`。先核对未截断、范围与路径一致，并检查关心的字段实际出现过。变化行数量不同时可改用 `--trace-all` 缩小区间。测速另跑 `benchmark`，禁止将其混入字段追踪。

### 核对追踪字段是否出现

`trace.coverage` 按原始路径列出 `seen` 次出现和 `missing` 次缺失，两者之和等于 `sampled`。计数发生在压缩相同行之前。已有的 `null`、`false`、零和空数组都算出现。字段可选，缺失不会令回放失败。

| `status` | 如何理解 |
| --- | --- |
| `noSamples` | 没有采到任何一步，两项计数都为零。检查起步、总步数与暂停 |
| `neverFound` | 采了样，但每次都缺少该路径。检查拼写、对象 ID 和事件触发条件 |
| `partial` | 只在部分样本出现。按 `rows` 里的 `tick` 找出现与消失的时点 |
| `complete` | 每个样本都存在该字段。相同值可能只留一行 |

例如 `last.json` 在第 7 步起跳。以下从第 4 步开始的四次采样中，`/state/hero/jumped` 出现四次，`/events/0/type` 出现一次，少写了 `ed` 的 `/state/hero/jump` 一次也没出现。若改用 `--trace-start 8`，因 `--until 7` 只跑到第 7 步，三个字段都是 `noSamples`。

```powershell
python -B ifscape.py inspect $game --script last.json --until 7 --trace-start 4 --trace /state/hero/jumped --trace /events/0/type --trace /state/hero/jump --select /state/hero/jumped --report "$reports/last.json" --json
$trace = (Get-Content -Raw -Encoding UTF8 "$reports/last.json" | ConvertFrom-Json).trace
$trace.coverage.'/state/hero/jumped'
$trace.rows[0].values.'/state/hero/jumped'
```

`inspect` 或 `live` 的 `--select` 读取末态，追踪结果另在顶层 `trace` 中。Lua 或 Python 读解析后的对象时用 `trace.coverage["/state/hero/jumped"]` 或 `trace["coverage"]["/state/hero/jumped"]`。`compare --raw` 的 `--select` 从整个报告开始，路径键中的 `~` 写成 `~0`、`/` 写成 `~1`。例如 `--select /trace/coverage/~1state~1hero~1jumped/seen` 只比较出现次数。两份都未观测到目标字段的报告也可以相等。

若 `truncated=true`，计数包括 `firstOmitted` 那次已采样但未保存的行。后续只继续统计模拟总步数，不能根据 `complete` 推断未采样部分。双端复测用 `python -B tests/regression/trace_coverage.py --work "$job/trace" --reports "$reports/coverage"`，选择新报告目录。

## 比较按键时点

想知道「再晚一步还跳得起来吗」，可以让同一次按键在前后几步分别发生。下面五个试验各用一次新会话，观察时刻固定在第 9 步。第二条命令只改一次宽限设置。原始录制和工程保持原样。

```powershell
$probe = (Resolve-Path tests/fixtures/platform2d).Path
python -B ifscape.py timing "$probe" --script last.json --key SPACE --at 9 --select /state/jumps --select /state/firedAt --report "$reports/edge.json" --out "$reports/variants" --json
python -B ifscape.py timing "$probe" --script last.json --key SPACE --at 9 --set /config/coyote=4 --select /state/jumps --select /state/firedAt --report "$reports/wider.json" --json
python -B ifscape.py inspect "$probe" --script "$reports/variants/press-00008.json" --trace /state/hero/reason --trace /state/hero/grace --json
```

- `--key` 与录制中的键名严格匹配。`--press 1` 表示第一次按下，`--early 2 --late 2` 是默认范围，每侧 0～12 步。按下与配对的松开一起移动，保留按住时长。其他键鼠输入保持在原步，同步事件保持原顺序。不能早于第 1 步，不能与同键相邻动作重叠。
- `--at N` 在第 N 步之后观察，必须包括最晚的按下。超过原录制末尾时保持最后的输入状态继续模拟。到此为止还没松开则 `releasedAt=null`。每个字段通过 `--select` 指定，最多 32 个，缺项记为 `missing`。所有试验都找不到某个字段时列入 `neverFound` 并返回失败。
- 仅取开头一段连续的 `key/tap/mouse/advance/step` 输入。重置、清键、暂停、写状态、换场、重载或基准操作在观察步之前出现会报错。可用 `--set /config/...` 在开始后改参数。需要设置中途状态的案例请单独用 `inspect`。
- 输出标明 `observationOnly=true`。原脚本中的断言、截图与快照在试验中略过，数量见 `ignoredCommands`。`ok` 表示观测完成。验收原路线另用 `test`。可选的 `--out` 会导出各时点的输入片段供再次追踪、抓帧或常速播放，文件名里的数字是按下步数。请使用新目录，已有同名片段会保留并报错。

## 按步抓图与截取前段

保留原始输入文件，用 `inspect` 只读观察。以下命令停在第 7 步刚起跳时，生成 `t00000.png`、`t00004.png`、`t00007.png`，并在报告中保存第 4、6、7 步的状态快照。

```powershell
$game = (Resolve-Path tests/fixtures/platform2d).Path
python -B ifscape.py inspect "$game" --script last.json --until 7 --capture-at 0,4,7 --snapshot-at 4,6 --out "$reports/jump" --report "$reports/edge.json" --select /state/hero/reason --json
```

- `--capture-at` 只抓游戏画面，`--snapshot-at` 保存完整状态。选项可重复，多个整数用逗号分隔。同类去重后分别最多 32 张图、128 个快照，名称为小写 t 加至少五位步号。避免与原脚本的同类名称重复。
- 0 表示应用命令行 `--set` 后、原脚本开始前。其余数字按累计固定步 `tick` 从 1 计，采样发生在这一步完成后、下一条命令之前。暂停时 `advance` 不计步，`step` 计步，`tap` 可在按下与松开之间采样。换场与重置不会归零。每个指定样本另有当前场景的 `frame`。越界、提前退出没走到目标步或混入 `benchmark` 会报错。
- `--until` 截止在指定步，自动加该步的快照。输出 `prefixOnly=true` 和 `until`，后续命令（含同一时刻排在后面的断言）不运行。核对整条路线请去掉此选项。

## 定位音效叠加与削波

在 Windows 测试宿主上给 `inspect` 加 `--mix-audio`，用原生混音器快速检查一整条路线。无需播放设备，不输出声音或音频文件。例如用 `$game` 指向外置动作工程，先完整运行一次，再看第一个超限点附近的 `audioEvents`。

```powershell
python -B ifscape.py inspect "$game" --script finish.json --headless --mix-audio --track-audio --report "$reports/mix.json" --json
$r = Get-Content -Raw "$reports/mix.json" | ConvertFrom-Json
$r.audioMix
if ($r.audioMix.clippedTicks) {
    $tick = $r.audioMix.overloads[0].tick
    $r.audioEvents | Where-Object { $_.tick -ge $tick - 15 -and $_.tick -le $tick }
}
```

每个实际模拟步结束后取 800 个 48 kHz 立体声采样帧。暂停而未推进的时间不计，脚本结束时不补余音。重置、换场按游戏规则切换声源，统计和步号连续。`--until` 可缩短路线。本项限 Windows 的快速回放，不能与 `--pace` 或性能基准混用。

- `audioMix.channelPeaks` 按左、右给出主音量之后、限幅之前的绝对峰值。`peakTicks` 是各自第一次达到该峰值的步号，0 表示该侧无非零信号。
- `clippedSamples` 分声道计数绝对值超过 1 的采样，`clippedTicks` 统计受影响的模拟步数。`overloads` 最多列出最早 16 步，`truncated` 只影响这个列表。`mixedFrames` 是采样帧数，等于 `ticks × 800`。
- `--track-audio` 另列实际提交的请求。注意音效的最大峰值可能晚于开始播放的步号。固定步混音便于复验，实际设备调度、浏览器重采样和输出链路会影响最终声音。仍应在代表性片段检查常速信号。

## 常速检查一段回放

给 `inspect` 加 `--pace 起步:末步`，让测试宿主在指定区间按真实时间执行固定步、绘制和混音。Windows 用隐藏 OpenGL 窗口，Web 用后台浏览器的动画帧回调。输出静音，系统音量保持原样。原脚本、断言、追踪和抓帧继续生效。下面在离台前开始，观察跳跃与落地。

```powershell
$game = (Resolve-Path tests/fixtures/platform2d).Path
python -B ifscape.py inspect "$game" --script last.json --frames 60 --pace 3:63 --trace /events --select /frame --report "$reports/jump-pace.json" --json
```

- 起止均含，单位与 `--trace` 的请求步数相同。前后段快速执行，末态仍是整个脚本的结果。区间超出实际模拟步数会失败。耗时较长时增加 `--timeout`。常速选项只放在命令行，不能与 `--headless`、`benchmark` 合用。
- `pace.elapsedMs` 从初始预热后计到末步所在的绘制回调。间隔 `p50Ms`、`p95Ms`、`maxMs` 含等待与调度。前 12 万个样本中超过两步的最长 8 个间隔记在 `longIntervals`，`afterTick` 指间隔前的累计步数。抓帧、追踪、浏览器和后台负载都可能影响间隔。单帧运算耗时用独立的 `benchmark` 测量。
- `draws` 只计常速循环绘制，`repeatedFrames` 是没有推进的绘制次数，`unshownTicks` 是一次推进多步时未单独显示的中间步数。三者按「绘制减重复加未显示」得到区间步数。`droppedSteps` 记录固定时钟超过追赶上限的时间量，单位是步。脚本的按键和模拟步仍会顺序执行。
- `meanAdvanceMs`、`meanSubmitMs` 分别统计每次回调平均用于回放操作与模拟、提交绘制的时间。后者不等 GPU 完成。`meanDrawCalls`、`maxDrawCalls` 记录绘制调用数。长间隔另附上一次回调的 `advanceMs`、`submitMs`，两者很小时还要检查交换缓冲和宿主调度。
- Windows 的 `nativeStartupMs` 从准备原生窗口开始，计至区间时钟启动前，包括图形上下文、音频设备准备、会话预载、快进、首次绘制和混音启动。隐藏窗口会在资源解码前提交一次清屏，让驱动有机会并行处理首次缓冲交换。小工程可能将部分等待留在准备阶段。评估启动体验时连同首段帧间隔一起看，`prepareMs` 已计入其中。
- `prepareMs` 是启动会话与预载耗时，不含进程启动、快进与首次绘制。初次绘制后，`loads` 列出区间内新进入媒体缓存的 `assets/` 文件、原始字节数、步数及阶段，最多 256 条，超限看 `loadsTruncated`。同名文件在切换会话前后都存在时不重复列出。它不覆盖玩法脚本、已有文件的重复解码或向 Web Audio 复制的时间。若长间隔恰逢新资源进入，可尝试把它加入 `game.json` 的 `preload`，同时比较准备时间、峰值内存与原路线。
- `pace.audioStart` 列出快进至起步前一刻仍在发声的音源。每模拟步静默前移 800 个输出采样帧，过期短音不会积在开头。每条给出文件、类型（`play`、`music`、`tail`）、48 kHz 源采样位置 `sourceFrame`、倍率、循环、当前增益、声像和剩余渐变帧数 `rampFrames`。零增益的淡入也可在表中。按步重建沿用游戏时钟，不计原设备延迟。
- `pace.audio` 是区间结束时现有会话的混音观测。Windows 的 `channelPeaks` 为限幅前左右峰值，`clippedSamples` 为超限采样总数，`signalPeak` 为限幅后峰值。Web 的 `sampledPeak` 是每次显示抽样的单声道峰值，`sampledChannelPeaks` 分别测量左右声道，仍可能漏掉短音。先确认 `activated` 与 `monitorMuted`。音色、音量平衡与实际听感仍需试玩。
- 常速循环中的截图即时读回像素，延后到区间结束再压缩为 PNG。`deferredCaptures` 和 `deferredBytes` 是延后压缩的数量和原始字节数。超过 32 MiB 队列预算的截图会直接压缩，计入 `synchronousCaptures`。区间外的快进与结束后的命令不计入这两类。绘制与读回仍有成本，评估帧间隔时尽量少抓图。

源码测试使用 `python -B tests/regression/paced_replay.py --work "$job/pace" --reports "$reports/pace"` 比较快放和常速区间的操作、断言、换场、像素及资源释放。

## 只看变化

```powershell
python ifscape.py inspect tide --script win.json --report .local/reports/local/a.json --select /frame
python ifscape.py inspect tide --script win.json -p web --report .local/reports/local/b.json --select /frame
python ifscape.py compare .local/reports/local/a.json .local/reports/local/b.json --snapshot victory --tolerance 0.0001 --json
python ifscape.py compare .local/reports/local/a.json .local/reports/local/b.json --simulation --json
python ifscape.py compare .local/reports/local/a.json .local/reports/local/b.json --select /state --limit 5 --json
python ifscape.py screenshot tide --script win.json -p windows --out .local/reports/local/tide-windows.png
python ifscape.py screenshot tide --script win.json -p web --out .local/reports/local/tide-web.png
python ifscape.py compare .local/reports/local/tide-windows.png .local/reports/local/tide-web.png --mean-rgb 1
```

默认比较完整报告的 `final`，跳过平台相关的 `performance`、`resources`、`audio` 和 `logs`。也能直接读取 `window.ifscape.inspect()` 保存的对象。`--select` 显式选择字段时不跳过任何子字段。`--snapshot` 要求两个报告中各有且仅有一个同名快照。`--raw` 从整个 JSON 对象根开始，可对比场景源文件。普通模式拒绝失败报告。输出含变更数量、最大数值差及路径，默认列出前 12 项。标量按类型区分，数值比较使用绝对误差。

同一 Web 页面连续 `ifscape.run` 或跨引擎升级复测，使用 `--simulation`。它在默认忽略列表上再排除顶层 `generation`、`version`，继续检查实体、接触、输入、帧号、错误和警告，也保留 `/state/generation` 等游戏字段。可与 `--snapshot`、`--tolerance` 配合，不能与 `--select`、`--raw` 或图片输入混用。验证一次失败重载是否保留原会话时，默认比较会显示代次变化。

PNG 模式按像素比较相同尺寸的 RGB，报告变化像素数、平均通道绝对差、最大通道差及变化的外接矩形（右、下边界不含）。`--mean-rgb` 取 0 到 255 的平均误差容限，不检查透明度。两种比较的默认容差均为零。跨平台接受值需结合游戏和显示设备实测，细小 UI 变化可能只有极低平均差值。

## 自动化输出

常规命令在标准输出写一个 UTF-8 JSON 对象。`--json` 输出紧凑单行，并收起编译日志。`ok` 表示成功与否。退出码 0 表示成功，1 表示运行、校验或断言失败，2 表示参数用法错误。Web 交互运行会先打印 URL 并持续提供 HTTP 服务。

完整运行报告默认在 `.local/reports/local/<工程副本>/<平台>/<命令>.json`。`--report FILE.json` 可指定路径。测试套件的 `cases[].report` 指向各用例的完整状态、断言、快照、截图路径和错误。重复运行会覆盖同一路径的报告，请为对照实验指定不同输出。

- `released` 记录回放关闭后的资源状态。`liveFiles`、`liveBytes`、`decodedBytes`、`gpuObjects` 应归零，`sessionActive` 应为 false。
- 每次调用写入前会检查脚本、报告和截图的最终路径。若脚本里有 `{"op":"capture","name":"menu"}`，同目录的最终 `--out menu.png` 或 `--out MENU.PNG` 会以 `overlap` 失败。改用 `--out playing.png` 即可保留两张图。脚本内名称忽略大小写去重，禁止 Windows 设备名。指向已有多重硬链接文件的输出也会被拒绝。不同命令仍可有意更新同一文件。
- 截图包含宽高、大小和 SHA-256。`elapsedMs` 包含宿主启动开销，性能比较应读取 `benchmark.meanMs`、`p95Ms`、`p99Ms` 等引擎内指标。自动回放的吞吐率受计时器精度影响，与显示器刷新率不等同。

## 本地交付与回归

`package` 默认构建正式游戏。需要分开两步时先 `build comet --release`，再 `package comet --no-build`。只有正式构建能提供这个包。`--dev` 选择共创体验版。仅做自动化用 `package comet --test-host`，默认输出到构建根下的 `test-hosts/`。测试宿主与正式 ZIP 的文件名相同，显式 `--dest` 时请分开目录。测试宿主有输入、录制、调试与检查入口，不分发。正式包不支持 `inspect`、`--record`、`?test=1` 或 F8 面板。构建边界见源码包的 `docs/architecture/players.md`。

```powershell
python ifscape.py package comet --platform windows --dest "$job/dist" --json
python ifscape.py package comet --platform web --dest "$job/dist" --json
python -m unittest discover -s tests/cli -v
python tests/cli/integration.py --template 2d --platform both
```

输出目录下的 `<id>-<platform>/` 含独立运行文件、许可说明和启动说明。提供 `PLAY.md` 的项目会把玩家操作附在包内 README。开发版目录名带 `-dev`，另附 `PLAYTEST.md`。解压同名 ZIP 后，Windows 直接运行 exe，Web 用普通静态 HTTP 服务器提供整个目录。每次打包都会校验 ZIP 并写出旁边的 `.manifest.json`。试打包请用 `--dest` 指定独立目录，保留已有发行物。

单元测试无需编译器。可选集成测试会在独立临时目录新建项目、干净编译、检查真实截图与故意失败的断言、打包、解压、再次执行回放。省略 `--template` 和 `--platform` 即覆盖两个 C++ 模板与两个平台。详细证据保存在 `.local/reports/local/cli-integration/` 或 `--out` 指定的目录。可加 `--summary-dir .local/reports/local/template-summary` 单独导出精简结果和解包后的原始截图。Lua 模板与组合测试见[脚本复测](../tutorials/scripting.md)。
