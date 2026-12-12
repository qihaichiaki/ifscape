# 节拍接力

按住右方向键穿过三道门。经过门的那一步按住空格可得双分，总分达到 5 分即成功。按 R 重来。

- 在 `assets/scripts/rules.lua` 中把 `return 2` 改成 `return 3`。通过 `reloadData` 重载后，同时按住右方向键和空格，到第 48 步检查 `/state/entities/first/points`。
- `/config/stride` 在下一次移动时读取。目标分数从 `/config/target` 复制到 `/state/target`，需要重启当前场景才会重新读取。
- `tests/relay.json` 在原规则下验证首门、成功、重开和失败。改规则后同步检查新的预期。

几何图形由场景和 UI 直接绘制，不需要编译游戏 C++，无需额外素材。
