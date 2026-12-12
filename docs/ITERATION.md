# 复测构建与热重载

v0.1.2 是可单独检出的开发里程碑。正式发行随 v0.2.0 一起交付。下列测试在 Windows x64 主机运行，需准备能编译两端的本地工具链、Chrome 或 Edge、OpenGL 3.3 和 WebGL 2。测试使用独立目录，旧项目和发行包不参与写入。

## 运行

在仓库根目录打开 PowerShell，按 [AGENTS](../AGENTS.md) 初始化当前批次的 `$job`、`$reports` 与临时环境。每条命令都应检查退出码。同一台机器、同一套工具链、相同并发度顺序执行，避免同时运行其他构建。对比历史提交需要含两个标签的 Git 仓库。仅有源码 ZIP 时，去掉 `--ref` 可对当前源码做单方测量。

```powershell
$iter = Join-Path $reports 'iteration'
python -B tests/iteration.py --ref v0.1.1 --runs 3 --jobs 8 --out "$iter/before/small.json"
python -B tests/iteration.py --ref v0.1.1 --runs 3 --jobs 8 --sizes 10 100 1000 --out "$iter/before/scale.json"
python -B tests/iteration.py --ref v0.1.2 --runs 3 --jobs 8 --out "$iter/after/small.json"
python -B tests/iteration.py --ref v0.1.2 --runs 3 --jobs 8 --sizes 10 100 1000 --out "$iter/after/scale.json"
python -B tests/iteration.py --ref v0.1.2 --daily --runs 3 --jobs 8 --out "$iter/daily.json"
python -B tests/iteration_report.py $iter
python -B tests/build_cache.py --reports "$reports/cache" --jobs 8
```

[测量脚本](../tests/iteration.py) 从各提交提取最小构建输入，按轮次创建新源码与构建树，保留已安装的 SDK 和系统缓存。在 [2D 模板](../templates/2d/) 中加入两处可观察的探针，用种子 7 向右移动十步。每轮先干净构建，再在原目录无修改构建，依次修改玩法函数、引擎公共头、速度参数和可见的背景纹理。分档项目以 10、100、1,000 为总翻译单元数，额外素材数是其四倍，每个 1 KiB。附加函数只有一个小项目头依赖。规模数据反映文件调度和依赖跟踪，实际业务代码的单文件成本参看原模板。

- **构建时间** 从创建 CLI 进程计到进程退出。包含工具启动、字形与资源暂存。只对数值变化仍检查实际更新，绝不使用 `--no-build` 代替构建。
- **到验证帧时间** 从保存修改后计到一份新的 `screenshot --no-build` 结果返回。包括上述构建、进程或浏览器启动、10 个固定步、真实图形后端、PNG 保存及退出。这个数通常高于已打开的玩家看到变化所需的时间。
- **内存** Windows Job Object 的 `PeakJobMemoryUsed` 统计本次命令及子进程峰值提交内存。报告另记截图命令的峰值。它和玩家工作集、Wasm 堆、显卡显存有不同含义。
- **证明生效** 每轮检查探针、位移、图像变化和释放。汇总程序再比较前后输入散列、同端 RGB 的 SHA-256、实际值、Ninja 新产物和资源处理计数。输出 `comparison.json` 与 `ITERATION.md`。计时参考值不参与正确性断言。

默认计时在隔离目录中编译整套代码。`--daily` 在一次性引擎副本内采用默认构建路径，额外计入共享引擎库的依赖检查。两种口径分别报告。

[缓存专项](../tests/build_cache.py) 运行当前工作树的隔离副本，依次构建两个不同 ID 的模板，检查引擎复用、源码增删、公共头依赖、改名、移动、父目录及文件大小写、实际删除。每次资源变化都要在原目录生效，同时重建一套完整独立的干净玩家，对照模拟状态与每个像素。Web 另在同页拉取新包，验证候选场景出错后内存文件也会回退。损坏 `game.data` 后再次普通构建，应只修复数据包。

## 同一进程内重载

```powershell
foreach ($game in 'tide','vale') {
  foreach ($platform in 'windows','web') {
    python ifscape.py build $game -p $platform --build-dir "$job/build/$game/$platform" --json
    if ($LASTEXITCODE) { throw "Build failed for $game $platform" }
  }
}
python -B tests/data_reload.py --build "$job/build" --reports "$reports/reload" --runs 5 --cycles 20
```

[重载专项](../tests/data_reload.py) 在一次性玩家副本内交替修改配置、相机和媒体。可对照 `reloadData` 与 `reload` 的内核耗时、从改文件到控制回复的耗时、取得同步渲染 PNG 的总时间。注入损坏的清单、场景、引用、图像和声音后应保留旧帧号、图像、缓存与声音。修复后复测重复切换和关闭释放。日常实际操作见 [实时调试](LIVE.md)。

## 取舍和排查

无改动也会检查内容，素材数多、路径长或磁盘较慢时仍有开销。素材更改会重写整份 Web 数据，程序链接与这一步独立。原生开发挂载会立即读项目文件，但生成的图集仍需通过构建更新。首次启动、切换工具链、引擎版本升级、变更公共头、丢失 Wasm 都可能触发较多工作。C++ 编译依赖沿用 Ninja 的修改时间规则，若外部工具强行保留旧源码时间戳，请使用干净构建。字形与媒体按内容比对。

查看 `build --json` 的 `work` 和 `.ninja_log` 可以定位重编范围。若出现 `stale_build`，去掉 `--no-build` 重建。已确认的构建目录升级不改变游戏 ID、存档或回放输入。
