# 三盏灯

按数字键 1、2、3 或点击对应灯球，可分别开关三盏灯。全部点亮即可完成。按 R 重置。

- game.json 中的 config.glow 控制点亮后的自发光强度。
- scenes/main.json 使用引擎内置立方体和球体。可在 assets 中加入自己的 GLB，替换 mesh.model 为 assets/模型文件名。
- src/game.cpp 使用世界投影实现点击，/state/lit 按位记录开关，/state/solved 表示是否全部亮起。
- tests/lights.json 演示输入回放和状态断言。

Windows 包解压后运行同目录的 exe。Web 包请在解压目录启动普通静态 HTTP 服务器，浏览器访问服务器首页。
