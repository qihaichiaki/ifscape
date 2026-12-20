# 星仪陈列室

一张可转动日光的静物台，用于观察折射、玻璃吸收、抛光金属和实时焦散。按 **T** 巡展，按 **H** 查看帮助。更多键鼠和手柄操作见 [PLAY.md](PLAY.md)。

本工程明确选择 Windows D3D12，需要 Shader Model 6.6、资源绑定层级 3 和 DXR 1.1。建议使用独立显卡。若帧耗过高，可在 `scenes/salon.json` 中把 `samples` 改为 1，`caustics.resolution` 改为 256，或关闭 `horizonOcclusion`。GL43 和 Web 不具备本例所需的折射路径。

## 试着改一件东西

1. 在 Studio 选中 `Cobalt`，打开 `blue` 槽。把钴蓝色的 `attenuationDistance` 从 0.33 米加到 0.8 米，观察蓝球中心和边缘的差别。
2. 把 `caustics.blend` 设为 0，再设回 1。对比相同机位下桌面亮斑的位置和颜色。开启焦散时，玻璃与桌面应位于光照球体内。
3. 通过 `assets/coatings/Amber.material.json` 同时改变琥珀瓶和前景小球。瓶内的 `Garnet` 仍可独立调色。
4. 机位在 `game.json` 的 `config.views`，转动机械环和镜头的逻辑在 `assets/scripts/main.lua`。场景和材质文件可以直接修改。

## 复现画面

在工作包目录打开 PowerShell，将 `$game` 设为你创建的工程目录。输出需要一个新目录。

```powershell
.\Ifscape.Cli.exe study "$game" --script "$game\tests\optics.json" --at 24,106,222,266,306,474 --history 16 -o .\OpticsStudy
```

第 222 帧与 266 帧对照星仪停下时的焦散，第 306 帧显示磨砂玻璃。第 106 帧可以查看瓶里的三只机械环。

## 重建原始资源

模型、纹理、灯箱和场景均用若境的几何和材质工具生成。随包的 GLB 和材质可直接使用。需要重新生成时，在工作包根运行以下命令。脚本只写入全新目录，保留在 Studio 中做过的修改。

```powershell
.\Runtime\python.exe -E -s -B -X utf8 "$game\art\rebuild.py" --engine .\Engine --out .\OpticsArt
```

在引擎源码根目录也可以用 `python -B templates/optics/art/rebuild.py --engine . --out NEW_DIRECTORY`。重建结果包括 `scenes`、模型、纹理、材质与灯箱，不包含玩法脚本、工程设置、封面和重放。
