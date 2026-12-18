# 汐光游记 · 素材工坊

从项目根运行。所有图像与音频都已提交，直接构建游戏无需安装美术工具。全部坐标以像素为单位。颜色为 sRGB，PNG 使用直通 alpha。生成器不读取个人字体目录或网络。

```powershell
python examples/tide/art/generate.py --check
python examples/tide/art/generate.py --only creatures
```

普通重建依赖 Python、Pillow 和 NumPy。基线环境为 Python 3.14.3、Pillow 12.2.0、NumPy 2.4.4。直接生成会覆盖对应输出。`--check` 在临时目录重建并对比 SHA-256，不改原文件，不一致时返回 1。用 `--output 新目录` 可单独导出。不同的压缩库、字形栅格器或数学库版本可能导致文件字节不同。

| 入口 | 输出和修改点 |
|---|---|
| `ink.py` | 超采样曲线、渐变、曲线宽度和局部坐标 |
| `creatures.py` | 金鳐、水母、汐光珠、鱼群。图集等间距采样连续动作，相位不重复终点 |
| `depths.py` | 折射光、鲸、城市、桥梁。横向卷动使用不同速率 |
| `reef.py` | 分形珊瑚、前景、柱体。障碍主要可碰撞区域宽 112，顶部距画布上边约 65 |
| `gate.py` | 海月门、旋转光环、汐光徽记与粒子 |
| `interface.py` | 中文标题、菜单、图标、HUD |
| `soundtrack.py` | D 宫五声音阶原创乐曲、拾取音阶和反馈声。24 kHz、PCM16、单声道、48 秒循环 |

## 来源与许可

此目录脚本原创生成角色、场景、UI 和音乐，未使用外部游戏图像、预制模型或音频采样。标题使用 [Ma Shan Zheng](https://github.com/google/fonts/tree/main/ofl/mashanzheng) 的中文笔画。Copyright 2018 The Ma Shan Zheng Project Authors，采用 [SIL Open Font License 1.1](../assets/ui/MaShanZheng-OFL.txt)。`TidekeeperDisplay.ttf` 是仅用于静态标题的重命名字形子集，保留许可证及版权信息。

要重建子集，可另装 fonttools 4.61.1，将[原始字体](https://cdn.jsdelivr.net/gh/google/fonts@main/ofl/mashanzheng/MaShanZheng-Regular.ttf)传给 `python examples/tide/art/subset_font.py 路径`。脚本校验 SHA-256 后生成。修改标题时需同步字符清单。运行时动态中文由引擎提供。
