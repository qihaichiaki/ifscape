# 共创 · 本地导出与离线复查

适用于 v0.2.0。两种 ZIP 各有用途。Source 相当于从指定提交取出的干净工程，Review 汇集该批开发自测的完整本地资料。独立验收与用户试玩在交付后进行，导出工具不读取规划师的工作目录。

## 从交付文件复查

在同版仓库根目录或已解压的同版 Source 根目录，用 PowerShell 指定交付文件夹和共享的开发依赖 ZIP。以下示例假设当前目录下保留了仓库的 `dist` 布局。若另外存放，直接填入实际路径。

```powershell
$dist = 'dist/v0.2.0'
$kit = 'dist/v0.1.1/Ifscape-v0.1.1-DevKit-win64-py314.zip'
python -B tools/export.py --verify-only --dest $dist --kit $kit
```

校验使用标准 Python，不需要 Git 历史、编译器、浏览器或原始报告目录。它会核对每个发行 ZIP 的 CRC、文件清单和 SHA-256，检查合集内游戏与单包逐文件相同，并在独立临时目录解开 Review，检查包内清单、链接、截图和同批测试记录。若还保留了原始开发报告，可加 `--reports reports/v0.2.0` 逐项对照。支持更换依赖包的存储位置，散列与本版源码锁定的依赖内容必须吻合。

解压 `Ifscape-v0.2.0-Review.zip` 后打开其顶层目录里的 `index.html`。对照页、原始 PNG、录制、JSON 和说明文件可以离线查看。包内 `EVIDENCE.json` 给出源码及受测代码的完整提交号、各发行包和清单散列、共享开发依赖位置及散列、所有报告文件的字节数及 SHA-256。旁边的 `SHA256SUMS.txt` 校验本批发行包及其配套清单，复用的外部依赖单独记在 Review 清单和 `EVIDENCE.json` 中。

Source 由已提交的文件生成，排除全部 `reports/`、`reviews/`、`dist/`、构建缓存、个人 `feedback/` 和 `.iffeedback`、`.iffeedback.json` 文件。源码内部分历史说明仍指向原仓库的报告目录。查询旧版本证据请使用保留的原仓库或对应旧版 Review。缺少旧报告不影响本版构建和回放。离线安装见 [开发依赖](DEVKIT.md)。

## 从新批次导出

1. 按 [本地测试流程](TESTING.md) 选用空的临时构建与发行目录。设置 `$dist` 为本批发行暂存目录，`$reports` 为本批正式开发报告目录，保留原始输出。沿用上面的 `$kit` 或提供通过当前依赖锁校验的其他副本。
2. 在同一代码提交上运行构建和复测。保存十个普通游戏单包、两个合集和四个开发体验包，连同各自的 `.manifest.json`。开发体验包沿用 `tools.cli.package.publish` 格式。所有包的测试结果都写到同一 `$reports`。完整命令可用[批次入口](../tests/release_batch.py)的 `--list` 展开。
3. 确认源码已提交且工作树干净。自受测提交到导出提交只允许仓库根目录、`docs/`、`memory/` 的 Markdown 文档变化。游戏说明、启动器、测试、脚本等有变化时重新生成受影响的批次，避免把其他版本的结果归到当前代码。
4. 先生成确定的 Source 字节，用该 ZIP 独立离线恢复、编译和回放。随后生成对照页并运行浏览器复测。逐条检查命令退出码，失败即停止。

```powershell
python -B tools/export.py --source-only --dest $dist
python -B tests/offline.py --kit $kit --source "$dist/Ifscape-v0.2.0-Source.zip" --dist $dist --reports $reports --jobs 8
python -B tools/cocreation.py --reports $reports
python -B tools/review.py --reports $reports
python -B tests/review.py --reports $reports
python -B tools/export.py --reports $reports --dest $dist --kit $kit
python -B tools/export.py --verify-only --dest $dist --kit $kit --reports $reports
```

经过 `--source-only` 后若再次提交文档，Source 的散列也会改变。此时另选未使用的暂存目录，重新按新源码 ZIP 测试。导出会事先检查全部目标，遇到同名异内容文件会停止。输出完全一致时可重复运行。核验通过后保留正式目录及共享依赖。针对 v0.1.0、v0.1.1 的历史复现仍在独立副本中使用对应标签自带的工具和文档。

### 报告约定

- 运行 `tools/review.py` 和 `tests/review.py` 要用的标准报告及录制需完整保留。另需 `input-edges.json`、含双端原版录制的 `compatibility.json`、确切 Source 的 `devkit.json` 和本次开发体验的 `development.json`。原生与 Web 六包需一起参加基准测量。
- `tools/cocreation.py` 从八个示例包的构建、通关、真实交接、旧版录制与离线复现数据生成 `development.json`。它与 `build.json`、`compatibility.json` 使用相同的 `version` 和 `revision`。核对步骤会从底层测试记录重新计算。`packages` 以不含扩展名的发行名为键，值含实测 ZIP 的 `sha256`。可重复使用 `--extra 发行名` 显式核对该列表。
- `images` 为 `development.json` 内的映射，键为相对于 `$reports` 的 PNG 路径，用正斜杠，值为拍摄时记录的 SHA-256。标准游戏、外置工程、合集、启停、模板、教程、渲染、运行时报告已登记的图片自动核对。其他新增原图应由各自的测试登记在 `images` 中。遗漏、多出或散列改变均会停止导出。
- 对照页数据在导出时从本批原始报告重新计算。文档链接使用准确大小写的相对路径，保持在 Review 内。保留报告原始字节，包括文本行尾。不要把个人反馈或其他批次的输出放进正式报告目录。报告根目录的 `EVIDENCE.json` 为工具生成的清单保留。
