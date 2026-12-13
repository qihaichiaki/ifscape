# 文件位置与本机数据

适用于 v0.3.0。本机设置在关联的若境根目录 `.ifscape.local.json`，随系统固定步长、种子和工程一起计算版本时不读取这个文件。Studio 设置默认列出绝对路径。分享此对话框的截图前点击「隐藏本机路径」，可保留目录关系和读写状态，个人目录名称会隐藏。显示完整路径后才能继续选择、打开或重设。改完设置请重新启动玩家和 Studio。已运行的玩家保留启动时的位置。用同一个引擎目录下的 `ifscape.py` 可从任意工作目录执行命令。

```powershell
python ifscape.py paths --json
python ifscape.py paths get feedback --json
python ifscape.py paths set data "$newRoot" --preview --json
python ifscape.py paths set data "$newRoot" --revision 0 --json
python ifscape.py paths set feedback "$notes" --json
python ifscape.py paths open feedback
python ifscape.py paths reset feedback --json
python ifscape.py paths reset data --json
```

`--revision` 可选。填最近查询返回的修订号，并发修改时会拒绝旧值。预览显示 `changes`，每一项含原位置和新位置。可写性用目标目录或最近已存在的父目录试写空临时文件。存储设备随后断开时仍可能写入失败。路径按绝对位置保存。恢复默认只删除分项设置，切换前的数据仍留在原处。

| 键 | 默认路径 | 内容 |
| --- | --- | --- |
| data | userdata | 以下三项的根 |
| feedback | data/feedback | 反馈、提案、决定，文件各自独立，可按 ID 查询 |
| saves | data/saves | Windows 各游戏自己的子目录。共创试玩、自动回放和录制用内存存档 |
| studio | data/studio | 布局、个人偏好、会话恢复资料 |
| build | build | 外置工程目录名附带副本路径摘要，并按平台和用途细分 |
| cache | .cache | 本地工具缓存与并行构建锁。已安装 SDK 和依赖仍在 .tools、.deps |
| temp | cache/temp | 优先使用本机分项设置。未设置时支持调用方提供的进程级 TMPDIR |
| reports / reviews / dist | 同名目录 | 开发报告、规划师验收位置和本地发行归档。发行按版本建子目录 |
| games | games | `new ID` 的父目录。显式工程路径始终优先。同名工程请传完整路径 |

单次的 `--store`、`--build-dir`、`--dest`、`--report`、`--out` 等优先。可用 `paths get feedback --override "$notes"` 检查临时位置。CLI 和工具不会更改全局环境。测试或自动化可仅在当前进程设置 `IFSCAPE_HOME` 为已存在的绝对目录，用它隔离设置和默认数据。不要把私人路径放进工程输入、提交或共享资料。

## 从资源管理器启动

- 本地构建的关联记录在 `bin` 外。引擎目录内的新版玩家也能根据所在层级找到根目录。移到别处的解压副本可单独执行 `python ifscape.py paths associate "$exe"`。这会在该 EXE 旁生成仅供本机使用的 `.ifscape-engine.json`。关联文件不进入 ZIP。请在解压的试玩副本上操作，保留归档原样。
- 独立 Windows 玩家默认在 EXE 旁的 `userdata` 读写，无须安装若境。要自行指定位置，可在无关联的 EXE 旁放置 UTF-8 文件 `.ifscape.local.json`，内容形如 `{"schema":"ifscape.paths/1","revision":1,"paths":{"data":"E:/My Games"},"protected":[]}`，示例目录换为可用绝对路径。存档写入失败可为本局重选，取消后只在本局记忆。反馈保存失败可另存，取消后仍可编辑原草稿。先保存再退出。
- Web 正常游戏存档跟随浏览器与同源地址。共创通过显式下载交接，原文件可用开发玩家的「打开反馈包」或 `feedback import` 读入。不要将反馈复制到公开站点。

## 旧库预览、复制与核对

旧版 v0.2.0 仍按原位置工作。只有选择复制且获得数据所有者授权时才执行 `--copy`。以下命令用于**隔离的模拟库**。历史反馈的读取和复现分别检查。精确复现必须用匹配的旧源码、工具及工程。新版报 `version_mismatch` 时不能改写原件。

```powershell
python ifscape.py paths migrate feedback --from "$job/legacy/feedback" --to "$job/new/feedback" --json
python ifscape.py paths migrate feedback --from "$job/legacy/feedback" --to "$job/new/feedback" --copy --json
python ifscape.py paths migrate feedback --from "$job/legacy/feedback" --to "$job/new/feedback" --verify --json
```

不加动作只预览。复制按内容散列去重，有冲突时保留两边，排除目录联接，写完再次核对。中断后可在同一目标重跑。不会删除、合并或搬空源目录。省略 `--to` 时目标为当前对应位置。存档用 `saves` 和含游戏 ID 子目录的上级目录，仅复制 `<ID>/save-*.json`。Studio 使用 `studio`，排除协作会话登记。迁移数据与更改设置相互独立。

引擎保护当前和曾经配置的长期目录与其父子路径，`build --clean` 只清理归属匹配且没有链接的构建。外部工具及 Git 的忽略项清理不受保护。更换引擎根目录或机器前单独备份设置、所有长期数据、历史交付和本机报告。测试见 [路径单测](../tests/cli/test_locations.py) 与 [真实 Windows 交接](../tests/path_players.py)。
