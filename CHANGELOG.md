# 更新记录

## v0.4.0 · 开发候选

- **二维制作**　新增[平台动作模板](templates/platformer/README.md)、动作输入、移动平台、离台宽限、冲刺缓存和片段事件。支持局部布光、短音变速、音乐渐变和按动作合并音效。
- **回放与反馈**　可逐步改变按键时点、追踪状态、定点取帧，检查常速显示和混音。脚本绘制的对象可以登记选区，Studio 可以定位并试听两版声音的差异。
- **工程管理**　[若境中心](apps/hub/README.md)支持新建、查找工程、核对占用和管理网页试玩。Studio 可单独调整预览帧率。自由飞行时按 F8 写反馈，先前的相机更新不再打断输入。更改资料位置后，活动会话沿用启动时的目录。
- **源码布局**　入口集中在 `apps/`，工程工具放在 `toolchain/`，安装和导出脚本放在 `scripts/`。随引擎维护的游戏移至 `examples/`。已有个人工程沿用原路径和 ID。构建前核对[本机目录](docs/manual/locations.md)，在新位置重新构建，保留旧资料与匹配的运行程序。
- **资料保护**　切换工程库后，预览或应用存档、反馈等位置时会检查旧工程和未登记的工程。Windows 新建工程或读写目录设置遇到短时文件占用时会有限重试。持续占用不会解除资料保护，新建工程不会覆盖同名目标。已有误设的资料见[恢复说明](docs/manual/locations.md)。
- **引擎开发**　加入[按改动选测与测试检索](docs/development/testing.md#checks)、双端回放比对和[源码风格检查](docs/development/style.md)。修正 Studio 音频与短片测试、[跨目录重构的构建测量](docs/development/iteration.md)和[完整发行批次目录](docs/development/testing.md#batch)，可先检查输入再运行。

二维候选的独立技术验收有条件通过。创作者已试玩两款外置作品，指出《长夜回灯》的[四项战斗体验问题](docs/design/benchmarks.md#combat-feedback)。工程管理、浏览器常速显示和完整离线交付仍有[待复查项](docs/manual/limitations.md)。这些结论只适用于对应候选，整版签收和正式发行尚未确认。
