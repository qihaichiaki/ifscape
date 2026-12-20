# 从源码组装 Windows 创作工作包

创作者解压后先看工作包根目录的 `README.md`。它由[创作指南](WORKSHOP.md)和本次打包的版本信息生成，覆盖新建、打开、打包、资料迁移和错误排查。这里说明维护者如何准备、验证和交接工作包。

## 准备

使用干净、已提交的 Git 工作树。需要 Windows x64、普通 CPython 3.14 x64、PowerShell 和 .NET Framework 4.x 的 C# 编译器。请使用专用的干净 Python 发行目录。组装会从 `sys.base_prefix` 选取解释器、DLL、标准库、Tcl 与许可，不复制系统的 `site-packages`。

引擎依赖位于 `.local/tools/python`，版本由 [Windows wheel 清单](../../scripts/wheels-cp314-win_amd64.json)锁定。首次准备依赖可参考[源码起步说明](../../README.md)。安装了 DevKit 离线依赖的工作树无需重复下载。

打包机预编译 Windows 播放器需要 MSVC x64、带 DXC 的 Windows SDK、CMake 3.22+ 和 Ninja。可运行 `python -B ifscape.py hub doctor --require windows-cpp --json` 检查。OpenGL 4.3 和 Direct3D 12 使用同一套播放器，Direct3D 12 着色器在打包机离线编译并嵌入程序。自动选型发生在实际运行游戏的电脑上。验收机记录的设备只代表本机，测试不同显卡时请保留各自的研读报告。

## 组装 Windows 精简包

以下命令生成含引擎源码、Hub、Studio、模板、离线参考和三种 Windows Lua 播放器的工作包。创作者可以在没有编译工具的机器上制作纯 Lua 游戏。此流程无需 Emscripten。

在仓库根目录打开 PowerShell。为本次运行选择新的可写工作目录，避免嵌套在个人数据和游戏工程之内。以下示例为输出、工具设置和临时文件分别建立位置，变量只在当前窗口生效。完成后可关闭该窗口。

```powershell
$work = Join-Path $env:TEMP ("Ifscape-" + [guid]::NewGuid())
$local = New-Item -ItemType Directory -Path "$work\local"
$temp = New-Item -ItemType Directory -Path "$work\temp"
$env:IFSCAPE_HOME = $local.FullName
$env:TMPDIR = $env:TEMP = $env:TMP = $temp.FullName
$version = python -B -c "from toolchain.projects.project import VERSION; print(VERSION)"
$pair = "$work\pair"
$bundle = "$work\Ifscape-v$version-Windows.zip"

python -B scripts/export.py --source-only --dest $pair
if ($LASTEXITCODE) { throw "Source 或 Studio 导出失败" }
python -B apps/hub/players.py --platform windows --dest "$work\players" --work "$work\host-cache" -j 2
if ($LASTEXITCODE) { throw "Lua 播放器编译失败" }
python -B apps/hub/package.py --source "$pair\Ifscape-v$version-Source.zip" --studio "$pair\Ifscape-v$version-Studio.zip" --dest "$work\staging\Ifscape" --players "$work\players" --lua-only --archive $bundle
if ($LASTEXITCODE) { throw "工作包组装失败" }
```

| 选项 | 用途 |
| --- | --- |
| `--players 目录 --standalone --archive 新路径.zip` | 带预编译 Lua 播放器和可随包移动的 Web SDK，适合同时开发 Lua 和 C++ 的团队 |
| `--players 目录 --lua-only --archive 新路径.zip` | 保留 Lua 播放器和创作工具，省去 Web 编译器。若只提供 Windows 播放器，还会省去浏览器自动化依赖 |
| `--standalone --archive 新路径.zip` | 带 Web SDK 的源码编译版，所有游戏都需要编译。各类 ZIP 均重新读取核对，并输出大小和 SHA-256 |
| `--standalone` | 只组装独立目录，适合先测试启动或本机交接 |
| 省略 `--standalone` 和 `--lua-only` | 使用本机共享 SDK，减少本地重复文件。包内的 Web SDK 路径绑定本机，不能作为便携工作包 |
| `--workspace-config 本机路径.json` | 仅供专用本机安装设置工作区范围和排除目录。含本机资料位置，不允许与 `--archive` 共用 |

工作包会对照 Source 和 Studio 两份归档及同目录清单，拒绝混用不同提交的文件。引擎源码、第三方依赖、模板、文档、经选择的学习示例和原始创作脚本随包提供。默认项目库在最终安装目录旁的 `Projects`，由启动器在运行时确定。归档不会收录已有项目库、设置、回放反馈、存档或本机构建缓存。

为缩短命令行启动时间，组装器用工作包内的 CPython 3.14 预编译常用标准库、CLI 和工具链模块。只处理刚装配的源码，字节码记录相对路径，随 `Engine/Authoring.json` 一起校验。启动时解释器先核对对应的源码哈希。即使改动前后大小、时间戳相同，源码变更后也会重新读取源码。启动器关闭字节码写回，移动工作包后无需重新生成。

重复编译可保留 `--work` 缓存，`--dest` 每次使用新目录。每个平台单独编译测试、共创和正式版本。组装器对照解包后的引擎源码指纹、品牌图标和程序清单，拒绝混装过期播放器。`--players` 指向自己生产并核对的产物，清单不代替签名。

如需同时提供 Web 播放器，把 `--platform windows` 改为 `--platform all`，打包机需准备 Emscripten 4.0.16。默认位置为 `.local/tools/emsdk-4.0.16`。已有同版 SDK 时可在当前 PowerShell 将 `$env:IFSCAPE_EMSDK` 指向其绝对目录，保留相对路径的 `.emscripten` 激活配置。若创作者还需编译 Web C++ 游戏，把 `--lua-only` 换为 `--standalone`。

纯 Lua 工程有对应播放器时可在目标机直接测试和导出。混合或 C++ 工程仍使用源码构建，需要 CMake 3.22+、Ninja，Windows 另需 MSVC x64、Windows SDK，Web 另需带 Emscripten 的工作包。组装器不会复制 Visual Studio 安装目录。交接前还应核对可信来源提供的 ZIP 哈希。

Windows 版在通过哈希核对的临时副本上调用 [UpdateResourceW](https://learn.microsoft.com/windows/win32/api/winbase/nf-winbase-updateresourcew)，写入[作品名和版本信息](https://learn.microsoft.com/windows/win32/menurc/vs-versioninfo)与工程提供的[图标资源](https://devblogs.microsoft.com/oldnewthing/20120720-00/?p=7083)。修改玩法或场景时，若程序、作品名、ID 和图标仍匹配，会复用现有 EXE。工作包不附代码签名。

## 在新目录验证

请使用一次性解压目录。下列流程先核对启动器和全部工程起点，再验证 CLI、WPF、迁移、资源制作与实际导出。第二条测试会在解压位置旁创建专用测试工程，并在测试包中写入模拟存档。切勿把在用的安装或真实游戏库传给它。两条命令都经隔离桌面运行，保持主桌面与系统剪贴板不变。

```powershell
python -B -m zipfile -e $bundle "$work\解压 复核"
$kit = "$work\解压 复核\Ifscape"
python -B tests/support/isolated_desktop.py --timeout 240 tests/e2e/installed.py $kit --scratch $temp.FullName --reports "$work\smoke"
if ($LASTEXITCODE) { throw "Hub 启动或清单检查未通过" }
python -B tests/support/isolated_desktop.py --timeout 3000 tests/e2e/workshop.py $kit --work "$work\trial"
if ($LASTEXITCODE) { throw "创作流程未通过" }
```

`smoke/installed.json` 保存启动和文件核对结果。`trial/workshop.json` 保存玩家包摘要、回放数量和重新制作的模型哈希，`trial/images` 保存 WPF 画面。附带 Windows 播放器时，测试把子进程搜索路径缩减到系统目录，屏蔽开发工具发现，实际启动并关闭原生游戏窗口，分别检查 2D、3D 游戏回放与共创、正式版导出。双平台播放器还会验证 Web 回放和导出。无预编译播放器的完整源码包仍使用外置 Windows 编译器，Web 阶段单独提供 CMake 与 Ninja 并屏蔽 Visual Studio 发现。这些检查都在同一台 Windows 机器上进行。

验收用的浏览器自动化在构建机源码树中运行，Windows 精简包的使用者无需安装 Playwright。测试通过 Hub 新建第三人称示例，实际运行 Windows 工作台，检查 F5 播放和 F8 暂停标记。双平台工作包还会从同一界面进入 Web 工作台。Windows 正式版会从用户 ZIP 单独解压，在没有编译器的环境下检查窗口标题与退出码。

交接时使用组装步骤生成的原始 ZIP 和打印的 SHA-256，保留 Source 与 Studio 配对清单。不要重新压缩已运行测试的工作目录。若要分发到本机之外，须另行确定引擎、示例内容、工具和第三方许可的授权范围。
