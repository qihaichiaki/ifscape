# 复测构建与热重载

v0.1.2 是可单独检出的开发里程碑。正式发行随 v0.2.0 一起交付。下列测试在 Windows x64 主机运行，需准备能编译两端的本地工具链、Chrome 或 Edge、OpenGL 3.3 和 WebGL 2。测试使用独立目录，旧项目和发行包不参与写入。

## 本机开发自测

2026-12-13，源码从 `a28b216` 对照到 `7553645`。Windows 11、Ryzen 7 9800X3D、32 GiB、MSVC 19.51、Emscripten 4.0.16，8 个编译任务。下表是 2D 模板各三轮的中位数，单位为秒。前两列版本的构建使用同样的独立目录条件。共享列从空的默认引擎缓存开始，每轮只清一次。最后一列是新版隔离构建加上启动、十步输入和取图。

| 平台 | 改动 | v0.1.1 | v0.1.2 | v0.1.2 共享 | 到验证帧 |
|---|---|---:|---:|---:|---:|
| Windows | 干净 | 16.496 | 17.945 | 21.843 | 18.488 |
| Windows | 无 | 1.991 | 0.311 | 0.350 | 0.810 |
| Windows | 玩法 C++ | 4.173 | 2.735 | 2.712 | 3.267 |
| Windows | 公共头文件 | 8.934 | 7.913 | 10.375 | 8.458 |
| Windows | JSON | 1.986 | 0.327 | 0.332 | 0.780 |
| Windows | 素材 | 1.977 | 0.300 | 0.329 | 0.779 |
| Web | 干净 | 24.104 | 24.142 | 27.956 | 25.612 |
| Web | 无 | 1.208 | 0.311 | 0.372 | 1.738 |
| Web | 玩法 C++ | 10.439 | 10.601 | 10.537 | 11.982 |
| Web | 公共头文件 | 18.517 | 18.260 | 21.236 | 19.783 |
| Web | JSON | 8.622 | 0.319 | 0.354 | 1.746 |
| Web | 素材 | 8.954 | 0.317 | 0.346 | 1.726 |

小项目构建中位数均达到相应参考值。共享缓存下 Web 无改动有一轮耗时 0.558 秒。Web 改 JSON 时没有重链 Wasm，完整启动浏览器和取图仍超过一秒。首次生成两棵构建树和公共头跨库重编较贵。第二个游戏复用默认缓存时，两端引擎重编数都从首个游戏的 57 和 33 降为 0。Web 玩法 C++ 仍需重链。

10、100、1,000 个源码文件分别搭配 42、402、4,002 个素材。无改动的新版 Windows 中位数分别为 0.368、0.769、4.478 秒，Web 为 0.358、0.710、4.717 秒。千文件组旧版无改动为 17.041 和 8.469 秒。新版这组改 JSON 仍需 4.694 和 6.322 秒，逐文件核验与 Web 数据归档随规模增长。六类改动每轮都比对输入、运行中探针和 RGB 散列。

两款游戏的同进程数据重载各测五轮。取图中位数按《汐光游记》Windows、Web 和《风铃谷》Windows、Web 的顺序分别为 210、228、150、177 毫秒。各做 20 次切换，热载与完整重载的画面和模拟逐一核对。原始构建峰值、帧散列和操作范围保存在本机 `reports/v0.1.2/`，可由下列命令重测。换引擎版本后请按新版本重新计时。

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

v0.2.0 还会按内容核对引擎、项目与实际程序，四个读取线程分批计算散列。Windows 的共享缓存对第一行直接包含 `<ifscape/ifscape.hpp>` 的玩法源文件启用预编译头。源文件变更后由 CMake 复核适用范围，原有宏或其他头在前的文件沿用原来的包含顺序。临时、干净和发行构建保持独立，不使用这份项目缓存。普通玩家与开发体验版分别构建。

可另用 `python -B tests/iteration.py --ref v0.2.0 --daily --runs 3 --jobs 8 --out "$iter/current.json"` 复测交付代码。正式报告的 `current.json` 记录受测提交号。时间受系统负载影响，旧版本和本版本的测量分开保存。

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
