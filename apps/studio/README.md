# 若境 Studio · 本地工作台

在配套版本的引擎根目录用 PowerShell 运行。需要已安装的[开发工具链](../../docs/getting-started/source.md)和支持 WebGL 2 的桌面浏览器。所有运行资源在本机。先用工程副本试做，打开工程会运行所选工程的代码。

```powershell
python ifscape.py studio open
```

自动准备 Web 共创宿主并打开页面。省略工程参数会打开平台动作模板。创作前请[创建自己的工程](../../docs/getting-started/source.md#创建自己的工程)，在命令后加上工程目录，或在「文件 → 打开工程」中选择副本。首次编译可能需要几分钟。检查器里可以预览变换和参数。当前工程、副本路径、会话、修订号见「帮助 → 协作会话」。右上角齿轮和 [paths](../../docs/manual/locations.md) 共用配置。分享文件位置的截图前，可点「隐藏本机路径」。列表只显示目录关系、作用时间和可写性，显示完整路径后可继续修改。此开关只影响当前对话框。工作区布局、选择、草稿按本机设置保留。保存前，工程内容只在当前会话中预览。

- F5 运行，F6 暂停，F7 单步，Shift + F5 停止。游戏视口内单击接管输入，切出自动松键。
- 点游戏视口上方的 **FPS** 查看实测帧率、平均间隔和每秒模拟步数，选「自动」「30 FPS」「60 FPS」或输入自定义上限。也可从「运行 → 预览帧率」打开。详见[游戏预览](#preview-fps)。
- 拖动标签到另一个停靠区组合面板。右键标签可以独立成窗。拖动新窗口的标题栏到另一块屏幕，在那里检查和修改当前对象。遇到弹窗限制时允许此本机地址的窗口，或继续停靠使用。「布局」能找回窗口和恢复默认。Shift + 空格最大化视口。
- Ctrl + Z 和 Ctrl + Y 撤销与重做。操作失败时查看底部控制台。刷新会尝试从本机服务接回同一时间和修改。新窗口接管同一个地址时原窗口停止播放。
- 「文件 → 关闭工作台」或在终端 Ctrl + C 可以立即停止服务。Web 玩家准备完毕并公布地址后，首次页面连接有 90 秒时限。关掉已连接的页面后预留约六秒供刷新。异常断开超过 240 秒仍未同步会退出。显式指定的 `--serve-seconds` 仍限制服务总时长。断网不影响本机访问。临时断开时页面暂停。服务退出后需重新启动，只恢复与工程版本相符的个人草稿。

## 连接本地 Agent

默认关闭 CLI 协作。点击顶部「本机协作」，或启动时传 `--collaborate`。请勿公开随机本地地址或个人资料。只在信任的电脑与工程上开启。可用 `--no-open --json` 由本地工具读取首行 URL 后自行启动浏览器。

```powershell
python ifscape.py studio sessions --json
# 从结果选择预期工程的 session 和 copy，分别赋给 $sid 和 $copy
$s = python ifscape.py studio state --session $sid --copy $copy --json | ConvertFrom-Json
python ifscape.py studio op --session $sid --copy $copy --op describe --json
python ifscape.py studio op --session $sid --copy $copy --op settings --select /paths/feedback --json
python ifscape.py studio op --session $sid --copy $copy --base $s.revision --op edit --args '{"path":"/config/speed","value":276}' --json
python ifscape.py studio state --session $sid --full --select /runtime/config --select /changes --json
python ifscape.py studio capture --session $sid --view game --out "$reports/game.png" --json
python ifscape.py studio project skyway --op document --select /values/config --json
```

上述调参示例针对《云笺驿站》。用[临时目录](../../docs/getting-started/source.md#scratch)准备 `$reports`。普通 `state` 返回工程内容身份、场景、代次、累计步、场景帧、镜头、工具、选择和修改。加 `--full` 取得文件、资源、历史、模拟和输入。用 `--select` 按 JSON Pointer 精简。画面同步约每 135 毫秒一次。检查 `connected` 及 `content == runtimeContent` 确认已应用。读取结果里的 `v` 为协议版本，`version` 为引擎版本。CLI 以退出码与 `ok`、`error.code` 报错。

`op --request @文件` 或 `--request -` 接受完整请求，包含 `v: 1`、`session`、`copy`、`base`、`op` 和 `args`。`base` 为刚读到的修订号，过期返回 `stale_revision`。先读取新内容再决定是否仍要修改。发生断开或超时也先读回。每个副本单独启动，同 ID 不共享时钟。脱离工作台使用 `project 路径 --op` 操作文档，普通查询或预览不改源文件。关闭或移除 Studio 后仍可用常规 CLI 构建和测试。

## 构建与复测

`python apps/studio/build.py` 在内存中核对依赖和独立组件。加 `--out 新文件.zip` 可以导出，按包内目录结构解压到同版本引擎根。前端使用浏览器原生模块，测试依赖在 [锁定清单](frontend.lock.json) 与 DevKit 中。默认测试在后台 Chromium 内运行，自动隔离工作台设置。测试前按[测试准备](../../docs/getting-started/source.md#scratch)设置 `$job` 和 `$reports`。下例的 `$games` 是独立副本所在目录，包含 `skyway`。涉及 `ash` 和 `ashold` 的测试另需《灰烬长桥》的两个可信版本。

```powershell
python apps/studio/tests/shell.py --project "$games/skyway" --reports "$reports/shell"
python apps/studio/tests/sessions.py "$games/ash" "$games/ashold" --reports "$reports/sessions"
python apps/studio/tests/location_switch.py --project "$games/skyway" --reports "$reports/locations"
```

首项检查实际画面、数据位置、交互、协作和分辨率。第二项需要两个同 ID 工程副本，检查跨副本拒绝和关掉工作台后 CLI 独立测试。第三项用合成反馈检查换根、不可写目录、并行会话与重启后的实际位置。已构建当前共创版时可加 `--reuse`。在有多块显示器的 Windows 桌面给第一条命令加 `--desktop`，还会短暂打开独立的测试浏览器。它只在自己创建的窗口里移动检查器、修改并撤销参数，随后把工作台移到副屏、拆开层级树、操作右键菜单并停靠回来。没有第二块显示器时记录跳过原因。报告里的 `desktop` 给出实际屏幕尺寸与缩放。浏览器拦截拆窗时，普通用户可以允许当前本机页面打开弹窗。

<a id="navigation"></a>

## 在 3D 场景中自由飞行

按 **V** 或点视口上方的「飞行」。看到青色边框和底部按键提示，就能直接用键盘飞行。转向时拖动左键，松开鼠标仍可移动。再按 V、Esc 或点击「飞行」返回编辑，保留当前观察角度。场景观察只改变开发者视角。

| 操作 | 编辑模式默认值 | 飞行模式默认值 |
| --- | --- | --- |
| 拖动左键 | 选择或变换对象 | 原地转向 |
| W、A、S、D | W 选移动工具 | 前进、左移、后退、右移 |
| Q、E | 平移工具、旋转工具 | 下降、上升 |
| Shift | 配合其他快捷键 | 按住加速 |
| 调整视野 | Alt + 左键环绕，中键或空格 + 左键平移 | 按移动键穿行 |
| 滚轮 | 缩放 | 缩放 |

在「并排」中点游戏画面会交回输入。切出场景、窗口失焦或按 F8 都会结束飞行。标注时请先结束绘制，再按 V。默认导航无需右键，也没有锁住鼠标。环绕和飞行的区分参考 [SuperSplat 的相机模式](https://developer.playcanvas.com/user-manual/gaussian-splatting/editing/supersplat/camera-controls/) 与 [PlayCanvas 的编辑器视口](https://developer.playcanvas.com/user-manual/editor/interface/)。

### 改键

从「编辑 → 快捷键」或右上角齿轮 →「快捷键」打开。搜索动作或按键，点键位进入录入。在高亮处按键或按鼠标键，Esc 取消本次录入。「应用」立即生效，可清除、逐项恢复或恢复全部默认。编辑与飞行可以复用同一键，同一模式的冲突会标红。可在「帮助 → 操作速查」核对当前设置。

可调整场景导航、飞行与变换工具。连续移动使用单键，切换工具可用 Shift 组合。若想按住鼠标临时飞行，可设置「按住飞行」。传统右键方案会把其他键位恢复默认，浏览器手势可能优先处理右键。游戏操作、时间轴、工作台保存及运行键另行保留。

设置使用启动时的 Studio 个人目录，默认在 `userdata/studio/shortcuts.json`。同一目录关联的工程共用键位，重开仍有效，重置布局不会改键。独立开着的其他工作台可重新打开快捷键面板读取最新设置。配置与工程分开保存，CLI 可用 `shortcuts.get` 查询覆盖项。

## 场景与编辑

在「场景」中点实际像素或在层级树选对象。工具栏 Q 平移，W 移动，E 旋转，R 缩放。拖中心方块在屏幕平面移动或均匀缩放，拖轴或圆环做单轴修改。Ctrl 临时吸附，磁铁按钮持续吸附。右侧检查器改精确值，Enter 预览，Esc 取消，回转按钮恢复源值。工具栏可切局部和世界坐标。父级有非均匀缩放时，世界旋转按父子旋转合成，缩放为三个变换后轴长并保留局部符号。斜切无独立可写字段。

- 编辑时默认 F 或双击聚焦，Y 切换正交和透视。模型聚焦框按静态顶点范围估算，变形动画可能越过框。实际选取使用当帧绘制的可见几何。
- 视口右上角的图层菜单可显示网格、坐标轴、碰撞体和玩家边界或视锥，单独隐藏对象和精灵图层。用书签保留不同观察角度。切到「并排」边玩边看。点「匹配当前玩家镜头」只改变观察位置，明确执行「将观察镜头应用到场景」才修改场景草稿。
- 在检查器选择场景名可改相机或已有环境字段。检查器区分场景源值、草稿和实际运行值。游戏脚本、物理和动画可以接管已调整字段。动态创建的对象和生成资源不能直接写回。对资源双击或单击可查看引用和来源。可在 `game.json` 的 `studio.parameters` 中以 `/config/参数名` 为键、含 `label` 的对象为值设置名称。
- 参数改动重新载入开局。先试玩一段，暂停并调参，然后点「重播上次输入」复查先前结果。Ctrl + S 先显示差异。确认后写入场景或 game.json，保留无关字段和预制体继承，备份和记录位于个人工作台的 `history` 目录。保存后重新打包需重新构建。写入前外部修改会使保存失败，草稿保留。打开另一会话核对后重新应用所需部分。多文件写入按文件原子替换，异常时核对后回滚，进程被强制终止时需按记录核对原件。

### 结构化操作

| 操作 | 参数和结果 |
| --- | --- |
| `select`、`tool` | `id` 选择场景对象。`name` 可取 `hand`、`move`、`rotate`、`scale`。 |
| `view`、`bookmark`、`applyCamera` | `view` 按需传 `camera`、`mode`、`space`、`hidden`、`hiddenLayers` 或辅助层开关，空镜头恢复源视角。`bookmark` 传 `name`，可加 `remove: true`。`applyCamera` 明确将镜头加入草稿。 |
| `pick` | `view` 取 `scene` 或 `game`。传设计像素 `point: [x,y]`，可选 `rect: [x,y,w,h]`，返回实际可见 ID、表面、范围和覆盖量。 |
| `play`、`pause`、`step`、`stop`、`drive`、`replay` | `step` 传 `frames`，`drive` 传 `steps`，只收 `key`、`mouse`、`clear`、`advance`。停止保留草稿，`discard` 明确丢弃。调参后 `replay` 复查上段输入。 |
| `edit`、`undo`、`redo` | 单项传 `path` 和 `value`，或用 `restore: true` 复原。成组传 `changes` 数组及 `label`。路径用 `/entities/对象ID/position` 等，默认局部，变换可传 `space: "world"`。 |
| `diff`、`save` | 先读回 `state` 检查 `changes`、`stamp`、`content` 和 `runtimeContent`。保存须传相同的 `stamp` 和 `content`，并按最新 `revision` 执行。 |

离线编辑使用两次 `transaction`。第一步校验基线与范围，第二步显式传入相同修改和预览内容标识再落盘。下例只对指定的《云笺驿站》测试副本操作。

```powershell
$game = "$games/skyway"
$source = python ifscape.py studio project $game --op state --json | ConvertFrom-Json
$change = @{stamp=$source.stamp; changes=@(@{path="/config/speed";value=264})}
$preview = $change | ConvertTo-Json -Depth 8 | python ifscape.py studio project $game --op transaction --args - --json | ConvertFrom-Json
$preview.changes
# 确定需要保存这批修改后执行
$change.content = $preview.content
$change.save = $true
$change | ConvertTo-Json -Depth 8 | python ifscape.py studio project $game --op transaction --args - --json
```

```powershell
python -m unittest discover -s apps/studio/tests -v
python apps/studio/tests/navigation.py --project "$games/ash" --reports "$reports/navigation"
python apps/studio/tests/shortcut_panel.py --project "$games/ash" --reports "$reports/shortcuts"
python apps/studio/tests/input_observe.py --project "$games/skyway" --reports "$reports/input"
python apps/studio/tests/editing.py --skyway "$games/skyway" --ash "$games/ash" --work "$job/editing" --reports "$reports/editing"
```

最后一项使用新的 `--work`，自动另建可写副本与独立构建。覆盖暂停观察、真实拖动、精准调参后重播、保留或放弃、外部冲突、确认写回和重新构建。完成后按批次清理工作副本。

## 回看与标注

先保存需要保留的参数或构图，再试玩并按 F8。时间轴按 60 步一秒记时。拖动白色游标或输入步数，左右箭头单步，I 与 O 设起止，K 定重点，M 添加事件。可以拖绿色区间的端点。「输入」按原顺序定位按下、松开和清除输入。空格播放或暂停，倍速可降至 1/8，循环按钮重复播放这一段。反向定位从开局重建，耗时见时间轴。重开后的帧号配合代次与累计步读取。

在右侧反馈面板选择点、箭头或框，然后在游戏或观察视口标注。点击标记行找回当时的视角。点选表示明确指向，箭头按终点拾取，框选列出当帧可见像素数与候选，可以人工指定。空白处仍保留屏幕坐标。想只保存一帧，点「单帧」并填写文字即可。可保留 56 个标注、32 个事件，标注视图编码合计约 34 MiB，完整反馈包不超过 48 MiB。超限可拆成多条。

点「保存反馈」后复制编号。另一个工作台在相同版本工程的「本地反馈」打开，或从文件导入。原始证据、输入和提案由[本机反馈目录](../../docs/manual/locations.md)保管。打开时核验原件与中间采样。版本或状态不符时仍可查阅原图和文字。接管试玩会从游标位置清除历史按住状态，后续输入形成新录制。原件始终保留。

| 共享操作 | `args` 与作用 |
| --- | --- |
| `drive`、`freeze` | 前者传 `steps` 数组，支持键鼠、`clear` 和 `advance`。后者暂停开始回看 |
| `interval`、`seek`、`step`、`play` | 区间可传 `start`、`focus`、`end`。定位传 `tick`，单步传 `frames`，播放可传 `loop` 和 `speed` |
| `event`、`mark` | 事件传 `label`，可加 `tick` 和原输入 `index`。标注传 `kind`（`point`、`rect`、`arrow`）、`origin`（`game`、`scene`）、设计坐标 `from: [x,y]` 和终点 `to`，可加 `tick` |
| `choose`、`unmark` | 传标注 `index`。框内指定候选另传 `id`，清除选择传 `null` |
| `feedback.save`、`feedback.open`、`resume` | 传 `note` 保存当前区间，传 `ref` 按编号或文件打开，接管不需参数。状态见 `/interval` |

```powershell
python apps/studio/tests/interval.py --skyway "$games/skyway" --ash "$games/ash" --work "$job/interval" --reports "$reports/interval"
```

用有苏醒动作的 Review01 副本。覆盖晚按 F8、区间前已按住、同帧多事件、重开、缩放与留边、两种镜头、空白与遮挡、手动改选、单帧文字、跨会话和两端核验。

## 动态对照

保留原版目录，把[提案](../../docs/reference/feedback.md#逐步比较两份工程)交回本机反馈库。保存意见的页面点「检查新提案」，或从「本地反馈」打开该条意见。用「并排复验」选择可信的提案工程副本。若持有完整包，也可用「导入」。已有原版、意见和副本时可一次打开。

```powershell
python ifscape.py studio open "$original" --feedback "$id" --proposal "$changed"
```

两侧都要通过各自的版本、原输入和采样状态检查。左侧 A 是原版，右侧 B 是提案。同一游标默认表示同一累计步。右栏列出修改说明、运行差异、变化起点和当前字段。点「详情」看人工调整、改动文件与模拟发声。时间轴细金线表示原始时序下发生状态变化的范围。两个独立 WebGL 上下文可能有微小的边缘色差。

- 用视口顶栏的放大镜以原标记为中心同步放大两侧，眼睛按钮切换标注。时间轴的放大镜单独缩放区间。常速、慢放、循环和单步都能使用。需要在场景镜头看原始标注时，定位观察标注会退出并排视图。
- 点「事件对齐」选择检测到的共同数值变化或声音，或分别填入同一动作出现的累计步。提案按显示的差值平移，超出录制时明示无对应画面。「原始时序」恢复同步。变化区间和文件说明始终使用原始时序。
- 选择「原版」「提案」或「静音」独听一个声道。首次键鼠手势后浏览器才能发声。按模拟请求读取对应版本的 WAV，定位到中途时从已播放的偏移继续，慢放会变调。实际发声时间还受绘制、解码与设备影响。
- 时间轴键鼠行下方的粉色短线标记发声变化，点击可恢复原始时序并定位。点「详情」看增益、声像、倍率、时刻等双侧值。点「试听原版」或「试听提案」，从该次发声前 12 步播放至后 30 步，沿用当前速度，保留标记和循环区间。在录制末尾停住画面，让尾音播完这段时间。用 `/interval/compare/measurement/audioChanges` 读取与 [CLI](../../docs/reference/feedback.md) 相同的配对字段。
- 「试玩原版」或「试玩提案」从当前画面接管，新操作仅供体验。F8 或「返回意见」恢复同一条录制和对齐方式。最后按「接受提案」或「继续调整」，填写文字并确认，才会单独保存玩家决定。原件、提案和工程副本保留。接受本身不合并工程。

### 同一会话的协作

`compare.open` 传 `ref` 和 `project`（可信的提案目录），可指定 `buildDir` 和 `noBuild`。`compare.align` 传 `path`、`above` 或 `original`、`proposal` 两个累计步，不传字段恢复原始时序。`compare.sound` 的 `side` 为 `original`、`proposal` 或 `mute`。`compare.takeover` 传要接管的 `side`，`compare.return` 返回，`compare.close` 关闭对照。查询 `/interval/compare` 读取两侧时间、自动测得的事件、文件范围、声音和匹配状态。`capture --view proposal` 取提案干净画面。工作台自动逐步测量重点附近不超过 600 步，较大状态缩短测量窗口，长区间仍可完整播放。详细数值使用 `feedback compare` 分窗。

```powershell
python apps/studio/tests/handoff.py --skyway "$games/skyway" --ash "$games/ash" --work "$job/motion" --reports "$reports/motion"
python apps/studio/tests/compare.py --work "$job/motion" --reports "$reports/motion"
```

第一项新建两款原版和提案，借助检查器做模拟人工调整，写入模拟意见。独立的 `proposal.py` 只接收工程、版本、编号和输出位置，在 CLI 重现并修改两个明确的合成用例。第二项仅导入这批模拟意见，独立检查两侧声音、画面、接管、重新打开及两条模拟决定。复测时使用新目录。源工程不变。

<a id="preview-fps"></a>

## 游戏预览

按 F5 运行，点击视口工具栏的 **FPS**。切换上限时画面会重新采样，可以继续操作。点击空白处或按 Esc 收起面板。勾选「收起读数」只保留工具栏入口。窄视口会自动节省空间，点击仍能查看完整数字。

| 读数 | 含义 |
| --- | --- |
| 提交帧率 | 游戏画面实际提交到视口的频率。约取最近两秒，使用首末两次成功提交的时间差和其中的间隔数。左右对照按一组计，接管时测当前这一侧。 |
| 平均间隔 | 相邻画面提交之间经过的毫秒数。小图从左至右显示各次间隔，越高表示等得越久。它包含等待时间，不能用来估算 GPU 耗时或显示器实际刷新率。 |
| 模拟步率 | 同一采样时间内每秒推进多少步。正常常速约每秒 60 步，四分之一速约每秒 15 步。时间轴和游戏帧号仍按模拟记录，跨代次请看累计步。 |

「自动」沿用原本的绘制节奏。「30 FPS」「60 FPS」和自定义 5 至 60 的整数只设游戏画面上限。自动与 60 在常速下通常相同。性能不足、慢放和浏览器调度都可能使结果更低。输入、声音、自由相机与面板独立更新，单步、定位和截图立即取得当前模拟步的画面。统计界面不会写进游戏截图、录制、提案或正式玩家。暂停、载入、后台及样本不足时显示状态，切回前台后重新采样。

切换上限和收起读数记在本机 Studio 个人目录的 `preview.json`，跟随本次启动位置，重开工程仍有效。选「自动」恢复默认帧率。另一工作台已改写偏好时先取回新值，核对后再切换。也可通过「帮助 → 本次性能」查看当前摘要。

开启本机协作后，可用同一会话读取摘要或临时调整当前页面的上限。用上文的 `$sid` 和 `$copy` 核对工程副本。

```powershell
python ifscape.py studio state --session $sid --copy $copy --full --select /metrics/preview --json
$s = python ifscape.py studio state --session $sid --copy $copy --json | ConvertFrom-Json
'{"limit":30}' | python ifscape.py studio op --session $sid --copy $copy --base $s.revision --op preview.limit --args - --json
python ifscape.py studio op --session $sid --copy $copy --op preview.get --json
```

`preview.limit` 传 0 表示自动。它不改本机偏好，刷新页面会恢复保存值。`preview.get` 读保存值。测量时确认 `connected` 为真且 `metrics.preview.state` 为 `running`。读取 `fps`、`intervalMs`、`stepsPerSecond` 和 `limit`。其余状态的速率为 `null`。`fromMs` 与 `toMs` 是本页时间，`intervals` 为首末提交之间的间隔数，`steps` 为期间的模拟步数。

从源码目录执行下列复测，指定两个新建的独立目录。脚本自行复制《云笺驿站》并生成模拟意见与提案，在独立 Chromium 里分别核对画布提交、运行时绘制、模拟状态、声音事件、后台切换和重开。候选复测可加 `--install 工作包目录 --data-root 测试数据根目录`，需事先将该测试安装的 Studio 与反馈目录都指向此根内的独立空目录。请勿用已有个人设置或真实意见库测试。

```powershell
python apps/studio/tests/preview.py --work "$job/preview" --reports "$reports/preview"
```

## 性能与启动

Windows 上，完整源码的启动脚本是 `scripts/Studio.cmd`。单独安装 Studio 组件后，启动脚本是引擎根目录里和 `Studio.json` 并列的 `Studio.cmd`。双击脚本，或把可信的工程目录拖到它上面。命令行用 `python ifscape.py studio open 工程路径`。保留终端窗口，等待 Web 玩家准备好。独立组件安装后核对 `Studio.json` 的版本与前端文件。需要源码开发时直接使用 Git 检出树，保持工作台和引擎版本一致。

想从不会改动原件的副本开始，使用 `python apps/studio/examples.py --dest "新建的练习目录" --ash "龙醒工程目录"`。不指定 `--ash` 时只准备《云笺驿站》。生成的 `Skyway.cmd` 与 `Dragon.cmd` 使用这一份本机引擎，工程文件保存在对应子目录的 `edit` 中。迁移引擎后请更新本机练习目录 `Open.py` 的相对位置。发行包不含外置游戏工程、练习意见或个人数据。

在「帮助 → 本次性能」查看工作区就绪、选择、修改生效、定位、单路与双路步进、循环、提案载入和玩家释放耗时。表中以毫秒计，次数为本次累计值，中位与最慢值取最近 120 次。开启协作后也可执行 `python ifscape.py studio state --session $sid --full --select /metrics --json`。游戏首次编译与浏览器启动时间单列在开发报告中。

倒退仍从起点重播。相同挂载内容、场景和种子下，工作台可保留已准备的纹理、模型和声音采样。游戏对象、Lua、物理、输入和临时存档重新建立。切换工程、重新核验现场及遇到动态载入的媒体时走完整重建。用 `apps/studio/tests/seek.py` 比较两条路径的模拟状态、声音事件、输入和像素。运行 `apps/studio/tests/handoff.py` 后，使用相同的 `--work` 和 `--reports` 执行 `apps/studio/tests/performance.py --runs 5 --cycles 3`，分别记录单画面、双画面和关闭后资源计数。
