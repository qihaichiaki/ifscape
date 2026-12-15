# 测试与本地发行

在仓库根目录打开 PowerShell，按 [快速开始](../README.md) 准备工具。日常输出放 `reports/local/`。使用脚本串联命令时逐条检查 `$LASTEXITCODE`，失败后停止，保留当前报告与复现输入。

开发报告与独立验收报告分别留在本地 `reports/`、`reviews/`，不提交新报告。需要跨会话保留的结论按[交接规则](../AGENTS.md)提炼到文字记忆。已有 v0.3.0 文件可直接做[离线核对](EXPORT.md)。文末的 v0.1.1 归档导出适用于旧标签。

## v0.4.0 二维实践与普通玩家

两款外置工程的匹配版本、开局操作、关键时点和完整通关路线见[独立验收入口](REVIEW_040.md)。

- 引擎自带 [Lua 小工程](PLATFORM_2D.md#验证)，含宽限边界、离墙、缓存冲刺、下穿、误落地和图集。原生核心用 `build skyway --tests`。用 [timing](CLI.md#比较按键时点)观察前后两步，用 [常速区间](CLI.md#常速检查一段回放)检查实际展示、声音请求和首次加载。
- [平台动作模板](../templates/platformer/README.md)提供一份能调参的通关例子。双端分别跑 `python -B ifscape.py test templates/platformer -p windows` 和 `python -B ifscape.py test templates/platformer -p web`。两份外置工程另见[实践记录](BENCHMARKS.md#practice-040)。
- 已有同版本的两套 `test --report` 时，可用 `python -B tests/paired_reports.py "$reports/windows/tests.json" "$reports/web/tests.json" --report "$reports/parity.json"` 一次核对全部用例、断言、资源释放、快照和末态。摘要文件与同名的 `-cases` 目录一起保留。对应版本、项目、平台与用例集合必须匹配，结果写入新文件。模拟采用 `compare --simulation` 的字段，数值零容差。脚本内容与构建身份须单独核对，图像、声音与实际帧间隔另验。
- 根据改动选择下表的专题检查。先按 [AGENTS](../AGENTS.md) 初始化本批位置。每项使用未占用的子目录，例如 `python -B tests/music_fades.py --work "$job/music" --reports "$reports/music"`。

| 脚本 | 检查内容 |
|---|---|
| [trace_coverage.py](../tests/trace_coverage.py) | 区分字段缺失、显式空值、没有样本和结果被截断 |
| [platform2d_render.py](../tests/platform2d_render.py) | 实际帧的图集、透明闪白、局部光照、离屏裁切和重载 |
| [paced_replay.py](../tests/paced_replay.py) | 指定区间按常速播放，核对前后模拟、跨重置和抓帧 |
| [music_fades.py](../tests/music_fades.py) | 短音倍率、曲目切换、渐变与快进后的声源位置 |
| [audio_balance.py](../tests/audio_balance.py) | 同步触发分组、立体声平衡、离线超限步号与两端的声道峰值 |
| [audio_changes.py](../studio/tests/audio_changes.py) | 反馈对照中的声音差异定位、区间标记和两侧试听 |

### 截取带声音的短片

源码侧可选的[预览脚本](../tests/replay_preview.py)给动作评审用。需要已构建的 Windows 测试宿主、匹配的 Studio、Chromium 和开发机上的 PyAV（本机使用 18.1.1，需能编码 libx264 和 AAC）。PyAV 不随工作包与游戏分发。先按接手指南隔离临时目录，再选新的输出目录。下面的 `$game` 是连续输入的外置工程，省略 `--cli "$cli"` 时使用当前源码和 Studio。

```powershell
python -B tests/replay_preview.py "$game" --cli "$cli" --build-dir "$b" --script finish.json --ticks 1 180 --out "$reports/opening"
```

- 取首尾都包含的 1～900 步，每秒 60 帧。使用偶数宽高，最多 1920 × 1080 个像素。保留原来的按键、鼠标、种子和前缀断言，用 `inspect` 的采样逻辑生成临时输入，替换原有快照与抓帧。拒绝改状态、暂停、重启和切场景命令。每步从游戏帧缓冲取一次图。长片段临时 PNG 可能需要数 GiB，正常结束即清理。
- `preview.json` 记下输入和视频散列、原图按步排列的 SHA-256、音频帧数与编码前峰值。可与另一次 `inspect --capture-at` 的 `captures[].sha256` 对照。MP4 有损压缩，精确像素检查仍用原图。
- 声音取自同次 `--track-audio` 的事件，用 Studio 的监听器和浏览器离线音频上下文重建，接续截入点前的乐曲。调度受浏览器音频块大小影响。首尾各最多 10 毫秒淡入淡出。没有录制桌面、麦克风或系统音频。此片用于观察动作先后和节奏，真实帧间隔用 `--pace` 测，原生削波另用 `--mix-audio` 查。
- 输出目录供本地评审。项目含 `NOTICE.txt` 时一同复制。对外使用前另查游戏和资源的授权范围。

### 普通玩家的真实按键

- Windows 与 Web 的普通游戏 ZIP 可用 [retail_route.py](../tests/retail_route.py)复查。只在可信的本轮产物上运行，使用匹配的引擎与游戏源码。`$game` 是外置工程，`$dest` 是包括 ZIP 与清单的同一打包目录。先按 [AGENTS](../AGENTS.md) 设置新的临时、长期数据替身和报告目录。下面用外置平台游戏首段示例，键位与存档字段按实际工程调整。

```powershell
$route = @($game, '--dist', $dest, '--script', 'firstlight.json', '--until', '288',
           '--expect', '/windroost_v1/unlocked=2', '--resume-key', 'C')
python -B tests/isolated_desktop.py --timeout 100 tests/retail_route.py @route -p windows --reports "$reports/first-win"
python -B tests/retail_route.py @route -p web --reports "$reports/first-web"
```

脚本核对内容身份、压缩包和清单，在空目录解压，检查正式玩家边界。按真实时钟发送键盘操作，再核对首次存档与关闭重开的内容。时间单位是 1/60 秒，`--until` 指输入时长，之后释放还按着的键。限开头连续的纯键盘操作，不能中途改状态。略过原断言、抓图和快照。可多次传 `--expect` 检查存档内的 JSON 字段。结果不能代替固定步回归。

Windows 要求隔离桌面，仅对已核验进程的窗口发消息，不抓桌面图。Web 在独立浏览器上下文用 HTTP 启动，保留页面首屏、到达、重开和可选继续按键后的图。检查 `player.json` 里的输入时刻、`openMs` 与 Web 的 `firstKey`，后者记录 DOM 事件处理区间与下一次动画回调，不等于设备到屏幕延迟。再次按键后的实际房间需结合图或另一处存档核对。

## v0.3.0 路径与双端基线

先按[文件位置](LOCATIONS.md)隔离设置与玩家数据。使用干净的工程副本，双端都运行一遍。以下示例的 `$example` 指向《云笺驿站》副本，`$old` 指向只读的 v0.2.0 发行目录。

```powershell
$env:IFSCAPE_HOME = (New-Item -ItemType Directory "$job/profile").FullName
python -B -m unittest discover -s tests/cli -v
$w = python -B ifscape.py build $example -p windows --dev --json | ConvertFrom-Json
if (!$w.ok) { throw $w.error.message }
$b = python -B ifscape.py build $example -p web --dev --json | ConvertFrom-Json
if (!$b.ok) { throw $b.error.message }
python -B tests/path_players.py --bin $w.bin --web $b.bin --project $example --old $old --report "$reports/paths.json"
```

用原标签随附工具复测旧录制和合成反馈，见[玩家边界](PLAYER_BOUNDARIES.md)。比较模拟时，先在旧版隔离源码目录运行 `test $example -p web --report "$reports/paired/skyway/web/before.json"`。再在新版本下换成 `after.json`。另测 windows。用 `python tests/project_parity.py "$reports/paired" --project skyway --report "$reports/parity.json"` 核对各用例的版本、断言、全部快照和终局。可重复传 `--project`，名称对应配对目录。两个同 ID 副本应分别命名。

## v0.2.0 共创

本节只在 v0.2.0 的独立源码副本中执行。v0.3.0 的普通回放改用测试宿主，见[完整批次](#v030-evidence)。

按 [AGENTS](../AGENTS.md) 初始化本次 `$job`、`$reports` 和临时环境。只想复测现成发行包时，用下列命令检查两款游戏的普通版与开发版、四条旧录制和协作流程。各个脚本先校验清单，解压到临时目录。反馈测试会编译独立副本并替换其中的规则，副本不用于发行。

```powershell
$dist = 'dist/v0.2.0'
python -B tests/script_packages.py --dist $dist --reports "$reports/examples"
python -B tests/legacy_inputs.py --old dist/v0.1.1 --dist $dist --reports $reports
python -B tests/playtest.py --dist $dist --work "$job/proposals" --reports "$reports/beta" --jobs 8
python -B tests/playtest_boundaries.py --dist $dist --reports "$reports/beta"
```

没有旧包时可以跳过 `legacy_inputs.py`，该次复测便不包含旧录制的跨版本结论。小模板脚本改动和故障回退见[脚本指南](SCRIPTING.md)，反馈转交见[玩家操作](FEEDBACK.md)与[命令行复现](FEEDBACK_CLI.md)。单独复测实验时用 `tests/experiments.py`。实验只说明从开局重放与两个实例对照的代价。

倒带与双实例实验默认要求同端重复画面的 RGBA 逐像素相同。发行批次显式传入 `--allow-rounding`，沿用脚本示例的边缘采样容差。透明度必须相同，每个 RGB 通道最多差 1，整帧平均通道差不超过 0.0001 / 255。报告分开记录逐像素相等次数、变化像素数和最大差值。两种模式下模拟状态都须精确相同，原始图片和包清单仍按 SHA-256 逐一核对。

### 长局与累计步数

本机的[长局补测](../reports/v0.2.0/SUPPLEMENT.md)与主批次共用同一批开发体验包和普通玩家。以下为附加检查，不计入构建性能测量。脚本中的 `client`、`Driver` 和 `cli` 见[反馈测试](../tests/playtest.py)与[玩家操作](../tests/playtest_driver.py)。从源码复测时用独立目录重新构建，给每条路线使用新的玩家、反馈目录和临时存档。

1. **连续试玩**　在四个开发玩家中分别完成一次操作，暂停、单步、输入中文、保存并继续。按现实时间运行五分钟，每 30 秒观察一次逻辑帧、绘制、音频和资源，再次保存。用相同工程在另一端按 ID 依次重放两条反馈。确认两条记录各自独立，运行中逻辑帧和渲染帧不断增加，资源计数稳定，退出后引擎资源归零。
2. **快速推进**　从暂停状态以 `step` 送入固定步。以下每段按下指定键，步进后松开。《云笺驿站》依次向右 62 步，空走 5,958 步，R 一步，向上 33 步，空走 4,902 步，R 一步，向右 57 步。《潮汐花园》依次按 1 一步，空走 6,100 步，Z 一步，空走 4,301 步，按 2 一步。在空走段不按任何键。
3. **跨端核对**　余下的时间以每段至多 5,000 步空走到累计 36,017 步或 215,999 步。按 F8 打开面板，按 F7 单步一次，输入中文并保存。对端的 `feedback replay` 应复现原始版本、场景帧和累计步数。两次重开后，飞艇的两个场景帧分别为 25,061 和 205,043。后者再继续超过 216,000 步，检查新反馈不能保存、已保存的原件未变、草稿仍可读。此法只考察加速后的逻辑步和交接，不等同于连续运行一小时。

<a id="v030-evidence"></a>

## v0.4.0 完整批次

在 Windows 桌面准备 OpenGL 3.3、音频设备、Chrome 或 Edge、开发与 Web 工具链。按 [AGENTS](../AGENTS.md) 创建本次 `$job`、`$reports` 与临时环境。设置 `$lumen`、`$dragon`、`$earlier` 分别指向《星灯回路》《灰烬长桥》龙醒版与上一版的可信副本。外置游戏不会写入仓库。使用干净的提交。

```powershell
$options = @('--project', $lumen, '--ash', $dragon, '--ash-old', $earlier,
             '--work', "$job/run", '--dest', "$job/run/dist", '--reports', $reports, '--jobs', 8, '--desktop')
python -B tests/release_batch.py @options --list
python -B tests/release_batch.py @options
```

[批次入口](../tests/release_batch.py)核对同一提交和工程身份，创建七份副本。原生窗口消息仅发往测试启动的子进程。`--desktop` 在 Windows 检查真实显示区域。连接两块屏幕时会打开临时的可见 Chromium，把工作台与拆出的面板放到不同屏幕，测试选择联动、跨窗口编辑、撤销和找回。只捕获自身网页内容。单屏时记录跳过。需要全程无头运行 Studio 测试时去掉此选项。

旧输入默认取 `dist/v0.1.1`、`dist/v0.2.0`、`dist/v0.3.0`、`reviews/Ifscape-v0.1.0-review` 与 `reports/v0.1.2/iteration`。换位置分别传 `--old`、`--previous`、`--studio-previous`、`--review` 与 `--iteration`。共享开发依赖另传 `--kit`。三版发行物与原始录制按清单核对。历史工程和迭代报告参考对应标签及[测量方法](ITERATION.md)。不要用新生成的画面替代旧原图。

每条命令单独记录到工作目录的 `logs`。失败先核对输出。`--start` 和 `--end` 选择闭区间，适合已具备全部前置输入的同批复测。已有输出要求空目录的步骤须用新批次。版本、输入或提交改变时换新位置。性能测量期间避免其他编译与图形任务。持续运行默认 1200 秒，每 60 秒采样。缩短的试跑不能替代完整交付。

| 步骤 | 复查目标 |
| --- | --- |
| build 至 showcase | 回放宿主、共创、正式 ZIP 和合集的独立启动、通关、开发入口边界、原图与包内容 |
| paths 至 boundaries | 临时用户根、历史数据读取与旧版配套复现、七个工程双端回放、旧录制、共创转交 |
| alpha 至 soak | 脚本错误与热改、增量构建、升级、模板、渲染、资源释放、实时输入与长期运行 |
| documents 至 launch | 文档模型、实际窗口交互、同 ID 副本、换根、飞行与改键、观察编辑、回看、定位、提案对照、性能和可试玩入口 |
| source 至 verify | 无工作台离线恢复、安装组件、交互报告与[最终校验](EXPORT.md) |

### v0.3.0 原包升级

`upgrade030` 需要本批 `players` 生成的正式包、共创包和测试宿主。前版 `--previous` 参数沿用 v0.2.0，保留既有旧录制和同目录升级检查。单独执行[本次升级](../tests/upgrade_studio.py)时，直接给脚本的 `--previous` 指向 v0.3.0。

```powershell
python -B tests/release_batch.py @options --start upgrade030 --end upgrade030
# 或单独指定已建好的包，报告放新目录
python -B tests/upgrade_studio.py --previous dist/v0.3.0 --hosts "$job/run/hosts" --dist "$job/run/dist" --reports "$reports/standalone/v030" --jobs 3
```

- 依据 [v0.3.0 清单](../tools/evidence.py)核对 SHA256SUMS、Source、Studio、Review 和使用的玩家包。脚本自动在临时 Win32 桌面运行，使用独立源文件副本、构建目录和玩家数据。
- 《汐光游记》两端分别在原版正式包用普通按键通关。Windows 两份解包副本关联同一临时数据根，Web 在同一临时来源切换页面。新版正式包重开，按 M 应反转旧偏好并保留成绩。
- 《云笺驿站》在原版工作台保存布局，新版第一次启动时检查无个人键位文件、默认 V 和旧布局。两个 Windows 共创包各保存一份模拟意见。CLI 和工作台按旧编号读回原件，错版复现必须被拒。同一工程、同一构建目录升级后，用匹配版本在双端重放各自的意见。
- 《汐光游记》和《风铃谷》的四份旧录制只交给双端测试宿主，各版本各跑一次。同端升级精确比较，跨端容差 0.0001。旧宿主从原 Source 重建，必须匹配原始内容身份。程序字节另与原 Review 的散列对照。批次只保存最小结果和校验数据，入口为 `studio/v030/upgrade.json`。

### Windows 隔离运行

`python -B tests/isolated_desktop.py --check` 检查 Python 及子进程是否进入独立 Win32 桌面。运行可信的测试脚本时，用 `python -B tests/isolated_desktop.py --timeout 180 路径/脚本.py 参数`。脚本启动后只向自己创建的游戏窗口发送消息。包装器不会切换输入桌面，按 250 毫秒间隔检查输入桌面，超时会停止本次测试进程组。文件、网络和音频仍共享，继续使用独立玩家副本与进程级 `IFSCAPE_HOME`。

包装器调用 [CreateDesktopW](https://learn.microsoft.com/zh-cn/windows/win32/api/winuser/nf-winuser-createdesktopw) 创建临时桌面，通过 [STARTUPINFOW.lpDesktop](https://learn.microsoft.com/zh-cn/windows/win32/api/processthreadsapi/ns-processthreadsapi-startupinfow) 指定测试进程的桌面。正式开始前再启动一个普通子进程，分别比较线程所属桌面和 [OpenInputDesktop](https://learn.microsoft.com/zh-cn/windows/win32/api/winuser/nf-winuser-openinputdesktop) 返回的输入桌面。未通过时不启动游戏。

此模式适用于启动、按键、存档和退出检查。Windows 的窗口截图可能读取输入桌面的同一区域，因此 `retail.py` 和 `showcase.py` 在非输入桌面拒绝截图。需要正式包画面时，由使用者主动在输入桌面运行，并保持目标窗口完整可见。采集前后检查归属、前台、位置和上层遮挡，失败的帧不落盘。测试宿主从自己的渲染结果抓帧，其画面不能充当正式包的原图。

### 《风铃谷》实时路线

[固定步基准](../games/vale/tests/journey.json)保留经过塔柱的碰撞、鼠标操作和错误演奏。普通包的[实时路线](../tests/vale_route.py)按 W、D、A、D、W、S 依次移动，计划按住 84、240、480、240、240、162 步。每次松开留 21 步减速，在可交互距离内停下，避开塔柱。依次敲响潮铃、枫铃、雪铃，再回到云门用数字键 3、1、2 完成合奏。

已有本批的普通包和测试宿主时，可在完整报告目录之外分别诊断。`timing` 只向匹配的 Windows 测试宿主发送回放。取固定步基准到 `end` 的原输入段和实时路线，分别将首次 W 的松开时间从提前 9 步到延后 9 步逐步改变，另加四组多键扰动。记录两条路线各个样本的结局、敲铃顺序、救援和附近交互点。

```powershell
foreach ($mode in 'timing', 'solo', 'parallel') {
    python -B tests/vale_route.py --mode $mode --hosts "$job/run/hosts" --dist "$job/run/dist" --reports "$($reports)-vale/$mode"
    if ($LASTEXITCODE -ne 0) { throw "Vale $mode failed" }
}
```

`solo` 依次运行两端普通包，`parallel` 在独立临时目录并行运行，`schedule.json` 给出进程重叠时长。Windows 诊断调用 `tests/retail.py --game vale --platform windows --input-only`，验证普通按键、成绩、重开和静音，参考帧仅由测试宿主产生。Web 验证普通包的实际画面。完整批次的 `retail` 仍需两端普通包的原图和分别生成的参考帧。

`retail/vale-{windows,web}/play.json` 逐键记录计划步、发送时刻及累计抓图开销。无按键按住时采图，采图时间从下一段输入计时中扣除。三次敲铃检查左上角已完成图标和未敲响的铃。云门检查合奏面板和顺序，结局另查通关画面、参考帧和存档。能识别的错误阶段记为 `route`，画面不可读或与参考不符记为 `image`，存档不符记为 `save`。无画面的诊断若缺少通关记录，只能记作 `unconfirmed`。检查失败后不重复按键或更换成功帧。若画面可安全采集，保留操作前、失败时和稍后的诊断帧，便于查找延迟显示。

### 工作台位置、飞行和个人键位

带齐上文批次输入后可在新批次单跑 `python -B tests/release_batch.py @options --start locations --end shortcuts`。这三步自行构建所需的 Web 开发玩家，使用无头浏览器和一次性个人设置。日常只测单项时也可直接运行以下脚本。

```powershell
python -B studio/tests/location_switch.py --project games/skyway --build-dir "$job/skyway/web-dev" --reports "$reports/standalone/locations" --jobs 3
python -B studio/tests/navigation.py --project $dragon --build-dir "$job/ash/web-dev" --reports "$reports/standalone/navigation" --jobs 3
python -B studio/tests/shortcut_panel.py --project $dragon --build-dir "$job/ash/web-dev" --reports "$reports/standalone/shortcuts" --jobs 3
```

- `locations` 使用两份模拟库，检查正在运行的会话、未保存文字、切换时机、跟随位置冲突和恢复。关联玩家另见 `paths`。
- `navigation` 在 3D 副本上按 V 飞行，W 前进，左键拖动转向。验证失焦、切换面板和 F8 会清除按住的输入。游戏录制和编辑镜头分别核对。
- `shortcuts` 检查默认右拖无效、冲突禁止保存、重开后键鼠操作生效、传统方案和恢复默认。

批次逐项登记五张原图的 SHA-256，在 `shortcuts` 结束时和离线核验时核对报告、内容身份、行为及原图归属。单跑脚本只产出各自的结果，不补记批次截图。缺报告、错图和换版的负例见 [test_studio_evidence.py](../tests/cli/test_studio_evidence.py)。

`studio/tests/handoff.py` 让工作台内的作者操作与独立提案进程通过模拟意见编号交接。提案进程执行两个可重复的预设改动，便于核对修改范围、不同分支与声音。用户认可和创作判断留给真人。`studio/tests/compare.py` 复测对照、切换、决定和按编号重开。交付之外需要可持续试玩的入口时，指定新目录重新生成，保留其独立测试数据。

```powershell
python -B studio/examples.py --skyway "$job/run/games/skyway" --ash "$job/run/games/ash" --work "$job/run/handoff" --reports "$reports/studio/motion" --dest $playgrounds
python -B studio/tests/launch.py --examples $playgrounds --reports "$job/launch-check"
```

## 改一个游戏时

```powershell
python ifscape.py validate tide --json
python ifscape.py test tide --headless --json
python ifscape.py test tide -p web --json
python ifscape.py screenshot tide --script visual/reef.json --out reports/local/windows.png
python ifscape.py screenshot tide -p web --script visual/reef.json --out reports/local/web.png
python ifscape.py compare reports/local/windows.png reports/local/web.png --mean-rgb 3
python ifscape.py benchmark tide --script visual/reef.json --render --warmup 120 --frames 900
```

用 `test` 检查玩法，用 `inspect --select /state` 读取关键结果。测试按文件名扫描项目 `tests/*.json`，嵌套的视觉用例需显式指定。默认 Windows 纯逻辑脚本不创建窗口。带 `capture` 的脚本执行真实渲染。Web 自动化运行真实无头浏览器与 WebGL 2。截图 PNG 从实际帧缓冲读出。字节相同可用 SHA-256 验证，跨后端建议同时看状态和原图。

- 设计输入序列、初始场景与种子。让回放通过正常操作达到目标，在关键帧添加 `snapshot` 和 `assert`。用 `tap` 时记入按下与释放两帧。参考 [九珠通关](../games/tide/tests/win.json)、[九羽通关](../games/vale/tests/feathers.json)。
- 保存一份基线和改动后的 `--report`，用 `compare` 限定路径、误差与输出条数。不要用 `--set /state` 直接设置通关结果。实际游玩可录制，见 [实时指南](LIVE.md)。
- `test` 的套件报告给出用例摘要和各个 `cases[].report` 的完整路径。检查 `ok`、`errors`、失败断言的实际值、脚本位置和最终帧。`released` 应在会话关闭后归零。资源计数衡量引擎持有的文件、PCM 和图形对象，不能替代系统内存分析。
- 一次性修改配置可以用 `--set /config/...`，场景与资源改动可在原生开发玩家按 F5 或使用 Web 的 `patch` 验证。C++、字形集合或 Web 预加载内容持久化变更需重新构建。

## 改引擎或工具时

```powershell
python ifscape.py build tide --tests --json
python -m unittest discover -s tests/cli -v
python tests/cli/integration.py --jobs 8 --summary-dir reports/local/templates
python tests/tutorial.py --jobs 8 --reports reports/local/tutorial
python tests/tooling.py --reports reports/local/tooling
python tests/runtime_edges.py --reports reports/local/runtime --jobs 8
```

`build --tests` 运行 C++ 断言。故意损坏候选场景的负例会向 stderr 输出保留旧场景的诊断，最终应按退出码和 `checks` 判定。`integration.py` 从两个模板在仓库外生成独立项目，测试中文路径、错误码、标准输入、即时查询、录制、关闭后重新链接和解压后图像与状态。`tutorial.py` 编译开发指南中的 C++ 和程序化模型。`tooling.py` 包括 CLI 单测与四款游戏的美术复现。`runtime_edges.py` 编译独立小项目，检查双端休眠体、传感器、混合场景残影、错误回退、20 次重置与释放。

改构建系统时，重点看 `templates/summary.json` 中 `incremental` 的文件名、父目录大小写和丢失的 Web 链接产物。改输入系统时，生成单包后运行下方 `input_edges.py`。Windows 测试只给本次创建的隐藏窗口发送消息，浏览器使用真实页面的键盘和指针事件。输入测试还会直接调用 EXE，检查同批次报告、回放与 PNG 的冲突拒绝行为。

### 渲染和重载回归

```powershell
$work = Join-Path $env:TEMP ("render-" + [guid]::NewGuid().ToString("N"))
python tests/render/fixture.py $work --jobs 8
python tests/render/check.py $work --report reports/local/renderer/verification.json --screens reports/local/renderer/screenshots
```

`fixture.py` 创建独立工程，包括同一模型的 GLB、外部 glTF、内嵌 glTF、正交投影及其他变体。`check.py` 逐像素验证转换，检查光影、骨骼、材质、图集与排序的实际变化。在可丢弃的副本中注入坏配置、缺失实体、坏图像、坏模型与着色器编译错误，要求原会话继续接受输入、保留 GPU 对象数和图像。编辑引擎后可在同一工作目录加 `--reuse` 重编译。该目录包含测试构建和截图。

### 基础探针

`python tools/toolchain.py windows` 和 `python tools/toolchain.py web` 构建同源最小程序。`python tools/test_probe.py` 比较实际像素和逻辑位置，默认写入 `reports/local/platform`。可用 `--reports` 另选输出目录。

## 分开验证测试宿主与最终游戏

完整流程用上方批次。以下展示其中的打包顺序，各阶段共用同一套构建与报告目录。`$games` 含七个可信副本，名称与批次入口一致。`$lumen` 指向其中 `lumenrelay`，`$review` 指向原版验收目录。为每次运行选择新目录。

```powershell
$work = "$job/build"
$hosts = "$job/hosts"
$dist = "$job/dist"
python tools/release.py build --fresh --work $work --dest $hosts --reports $reports --jobs 8
python tests/acceptance.py --dist $hosts --reports $reports
python tools/release.py examples --fresh --work $work --dest $hosts --reports $reports --jobs 8
python tests/script_packages.py --dist $hosts --reports "$reports/examples"
python tests/compatibility.py --project $lumen --review $review --work "$work/lumenrelay" --dist $hosts --reports $reports --jobs 8
python tools/release.py players --fresh --work $work --dest $dist --hosts $hosts --lumen $lumen --reports $reports --jobs 8
python tests/retail.py --dist $dist --hosts $hosts --projects $games --previous dist/v0.2.0 --reports $reports
python tools/release.py collect --work $work --dest $dist --reports $reports --jobs 8
python tests/showcase.py --dist $dist --reports $reports
python tests/input_edges.py --dist $hosts --reports $reports
python tests/recording.py --dist $hosts --reports $reports
python tests/realtime.py --dist $hosts --reports $reports
```

正式游戏按真实玩家输入复查。自动化回放、输入边界、基准和重复测量都用 `$hosts`。`tests/retail.py` 核对包身份、快捷键、参数、依赖、实体文件和存档重开。`collect` 以已验证画面为封面，复制正式玩家，`showcase` 从压缩包检查启动器、页面与离线资源。

《汐光游记》的 `win.json` 仍用于固定步回归。正式包键鼠测试使用 `tests/retail.py` 的 `tide_route`，在第二关略早冲过水母，再下潜拾珠。两端 `retail/tide-<平台>/play.json` 的 `events` 记录计划步与实际发送毫秒。Windows 的 `timing` 是额外检查，在同身份测试宿主上用 0 至 95 号种子将每组按键提前或推迟至多一步，约十分之一的同组按键拆到相邻步。逐条检查通关和九颗汐光珠。正式包始终只用实际键鼠事件，另验结算画面、静音和成绩重开。

单包用 `python ifscape.py package 游戏目录 -p windows --dest $dist`，浏览器改为 `-p web`。详见[玩家边界](PLAYER_BOUNDARIES.md)。[离线验证](DEVKIT.md)使用交付 Source 和共享依赖恢复、构建和重放。测试中请勿写入已交付目录。

## v0.1.1 三款游戏升级回归

需要原有 `dist/` 下的 v0.1.0 单包和清单、外部项目及独立验收资料。在 v0.1.1 的单独源码副本中按该版流程打包示例。使用下列三款游戏的基准命令，随后再生成对照页。`$dist`、`$reports` 和 `$work` 仍为本次新建批次。完整长测期间不要同时跑其他测试或构建。

```powershell
$g = (Resolve-Path '../ifscape_games/LumenRelay').Path  # 示例，按实际外置工程位置调整
$audit = Join-Path (Get-Location).Path 'reviews/Ifscape-v0.1.0-review'
python tests/compatibility.py --project $g --review $audit --work "$work/lumenrelay" --dist $dist --reports $reports --jobs 8
python tests/upgrade_build.py --project $g --reports $reports --jobs 6
python tests/upgrade_parity.py --old dist --lumen-old "$g/dist" --lumen $g --dist $dist --review $audit --reports $reports
python tests/benchmark.py --dist $dist --reports $reports --runs 3 --lumen $g
python tests/soak.py --dist $dist --reports $reports --progress "${reports}-progress" --lumen --seconds 15 --interval 5
```

- `compatibility.py` 读取外部源文件并在临时副本中构建。两端都检查六关、原版录制、画面、进度和音频，再核对构建前后的源文件散列。`--verify-only` 可复用已有单包，证据输出应另选目录。
- `upgrade_build.py` 需本地 Git 标签 `v0.1.0`。从标签导出旧引擎，对临时副本先构建旧版，再用新引擎在两个旧目录直接构建。检查错误复用被拒、目录保留、CMake 指向当前引擎以及升级前后六关结果。
- `upgrade_parity.py` 从 ZIP 独立解压，两版分别重放同一脚本。按序逐一比较所有快照、最终状态、断言、截图名称与帧号。状态采用 `--simulation` 的字段范围，数值容差为零。颜色情况见下节。原版和新版故意表现不同的六个用例，单独查阅 [修复对照](../reports/v0.1.1/FIXES.md)。
- `soak.py` 使用正常时钟，同时运行三组 Windows / Chrome 进程。按设定间隔检查帧号、渲染次数、会话代次、音频激活、玩法状态、诊断与资源计数，结束时截取真实画面并检查释放。上方命令复测启停。运行观察可另选报告目录，用 `--seconds 1200 --interval 60` 采样 20 分钟。无外部包时去掉 `--lumen`，仍可对两个内置游戏长测。
- 完整归档还汇集 `platform/`、`runtime/`、`renderer/`、`templates/`、`tutorial/`、`devkit.json` 及首轮复现证据。已交付的 `reports/v0.1.1/` 和旧版历史只作参照，日常复测请另选目录。

## 如何判断两次截图的差别

文件传递和解压用原始 SHA-256。新渲染的画面即使输入和状态相同，也可能在少量像素上相差一个颜色级。先检查种子、帧号与 `compare A.json B.json`，再用 `compare A.png B.png --mean-rgb 0.001` 查看平均通道差、最大通道差、变化像素数和差异包围盒。重点核对交互物、按钮和字符，避免整图平均值掩盖局部错误。Windows 与 Web 分属不同图形后端，跨端验收另用 `--mean-rgb 3`。阈值以两款样例和本机实测为依据，新增项目应自行选取基线。

## 导出或核对已归档版本

以下步骤核对最初的离线发行物，需要在独立目录使用归档中的原始历史和报告。GitHub 上的同名标签保留了源码，但已移除验收文件，提交号也随之改变。详见[提交号对照表](HISTORY.md)。

在干净的 Git 工作区检出本地标签 `v0.1.1` 的提交。若在原目录中新建了游戏，可在临时目录单独克隆该标签进行导出，保留原工作区。`dist/v0.1.1/` 中应已有和该版本的测试记录逐字节相同的六个独立游戏包、两个合集包与可选开发依赖包。下面命令会检查归档 CRC、SHA-256 和原始 PNG，导出源码与离线对照页，生成 `SHA256SUMS.txt`。如已有同名不同内容的文件，导出会停止。另选 `--dest` 时先把待核对 ZIP 放入该目录。

```powershell
python tools/export.py --ref v0.1.1 --dest dist/v0.1.1 --devkit
python tests/offline.py --kit dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip --source dist/v0.1.1/Ifscape-v0.1.1-Source.zip --reports reports/local/source-check --jobs 8
```

第二条命令直接从刚导出的源码 ZIP 复测，报告中的 `source.sourceSha256` 对应交付清单。归档内置的 `devkit.json` 记录封版前的 Git 导出测试。若仅持有源码 ZIP，从开发依赖安装步骤或普通构建开始，无需 Git 导出。
