# 构建、快速迭代与交付

在源码根目录运行以下命令。使用 Windows 工作包时，把 `python ifscape.py` 换成 `.\Ifscape.Cli.exe`。工程参数可以是游戏目录的绝对路径。只在受信任的工程上构建和运行。

```powershell
$p = '..\MyGame'
python ifscape.py validate $p --json
python ifscape.py build $p --platform windows --dev --json
python ifscape.py test $p --platform windows --headless
python ifscape.py test $p --platform web --headless
python ifscape.py package $p --platform windows --dest ..\deliveries
python ifscape.py package $p --platform web --dest ..\deliveries
```

## 改一次内容要做多少工作

想从一个资源追到它的场景和实机使用位置，见[查找引用与核对实机资源](asset-audit.md)。检查同步渲染、逻辑与阶段耗时，见[Windows 原生帧分析](frame-profile.md)。

- 默认的测试播放器、`--dev` 共创版与 `--release` 正式版分开保存。同一套源码、平台、模式中的多个工程可以共享引擎编译结果。显式 `--build-dir` 或 `--clean` 建立独立构建。
- 游戏清单、场景和资源使用完整内容摘要。即使只改了一个字节，随后又还原了文件时间，下一次常规构建也会发现。源码目录、存档、反馈和引擎缓存不要混进 `assets/` 或 `scenes/`。
- `build --json` 返回本次的 `work`。先看 `stageMs`、`resources.copied`、`removed`、`dataPacked`，再看 `engine` 与 `targets` 的编译、链接次数。只换一张图通常无需重新链接播放器。
- `--no-build` 用于重放已经构建的相同版本。它会核对源输入和播放器产物。更新了源码、资源或引擎后，去掉该选项重建。构建被中断时也应重建。

## Web

部署包中的文件需要在同一目录下，通过 HTTP 本地预览，线上使用 HTTPS。为 `.wasm` 提供 `application/wasm` 类型。允许对 `game.data` 做传输压缩，确保服务器发送正确的 `Content-Encoding`。用 `serve --help` 查看本机预览选项。

`game.data` 以 `IFSRES1\n` 和 4 字节小端索引长度开头。UTF-8 JSON 索引为按文件名排序的 `[路径, 字节数, SHA-256]` 数组，随后为各文件的原始字节。写入时再次核对分项内容，打包中途发现暂存文件变化会保留上一个完整资源包。上次打包的摘要与当次内容都吻合时跳过改写。

启动时浏览器边读取边分配各文件，挂载后由虚拟文件系统直接持有各自的字节。索引上限 64 MiB，单个文件上限 512 MiB。播放器拒收路径异常、重复文件、数据截断和多余尾部。在可用 [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto/digest) 的安全上下文（包括 localhost）内逐文件核对摘要。每批至多 8 个文件、合计至多 16 MiB，超过此大小的单文件单独处理。摘要只用于检测损坏，资源包本身不带数字签名。

首次进入游戏仍然需要整个包。下载进度按解压后的数据计算，后面还有场景创建、GPU 上传和着色器准备。开发播放器刷新时保留旧资源，候选数据成功后才切换，验证失败会回滚。快速连续刷新以最新请求为准。规划浏览器内存时需预留旧版、新版同时存在的空间，也要单独预算 Wasm、解码后的贴图、几何和渲染目标。

可运行 `python -B -m tests cli.staging web_bundle` 验证资源更改、损坏修复和浏览器刷新。
