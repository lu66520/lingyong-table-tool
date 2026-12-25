# LingYongTable · 灵俑数据库与存档管理

[![Version](https://img.shields.io/badge/version-2.1.0-0F766E)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Windows-10%2F11-0078D4)](#快速开始)
[![License](https://img.shields.io/badge/License-MIT-0F766E)](LICENSE)

《我在地府打麻将》(Demonic Mahjong) 的 Windows 本地离线小工具：把游戏安装包里的本地化词条整理成**可查询的本地数据库**，同时提供可视化、带备份的**存档管理**界面。

- **完全离线**：不联网、不写游戏安装目录、不上传任何数据。
- **只改存档**：所有修改只写入存档 `game.db` 中目标字段的文本区间，其余字节原样保留；保存前自动备份。
- **开箱即用**：单文件 `LingYongTable.exe`（约 29.7 MB），无需安装 Python。

> 本项目为非官方爱好者工具，与游戏开发商 / 发行商无关联。仓库中不包含任何游戏本体文件、游戏文案或资源；数据库与图标均由用户本机的游戏文件在本地生成。详见[声明与许可](#声明与许可)。

## 界面预览

| 存档管理（默认首页） | 数据库（灵俑） |
| --- | --- |
| ![存档管理](docs/images/save_page.png) | ![数据库](docs/images/database_page.png) |
| **牌面绑定选择器** | **宝牌与牌灵数据库** |
| ![牌灵选择器](docs/images/baoling_picker.png) | ![宝牌与牌灵](docs/images/database_baoling.png) |

## 功能特性

### 本地数据库

- **9 类词条 + 难度规则**：灵俑 / 遗物 / 祭品 / 番种 / 角色 / 成就 / 天赋 / 术语 / 宝牌与牌灵（共 1302 条），另有 10 个难度的奖励 / 惩罚规则。
- **五语名称与官方效果描述**：自动识别简体中文 / 英文 / 繁体中文 / 日文 / 韩文槽位，清理富文本标签。
- **灵俑图标**：从游戏 `ui_icons_*.bundle` 提取 Sprite（最长边 128px PNG），当前匹配 381 / 494。
- **多格式输出**：`out/database.csv`（UTF-8 BOM，Excel 可直接打开）、`out/database.json`、`out/report.txt`。
- **一次生成，本地缓存**：结果保存在 `out/database.json`，之后启动直接载入；只有游戏更新后手动点「更新数据库」才重新扫描。若新读取结果条目骤降（低于旧缓存 90% 且少 ≥3 条），会中止写入并询问是否强制覆盖。

### 存档管理

- **只读概览**：当前角色、当前对局进度、存档时间；只读难度规则卡（当前难度高亮）。
- **灵俑栏**：按槽位可视化展示，可**添加 / 删除 / 替换**灵俑；新换上的灵俑不保留旧成长记录；不修改图鉴解锁字段 `UnlockedLingYongList`。
- **牌面绑定（牌灵 / 宝牌）**：可视化查看 `WorkbenchPaiMianBindList`，可替换、移除、添加绑定，选择器显示中文名与完整效果；不修改牌灵 / 宝牌图鉴字段。
- **数值修改**：金币、命、命上限、魂力、魂力上限、魂力回复；更多设置（商店价格倍率、刷新费用、刷新递加价、金币倍率、灵俑栏上限、供品栏上限）。
- **局外数值默认锁定**：修为 / 精魄需先点「修改局外」并确认，保存时还会二次确认。
- **草稿与撤销**：所有改动先进入同一份草稿，支持撤销上一步 / 放弃更改；点「保存到存档」才统一写入并备份。
- **写盘安全**：游戏运行中自动只读、存档快照哈希比对、SQLite 事务写入、`integrity_check` + 读回校验、失败自动回滚；版本或结构不识别时拒绝写入并保持只读。
- **备份与还原**：每次保存前完整备份到 `backups/`，可在界面里选择备份点还原（还原前会再备份当前状态）。

## 快速开始

### 方式一：直接运行 exe（推荐普通用户）

1. 到本仓库的 **Releases** 下载 `LingYongTable-v2.1.0-win64.zip`，解压后双击 `LingYongTable.exe`（也可以直接使用仓库根的 `LingYongTable.exe`）。
2. 首次启动会自动探测游戏安装目录（Epic 清单 → Steam 库 → 常见路径 → 磁盘扫描）；探测不到时点「浏览…」选择包含 `Demonic Mahjong.exe` 的文件夹，或把文件夹拖进窗口。
3. 首次打开会读取一次游戏数据并生成数据库（约 7 秒）；之后启动直接读缓存。
4. 默认进入「存档管理」页，可查看存档并编辑；顶部切到「数据库」页查询词条、导出 CSV / JSON。

> 修改存档前请先**退出游戏**。存档默认位于：
> `%USERPROFILE%\AppData\LocalLow\Boxed Lightning Games\Demonic Mahjong\game.db`

### 方式二：从源码运行

需要 **Windows 10/11 64 位** 和 **Python 3.12（64 位）**。

```bat
:: 1. 获取源码（git clone 或下载 ZIP 解压）
cd LingYongTable

:: 2. 创建虚拟环境并安装依赖（建议）
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

:: 3. 启动
python src\main.py
```

如果只需要数据库功能、不需要图标，可跳过 `UnityPy` / `pypinyin`；但建议按 `requirements.txt` 完整安装。

### 使用前须知

- 本工具**只写存档**，不会修改游戏安装目录中的任何文件，也不会改变游戏内灵俑 / 牌灵的效果。
- 仅支持当前已验证的存档结构（`Version = 9`）；若游戏大版本更新导致结构变化，界面会自动锁定为只读并提示原因。
- 存档数值修改属于个人单机离线玩法，可能影响成就 / 平衡；请自行评估风险并保留备份。
- 建议先在一份存档副本上试用，再对自己的真实存档操作。

## 命令行（可选）

图形程序不带控制台回显；需要文字输出时通过源码运行 `python src\main.py --cli …`。

```bat
:: 数据库：更新 / 强制覆盖被护栏拦下的旧缓存 / 跳过图标
python src\main.py --cli
python src\main.py --cli --force
python src\main.py --cli --no-icons

:: 存档：查看概览 / 数值
python src\main.py --cli --save-show
python src\main.py --cli --save-set 金币=9999 --save-set 魂力上限=240 --save-dry-run

:: 存档：灵俑增删替（默认先备份再写入）
python src\main.py --cli --save-add 34
python src\main.py --cli --save-del 34
python src\main.py --cli --save-replace 11 34 --save-dry-run

:: 局外数值需显式允许
python src\main.py --cli --save-set 修为=9999 --allow-meta
```

完整参数、字段范围与操作细节见 **[使用手册](docs/USAGE.md)**。

## 开发与打包

```bat
:: 安装运行 + 打包依赖
pip install -r requirements-build.txt

:: 运行离线单测（写盘测试只在临时副本上进行；没有本地存档时自动跳过）
set PYTHONPATH=src
python -m unittest discover -s tests -t .

:: 重新打包单文件 exe（使用 LingYongTable.spec 的精简过滤配置）
build.bat
```

- 架构、模块职责、安全红线与界面结构见 **[AGENTS.md](AGENTS.md)**（给开发者和 AI 助手的交接文档）。
- 贡献流程与代码约定见 **[CONTRIBUTING.md](CONTRIBUTING.md)**。
- 打包脚本按 `LingYongTable.spec` 过滤未使用的 Qt 组件、调试符号与 OpenSSL，把 exe 从约 58 MB 精简到约 29.7 MB；修改过滤规则后请按 AGENTS.md 的验收清单用 exe 实测图标提取与存档读写。

## 项目结构

```text
.
├─ src/
│  ├─ main.py                 入口（GUI / CLI / 打包入口）
│  ├─ lingyong/
│  │  ├─ app.py               参数解析：GUI、数据库 CLI、存档 CLI
│  │  ├─ core.py              公共底层：资源词条解析、存档定位、缓存过期判断
│  │  ├─ gamedir.py           游戏目录探测（Epic / Steam / 常见路径 / 磁盘扫描）
│  │  ├─ db.py                数据库扫描、合并、构建、缓存、骤降护栏、输出
│  │  ├─ icons.py             灵俑图标提取（UnityPy）
│  │  ├─ roles.py             角色名表扫描与缓存
│  │  ├─ save.py              存档读取、草稿、区间级改写、备份 / 还原
│  │  ├─ ui.py                主窗口、顶部导航、数据库页
│  │  ├─ save_ui.py           存档管理页、灵俑栏、牌面绑定、选择器、备份对话框
│  │  ├─ theme.py             全部 QSS 样式与设计 token
│  │  ├─ dialogs.py           统一主题弹窗
│  │  └─ paths.py             打包 / 源码模式路径
│  ├─ assets/                 应用图标
│  └─ tools/make_icon.py      生成应用图标
├─ tests/                     离线单测（unittest）
├─ docs/
│  ├─ USAGE.md                完整使用手册
│  └─ images/                 界面截图
├─ AGENTS.md                  开发交接文档（架构 / 红线 / 验收）
├─ CONTRIBUTING.md            贡献指南
├─ CHANGELOG.md               更新日志
├─ THIRD_PARTY_NOTICES.md     第三方组件声明
├─ requirements.txt           运行依赖
├─ requirements-build.txt     打包依赖
├─ LingYongTable.spec         PyInstaller 精简打包配置
├─ build.bat                  一键打包脚本
└─ LICENSE                    MIT
```

运行时会在工具目录生成 `out/`（数据库缓存、CSV/JSON、图标、报告）、`backups/`（存档备份）与 `config.json`（上次游戏目录等），这些均已在 `.gitignore` 中忽略，不会进入仓库。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [docs/USAGE.md](docs/USAGE.md) | 完整使用手册：界面说明、数值字段与范围、灵俑 / 牌面绑定操作、备份还原、常见问题、原理 |
| [AGENTS.md](AGENTS.md) | 开发交接：模块职责、公开契约、安全红线、测试与验收清单 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 如何搭建开发环境、提交改动、扩展数据库类别或数值字段 |
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录 |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | 第三方组件与许可证说明 |

## 声明与许可

- 本项目为**非官方**的本地单机辅助工具，与《我在地府打麻将》的开发商、发行商及 Epic Games / Steam 均无关联。
- 游戏名称、游戏内文案、图标、资源等知识产权归其权利人所有。本仓库**不包含**游戏本体、游戏本地化文本、图标资源或存档文件；`out/` 中的数据库与图标由工具在用户本机从已安装的游戏资源生成，仅供本机查询使用。
- 请支持正版游戏；修改存档属于个人离线玩法，由此产生的一切后果由使用者自行承担。
- 本仓库代码以 [MIT License](LICENSE) 开源；第三方组件的许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
