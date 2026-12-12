# 在本机接手一条反馈

每份 `.iffeedback.json` 都带有原始反馈、PNG、标注、状态、版本清单和从开局到标记处的输入。查看现场只需反馈文件。重新运行还需要与要核对的版本匹配的可信工程、引擎和本地工具链。命令直接操作本机文件，Web 回放使用本机静态服务。

## 找到现场

在引擎根目录运行。v0.3.0 默认读取关联引擎的 `userdata/feedback`，可用 `python ifscape.py paths get feedback` 查看[实际位置](LOCATIONS.md)。v0.2.0 仍用 `%LOCALAPPDATA%/Ifscape/feedback`。每条命令都可用 `--store 目录` 单独指定资料夹。练习或自动测试时建议使用独立的空目录。

```powershell
python ifscape.py feedback list --json
python ifscape.py feedback list --project skyway --status open --json
```

列表按反馈 ID 合并。最新状态见 `items`，读取失败或 ID 冲突见 `invalid`。状态可选 `open`（待处理）、`proposed`（等待复验）、`accepted`（玩家已接受）、`changes`（玩家要求继续调整）。同一份提案下玩家的决定优先。并列分支按 UTC 时间排序，同一秒内按本地文件修改时间和 ID 区分。需要核对特定分支时直接传那份文件。

浏览器使用下载的原文件。把下面的示例路径换成实际文件名。导入按原字节复制，返回 `importedFile` 和 `sha256`。重复导入相同文件不会再创建一份。同一文件名下的不同内容会报冲突，原件保留。

```powershell
$download = ".\下载的反馈.iffeedback.json"
$entry = python ifscape.py feedback import $download --json | ConvertFrom-Json
if ($LASTEXITCODE) { throw $entry.error.message }
$id = $entry.id
python ifscape.py feedback show $id --json
python ifscape.py feedback show $id --select /note --select /selection --select /anchor --select /timeline --json
```

`show`、`replay` 和 `propose` 都可把 `$id` 换成文件路径，无需导入。传 ID 时读取存储目录中整条沿革，传文件时只看这一份完整记录。`show` 默认略去图像编码及完整输入，可重复指定 `--select` 查询 JSON Pointer，例如 `/snapshot/state/entities/wind1`、`/versions/scripts`、`/revision/note`、`/decision/note`、`/status`。

```powershell
$review = Join-Path "reports/local" ("feedback-" + [guid]::NewGuid().ToString('N'))
python ifscape.py feedback show $id --out $review --json
```

导出保留原图 `before.png`、输入 `recording.json` 和已有提案的 `after.png`。遇到同名文件停止写入。记录缺失或包含不支持的操作时，仍可提取有效图片并查看 `recordingUnavailable`。标注在 `marks` 中，坐标基准见 `anchor.design`，原图尺寸见 `anchor.viewport`，游戏在原图中的矩形见 `anchor.fit`。例如设计位置 `(x,y)` 在原图中对应 `(fit[0]+x*fit[2]/design[0], fit[1]+y*fit[3]/design[1])`。提案截图使用新工程设计分辨率，直接按宽高映射。

## 核对原版本，交回修改

```powershell
python ifscape.py feedback replay $id --project skyway -p windows --json
python ifscape.py feedback replay $id --project skyway -p web --json
```

`--project` 接受内置 ID 或外置工程路径。默认平台是 Windows。可选 `--build-dir 目录`、`--jobs 8`、`--timeout 120`。默认增量构建，`--no-build` 要求已有玩家通过身份及产物检查，不能与 `--jobs` 合用。录制来自哪个平台不会限制复测平台。

原件复现逐一核对实际切换场景的累计步数，包括玩法内部触发的重开。跨工作区时保留 JSON、Lua 和素材的原始字节。新建的外置工程自带 `.gitattributes`。已有 Git 工程遇到版本不符时可检查行尾，先找回原件，勿改反馈中的散列。运行时脚本发生错误后保存的现场可通过 `--select /snapshot/script/fault` 查看诊断，回放报错时仍属未复现。

核对通过后，在开发副本修改工程并在游戏中测试。用新工程执行原录制，写下玩家能观察的变化。

```powershell
python ifscape.py feedback propose $id --project skyway --note "缩短首环的顺风时间。请从开局按住右键，比较抵达灯塔港时的速度。" --json
python ifscape.py feedback show $id --select /timeline --select /revision/note --json
python ifscape.py feedback replay $id --project skyway --revision --json
```

- `propose` 创建带同一原始 ID 的新文件。文件包含完整原件、新版本、同一输入结束时的新状态、干净画面和修改说明。返回 `originalVerified=false`，即使新运行成功，也没有核验旧程序。提案上限 48 MiB。
- 默认在存储目录新增 `<反馈ID>.<提案ID>.iffeedback.json`。加 `--out 新文件路径` 可另存到其他目录，扩展名须为 `.iffeedback.json`。另存的文件可以直接打开，或用 `import` 加入本机沿革。
- `replay` 默认核验最初工程。`--revision` 改为核验提案工程及其新状态。通过时 `reproduced=true` 且 `verifiedId` 指明具体版本。提案可能有意改变场景或重开时机，比较使用该版本的现场快照。
- 把完整提案文件交回玩家在开发体验入口复验。玩家在游戏里确认接受或继续调整。Web 下载的新决定同样用 `import` 导入。可再用 `show` 看沿革。每次提案和决定各有独立 ID，原文件保留。命令行不会代替玩家确认。

## 判断能否复现

复现先核对原始场景、种子、记录版本、累计步数和每次场景切换，再检查工程 ID、引擎、C++、玩法脚本和资源散列。重开后场景帧号可能重复，`anchor.ticks` 必须同时等于 `recording.recordedTicks` 和全部 `advance` 步数之和。近期输入只用于浏览。若过程中加载过不同内容，单个当前工程无法还原整条历史。

在干净普通玩家中运行到指定输入末尾后，按字段比较整个快照。忽略性能、缓存、声音、日志、调试暂停状态及开发面板。引擎版本与原会话代次另外核对。数值差容限为 0，`1` 和 `1.0` 等价，布尔值、缺失值和数字分开比较。画面用于人工观察。相同画面无法代替关键状态核对。

| 错误 | 可继续做什么 |
| --- | --- |
| `missing_content`、`version_mismatch`、`project_mismatch` | 逐项检查 `missing`、`comparison`、工程路径及版本清单，找回匹配的内容 |
| `stale_build` | 去掉 `--no-build` 重建，必要时换独立构建目录 |
| `incomplete_recording`、`missing_history` | 找回完整原件和原工程，或让玩家在一个固定版本重新标记。仍可查看原图及标注 |
| `anchor_mismatch`、`state_drift` | 查看实际场景、帧号和差异路径。保留原图，按同种子和输入缩小首次偏差范围 |
| `unsafe_recording`、`recording_limit` | 检查来源和录制长度。单次最多 250,000 条事件及 216,000 个固定步，约 60 分钟 |
| `feedback_conflict` | 保留两份文件，核对原始 ID、所属提案及散列。可用文件路径分别读取 |

只在明确指定的本地工程执行录制。允许的操作是 `key`、`mouse`、`clear`、`advance`、`set`、`reset`、`reload`、`reloadData` 和 `scene`。生成提案时由 CLI 额外请求一次固定名称的截图。单份文件上限 48 MiB，图像长边不超过 4,096 像素。原图、备注和按键可能含个人信息，反馈目录及导出结果留在本机，不放入源码或通用发行包。

## Studio 区间

v0.3.0 保留原有单帧格式。可选的 `interval.schema` 为 `ifscape.interval/1`。`anchor.ticks` 仍指暂停时的完整输入末端。`interval.start` 到 `end` 两端都包含，`focus` 在其间。每个累计步 t 指已推进 t 个固定步并依原顺序应用此处全部输入边缘、尚未推进下一步的时刻。重开不会清零累计步。切勿只截取中间的输入，区间起点可能已有按住的键。

```powershell
python ifscape.py feedback show $id --select /note --select /interval/edits --select /interval/markers --select /interval/events --select /inputEvents --json
python ifscape.py feedback show $id --out "$reports/feedback-views" --json
python ifscape.py feedback replay $id --project "$game" --tick 441 --select /state --json
```

`show` 默认返回精简区间。`--out` 另存 `interval.json` 和从 `view-00.png` 起编号的干净视图。`markers[].view` 对应 `views` 的下标。`origin` 区分 `game` 与 `scene`。标记坐标以左上角为原点，按 `mapping.design` 计，原视口、缩放留边和像素比见 `mapping`。点选与箭头落点看 `hit`，有效的 `surface` 可核对模型、坐标或图层。框内 `candidates` 依可见覆盖排序，只有 `choice` 表示手工指定。`uncertain` 表示信息不足。不要把推断、旧版坐标或未命中当成明确选择。

`replay` 校验历史、完整录制末态、区间两端、重点及相邻步、标记和事件所在步。`--tick` 可再查看录制范围内任意一步。提案保留独立的 `revision.checkpoints`。缺历史、混合版本、关键状态漂移或越界时保留原件，按错误和证据定位原因。具体交互见[工作台](../studio/README.md#回看与标注)。
