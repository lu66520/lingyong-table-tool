# 贡献指南

感谢愿意改进 LingYongTable！这份文档说明如何搭建开发环境、跑测试、打包，以及提交改动前需要遵守的红线。

## 环境准备

- 系统：Windows 10 / 11 64 位
- Python：3.12（64 位）；其他版本未验证
- 游戏：需要本机安装《我在地府打麻将》，用于生成数据库 / 读取存档（离线单测不强制要求）

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-build.txt
```

`requirements.txt` 是运行依赖；`requirements-build.txt` 额外包含 PyInstaller。数据库图标提取依赖 `UnityPy` / `pypinyin`（由 `UnityPy` 自动带入图像编解码依赖）。

## 运行与测试

```bat
:: 源码运行（默认进入存档管理页）
python src\main.py

:: 无人值守截图自检
python src\main.py --screenshot out\ui_preview_save.png
python src\main.py --screenshot out\ui_preview_db.png --screenshot-page db

:: 离线单测（25 项）
set PYTHONPATH=src
python -m unittest discover -s tests -t .

:: 源码 CLI 更新数据库（写入 out/）
python src\main.py --cli
```

说明：

- `tests/test_db.py` 是纯离线数据库解析 / 构建 / 缓存 / 护栏测试，不依赖游戏安装目录。
- `tests/test_icons.py` 只测图标匹配纯函数；缺 `pypinyin` 时自动跳过。
- `tests/test_save_draft.py` 会复制本机真实存档到临时目录并构造固定初始状态后测试，**不会写真实存档**；没有本地存档时自动跳过。测试结束会断言真实存档 SHA-1 未变化。

## 打包

```bat
build.bat
```

- 打包由 `LingYongTable.spec` 控制（仓库根目录）。它基于 PyInstaller `--onefile` + 精简过滤：去掉软件 OpenGL、QtNetwork / QtSvg、未用 Qt 插件与翻译、PIL 未用编码器、ast/etcpak 调试符号、OpenSSL 等。
- 修改 `LingYongTable.spec` 的过滤列表后，必须用新 exe 实测：
  - `LingYongTable.exe --cli --out <临时目录>` → 报告应为 **1302 条 / 9 类**、难度规则 10、图标 **381/494**、无警告；
  - `LingYongTable.exe --screenshot <路径> --screenshot-page save` 与 `--screenshot-page baoling` → 退出码 0；
  - 在**存档副本**上执行一次 `--save-set` 写盘与还原。
- **不要删除**图标提取链路依赖（`fmod_toolkit` / `pyfmodex` / `fmod.dll`、`UnityPy`、`Pillow._imaging`、`pypinyin` 词典、Qt 的 `Core/Gui/Widgets` 与 `qwindows` / `qico` 插件、`PySide6/plugins/platforms/qwindows.dll`），否则 exe 的图标提取或界面会失效。
- 改完 `build.bat` / spec 后清理 `build/` 中不需要入库的产物（已在 `.gitignore` 中忽略）。

## 代码地图与扩展点

先读 **[AGENTS.md](AGENTS.md)**，其中写清了模块职责、公开契约、UI 结构与验收清单。常见扩展方式：

### 新增 / 调整数据库类别

在 `src/lingyong/db.py` 中：

1. `KINDS` 增加 `(key, 中文名)`；
2. `KEY_RE` 增加对应词条键的正则命名分组；
3. `GROUP_PREFIX` 增加 `key -> 分组前缀`；
4. 如该类有特殊合并规则（别名、等级变体等），在 `_build_items` 中补特例，否则走通用逻辑；
5. 同步 `tests/test_db.py`（构造样例词条并断言解析结果）、`docs/USAGE.md`、`README.md`、`AGENTS.md` 与 `CHANGELOG.md`；
6. 如需纳入骤降护栏，加入 `GUARDED_KINDS`。

### 新增可编辑数值字段

在 `src/lingyong/save.py` 的 `FIELDS` 中追加 `FieldSpec`（显示名、JSON 路径、类型、分组、范围、提示、快捷值）即可，界面、草稿校验、CLI `--save-set` 与预览会自动接入；随后补一条单测并更新文档。

### 修改界面 / 样式

- 颜色、间距、字体等视觉 token 集中在 `src/lingyong/theme.py`；
- 弹窗统一用 `src/lingyong/dialogs.py`（不要新增原生 `QMessageBox`）；
- 不要改 objectName（QSS 全靠它命中）、信号连接、父子层级，除非同步修改 `theme.py` 与 AGENTS.md 第 5、6 节；
- 改完界面后在 1280×800、1120×900、920×640 下截图检查是否溢出 / 截断，并更新 `docs/images/` 里的预览图。

## 安全红线（务必遵守）

1. **只改存档，不写游戏安装目录**；读取游戏资源一律只读。
2. **绝不整份重序列化 `jsonString`**。必须走 `save.rewrite_raw` 做区间级替换（存档里有高精度浮点数，整份 `json.loads → json.dumps` 会截断数值）；改完要做反向还原校验与读回比对。
3. **不碰这些字段**：`UnlockedLingYongList`、`DiscoveredPaiLing` / `DiscoveredBaoPai`、`AllXcpRepository`、`AllFakeXcp/FakeXcp`、`achievements.*`、角色等级、游戏速度、`Version`。灵俑栏只动 `AllXcp` / `Xcp` / `LingYongSlotNum`；牌面绑定只动 `WorkbenchPaiMianBindList`。
4. **新灵俑零成长**：添加 / 替换 / 删除时清除 `Xcp` 中对应记录且不新建。
5. **局外数值（修为 / 精魄）默认锁定**：界面开关 + 二次确认 + `Draft(allow_meta=True)` / CLI `--allow-meta` 的拦截不能删。
6. **写盘安全链不能跳步**：快照哈希比对 → 游戏进程检测 → 自动备份 → 事务写入 → `integrity_check` → 读回校验 → 失败回滚。
7. **数据库骤降护栏不能绕过**：覆盖旧缓存前必须经过 `db.count_regressions`；触发时抛 `CacheRegression` 并中止写入，仅允许用户显式确认（界面强制覆盖 / CLI `--force`）。
8. **测试只写临时副本**：任何写盘测试不得操作真实存档；提交前确认真实存档 SHA-1 未变、工作区没有遗留 `backups/` 测试文件。
9. **不要提交个人数据**：`out/`、`backups/`、`config.json`、`*.db` 已被 `.gitignore` 忽略；提交前用 `git status` 检查，不要把本机路径、存档内容或用户数据带进仓库 / 截图。

## 提交改动

1. Fork / 新建分支，保持每个提交聚焦一件事；
2. 运行完整单测与必要的截图 / exe 验证；
3. 同步文档：`docs/USAGE.md`（用户可见变化）、`AGENTS.md`（模块 / 契约变化）、`CHANGELOG.md`（未发布段落）；
4. 如涉及版本号，更新 `src/lingyong/core.py` 的 `TOOL_VERSION`；
5. 提交 Pull Request，说明动机、改动点与验证结果（命令 / 截图 / 测试输出）。

## 代码风格

- 遵循现有风格：Python 3.12 类型注解、`from __future__ import annotations`、模块级 docstring；
- 新增依赖请尽量克制（核心仅标准库 + PySide6；Pillow / UnityPy / pypinyin 仅用于图标链路，且缺失时只降级为警告）；
- 不要新增裸 `except: pass`；无法处理的异常写入 `warnings` 或界面日志；
- 界面文案保持简体中文、简洁明确；
- 注释说明「为什么」而不是复述代码。

## 报告问题

提交 Issue 时请附上：

- 游戏版本 / 平台（Epic 或 Steam）与 Windows 版本；
- 复现步骤、界面截图或运行日志；
- 与问题相关的 `out/report.txt`（数据库问题）或界面提示文字；
- **不要**上传完整存档或包含个人路径的截图，涉及存档的问题请先自行脱敏。

提交贡献即表示同意以 [MIT License](LICENSE) 发布你的改动。
