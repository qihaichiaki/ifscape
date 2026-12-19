# 离线准备 Windows 开发环境

DevKit 保存 Emscripten 的原始归档和配套的 Python 安装包。可以把它与源码一起带到离线的开发机。游玩 Windows 成品和部署 Web 成品都无需安装 DevKit。Lua 从源码直接编译。

## 本机前提

- Windows x64、普通 CPython 3.14 x64 和 pip。锁定的二进制 wheel 不适配自由线程构建、ARM64 或其他 Python 小版本。
- 原生编译需要 Visual Studio 的 C++ 桌面开发工具、MSVC x64、Windows SDK、CMake 3.22 以上和 Ninja。脚本可查找 VS 附带的 CMake 和 Ninja。复用旧引擎的构建目录时，自动刷新旧 CMake 缓存需要 3.24+。使用 3.22 或 3.23 时请传入空的 `--build-dir`。
- Web 自动化需要本机 Chrome 或 Edge 和 WebGL 2。可用 `IFSCAPE_BROWSER` 指向浏览器可执行文件。
- 开发依赖包不含微软编译器、主机 Windows SDK、系统 Python 安装程序或浏览器。请预留数 GB 可用空间。完整编译多个独立目标还会生成各自的对象文件。

## 从本地文件安装

先完整解压源码 ZIP，在其根目录执行命令。`$kit` 填写依赖 ZIP 的真实位置，直接传入原始 ZIP。无需手工解压依赖包。

```powershell
$kit = "D:/Kits/Ifscape-DevKit-4.0.16-win64-py314.zip"
python scripts/devkit.py check $kit
if ($LASTEXITCODE) { throw "DevKit check failed" }
python scripts/devkit.py install $kit
if ($LASTEXITCODE) { throw "DevKit installation failed" }
python ifscape.py build templates/2d --tests --json
python ifscape.py test templates/3d -p web --json
```

`check` 按源码内的固定 SHA-256 校验四份 SDK 相关归档与六个 wheel。`install` 在校验全部成功后填充 `.local/dependencies/` 和 `.local/tools/`，使用 pip 的 `--no-index --no-deps --target` 参数和 emsdk 的本地缓存。ZIP 中的 `sdk/` 和 `wheels/` 按源码锁定的文件名安装到[本机目录](../manual/locations.md)。只在这份源码中使用 SDK 和 Python 包，无需改系统 PATH。已存在的缓存若与预期不同会停止。建议用新解压的源码目录，避免混合旧包。

其他 Python 版本可尝试通过 `python scripts/bootstrap.py --python --web` 在线安装。若已有兼容 SDK，可在当前终端将 `IFSCAPE_EMSDK` 指向其根目录。普通增量构建无需重新安装。

## 重新制作依赖包

在当前源码根目录运行以下命令。标准 CPython 3.14 x64 和 pip 即可准备依赖 ZIP，无需安装若境或准备以前的发行物。把 `$kit` 换成新的输出文件，保留它供同一锁定版本重复使用。请为下载、校验和离线恢复预留足够的临时空间。

```powershell
$kit = Join-Path $PWD '.local/dependencies/Ifscape-DevKit-4.0.16-win64-py314.zip'
python -B scripts/devkit.py prepare "$kit"
if ($LASTEXITCODE) { throw 'DevKit download failed' }
python -B scripts/devkit.py check "$kit"
if ($LASTEXITCODE) { throw 'DevKit check failed' }
```

`prepare` 在临时目录从上游取得四份 SDK 归档，并由 pip 按固定版本和 SHA-256 取得六个 wheel。校验后新建 ZIP，再逐项复核。不会激活 SDK，也不会修改系统环境。网络允许直连且本机代理不可用时，可在 `prepare` 后加 `--direct`，仅对本次准备的上游连接生效。

已有完整的当前缓存时，可以在源码根目录运行 `python -B scripts/devkit.py pack "$kit"`。离线安装后即可按此方式从本机重建。只有已安装的 Python 模块、没有原始 wheel 时请用 `prepare`。离线验证和制作 Windows 工作包还需要前述编译工具和浏览器。

## 依赖来源

- Emscripten SDK 4.0.16、对应的 Wasm 编译工具、Node 22.16.0 和 SDK 专用 Python 3.13.3 使用 [emsdk](https://github.com/emscripten-core/emsdk/tree/4.0.16) 指定的 Windows x64 分发文件。地址与散列见源码 `scripts/bootstrap.py`。内含的 Python 仅供 SDK 使用。
- PyPI 原始 wheel 包括 [Pillow](https://pypi.org/project/pillow/12.2.0/)、[NumPy](https://pypi.org/project/numpy/2.4.4/)、[Playwright](https://pypi.org/project/playwright/1.58.0/)、[greenlet](https://pypi.org/project/greenlet/3.5.6/)、[pyee](https://pypi.org/project/pyee/13.0.1/) 和 [typing-extensions](https://pypi.org/project/typing-extensions/4.16.0/)。原始文件名和散列在源码 `scripts/wheels-cp314-win_amd64.json`。
- 各依赖仍适用原有授权，保留原始归档中的许可证和声明。游戏运行库、字体及 SDK 许可汇总见 [第三方清单](../../licenses/README.md)。此缓存用于本地开发和复现，没有上传到公开平台。

## 可选的 Studio 组件

完整 Source 已带 `apps/studio/` 和 `scripts/Studio.cmd`。在只需 CLI 的新安装中可以不解出这两项。保留 `scripts/Play-Web.cmd` 即可用脚本预览已解压的 Web 游戏。构建、回放、打包 Windows 与 Web 游戏都可独立运行。已有正式游戏无须安装 SDK、Python、Node.js 或 Studio。

为纯 CLI 安装加回工作台时，先核对[同版交付校验值](release.md)。将同版的 `Ifscape-v<版本>-Studio.zip` 解压到含 `ifscape.py` 的配套引擎根目录，得到 `Studio.cmd`、`Studio.json` 和 `apps/studio/`。请使用没有旧组件的新目录，避免覆盖自行修改过的文件。运行 `python -B apps/studio/build.py` 校验前端清单，或用 `--out` 指定尚不存在的 ZIP 重建。运行 `python ifscape.py studio open` 打开工作台。桌面浏览器需支持 WebGL 2。首次编译使用已安装的 Emscripten 工具。前端资源均随包提供，运行时没有外部模块下载。
