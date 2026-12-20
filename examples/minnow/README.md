# 咕噜 · A Flying Minnow

夜潮里有一条会唱歌的小飞鱼。按住空格或鼠标左键让它鼓起脸颊，松开便能吹出一串音符。用鼠标划过泡泡，试着弹出一小段旋律。

从引擎源码根目录运行。可将本例整个目录复制到自己的游戏工作区，改用副本的路径。开发包中用 `Ifscape.Cli.exe` 代替 `python ifscape.py`。

```powershell
python ifscape.py run examples/minnow
python ifscape.py test examples/minnow --render
python ifscape.py test examples/minnow --platform web --render
```

鼠标左右移动时咕噜会看过来。方向键环视，滚轮拉近或拉远，R 回到正面。自动回放 [smile.json](tests/smile.json) 会依次检查鼓腮、转头看向鼠标、交回动画、张嘴发声、吹出五颗泡泡、戳破一颗和切到背面。首帧操作提示在第一次蓄力时淡出。

## 借用咕噜

[模型](assets/minnow.glb)可单独复制。单位米，Y 朝上，**局部 +Z 朝前**，以躯体中心为原点，头尾约 0.91 米，展鳍 1.3 米。几何、顶点色、材质、动画与骨架全部内嵌。主画面 12 个图元、26,542 个三角形、18 个关节，适合近景单体引导。

| 节点 | 约定 |
| --- | --- |
| `Face` | `Blink` 闭眼、`Puff` 鼓腮、`Smile` 微笑、`Call` 张嘴，通常用 0 到 1。`Gaze` 用 −1 到 1，正值看向局部 +X |
| `Silk` | `Fan` 展开双鳍、背鳍和尾鳍，通常用 0 到 1 |
| `nose`、`bell`、`heart` | 口边、额灯、身体中心的骨骼挂点 |
| `tip.L`、`tip.R`、`tip.tail` | 左右翼尖与上尾尖的骨骼挂点 |

`swim` 是 3.6 秒循环，`answer` 是 1.5 秒应答，后者在约 0.86 秒张嘴最明显。示例从 `answer` 的 0.30 秒处进入，约 0.17 秒后交回蓄力时接管的两个形态键。参见 [main.lua](assets/scripts/main.lua) 和[形态键文档](../../docs/morph3d.md)。

## 重新生成资源

全部模型、纹样、薄膜泡泡和两枚合成音色来自 [art](art/) 下的 Python 与 NumPy 源码。可在本例目录执行以下 PowerShell，把新版本与现有文件分开比较。

```powershell
$out = Join-Path $env:TEMP ('minnow-' + [guid]::NewGuid())
python art/drops.py $out
python art/minnow.py "$out/minnow.glb"
```

`sculpt.py` 将参数曲面组织成蒙皮图元，适合复用到同类程序化小角色。`minnow.py` 保持各表情的顶点顺序一致，同时导出位置和法线增量。`drops.py` 合成月光泡泡贴图以及短促的水滴声和余韵较长的风铃声。
