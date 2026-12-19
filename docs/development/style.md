# 若境源码风格

修改前从[工程结构](../architecture/structure.md)确认归属，读同目录的实现和测试，再用[测试入口](testing.md#checks)找同类用例。以下约定适用于引擎自有代码。第三方库保留原样，生成文件从生成器更新，个人游戏由作者决定风格。

## 让下一位开发者能接着改

- 用领域里的名字。区分工程 ID、具体副本、构建身份和会话 ID。时间、帧和字节等量带上单位，明确起止是否包含端点。沿用已有 JSON 字段、错误码和大小写。
- 一个函数先说清一件事。把校验放在写入前，尽早处理不合法的输入。跨模块接口写明输入、输出、所有权与失败后的状态。注释解释做法的原因、约束和容易误判的边界。
- 同一规则放在能被调用方共同使用的位置。例如，存档位置的约束在 [locations.py](../../toolchain/workspace/locations.py) 实现，CLI 和 Studio 共用。增加界面入口时复用这条规则。工具链保持独立，不从应用、测试或发行脚本导入实现。
- 游戏特有玩法留在工程内。出现第二个实际用例时比较差异，先共享最小的稳定行为。引入缓存、并行、索引或新格式时保留一条可以对照的简单路径，用[相同输入实测](iteration.md)收益、峰值开销和失效条件。更多取舍见[模块设计审查](../design/ai-development.md#module-review)。
- 保持变更能单独审阅。修问题时先用原用例或新负例重现，补一个正常路径。只整理本次涉及的语句，保留无关的手改和已有风格。

## 文件与命名

[EditorConfig](../../.editorconfig) 和 [Git 属性](../../.gitattributes) 约定 UTF-8 无 BOM、空格缩进、LF 和文件末尾换行。Windows 批处理用 CRLF。代码以 120 列为参考，优先在参数、表达式和条件的自然边界换行。原始数据串、路径和测试输入保持语义完整。

| 代码 | 写法 |
| --- | --- |
| Python | 4 空格。模块、函数和变量用 `snake_case`，类用 `PascalCase`，常量用 `UPPER_CASE`。路径用 `Path`，公共接口优先标注类型。导入按标准库、依赖和项目分组。可选工具在使用处加载，命令行入口保留最小依赖。 |
| C / C++ | 4 空格。按 [.clang-format](../../.clang-format) 排版。C++ 类型用 `PascalCase`，函数和变量用 `lowerCamelCase`。资源交给有明确生命周期的对象管理。引擎公共接口放入 `ifscape`，文件内辅助实现留在源文件。 |
| JavaScript、CSS、HTML | 2 空格。沿用浏览器原生模块，变量和函数用 `lowerCamelCase`，类用 `PascalCase`。状态、命令和绘制各自归位。改 Studio 前端时同步检查[构建与资源清单](../../apps/studio/build.py)。 |
| Lua | 4 空格。局部变量和回调用已有玩法接口的命名，内部函数用 `local`。可重放的状态留在游戏状态里，绘制期间保持规则不变。 |
| C#、CMake 和 JSON | C# 用 4 空格，类型和方法用 `PascalCase`，局部变量用 `camelCase`。CMake 和 JSON 用 2 空格。配置沿用现有字段顺序，避免无关重排。 |

## 在提交前检查

`python -B -m tests integration.layout` 检查受 Git 管理的自有源码文本、工具链依赖方向、文档链接和入口。新文件先加入索引。无 Git 的源码包仍可检查依赖方向和最小命令行。

需要检查 Python 或 C/C++ 格式时，在 Git 工作树里运行下面的命令。Python 使用 [Ruff 配置](../../ruff.toml) 和本机 Ruff。可用已有的 PATH 工具，或在仓库根目录单独安装 `python -m pip install --target .local/tools/style ruff==0.14.10`。C/C++ 使用 PATH 或 Visual Studio 附带的 clang-format，本次验证用 20.1.8。仅在对应语言有改动时查找工具。

```powershell
python -B -m tests style
python -B -m tests.style --base HEAD~1
python -B -m tests.style --fix tests/catalog.py
git diff
git diff --cached
```

前两条只检查。默认相对 HEAD，覆盖工作区、暂存区和未跟踪的自有源码。也可在末尾限定文件或目录。Git 检查已跟踪差异中的空白，Ruff 对涉及的 Python 文件检查未定义名称、无效控制流等问题。格式化按新增或修改行定位，工具可能扩展到完整语句。新文件检查全篇。

检查工作区时以 `--base` 为准，检查暂存改动时以 HEAD 为准。两份内容和基线相同的文件只查一次。若暂存的 Python 或 C/C++ 文件在工作区又改过、恢复过或被删除，工具会从 Git 索引读取暂存内容，按原路径交给 Ruff 或 clang-format。排版配置和工具取自当前工作区。Git 也会分别核对两份差异中的空白。

第三条示例只改写指定文件的工作区内容，永不重新暂存。范围内任一待排版文件在暂存区与工作区有不同改动时，`--fix` 在写入前停止，仍可先做只读检查。请复查两份差异，选择要保留的内容后重新检查。日常单测、游戏构建和工作包均不需要格式化工具。
