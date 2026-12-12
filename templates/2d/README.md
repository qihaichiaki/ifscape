# 星点收集

用方向键或 WASD 控制飞行员，依次穿过三颗星光。按 R 重开。

- 修改 game.json 中的 config.speed 可调整飞行速度。调整速度后请同步检查 tests/collect.json 的位置断言。
- scenes/main.json 定义精灵、四帧图集、碰撞体和可复用的星光模板。
- src/game.cpp 处理输入、碰撞反馈、得分与界面。可通过 inspect --select /state/score 查看进度。
- assets 包含模板原创素材。安装 Pillow 后执行 python art/rebuild.py 可从代码重建，游玩无需 Python。

Windows 包解压后运行同目录的 exe。Web 包请在解压目录启动普通静态 HTTP 服务器，浏览器访问服务器首页。
