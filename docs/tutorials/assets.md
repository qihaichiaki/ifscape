# 美术和资源管线

从引擎根目录执行。`art/` 放源脚本、参考许可、种子和布局，`assets/` 放运行时成品，`scenes/` 放场景，`src/` 只引用相对路径。文件名建议用小写英文、数字、下划线，保持扩展名和大小写精确。引擎保留 `engine/` 前缀。Windows 包使用独立文件，Web 构建会把同一批数据装入 `game.data`。

## 一个可验证的模型

以下示例假定使用源码默认工程目录 `games/`。先用 `python ifscape.py new workshop --template 3d` 新建工程。指定了其他父目录时，把后面命令中的 `games/workshop` 换成实际路径。按 [C++ 指南](../reference/cpp.md) 替换 `src/game.cpp` 为计数器，把模板的玩法测试替换为同页的 JSON 用例。把下面的 Python 存为 `games/workshop/art/bell.py`，先创建 `art` 目录。执行时工作目录为引擎根目录，项目本身也可放在仓库外。它会输出两根骨骼、一个循环动作和三个材质的独立 GLB。

```python
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from toolchain.paths import TOOLS
sys.path.insert(0, str(TOOLS / "python"))
from toolchain.assets import Mesh, Rig, BinaryScene

m, rig = Mesh("bell"), Rig()
base = rig.bone("frame", (0, 0, 0))
swing = rig.bone("pendulum", (0, 2.7, 0), base)
m.joint = base
for x in (-1.18, 1.18):
    m.box((x, 1.35, 0), (.16, 2.7, .16), "336575")
    m.box((x, .15, 0), (.46, .30, .46), "2c4651")
m.box((0, 2.8, 0), (3.1, .2, .32), "327c7c")
m.joint = swing
m.post((0, 2.1, 0), (0, 2.7, 0), .045, "c44932")
m.mat = "brass"
m.lathe((0, 1, 0), [(0, .58), (.1, .57), (.2, .48), (.86, .37), (1.1, .13)], "ffb637", 16)
m.mat = "glow"
m.oval((0, .94, 0), (.14, .20, .14), "fff59e")
rig.channel("sway", swing, "rotation", [0, .65, 1.3], [(0, 0, -14), (0, 0, 14), (0, 0, -14)])
out = Path(__file__).resolve().parents[1] / "assets/models/bell.glb"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(BinaryScene(m, rig=rig).bytes())
```

把下列内容存为 `games/workshop/scenes/workshop.json`。计数器示例不依赖模板里的灯泡实体，因而可以切换到这个场景。

```json
{
  "name": "workshop",
  "camera3d": {"eye":[2.6,2.9,6.3],"target":[0,1.3,0],"fov":40},
  "environment": {"shadowSize":10,"sky":"#5395c0","horizon":"#f6dfad"},
  "entities": [
    {"id":"base","position":[0,-0.18,0],"scale":[5,0.36,3.8],
     "mesh":{"model":"@cube","color":"#74a692"}},
    {"id":"bell","mesh":{"model":"assets/models/bell.glb","animation":"sway"}}
  ]
}
```

```powershell
python games/workshop/art/bell.py
python ifscape.py asset model games/workshop/assets/models/bell.glb --json
python ifscape.py validate workshop --json
python ifscape.py screenshot workshop --scene workshop --frames 26 --out .local/reports/local/bell.png
python ifscape.py screenshot workshop --scene workshop --frames 26 -p web --out .local/reports/local/bell-web.png
python ifscape.py compare .local/reports/local/bell.png .local/reports/local/bell-web.png --mean-rgb 3
```

要让双击启动进入新场景，将 `game.json` 的 `scene` 设为 `scenes/workshop.json` 再构建。默认 `run` 启动交互程序，附带 `--scene` 时会进入有界回放。教程验证脚本 `tests/integration/tutorial.py` 直接读取两份文档的代码块。

## 3D 创作和导入

- 独立的 [几何工具](../../toolchain/assets/mesh.py) 提供 `box`、`beam`、`post`、`lathe`、`oval`、`hoop` 和凸多边形。`m.mat` 选择材质。默认有 `clay/brass/glow/cloud`，也可传 `BinaryScene(m, materials={"jade":{"roughness":.45,"metallic":.1}})`。纹理为 PNG 字节，带贴图的面需要 UV。几何颜色填 sRGB 十六进制，写入顶点色时转换到线性空间。
- [骨骼与导出](../../toolchain/assets/gltf.py) 以模型空间支点创建单根树。设置 `m.joint` 后生成的刚性部件跟随该关节。`channel` 时间用秒，旋转用局部欧拉度数，位移为绑定姿态上的增量，缩放为三元组。导出器写 LINEAR 轨道，运行时还支持 STEP 和 CUBICSPLINE。验证动作名称时查 `asset model` 的 `animations`。
- 外部工具可导出 glTF 2.0，右手系、+Y 向上、米制、逆时针三角形，推荐单文件 GLB。使用普通 POSITION、NORMAL、TEXCOORD_0、COLOR_0，蒙皮用 JOINTS_0 / WEIGHTS_0，单皮肤最多 64 个关节。支持基础色、金属粗糙度、发光与透明裁剪，贴图为 PNG/JPEG。限制见 [已知问题](../manual/limitations.md)。
- `asset unpack` 把自包含 GLB 输出到新目录。默认写 `.gltf` 和外部二进制/图片，加 `--embedded` 改成 data URI。文本 glTF 的相对依赖随目录一起复制。禁止使用网络资源和越界路径。`validate` 检查引用、缓冲范围和图片头，真实解码请用截图回放确认。
- 参考 [风铃谷地图](../../examples/vale/art/layout.py)、[地形](../../examples/vale/art/landscape.py)、[植被](../../examples/vale/art/trees.py)、[建筑](../../examples/vale/art/architecture.py)、[道具](../../examples/vale/art/bells.py)、[角色](../../examples/vale/art/courier.py)。共用布局来生成几何和碰撞，避免两份手调坐标。

```powershell
python ifscape.py asset model examples/vale/assets/models/courier.glb --json
python ifscape.py asset unpack examples/vale/assets/models/tower_maple.glb --out games/workshop/assets/maple
```

## 2D、文字和声音

```powershell
python ifscape.py asset atlas examples/tide/assets/ui/sound.png examples/tide/assets/ui/muted.png --columns 2 --fps 0 --out games/workshop/assets/ui/sound.png
```

图集按输入顺序从左到右、从上到下排列。输入需同尺寸，工具限制为 4096×4096。将输出的 `sound.sprite.json` 内容用作实体的 `sprite`，`frame` 取 0 或 1。精灵尺寸以设计像素计，`layer` 越大越靠前，同层按实体 ID。`fps` 大于 0 可自动推进。也可以直接使用 `ui.image` 的 UV。视差、帧动画、光晕与粒子见 [汐光游记工坊](../../examples/tide/art/README.md)。

构建时 [字形脚本](../../toolchain/build/font_atlas.py) 从 `game.json`、`src/`、`scenes/` 和 `assets/` 中扩展名为 `.cpp`、`.h`、`.hpp`、`.json`、`.inc`、`.lua` 的文件收集字形，另外读取 `assets/glyphs.txt`。动态拼接或外部提供的中文提前列入该文件。使用随仓库提供的 Noto Sans SC，单图集最大 4096²。新增字形需要增量构建，直接 F5 不会运行字形生成器。Windows 可将自制图标放入 `assets/icon.ico`。

音频采用未压缩 PCM WAV，示例以单声道 24 kHz、16 位整型为主。运行时解码到双声道 48 kHz 浮点，长音乐会占用较多内存。把启动即用的文件列入 `game.json` 的 `preload`，在实际更新中通过 `ctx.audio` 播放。参见 [海底乐曲](../../examples/tide/art/soundtrack.py) 与 [风铃谷乐曲](../../examples/vale/art/sound.py)。

## 再生成和许可

```powershell
python examples/tide/art/generate.py --check
python examples/vale/art/generate.py --check --scene
```

两条命令都在临时目录重建后逐文件核对 SHA-256。`--output 新目录` 可导出预览。去掉 `--check` 和 `--output` 会更新原项目，先确认没有要保留的手工修改。`--scene` 同步生成风铃谷地图。自有素材保留生成脚本、依赖版本、布局和种子。引入外部素材时记录原始链接、作者、许可、改动和随包声明，依赖见[第三方清单](../../licenses/README.md)。
