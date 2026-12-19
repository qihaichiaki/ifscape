# 测量构建与热重载

修改一处规则后要等多久才能看见结果？分开记录三段时间，分别是增量构建、首次取得验证画面、运行中的玩家重载。测试采用同一台机器、同一套工具链和并发度，避免同时运行其他构建。

## 比较不同规模的构建

在仓库根目录打开 PowerShell。先用 `python -B -m tests performance` 快速检查源码选择和日志读取，无需编译。实际测量前按[测试准备](testing.md#scratch)设置 `$job` 和 `$reports`。每次指定新的输出文件。下面的命令测量当前工作树，解压的源码 ZIP 也可以运行。

```powershell
$iter = Join-Path $reports 'iteration'
python -B tests/performance/iteration.py --runs 3 --jobs 8 --out "$iter/small.json"
python -B tests/performance/iteration.py --runs 3 --jobs 8 --sizes 10 100 1000 --out "$iter/scale.json"
python -B tests/performance/iteration.py --daily --runs 3 --jobs 8 --out "$iter/daily.json"
python -B tests/regression/build_cache.py --reports "$reports/cache" --jobs 8
```

跨目录重构对照时，用 `--ref` 指定本地 Git 仓库中的可信提交。以下命令各跑一轮，检查两种目录下的共享构建和实际画面。比较耗时时，另选输出文件，把两边的 `--runs` 都提高到至少 3。

```powershell
foreach ($ref in '28709a6', 'a75f3e9') {
    python -B tests/performance/iteration.py --ref $ref --daily --runs 1 --jobs 8 --out "$iter/$ref.json"
    if ($LASTEXITCODE) { throw "Iteration failed for $ref" }
}
```

脚本从目标提交识别旧版的 `tools/`、`cmake/` 与新版的 `apps/`、`toolchain/`，按各自的目录提取源码。报告的 `engine.ref` 记录完整提交号，`engine.treeSha256` 记录提取内容的摘要。省略 `--ref` 时包含工作树里的未提交改动，无需 Git。

先核对两份报告中的环境、模式、样本数和生成工程的 `inputSha256`。上例的模板美术脚本随目录迁移而变化，两份工程摘要会不同。用 `git diff 28709a6 a75f3e9 -- templates/2d` 查明差异后，按同平台、同阶段对照 `observed`、`rgbSha256` 和重编记录。[历史汇总脚本](../../tests/performance/iteration_report.py)仅用于 v0.1.1 与 v0.1.2 的配套测量。

[测量脚本](../../tests/performance/iteration.py) 从各提交提取最小构建输入，按轮次创建新源码与构建树，保留已安装的 SDK 和系统缓存。在 [2D 模板](../../templates/2d) 中加入两处可观察的探针，用种子 7 向右移动十步。每轮先干净构建，再在原目录无修改构建，依次修改玩法函数、引擎公共头、速度参数和可见的背景纹理。分档项目以 10、100、1,000 为总翻译单元数，额外素材数是其四倍，每个 1 KiB。附加函数只有一个小项目头依赖。规模数据反映文件调度和依赖跟踪，实际业务代码的单文件成本参看原模板。

- **构建时间** 从创建 CLI 进程计到进程退出。包含工具启动、字形与资源暂存。只对数值变化仍检查实际更新，绝不使用 `--no-build` 代替构建。
- **到验证帧时间** 从保存修改后计到一份新的 `screenshot --no-build` 结果返回。包括上述构建、进程或浏览器启动、10 个固定步、真实图形后端、PNG 保存及退出。这个数通常高于已打开的玩家看到变化所需的时间。
- **内存** Windows Job Object 的 `PeakJobMemoryUsed` 统计本次命令及子进程峰值提交内存。报告另记截图命令的峰值。它和玩家工作集、Wasm 堆、显卡显存有不同含义。
- **证明生效** 每轮检查探针、位移、图像变化和释放。对比前后输入散列、同端 RGB 的 SHA-256、实际值、Ninja 新产物和资源处理计数。游戏或所用共享引擎的 `.ninja_log` 缺失、记录残缺或没有对象文件时，测量停止，避免误报零重编。计时参考值不参与正确性断言。

默认计时在隔离目录中编译整套代码。`--daily` 在一次性引擎副本内采用默认构建路径，额外计入共享引擎库的依赖检查。两种口径分别报告。

构建时也会按内容核对引擎、项目与实际程序，四个读取线程分批计算散列。Windows 的共享缓存对第一行直接包含 `<ifscape/ifscape.hpp>` 的玩法源文件启用预编译头。源文件变更后由 CMake 复核适用范围，原有宏或其他头在前的文件沿用原来的包含顺序。临时、干净和发行构建保持独立，不使用这份项目缓存。普通玩家与开发体验版分别构建。

[缓存专项](../../tests/regression/build_cache.py) 运行当前工作树的隔离副本，依次构建两个不同 ID 的模板，检查引擎复用、源码增删、公共头依赖、改名、移动、父目录及文件大小写、实际删除。每次资源变化都要在原目录生效，同时重建一套完整独立的干净玩家，对照模拟状态与每个像素。Web 另在同页拉取新包，验证候选场景出错后内存文件也会回退。损坏 `game.data` 后再次普通构建，应只修复数据包。

## 同一进程内重载

```powershell
foreach ($game in 'tide','vale') {
  foreach ($platform in 'windows','web') {
    python ifscape.py build $game -p $platform --build-dir "$job/build/$game/$platform" --json
    if ($LASTEXITCODE) { throw "Build failed for $game $platform" }
  }
}
python -B tests/regression/data_reload.py --build "$job/build" --reports "$reports/reload" --runs 5 --cycles 20
```

[重载专项](../../tests/regression/data_reload.py) 在一次性玩家副本内交替修改配置、相机和媒体。可对照 `reloadData` 与 `reload` 的内核耗时、从改文件到控制回复的耗时、取得同步渲染 PNG 的总时间。注入损坏的清单、场景、引用、图像和声音后应保留旧帧号、图像、缓存与声音。修复后复测重复切换和关闭释放。日常实际操作见 [实时调试](../manual/live.md)。

## 取舍和排查

无改动也会检查内容，素材数多、路径长或磁盘较慢时仍有开销。素材更改会重写整份 Web 数据，程序链接与这一步独立。原生开发挂载会立即读项目文件，但生成的图集仍需通过构建更新。首次启动、切换工具链、引擎版本升级、变更公共头、丢失 Wasm 都可能触发较多工作。字形与媒体按内容比对。

C++ 依赖沿用 Ninja 的时间戳规则。若境另存引擎、项目源码与生成程序的内容摘要。若发现源码改动保留了旧时间戳、程序被替换，或上一轮已经开始编译却未完成，下一次普通构建会让受影响的构建目录重新编译。游戏与共享引擎分开记录。进入编译前的资源预检失败不会单独引发重编。用 [构建身份测试](../../tests/regression/build_identity.py) 可复测链接中断后还原原始源码及时间戳、重建和再次无改动构建的结果。

SDK 首次编译也会生成系统头，下一次构建可能因此重新编译。记录构建条件时应分开说明 SDK 与项目缓存。试着保留已经初始化的 SDK，再换空的游戏构建目录测一次。

查看 `build --json` 的 `work` 和 `.ninja_log` 可以定位重编范围。若出现 `stale_build`，去掉 `--no-build` 重建。已确认的构建目录升级不改变游戏 ID、存档或回放输入。
