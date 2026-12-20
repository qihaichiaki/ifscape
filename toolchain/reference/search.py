"""Compact lookup over guide records. Aliases supply vocabulary, never API facts."""

from __future__ import annotations

import re

from toolchain.projects.project import Problem, VERSION
from . import catalog

# A small bilingual bridge between a creator's task and public identifiers.
# The actual signatures, arguments, limits, examples and locations live in
# the bound sources. Guide checks fail on stale identifiers below.
TOPICS = {
    "pmx mmd": ("cli:asset pmx", "doc:pmx", "doc:spring3d"),
    "发丝 骨链 摆动 随动 裙摆 spring3d springbone": ("lua:spring3D", "doc:spring3d", "doc:pmx"),
    "角色导入 导入角色 导入模型 模型导入 重导入 再导入 批量导入 批量重导 blender gltf glb fbx": (
        "cli:asset blender",
        "cli:asset preflight",
        "cli:asset model",
        "doc:blender",
    ),
    "动作库 纯动作 重定向 骨架匹配 motiononly retarget": (
        "cli:asset retarget-plan",
        "cli:asset retarget",
        "cli:asset blender",
        "doc:retarget",
        "doc:blender",
    ),
    "脚底 脚步 落脚 落足 锁脚 台阶 脚贴合 贴地 footing footik foot": (
        "lua:footing3D",
        "doc:footing3d",
        "cli:asset gait",
        "doc:animation3d",
    ),
    "角色 移动 碰撞 控制器 character": ("lua:character3D", "doc:character3d"),
    "动画 动作 状态图 animation": ("lua:animationGraph3D", "doc:animation_graph3d", "lua:animation3D"),
    "分区 区块 流送 streaming partition": (
        "scene:partition",
        "cli:asset partition",
        "lua:stream3D",
        "doc:partition",
        "lua:cells3D",
    ),
    "材质 贴图 纹理 material texture": ("scene:mesh.materials", "lua:material3D", "cli:asset swatch", "doc:materials"),
    "分色 描边 描线 卡通 二次元 风格化 面部 matcap cel shademap shading": ("doc:illustration", "scene:mesh.materials", "lua:material3D"),
    "云层分色 波峰分色 光束 cloudbands wavebands shafts": ("doc:illustration", "lua:environment", "lua:ocean"),
    "光线采样 自适应光线 软影 adaptiveRays": ("doc:native-gpu", "lua:environment"),
    "景深 对焦 光圈 入瞳 清晰半径 aperture focusradius": ("doc:native-gpu", "scene:camera3d", "lua:camera3D"),
    "样球 样片 材质库 试色 swatches": ("cli:asset swatch", "doc:materials"),
    "绒面 织物 丝绒 sheen sheenColor": ("doc:materials", "cli:asset swatch", "lua:material3D", "doc:cloth3d"),
    "穿模 布料 披风 试穿 clothFit cloth-fit": ("doc:cloth3d", "cli:inspect", "lua:cloth3D", "cli:study"),
    "星仪 陈列室 玻璃 折射 焦散 optics refraction caustics": ("doc:template/optics", "doc:materials", "doc:lighting"),
    "导入过期 过期模型 团队清单 资源审计 --imports": (
        "cli:asset audit",
        "cli:package",
        "doc:asset-audit",
        "cli:asset blender",
    ),
    "渲染器 direct3d dx12 d3d12 gl43": ("scene:player", "doc:native-gpu", "cli:run", "doc:build", "cli:inspect"),
    "快门 运动模糊 镜头模糊 shutter": ("doc:native-gpu", "scene:camera3d", "lua:camera3D", "cli:study"),
    "测光 曝光 自动曝光 autoExposure metering": ("doc:native-gpu", "scene:environment", "lua:environment", "cli:study"),
    "大气 天空 日出 日落 雾霾 散射 atmosphere rayleigh mie ozone": (
        "doc:native-gpu",
        "scene:environment",
        "lua:environment",
        "doc:motion3d",
    ),
    "遮挡剔除 可见性 occlusionCulling hiz": ("doc:native-gpu", "scene:environment", "cli:benchmark"),
    "几何簇 分簇 静态减面 clusterPixels clusters": ("cli:asset clusters", "doc:lod", "doc:native-gpu"),
    "远景网格 减面 lod": ("cli:asset lod", "doc:lod", "cli:asset clusters"),
    "dxc 着色器编译": ("cli:hub doctor", "doc:build"),
    "压缩 纹理烘焙 bc7": ("scene:player", "doc:build"),
    "帧诊断 帧分析 性能 掉帧 卡顿 profile profiler benchmark --profile": (
        "cli:benchmark",
        "doc:frame-profile",
        "cli:study",
    ),
    "观察 逐帧 快照 调试 inspect": ("cli:inspect", "cli:study", "doc:study"),
    "点击 误触 鼠标 点选 click mouse": ("doc:pointer", "lua:mousePresses", "lua:clicked"),
    "相对鼠标 环视 锁定光标 relativeMouse mouseDelta": ("lua:mouseDelta", "doc:pointer", "scene:player"),
    "叠加层 模块签名 windowsMicrosoftSignedOnly": ("doc:build", "scene:player"),
    "拾取 指针 射线 球面 picking pointer": ("lua:pointerRay3D", "doc:pointer", "lua:hitSphere3D", "lua:cameraRay"),
    "关节 铰链 电机 joint hinge": ("scene:joints3d", "lua:joint3D", "doc:dynamics3d"),
    "刚体 物理 受力 碰撞体 physics rigidbody": ("scene:body3d", "doc:dynamics3d", "lua:contacts3D"),
    "场景 切换 scene": ("scene:scene", "lua:scene", "doc:scenes"),
    "实例 植被 instances": ("cli:asset instances", "doc:instances"),
    "预制件 prefab": ("cli:asset prefab", "doc:prefabs"),
    "地形 高度图 terrain": ("cli:asset terrain", "doc:terrain"),
    "照明 灯光 灯 阴影 light": ("scene:light", "lua:light3D", "doc:lighting"),
    "环境 天空 雾 后处理 调色 environment": ("scene:environment", "lua:environment", "doc:lighting"),
    "摄像机 相机 镜头 camera": ("scene:camera3d", "lua:camera3D", "lua:cameraBoom"),
    "导航 寻路 navigation pathfinding": ("lua:navPath3D", "doc:navigation3d", "lua:navBake3D"),
    "音效 声音 音频 audio": ("doc:audio", "lua:play", "doc:soundbank"),
    "输入 手柄 按键 键盘 input": ("lua:actions", "doc:gamepads", "lua:pressed"),
    "存档 保存进度 savegame": ("lua:save", "lua:load"),
    "脚本 回调 上下文 lua script hooks": ("lua:context", "scene:game"),
    "构建 编译 build": ("cli:build", "doc:build"),
    "导出 打包 交付 发布 package": ("cli:package", "cli:hub export", "doc:build"),
    "重命名 迁移资源 移动素材 rename": ("cli:asset move", "doc:asset-audit"),
    "新建 创建 模板 入门 start": ("cli:new", "cli:hub templates", "cli:studio open"),
    "编辑器 试玩 工作台 studio": ("cli:studio open", "doc:studio-3d"),
    "检查 验证 测试 回放 test": ("cli:test", "cli:validate"),
    "依赖 安装 诊断 doctor": ("cli:hub doctor", "cli:hub verify"),
}


def _terms(query):
    for word in re.findall(r"[a-z0-9_.-]+|[\u3400-\u9fff]+", query):
        yield word
        if len(word) > 2 and ord(word[0]) > 255:
            for i in range(len(word) - 1):
                yield word[i : i + 2]


def rank(items, query, kind):
    query = query.casefold().strip()
    terms = set(_terms(query))
    matches = {}
    # A general noun provides context when an action is also present.
    # “角色 落脚” should lead to foot placement before movement controls.
    general = {"角色", "场景", "诊断", "动画", "素材", "character", "scene", "animation"}
    for topics, names in TOPICS.items():
        weight = max(
            (
                1 if t in general and t != query else 4 + min(len(t), 4)
                for t in topics.split()
                if t in terms or (ord(t[0]) > 255 and t in query)
            ),
            default=0,
        )
        if weight:
            for i, name in enumerate(names):
                matches[name] = max(matches.get(name, 0), 20 + weight * 10 - 7 * i)
    if not query:
        matches = {
            k: 20 - i
            for i, k in enumerate(
                (
                    "cli:new",
                    "lua:context",
                    "scene:game",
                    "cli:studio open",
                    "cli:build",
                    "cli:test",
                    "cli:package",
                    "doc:build",
                )
            )
        }
    scored = []
    for key, row in items.items():
        group, name = key.split(":", 1)
        if kind and group != kind:
            continue
        title = row["title"].casefold()
        name = name.casefold()
        score = matches.get(key, 0)
        if query:
            if query in (key.casefold(), name, title):
                score += 450
            elif query in name or query in title:
                score += 7 if group == "doc" else 50
            for term in terms:
                if term in name.split(" ") or term in row.get("options", {}):
                    score += 25
                elif term in name or term in title:
                    score += 6
            extra = [*row.get("fields", ()), *row.get("hooks", ()), *row.get("sections", ()), *row.get("options", ())]
            score += sum(18 if x.casefold() == query else 2 for x in extra if query in x.casefold())
            if not score:
                continue
        scored.append((-score, key))
    return [key for _, key in sorted(scored)]


def answer(args, *, parser_factory, parse_argv):
    data, package = catalog.load(parser_factory, check=args.check)
    items = data["items"]
    base = {"version": VERSION, "mode": "workshop" if package else "source"}
    if args.check:
        missing = sorted({name for names in TOPICS.values() for name in names} - items.keys())
        if missing:
            raise Problem("guide_drift", "Search aliases refer to missing references.", symbols=missing)
        return {**base, **catalog.summary(data)}
    from .cards import detail, preview

    players = package["luaPlayers"] if package else []
    base.update(target=args.target, bundledLua=args.target in players)
    if args.detail is not None:
        if args.detail not in items:
            choices = rank(items, args.detail.split(":", 1)[-1], None)[:4]
            raise Problem("guide_id", "Use the exact id returned by guide.", choices=choices)
        base["item"] = detail(data, args.detail, args.target, args.example, bool(package))
    else:
        keys = rank(items, " ".join(args.words), args.kind)
        page = keys[args.offset : args.offset + args.limit]
        base.update(total=len(keys), results=[preview(data, k, args.target) for k in page])
        if args.offset + len(page) < len(keys):
            base["nextOffset"] = args.offset + len(page)
        if not page:
            base["hint"] = "Try a shorter identifier or guide --kind lua. Remove --offset to start over."
        else:
            base["hint"] = "guide --detail ID"
    doctor = args.target
    if args.project:
        from .context import describe

        base["project"] = describe(args.project, args.target, players, base.get("item"), bool(package), parse_argv)
        if base["project"]["route"] == "compiler":
            doctor += "-cpp"
    base["checkTarget"] = f"hub doctor --require {doctor}"
    return base
