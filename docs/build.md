# 构建、快速迭代与交付

在源码根目录运行以下命令。使用 Windows 工作包时，把 `python ifscape.py` 换成 `.\Ifscape.Cli.exe`。工程参数可以是游戏目录的绝对路径。只在受信任的工程上构建和运行。

```powershell
$p = '..\MyGame'
python ifscape.py validate $p --json
python ifscape.py build $p --platform windows --dev --json
python ifscape.py build $p --platform web --dev --json
python ifscape.py test $p --platform windows --headless
python ifscape.py test $p --platform web --headless
python ifscape.py package $p --platform windows --dest ..\deliveries
python ifscape.py package $p --platform web --dest ..\deliveries
```

## 用现有工程启动独立试验

先在工作台保存修改，再用可信的工程目录或 `game.json` 路径新建一款独立游戏。`--from` 只读选中的磁盘版本，预演不会写入目录、存档或最近工程。可直接创建，也可要求与预演完全一致。

```powershell
$plan = python ifscape.py new '..\蓝港 试验' --from '..\MyGame' --preview --json | ConvertFrom-Json
if (-not $plan.ok) { throw $plan.error.message }
$plan.included
$plan.omitted
```

核对原工程、目标、文件与授权范围后，在同一终端运行第二段。

```powershell
python ifscape.py new '..\蓝港 试验' --from '..\MyGame' --expect $plan.token --json
if ($LASTEXITCODE -eq 0) { python ifscape.py validate '..\蓝港 试验' --json }
```

- 默认复制 `assets/`、`scenes/`、`src/`、`tests/`、`art/`、`docs/`、`licenses/`、封面、常用说明与授权文件。`game.json` 仅替换 `id` 和 `title`。附加 `--without-art` 可跳过 `art/`，预演和正式创建都要指定。请单独核对其中的授权、项目插件、自定义目录和脚本里的绝对路径。
- `included` 按顶层项目列出文件数和字节数。`omitted` 列出范围外的普通顶层名称。`ignored` 仅计数隐藏项、私有项和临时文件，保留 `.gitignore` 和 `.gitattributes`。存档、反馈、工作台历史和 Git 仓库不会复制。个人数据请始终放在创作目录以外。
- 新存档 ID 自动分配，不读取相邻工程或最近列表。显式 `--id` 不能沿用来源 ID，也不能命中当前存档根目录下的已有位置。其他未打开工程仍可能使用你手填的 ID，推荐自动分配。Windows 会在同一卷核对临时副本和源文件内容，再一次性发布到空闲路径。预演后遇到修改、链接、同名目录或存档冲突时，请检查冲突并重新预演。
- 建立副本不会构建或运行代码。验证通过后，在新工程上运行项目回放。若要搬迁同一个游戏并继续使用旧存档，请保留原 ID，另行迁移工程和个人数据。

## 作品设置

在工作台保存草稿，回到若境中心的「我的工程」，选中工程后点「作品设置」。修改项目名称、设计分辨率、程序图标、封面、快捷键或渲染器。先预览改动，再保存。作品名称独立于工程文件夹和存档 ID。内置游戏与模板请先「从此新建」。

命令行只接受选定的工程目录或 `game.json` 路径。省略修改选项只读现有设置。携带修改选项时默认返回预演，`changes` 给出逐项差异，`files` 列出要写的文件，`--images` 可选返回两幅 PNG 小图。`--expect` 能锁定读到的 `revision`。

```powershell
python ifscape.py hub player '..\MyGame' --json
$plan = python ifscape.py hub player '..\MyGame' --title '雾港' --width 1600 --height 900 --fullscreen on --json | ConvertFrom-Json
if (-not $plan.ok) { throw $plan.error.message }
$plan.changes
```

确认差异后，在同一终端重复选项并传 `--apply`。预演后修改过设置、原图或目标文件时，请重新预览。

```powershell
if ($plan.token) {
    $saved = python ifscape.py hub player '..\MyGame' --title '雾港' --width 1600 --height 900 --fullscreen on --apply $plan.token --json | ConvertFrom-Json
    if (-not $saved.ok) { throw $saved.error.message }
    $saved.backup
}
```

可用 `--icon` 和 `--cover` 选择本地 PNG、JPEG 原图，图标另接受 ICO。输入限制为 16 MiB、长边 16384、总计 33,554,432 像素。图标缩放后用透明边缘补齐，在 `assets/icon.ico` 生成 16 至 256 像素的十种尺寸。工程库封面居中裁切为 960 × 540，保存到 `cover.png`，不会打入玩家包。请使用有权分发的素材。

```powershell
python ifscape.py hub player '..\MyGame' --icon '.\art\mark.png' --cover '.\art\key.jpg' --json
```

通过若境中心或命令行构建 Windows 游戏时，资源管理器的「文件说明」「产品名称」和游戏窗口共用作品名。程序文件名、内部名称和存档目录仍取工程 ID，文件与产品版本取引擎版本。预编译 Lua 播放器和源码编译的 Lua、C++ 游戏使用同一套字段与图标。仅更改作品名或图标，源码增量构建只需重新链接。更改封面或分辨率不触发链接。手动调用 CMake 可独立编译通用宿主，保留引擎默认文件属性。

`--fullscreen on` 允许 Windows 玩家按 F11 切换全屏，初始窗口仍会按桌面可用空间缩放。`--screenshots on` 允许按 F10 保存截图。`--pixel-art on` 为 2D 贴图使用像素画采样。`--renderer` 和 `--textures` 对应下文的 Windows 渲染与纹理选项。切换分辨率后请检查 HUD、镜头和回放坐标。已启动的工作台请重新打开，已导出的游戏需重新构建。

每次保存前会在工作台历史目录留存原稿。可点「撤销上次保存」，或用 `hub player '..\MyGame' --undo 保存记录ID` 预览后再加 `--apply` 确认。保存记录 ID 取自 `receipt` 或重新读取时的 `lastReceipt`。撤销仅在三个文件仍匹配时可用。遇到 `rollback_conflict` 请保留现状，将报错 `path` 内的原稿与工程中对应文件核对后再恢复。

## 改一次内容要做多少工作

想从一个资源追到它的场景和实机使用位置，见[查找引用与核对实机资源](asset-audit.md)。检查同步渲染、逻辑与阶段耗时，见[Windows 原生帧分析](frame-profile.md)。

- 默认的测试播放器、`--dev` 共创版与 `--release` 正式版分开保存。同一套源码、平台、模式中的多个工程可以共享引擎编译结果。显式 `--build-dir` 或 `--clean` 建立独立构建。
- 同时构建不同工程时，只有一份构建会改写共享引擎库。引擎就绪后，使用相同源码和工具配置的工程可以同时编译和链接游戏。`work.engine.waitMs` 记录等待时间，`work.engine.reused` 为 `true` 表示本次借用了其他工程正在使用的引擎结果，跳过了引擎构建。若等待期间修改了引擎，请保存修改后重试。同一工程的同一输出目录仍只能由一份构建写入。
- Windows 源码版的日常共享构建会复用相同工具环境下的 MSVC 检测结果，并在各自的模式内共享窗口入口和 Lua 宿主。新 Lua 工程仍会生成专属图标与版本资源，链接独立的可执行文件。新 C++ 工程还会编译自己的源码和适用的预编译头。自带 Lua 播放器的工作包继续免编译器运行纯脚本项目。
- 带 `src/*.cpp` 入口的工程可以在 `src/` 及子目录放置辅助 `.c` 模块。从 C++ 调用时请用 `extern "C"` 声明相关函数。构建系统会在添加、移除文件时更新模块清单，并分别按 C 和 C++ 编译。C++ 预编译头只供首行直接包含 `<ifscape/ifscape.hpp>` 的 C++ 源文件使用。纯 Lua 工程没有 C++ 入口，不编译单独放置的 `.c` 文件。
- Windows 编译失败时先看 `error.message`。识别到编译器输出后，`error.diagnostics` 按出现顺序保留最多 6 条不同的错误。`stage=compile` 按 `file` 和从 1 开始的 `line`、`column` 定位，只有编译器报告列号时才有 `column`。`scope=project` 相对游戏目录，`engine` 相对引擎源码根目录，`reported` 沿用编译器路径。路径可能受 `#line` 影响，修改前请核对。`stage=link` 给出目标文件或链接器和错误码。`moreDiagnostics` 为真表示诊断已截断，`error.log` 保留原日志末尾。去掉 `--json` 可直接查看工具完整输出。
- Windows 上若 `build --json` 的错误含 `compilerRetry: true`，请修复 MSVC 报出的 C/C++ 错误或 DXC 指出的着色器语法错误，再执行原构建命令，保留原构建目录。引擎和游戏分别复用 Ninja 已编译的对象。失败期间 `--no-build` 仍会拒绝启动。只有能识别全部失败编译项、且失败前后输入核对一致时才记录一次性重试信息。进程中断、链接失败、预编译头异常、文件改名、用旧时间戳恢复源码或构建记录变化会保守地重建受影响的编译目录。
- 游戏清单、场景和资源使用完整内容摘要。即使只改了一个字节，随后又还原了文件时间，下一次常规构建也会发现。源码目录、存档、反馈和引擎缓存不要混进 `assets/` 或 `scenes/`。
- 多个 glTF 模型引用同一个外部文件时，`validate` 会在本次校验中复用首次核对的长度，并在结束前复查共享文件的路径和长度。若校验报告共享依赖发生变化，等素材导出完成后再次校验。每个模型的路径大小写与缓冲区长度要求仍分别检查。
- `build --json` 返回本次的 `work`。先看 `stageMs`、`resources.copied`、`removed`、`dataPacked`，再看 `engine` 与 `targets` 的编译、链接次数。只换一张图通常无需重新链接播放器。
- 移动或重命名素材时，`resources.moved` 和 `movedBytes` 记录在构建目录内改名并通过内容校验的文件数与字节数。这些文件的旧路径会计入 `removed`，不会计入 `copied`。仅修改大小写时可能重新复制。Web 的资源包会写入新路径。
- `--no-build` 用于重放已经构建的相同版本。它会核对源输入和播放器产物。更新了源码、资源或引擎后，去掉该选项重建。构建被中断时也应重建。
- 自带 Lua 播放器的工作包可直接运行 `study`，回放报告从工程脚本定位来源。`build --tests` 会编译引擎的 C++ 单元测试，仍需本机编译器。

## Windows 渲染路径

原生端默认 `auto`。[设备选择](native-gpu.md)优先在满足要求的独立显卡上使用 D3D12，其余设备使用 OpenGL 4.3。可用 `d3d12` 或 `gl43` 固定路径。显式选择失败会报告错误。Windows 不再提供 OpenGL 3.3 入口，旧工程和回放请移除对应参数或重新选定目标。

```powershell
python ifscape.py run $p --platform windows
python ifscape.py inspect $p --renderer d3d12 --frames 1 --select /resources/gpu/device --json
python ifscape.py run $p --renderer d3d12
```

`run`、`inspect`、`screenshot`、`study`、`benchmark`、`bake` 与 `test` 的 `--renderer` 只影响本次 Windows 运行，不能同时指定 `--headless` 或 Web。也可把 `windowsRenderer` 写到单个回放的根对象中。命令行优先于回放，回放优先于工程。要让工作台和正式玩家选用同一路径，请在 `game.json` 的 `player` 中加入下列字段并重新构建。已有的 `player` 设置应保留。Web 和无画面模拟不使用该工程字段。

```json
{
  "player": { "windowsRenderer": "d3d12" }
}
```

Windows 源码构建会用 DirectX Shader Compiler（DXC）离线编译内嵌着色器。用 `python ifscape.py hub doctor --require windows-cpp --json` 检查。自动检测优先当前 MSVC 环境所选 Windows SDK 的 `bin\<版本>\x64\dxc.exe`，再找该 SDK 目录内的其他版本及 `PATH`。可将 `IFSCAPE_DXC` 设为绝对文件路径来指定工具，错误路径会明确报错。使用匹配的预编译 Lua 播放器不需要这个编译器。

## 高刷新率下的 3D 运动

在第三人称漫游中，若希望角度直接响应新到的鼠标事件，可同时使用[锁定鼠标环视](motion3d.md#锁定鼠标环视)。角色和镜头支点仍随同一时刻的解算结果移动。

在 `game.json` 的 `player` 中设置 `"smooth3D": true` 可开启 D3D12 显示插值。默认关闭。模拟、存档、声音和回放仍为每秒 60 步。窗口绘制时按剩余时间，在相邻的已解算姿势间插入画面，延后量最多为一步。高速摄影、精确对点和屏幕空间标记需要考虑这段时间差。暂停、切镜、重载或一次推进四步及以上时直接使用当前姿势。

一次绘制前若连续推进两步或三步，播放器会在最后一步开始前保留镜头和已跟踪物体的姿势，用最后两个逻辑步插值。这样能保留恰好发生在倒数第二步的短暂触地或转向。取样只读取已有模型与解算状态，不额外运行游戏回调、物理或绘制。每次绘制推进零步或一步时无需这次取样。

镜头和景深、模型变换、骨骼与表情、风与海面共享显示时刻。插值取自 IK 和骨链解算之后的父子相对变换。场景最多为 32768 个实例和 16384 个关节或形变权重保留历史。模型瞬移超过 1.5 米会重置该物体。独立的逐顶点布料、离散事件和二维画布仍以逻辑步为准。普通离线截图保持原有精确步，检查中间画面见[研读](study.md)。

启用后，游戏在处理一帧新输入前等候 DXGI 显示队列腾出位置，限制队列深度为两帧，保留 CPU 与 GPU 并行的余地。可用 `inspect --pace 1:240@120` 按每秒 120 次绘制尝试回放第 1 到 240 步。Windows 可选 24 到 360 Hz，省略刷新率时为 60 Hz。计时回放使用隐藏窗口和本机时钟，不测显示器和鼠标本身的延迟。`pace.repeatedFrames` 数的是同一逻辑步内额外的绘制次数，即使有不同的插值姿势也会计入。

## Windows 临时目录

若命令返回 `scratch_directory`，可用 `ifscape paths --json` 核对 `paths.temp` 的来源和写入权限。工作包默认使用自身的 `.local/temp`，已有的本机目录偏好或启动进程传入的 `TMPDIR` 会改变这个位置。构建与回放需要能在此处创建、写入并删除临时文件。可为本次命令选择一个有权限的目录，保留系统设置不变。

## Windows 游戏窗口与第三方叠加层

若游戏只在显示窗口时崩溃，先核对 Windows 应用程序错误记录，检查故障模块。在确认与运行时加载的叠加层冲突后，可以在现有 `player` 内开启以下可选项。

```json
{
  "player": { "windowsMicrosoftSignedOnly": true }
}
```

默认关闭。开启后，Windows 交互玩家初始化图形和音频设备后，在进入游戏循环前为自身启用[微软签名模块策略](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-process_mitigation_binary_signature_policy)。已加载的模块保持不变，随后只允许加载微软签名的模块。可能影响录屏工具、输入法、辅助软件、音效和驱动扩展，须在目标机器验证。该设置不会改变系统或其他进程，退出后失效。若系统不支持策略，启动时会明确报错。脚本回放和无画面模拟不启用此策略。

此选项也会保留启动环境的错误模式并加入 [`SEM_FAILCRITICALERRORS`](https://learn.microsoft.com/en-us/windows/win32/api/errhandlingapi/nf-errhandlingapi-seterrormode)，让系统将加载失败交还调用方处理。这样从资源管理器双击发行程序时，第三方模块反复尝试加载不会每次弹出阻塞游戏的“损坏的映像”对话框。游戏本身的异常提示和 Windows 错误报告仍然保留。

在目标电脑从资源管理器双击发行目录中的 EXE，保持原先的叠加层运行。进入场景后持续操作，切换全屏和窗口，再正常退出。检查系统事件中的 CodeIntegrity/Operational 3033 和“应用程序错误”1000。前者可记录被拒绝的第三方模块，后者才是需要排查的进程故障。开发命令行可能继承了不同的错误模式，隐藏回放也不会经过这段逻辑。

## Windows 的 BC7 纹理

编码使用 [BC7 第 5 和第 6 模式](https://learn.microsoft.com/en-us/windows/win32/direct3d11/bc7-format-mode-reference)，上传路径使用 [OpenGL BPTC 纹理格式](https://wikis.khronos.org/opengl/BPTC_Texture_Compression)。

在游戏的 `game.json` 中把 `player.windowsTextures` 设为 `"bc7"`。如果已有 `player`，只添加这个字段，保留其他选项。缺省值为 `"source"`。

```json
{
  "player": {
    "windowsTextures": "bc7"
  }
}
```

Windows 测试版和正式版会预处理符合条件的 PNG、JPEG 及模型内嵌图片。两边长均须在 4 到 8192 之间，总像素数至少为 128 × 128。静态图像按原始字节去重，编码通过画质检查后写入含完整 mip 链的 BC7 DDS。包内仍保留原图和模型，压缩纹理会增加交付体积。适合在真实关卡比较显存、加载时间和画质后决定是否启用。

```powershell
python ifscape.py build $p -p windows --jobs 2 --json
python ifscape.py inspect $p -p windows --no-build --render --renderer gl43 --select /resources/gpu/cookedTextures --json
python ifscape.py package $p -p windows --dest ..\ship --zip-only --json
```

D3D12 和 GL43 的 3D 材质可使用压缩纹理。GL43 只对可重复采样的材质启用压缩。2D 与字体继续使用原图。Studio 和 `--dev` 共创版及 Web 构建均跳过预处理。用 `--render` 实绘后检查 `resources.gpu.cookedTextures` 的实际命中，不能从包中存在 DDS 推断显存节省。

`build --json` 的 `work.resources.textures` 记录以下信息。

| 字段 | 含义 |
| --- | --- |
| `images`、`unique` | 候选图像引用数、按原图摘要去重后的张数 |
| `encoded`、`reused` | 本次实际尝试编码和复用缓存的张数，两者都包含因画质回退的结果 |
| `fallback`、`written`、`bytes` | 因画质回退的张数、本次改写的 DDS 数、全部有效 DDS 的总字节数 |
| `planMs`、`cookMs` | 输入摘要与预筛耗时、查缓存与生成衍生文件的耗时，单位毫秒 |

本机 `cache/cooked-textures` 可在不同工程、测试版与正式版间复用，按原图摘要、编码器及依赖版本校验。最多并发编码两张，内存紧张时可用 `--jobs 1`。缓存损坏会在下一次构建重建。遇到 `texture_cook_failed` 时请按报错检查图片、模型或缓存目录，修复后去掉 `--no-build` 重建。

有候选图时，`data/engine/cooked/textures/index.json` 记录编码版本、逻辑名称与原图摘要，以及回退到原图的摘要。模型内嵌图用 `assets/模型.glb#0` 这样的名称。构建和打包会核对来源、索引及配套 DDS。将选项改回 `"source"` 并重建会从本次构建中移除衍生文件，工程原件保持不变。

## 交付方式和耗时

默认同时生成展开的游戏目录、ZIP 和同名 `.manifest.json` 清单。只需交付压缩包时，加 `--zip-only`。引擎从已核对的构建文件直接写入 ZIP，同时核对各文件的 SHA-256，最后重读压缩包检查 CRC。校验失败时不会替换上一次有效的交付。两种方式的 ZIP 和清单内容一致。

导出预编译 Lua 工程时，Windows 会用工作包里的同模式播放器和工程图标、标题独立生成一份临时程序进行核对，Web 直接核对 JS 和 Wasm。若旧构建缺少播放器记录，去掉 `--no-build` 重建。若程序仍与工作包不符，请选择新的 `--build-dir`，再运行 `hub verify` 检查安装文件。

```powershell
python ifscape.py package $p -p windows --dest ..\ship --zip-only --json
python ifscape.py hub export $p -p windows --dest ..\trials --zip-only --json
```

`package` 会复用同名目标，发现本地改动时停止。若目标已包含展开目录，改成只生成 ZIP 时应指定新的 `--dest`。需要保留多个版本时用 `hub export`，每次会创建新的子目录。两者均不上传文件。分享前检查来源和分发许可。

### 只在本机运行 Windows 玩家

用 `--directory-only` 跳过 ZIP 压缩和读回。请显式传 `--dest`，与 ZIP 交付使用不同的父目录。工作包中用 `.\Ifscape.Cli.exe` 替换 `python ifscape.py`。

```powershell
$build = python ifscape.py package $p -p windows --directory-only --dest ..\local-play --json | ConvertFrom-Json
if ($build.ok) { & (Join-Path $build.directory "$($build.project).exe") }
```

保留玩家旁边的 `.manifest.json` 清单。目录中包含与通常交付完全相同的游戏、说明和许可，仍会在目标盘暂存一份完整新目录再替换。重新导出前关闭正在运行的玩家。若目录里新增了反馈或其他文件，请保留现有目录并更换 `--dest`。`player_busy` 表示文件被占用或只读，工具不会结束其他进程。

JSON 结果的 `directoryOnly` 为真，`archive` 为 `null`，`directoryBytes` 是目录中文件的总字节数。`directorySha256` 对清单中 `files` 的有序紧凑 UTF-8 JSON 求摘要，覆盖相对路径、字节数和文件 SHA-256。此模式不产生可供 `patch make` 使用的 ZIP。

### 交付前核对已登记的 FBX

若美术改了原始 FBX 或外置贴图，忘记重导的 GLB 仍然可以独立运行。已登记团队素材的工程可选用下面两步。工作包中将 `python ifscape.py` 换成 `.\Ifscape.Cli.exe`。

```powershell
python ifscape.py asset audit $p --imports art/imports.json --json
python ifscape.py package $p -p windows --imports art/imports.json --dest ..\ship --zip-only --json
```

`package --imports` 检查明确列出的[导入清单](blender.md)及对应锁文件，路径相对工程，支持重复传参。完整构建会在编译之前拦截过期输入。`--no-build` 复用打包时刚核对过的模型摘要。两种模式都会在写入交付物前复查源件和模型。出现 `stale_imports` 或 `changed_imports` 时用 [asset audit](asset-audit.md) 定位，再确认配方与模型是否同步。

不需要 Blender。交付清单的 `imports` 只包含清单数、模型数和内容摘要，源码路径、原始文件和团队锁不进玩家 ZIP。未指定 `--imports` 时继续按运行时文件打包。常规构建和试玩无需签出 `art/`。

### 导出前检查玩家说明和署名

在「构建与导出」页查看随包说明，或先运行一次预览。检查 `documents` 后，把 `expected` 原样传给实际导出命令。工程副本、作品名、说明或许可文件发生变化时需要重新预览。这个确认值不锁定游戏资产、平台或输出目录。

```powershell
$plan = python ifscape.py hub export $p --preview --json | ConvertFrom-Json
$plan.documents | ConvertTo-Json -Depth 4
python ifscape.py hub export $p --expect $plan.expected --dest ..\trials --json
```

- `included` 列出明确随包的工程根文件。用 UTF-8 编写 `PLAY.md`，内容会合入自动生成的 `README.md`。`NOTICE.txt`、`LICENSE`、`LICENSE.txt`、`LICENSE.md` 会原样附上。共创体验版还会生成 `PLAYTEST.md`。请使用普通文件，避免硬链接、符号链接与重定向。
- `engineLicenses` 是引擎随包的 `LICENSES/` 文件数。工程自己的 `README.md`、`art/` 和 `licenses/` 不会自动打入玩家包。`omitted` 仅提示工程根目录里最多 12 个常见署名文件或目录名，如 `CREDITS.md`。不会读取它们的内容，也不会判断素材使用权。请将需要交付的署名和许可补入随包文件。

导出会在目标盘暂存新文件，需为新旧两份留足空间。替换前会复核旧版清单、ZIP 和展开目录。另一进程抢先完成交付或有人在压缩期间修改旧版时，当前导出会停止。遇到 `package_busy` 可等另一份导出结束或换用新的 `--dest`。若中途断电、回滚受阻或旧文件被占用，请先查看报错 `directory` 指向的 `.游戏名.ifscape-install` 目录，确认其中的旧文件已找回再清理。

在 JSON 结果中，`archive` 和 `manifest` 给出交付文件路径。只生成 ZIP 时 `zipOnly` 为真，`directory` 为 `null`。耗时只记在本次返回的 `work` 中，不写入交付清单。

| 字段 | 判断依据 |
| --- | --- |
| `buildMs`、`packageMs` | 分别为构建或复核已有构建所用时间、从检查输入到写出交付所用时间，单位毫秒 |
| `inputsMs`、`prepareMs` | 工程与构建身份核对、已有交付检查和输入文件定位 |
| `copyMs`、`inventoryMs` | 生成展开副本、整理许可说明和核对文件清单。只生成 ZIP 时 `copyMs` 为零 |
| `zipMs`、`crcMs`、`installMs` | 写入 ZIP、重读核对 CRC、计算归档摘要并放入最终位置 |
| `sourceBytes`、`storedFiles`、`storedBytes` | 全部展开文件字节数、跳过二次压缩的媒体文件数及其字节数 |
| `parallelFiles`、`parallelBytes` | 分给两个压缩线程的文件数与原始字节数。中等大小的文件足够多时自动启用，单件大于 8 MiB 时仍逐块读写 |

体积至少 32 KiB 的常见图片、音视频文件会先试压开头 8 KiB。若试压节省不超过 2%，直接存放原字节。模型、代码和小图仍使用 Deflate。

## 从旧版 ZIP 还原新版

同一款游戏发给内部测试人员时，可以保留首版的完整 ZIP，此后只传改动。`patch` 仅处理本地可信的 Windows 正式版。它不启动玩家、不解压游戏、不修改安装目录或存档。开发版、试玩反馈版和 Web 包请传完整包。

制作端先把两次 `package` 的产物分别存到不同目录，保留每个 ZIP 旁边的同名 `.manifest.json`。下例的工程 ID 是 `bay`。

```powershell
python ifscape.py patch make .\v1\bay-windows.zip .\v2\bay-windows.zip --out .\updates\bay-1-2.ifpatch --json
```

接收端只需原版 ZIP、差异包和制作端通过可信渠道给出的 `patchSha256`。运行下列命令后按提示输入该值。`--dest` 必须是全新的目录，磁盘上需留足一份完整新版的空间。

```powershell
python ifscape.py patch apply .\v1\bay-windows.zip .\updates\bay-1-2.ifpatch --dest .\restored-v2 --sha256 (Read-Host '输入 patchSha256') --json
```

成功时 `archive` 和 `manifest` 是逐字节还原的新版 ZIP 和清单。下一次可以直接用该 ZIP 作为原版。制作命令核对两版的工程、模式、归档摘要和内部文件内容，并完整回放一次差异。应用命令先核对原版，再还原和核对新版，检查通过后才发布。`baseVersion` 和 `targetVersion` 是引擎版本，实际匹配依据是 ZIP 的 SHA-256。遇到 `wrong_base` 请找回 `baseSha256` 对应的原始 ZIP，解压后重新压缩通常无法匹配。

`patchBytes` 是更新大小。若接近或超过 `archiveBytes`，直接传新版更省事。文件改名可以复用原有压缩数据，统计时计为一增一删。每个发行包最多 131,072 项，每项最多 512 MiB，ZIP 和展开总量各不超过 256 GiB，清单与 ZIP 目录各不超过 64 MiB。超出限制请交付完整包。SHA-256 可核对传输完整性，无法证明发布者身份，请勿应用来源不明的更新。

## Web

本机试玩可用 `run`，关闭预览页后命令会退出。

```powershell
python ifscape.py run $p --platform web
```

部署包中的文件需要在同一目录下，通过 HTTP 本地预览，线上使用 HTTPS。为 `.wasm` 提供 `application/wasm` 类型。允许对 `game.data` 做传输压缩，确保服务器发送正确的 `Content-Encoding`。用 `serve --help` 查看本机预览选项。

`game.data` 以 `IFSRES1\n` 和 4 字节小端索引长度开头。UTF-8 JSON 索引为按文件名排序的 `[路径, 字节数, SHA-256]` 数组，随后为各文件的原始字节。写入时再次核对分项内容，打包中途发现暂存文件变化会保留上一个完整资源包。上次打包的摘要与当次内容都吻合时跳过改写。

启动时浏览器边读取边分配各文件，挂载后由虚拟文件系统直接持有各自的字节。索引上限 64 MiB，单个文件上限 512 MiB。播放器拒收路径异常、重复文件、数据截断和多余尾部。在可用 [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto/digest) 的安全上下文（包括 localhost）内逐文件核对摘要。每批至多 8 个文件、合计至多 16 MiB，超过此大小的单文件单独处理。摘要只用于检测损坏，资源包本身不带数字签名。

首次进入游戏仍然需要整个包。下载进度按解压后的数据计算，后面还有场景创建、GPU 上传和着色器准备。开发播放器刷新时保留旧资源，候选数据成功后才切换，验证失败会回滚。快速连续刷新以最新请求为准。规划浏览器内存时需预留旧版、新版同时存在的空间，也要单独预算 Wasm、解码后的贴图、几何和渲染目标。

可运行 `python -B -m tests cli.staging web_bundle` 验证资源更改、损坏修复和浏览器刷新。
