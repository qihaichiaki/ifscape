# 若境中心 · Ifscape Hub

在 Windows 工作包里双击 **Ifscape.exe**。若境中心负责新建和找回游戏工程。选定工程后，浏览器里的 **Ifscape Studio** 负责编辑和运行。两者都在本机工作，无需注册或联网。

## 第一次打开

完整保留 `Engine` 和 `Runtime` 两个目录，把工作包放在可写位置。工作包带有 Python、引擎和工作台。本机包使用打包时绑定的 Web SDK 4.0.16，独立包自带 SDK。请在「开发环境」核对路径和安装状态。开发机还需 Windows x64、.NET Framework、CMake、Ninja 和支持 WebGL 2 的桌面浏览器。构建 Windows 游戏另需 Visual Studio C++ 桌面开发工具和 Windows SDK。

1. 点「新建工程」。想从空场景起步，选 2D 或 3D。想玩一段关卡，选「示例工程 → 平台动作」。
2. 输入「月落 星港」这样的作品名，确认父目录和完整路径，点「创建并打开工作台」。默认在工作包旁边的 `Projects` 文件夹创建。首次编译可能需要几分钟。
3. 在 Studio 按 **F5**，点一下游戏画面。平台关卡用方向键移动，空格跳跃，**X** 冲刺，**R** 重试。基础场景是静止的，点视口上方的帧率读数可以查看时间推进，并在自动、30 和 60 FPS 之间切换。
4. 按 **Shift + F5** 停止。要继续做别的游戏，选「文件 → 关闭工作台」返回中心。

创建之后若编译失败，查看窗口底部的详细信息。工程已经保存时，直接从列表里重新打开。左下角的「三分钟上手」也可以随时查看。

## 找回游戏与交接

- 在「工程库 → 我的工程」双击项目。**Ctrl + F** 搜索，**F5** 刷新。找不到时按 **Ctrl + O** 选择 `game.json`，或把目录或配置文件拖到启动器上。打开工程会运行其中的代码，只打开可信的工程。
- 在列表按 **Ctrl + C** 或点路径旁的复制按钮，交给协作者的是完整工程目录。候选版中，如果一个工程的 ID 与另一份工程的目录名相同，不同命令可能选中不同副本。核对完整路径和副本编号后再修改。
- 改显示名或移动工程时保留 `game.json` 的 `id`，旧进度按它查找。「内置游戏」可以为空。新建工程使用工作包里的模板，长期创作请保留独立副本。
- 在「开发环境」调整新建工程的默认父目录。更改不会搬动旧工程。请与所有安装的存档、反馈和个人资料目录分开，避免相互嵌套。
- 在「查看占用」中核对所选副本、安装和 SDK 的大小。点「查看产物与来源」可以核对展开目录和 ZIP。统计按文件长度计算，能归属到工程的缓存只计一次。没有清单的旧文件请保留原位。

## 网页试玩与退出

工程已有配套的 Web 导出时，核对需要的版本，点「在浏览器试玩」。在「试玩会话」里点「再开一页」，关掉一页时另一页可以继续玩。最后一页关闭约 6 秒后，普通试玩服务退出。网页存档跟随浏览器配置、地址和端口，续玩时请用原来的入口。

**勾选「常驻」后，即使关掉浏览器和中心，服务仍会运行。** 重新打开中心，在「试玩会话」里点「停止服务」。如已移交其他任务，请由接手者停止。端口被占用时先核对现有服务。

「Windows 调试」只读检查本安装的调试实例。「内存预算」比较已核对的网页服务与调试进程的工作集，按 F5 刷新。浏览器、编译器、工作台和显存另计。预算超额只作提示。

关闭中心会保留已经打开的工作台和试玩。工作台的本机协作默认关闭，需要时在 Studio 单独开启。

## 给开发者和 Agent

在工作包目录打开 PowerShell。**Ifscape.Cli.exe** 使用与中心相同的引擎、设置与工作区排除项。

```powershell
$cli = '.\Ifscape.Cli.exe'
& $cli hub settings --json
& $cli hub verify --json
& $cli hub list --json
& $cli hub space --json
& $cli session list --json
& $cli hub live --json
& $cli hub budget --memory-mib 512 --json
& $cli hub library --json
```

创建新的 3D 工程时运行以下示例。若已创建同名工程，请选其他名称。

```powershell
$game = & $cli hub create '初雪 庭院' --template basic3d --json | ConvertFrom-Json
if (!$game.ok) { throw $game.error.message }
& $cli validate $game.path --json
& $cli test $game.path -p windows --json
& $cli studio open $game.path
```

工作区范围和排除目录由 `userdata/hub/workspace.json` 指定，未配置时默认只查找游戏目录。要使用现有工作区，请先核对设置。工作包内还可查阅以下文件。

- `Engine/docs/getting-started/collaboration.md` 介绍如何和 AI 接续工程。
- `Engine/docs/manual/workspace.md` 和 `Engine/docs/manual/sessions.md` 说明查找范围、试玩和移交。
- `Engine/docs/reference/cli.md` 列出命令及示例。文中提到的引擎开发资料、源码测试和安装脚本请在配套 Source 源码包中查看。

## 更新与备份

本机设置保存在 `.ifscape.local.json`，存档、个人设置和反馈默认在 `userdata` 下。构建和缓存默认在 `.local/build` 和 `.local/cache`。运行 `.\Ifscape.Cli.exe paths --json` 核对实际位置。切换目录不会搬迁旧数据，已打开的工作台与玩家继续使用原位置。

升级前保存工程、结束相关会话，并保留原安装、设置与全部长期资料。版本与来源见 `package.json`。在「开发环境」点「校验安装」核对关键文件和 Studio 组件。给玩家游玩时，分发从工程导出的独立游戏包。
