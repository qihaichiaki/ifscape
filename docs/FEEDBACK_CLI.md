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

在匹配的干净测试宿主中运行到指定输入末尾后，按字段比较整个快照。忽略性能、缓存、声音、日志、调试暂停状态及开发面板。引擎版本与原会话代次另外核对。数值差容限为 0，`1` 和 `1.0` 等价，布尔值、缺失值和数字分开比较。画面用于人工观察。相同画面无法代替关键状态核对。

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

v0.4.0 候选允许游戏通过 [ctx.region](PLATFORM_2D.md#在反馈里指向脚本绘制的角色) 声明脚本对象。游戏视图中，`hit.region` 提供图层与登记顺序，`surface` 为空。框选的 `regions[].area` 按设计像素计算相交面积，`candidates[].pixels` 仍是实体可见覆盖。明确点选的末步对象可在 `selection.kind="region"` 下查看 `id,bounds,state`，此时 `entity` 为空。核实动作需使用同一步的 `snapshot.regions[id]` 和 `snapshot.state.entities[id]`，不能用末步代替早先的标注。

v0.3.0 保留原有单帧格式。可选的 `interval.schema` 为 `ifscape.interval/1`。`anchor.ticks` 仍指暂停时的完整输入末端。`interval.start` 到 `end` 两端都包含，`focus` 在其间。每个累计步 t 指已推进 t 个固定步并依原顺序应用此处全部输入边缘、尚未推进下一步的时刻。重开不会清零累计步。切勿只截取中间的输入，区间起点可能已有按住的键。

```powershell
python ifscape.py feedback show $id --select /note --select /interval/edits --select /interval/markers --select /interval/events --select /inputEvents --json
python ifscape.py feedback show $id --out "$reports/feedback-views" --json
python ifscape.py feedback replay $id --project "$game" --tick 441 --select /state --json
```

`show` 默认返回精简区间。`--out` 另存 `interval.json` 和从 `view-00.png` 起编号的干净视图。`markers[].view` 对应 `views` 的下标。`origin` 区分 `game` 与 `scene`。标记坐标以左上角为原点，按 `mapping.design` 计，原视口、缩放留边和像素比见 `mapping`。点选与箭头落点看 `hit`，有效的 `surface` 可核对模型、坐标或图层。框内 `candidates` 依可见覆盖排序，只有 `choice` 表示手工指定。`uncertain` 表示信息不足。不要把推断、旧版坐标或未命中当成明确选择。

`replay` 校验历史、完整录制末态、区间两端、重点及相邻步、标记和事件所在步。`--tick` 可再查看录制范围内任意一步。提案保留独立的 `revision.checkpoints`。缺历史、混合版本、关键状态漂移或越界时保留原件，按错误和证据定位原因。具体交互见[工作台](../studio/README.md#回看与标注)。

## 逐步比较两份工程

给执行者原版工程、内容版本和反馈 ID 或包即可。先用 `show` 找到备注、人工调整、镜头和事件，再用 `replay` 验证原版。另建受信任的工程副本，在副本上修改并用 `propose` 生成提案。仍按原编号打开即可读到本机最新记录。复验特定提案可以直接给完整包路径。

```powershell
python ifscape.py feedback compare $id --project "$original" --proposal "$changed" -p windows --json
python ifscape.py feedback compare $id --project "$original" --proposal "$changed" -p web --select /input/keys --select /state/entities/eyes/aperture --event /state/entities/eyes/aperture --above 520 --at 360 --at 361 --at 731 --json
```

第二行示例使用《灰烬长桥》龙醒副本的一段合成输入。`compare` 逐侧核对版本、输入、历史与各自的快照，核对通过后才报告差异。若一侧失败，错误里有 `side` 和已核对的记录。两份工程要用不同目录，显式指定测试宿主时分别传 `--build-dir` 和 `--proposal-build-dir`。

- `window` 默认取已标区间，两端包含。逐步报告变化范围、字段、是否回到相同末态。一次最多 600 步的跨度。较长片段用 `--start`、`--end` 分窗。单帧意见可向前扩展。`last` 另比整条录制的末态。
- `moments` 包含起止、重点、前六段变化的前一刻和边缘，另可传至多 32 个 `--at`。`--select` 用 JSON Pointer 附加两侧的值，顺序为原版和提案。`--event`、`--above` 查找数值首次从不超过阈值变为大于阈值的原始时刻，正差表示提案较晚。未同时出现时 `available=false`。
- `files` 单列内容改动。核验快照时完整比较散列，比较两版运动时只保留加载的脚本名，避免脚本内容变化遮住真正的动作差异。`audio` 比较每次模拟发声请求及累计步，包括音量、停止、场景重置，展示各自前 128 条。设备输出另在工作台试听。
- `audio.changes` 的 `total` 统计全程变化，`within` 包含任一侧落入测量区间的变化。`rows` 优先列区间内的变化，最多 64 条，超过时 `truncated=true`。每项给出 `change`、`fields`、`original` 和 `proposal`。新增或移除时缺的一侧为 `null`，同一步数量相同而顺序变动时另给从 1 开始的 `originalOrder`、`proposalOrder`。同一重置段、类型、文件按相同累计步配对，相邻已配对点之间的其余事件按发生顺序对应。重复声音密集时这是定位线索，原始请求仍以 `audio` 内的记录为准。
- 命令成功表示两份各自匹配的工程都能按原操作重现。是否更好由玩家在[动态对照](../studio/README.md#动态对照)中判断。CLI 不会写入玩家决定。
