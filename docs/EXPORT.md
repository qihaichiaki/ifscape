# 若境 Studio · 本地导出与离线复查

适用于 v0.3.0。历史版本按对应 Source 或标签中的流程复查。开发自测、规划师独立验收和用户试玩各自保留原件。新版本交付前后都不自动迁移长期数据或清理旧发行包。

## 交付目录

每个压缩包配有同名 `.manifest.json`。根目录 `SHA256SUMS.txt` 覆盖本批 19 个 ZIP 和配套清单。完整目录可另保留解压的游戏入口。

| 文件 | 用途 |
| --- | --- |
| 五款游戏各两个正式包 | 《汐光游记》《风铃谷》《星灯回路》《云笺驿站》《潮汐花园》的 Windows 与 Web 玩家 |
| 云笺、花园各两个开发体验包 | F8 反馈与复验。试玩数据随本机配置独立保留 |
| `Ifscape-v0.3.0-Windows.zip` 与 `Ifscape-v0.3.0-Web.zip` | 《汐光游记》《风铃谷》经典双游合集 |
| `Ifscape-v0.3.0-Source.zip` | 指定 Git 提交的源码与可重建组件。排除本地报告、验收、发行、缓存与用户数据 |
| `Ifscape-v0.3.0-Studio.zip` | 可选工作台，含启动器、服务、前端、依赖锁、校验记录及复测脚本。按[离线安装](DEVKIT.md)配合对应引擎 |
| `Ifscape-v0.3.0-Review.zip` | 本批自测证据、原图和离线入口。外置工程、反馈库、提案原件及规划师报告另行保留 |

## 对现有交付核验

在同版 Source 根目录或同版仓库根目录运行。换机器时将下面的路径指向实际文件。此步仅用标准 Python，无需 Git、编译器、浏览器或原始报告目录。

```powershell
$dist = 'dist/v0.3.0'
$kit = 'dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip'
python -B -S tools/export.py --verify-only --dest $dist --kit $kit
```

校验 CRC、逐文件长度、SHA-256、合集与游戏内容、Studio 与源码文件、离线依赖身份。独立解开 Review，重算原始记录和页面，检查全部相对链接与原图。若保留了原始开发报告，追加 `--reports reports/v0.3.0` 逐项核对。复用的 DevKit 可以移位，散列须与源码中锁定的内容吻合。

打开解压后 `Ifscape-v0.3.0-Review/index.html` 查看两款游戏的双路画面、操作与测量。`games.html` 展示经典游戏，`COCREATION.html` 展示共创流程。`STUDIO.md` 可供文本阅读。`EVIDENCE.json` 给出受测与导出提交、玩家包与组件、共享工具链和每份报告的校验信息。包内原图保持原始字节。文件位置截图使用工作台自带的隐藏路径选项。负面测试在记录诊断时用 `data/` 表示玩家数据目录。导出和解压复查会检查文本中的 Windows 绝对路径。页面可以直接离线打开，游戏 Web 包须通过 HTTP 运行。

## 从新批次导出

1. 准备干净的 Git 提交，按[完整批次](TESTING.md#v030-evidence)指定本次工作、发行和报告位置。先为原有自动化建立同源测试宿主。再建立独立正式包，用双端实际键鼠与持久化结果检查成品。保留构建证据、版本与资源身份。测试宿主不列入交付清单。
2. 由同一批次验证旧录制、脚本回退、加载、反馈、工程副本、编辑与动态对照。每项实测结束立即登记对应原图。工作台交接通过合成反馈和预先指定的测试修改复现，外置试玩入口在本机另存。
3. 用真实 Source ZIP 离线恢复。在无 Studio 时构建、测试、打包双端，再安装单独组件，核对重新构建结果和实际启动。以下是完整批次最后几步，需已有同批记录。逐步检查退出码。

```powershell
python -B tools/export.py --source-only --dest $dist
python -B tests/offline.py --kit $kit --source "$dist/Ifscape-v0.3.0-Source.zip" --studio "$dist/Ifscape-v0.3.0-Studio.zip" --dist $dist --reports $reports --jobs 8
python -B tools/cocreation.py --reports $reports
python -B tools/review.py --reports $reports
python -B tools/studio_report.py --reports $reports
python -B tests/review.py --reports $reports --screens "$job/layouts"
python -B tools/export.py --reports $reports --dest $dist --kit $kit
python -B tools/export.py --verify-only --dest $dist --kit $kit --reports $reports
```

`tools/export.py` 核对已提交源码和工作区。测试与导出提交之间只允许指定文档变化，源码归档内容变化后仍需重新验证对应的离线 ZIP。批次入口约束更严，整个批次保持一个提交。已存在同名异内容文件时导出停止，另用新位置。不得通过修改原始报告、跳过校验或临时提交报告补齐凭证。

## 证据与归档

- 开发结果使用 `build.json`、`development.json`、`compatibility.json`、`devkit.json`、`studio/` 等同批资料。`tools/evidence.py`、`tools/cocreation.py` 和 `tools/studio_evidence.py` 核对记录、PNG、包身份和测量。`EVIDENCE.json` 为工具保留名称。
- 启动前端、命令示例和页面说明随源码维护。原始结果留在本机。Review 使用大小写一致的相对路径。不要将玩家标注原件、会话地址、决定或其他批次资料混入报告。
- 完成校验后复制至尚未使用的正式版本目录。逐文件核对副本，再从另一位置解压 Source 和 Review 复查。确认长期入口不依赖批次目录后，按[文件管理](../AGENTS.md)清理本次中间产物。保留所有历史发行物，后续整理另行授权。
