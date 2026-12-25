# AGENTS.md · 灵俑数据库 / 存档管理工具（LingYongTable v2.1.0）

> 给接手本项目的 AI 或开发者：**先读这份文件再动代码**。  
> 本项目已把「能安全重构 / 美化界面的部分」和「不能碰的逻辑与红线」分开写清。按第 5、6 节做外观改造可以直接动手；改功能前请先看第 1 节。项目根目录即本仓库根目录（本文路径均相对项目根）。
>
> 仓库文档：`README.md`（项目介绍）、`docs/USAGE.md`（完整使用手册）、`CONTRIBUTING.md`（贡献指南）、`CHANGELOG.md`（更新日志）、`THIRD_PARTY_NOTICES.md`（第三方组件）。仓库以 MIT 许可开源，不含任何游戏资源或个人存档；`out/`、`backups/`、`config.json`、`*.exe` 不入库。

---

## 0. 一句话说明

《我在地府打麻将》(Demonic Mahjong, Epic 版) 的 Windows 桌面小工具，Python 3.12 + PySide6，PyInstaller 打成单文件 `LingYongTable.exe`。两个页面，**存档管理是默认首页**：

1. **存档管理**（顶部横排导航第 1 项，默认显示）：读取并可视化 `game.db` 的存档——只读概览（当前角色、对局进度、存档时间）+ 只读难度规则卡、灵俑栏增删替（基础段 1–999，带图标）、**牌面绑定（牌灵 / 宝牌，增删替，v2.1.0）**、对局内数值、局外数值（修为/精魄，默认锁定）、更多设置（商店倍率、刷新费用、金币倍率、槽位上限等）。所有改动先进入同一份草稿，点「保存到存档」时一次备份、一次写入。
2. **数据库**（顶部横排导航第 2 项）：只读扫描游戏安装目录里的本地化词条，构建 **9 类本地数据库**——灵俑 494（基础段 283 / 等级变体 129 / 假灵俑 41 / 其他变体 41）、遗物 172、祭品 84、番种 137、角色 44、成就 192、天赋 24、术语 118、宝牌与牌灵 37（牌灵 21 + 宝牌 16），共 1302 条——外加 10 条难度规则（Level 0–9，单独放第 10 个只读标签页）；灵俑可匹配 381 个图标；导出 `database.csv / database.json / report.txt`；结果缓存到 `out/database.json`，启动直接载入，**只有手动点「更新数据库」才重新扫描**。

**绝对定位**：只改存档，不改游戏文件；所有编辑都是「只替换存档 JSON 里目标字段的文本区间」，其余字节原样保留。

---

## 1. 红线（改代码前必读，违反会损坏用户存档或破坏功能）

1. **不写游戏安装目录**。读取游戏资源一律只读（`mmap` / 只读打开），永远不往 `<游戏安装目录>` 写任何东西。
2. **绝不整份重序列化 `jsonString`**。存档里有高精度浮点（如 `MaxSumScore = 40839562139193.03`），`json.loads → json.dumps` 会截断它们，污染无关字段。所有改写必须走 `save.rewrite_raw`：用 `JSONDecoder.raw_decode` 定位目标字段的精确字符区间，只替换这一段；替换前校验原片段能用紧凑格式逐字符还原（否则拒绝），替换后做反向还原校验 + 顶层字段顺序 / 其余字段 / 数值类型比对。这个检查在 `save.rewrite_raw` 里，不要绕过。
3. **不改这些字段**：`UnlockedLingYongList`（图鉴解锁）、`DiscoveredPaiLing / DiscoveredBaoPai`（牌灵 / 宝牌图鉴）、`AllXcpRepository`、`AllFakeXcp/FakeXcp`、`achievements.*`、角色等级、游戏速度、`Version`。灵俑栏只动 `AllXcp`、`Xcp`、`LingYongSlotNum`；牌面绑定只动 `WorkbenchPaiMianBindList`（`save.BINDINGS_FIELD`）；数值只动 `save.FIELDS` 里列出的字段。用户明确说过：角色等级满级、游戏速度、解锁全图鉴、自动胜利不做。
4. **新灵俑必须零成长**：添加 / 替换 / 删除时把 `Xcp` 里相关 id 的记录删掉且**不创建新记录**（`Draft.add/remove/replace` + `Draft.finalize` 已实现）。
5. **局外数值（修为 / 精魄，`group == "meta"`）默认锁定**：界面必须保留「修改局外」开关 + 开启确认 + 保存时的第二次专门确认；`Draft` 必须保留 `allow_meta` 拦截；CLI 必须保留 `--allow-meta`。这是用户明确要求的防误触设计。
6. **写盘安全链一个都不能省**：只读打开校验 → 快照哈希比对（`SaveStale`）→ 游戏进程检测（`GameRunning`）→ 自动备份（`backups/game_*.db` + `manifest.json`）→ `BEGIN IMMEDIATE` 事务 `UPDATE slot ... WHERE id=? AND slotIndex=? AND userAccount=?`（rowcount 必须为 1）→ `PRAGMA integrity_check` → 读回校验 → 失败从备份回滚。还原（`restore_backup`）只写 `slot` 行并先做 `pre-restore` 备份。
7. **真实存档是用户数据**：所有写盘验收必须在副本上做（复制 `game.db` 到临时目录，用 `--save-db` / `SavePage.db_path` 指向副本；`tests/test_save_draft.py` 已按此实现，并在结束时断言真实存档 sha1 不变）。真实存档路径：`%USERPROFILE%\AppData\LocalLow\Boxed Lightning Games\Demonic Mahjong\game.db`，验收前后各算一次 sha1 确认未变（以**当次验收前后的 sha1 相等**为准）。
8. **界面文案用简体中文**；`out/` 里的缓存与 `backups/` 是用户数据，测试完清理临时目录，不要留下测试产生的备份。
9. **数据库护栏不能绕过**：`db.generate` 在覆盖旧缓存前必须经过 `db.count_regressions`；骤降（低于 90% 且少 ≥3 条）必须抛 `db.CacheRegression` 并中止写入，只能由用户显式确认（界面「强制覆盖本地缓存」/ CLI `--force`）放行。扫描异常不得静默丢文件：失败文件 / 零类别 / 结构不符异常写入 `warnings` 与报告。
10. **不静默 `except` 新代码**：要么明确处理并降级为警告（如图标提取失败只记 `warnings`），要么保留 `# noqa: BLE001` 并说明原因；不要新增裸 `except: pass`（已有历史代码里的少量兜底保持原样）。
11. **依赖**：核心只允许标准库 + PySide6（Pillow 仅 `src/tools/make_icon.py` 生成图标用）；数据库图标提取额外使用 `UnityPy` + `pypinyin`（**可选**：缺失 / 资源包异常时只记录警告，数据库其余功能必须照常可用）。不要引入其它三方依赖。打包必须是单文件 exe 且能直接用源码跑。
12. **数据库缓存只在用户要求时更新**：界面启动一律读 `out/database.json`，只有首次无缓存或用户点「更新数据库」才 `db.generate`；不要在启动路径重新引入「每次扫描」。

---

## 2. 环境与常用命令

- Python：`python`（3.12.10；依赖 PySide6 6.12.x、PyInstaller、Pillow、UnityPy 1.25.4、pypinyin 0.56.0）。系统里另有 3.13 但没有依赖，别用。
- 游戏目录（Epic）：`<游戏安装目录>`（`GameAssembly.dll`、`Demonic Mahjong_Data\`、`StreamingAssets\aa\StandaloneWindows64\ui_icons_assets_bundle\ui_icons_*.bundle`）。
- 存档：`%USERPROFILE%\AppData\LocalLow\Boxed Lightning Games\Demonic Mahjong\game.db`（SQLite，`Version=9`，表 `slot / config / backup / version`）。

```bat
:: 源码运行 GUI（默认显示存档管理页）
python src\main.py

:: 命令行：更新数据库（写 out/；默认含图标提取，约 7 秒；--no-icons 只扫文本约 2.3 秒）
python src\main.py --cli
python src\main.py --cli --game-dir "<游戏安装目录>" --out out --deep --no-icons
python src\main.py --cli --force     :: 忽略骤降护栏强制覆盖；被护栏拦下时退出码 3

:: 命令行：存档（默认自动定位存档；测试务必加 --save-db 副本路径）
... --cli --save-list
... --cli --save-show                     :: 概览（角色/对局/最后保存，已精简）+ 15 个数值字段
... --cli --save-set 金币=9999 --save-set 魂力上限=240 --save-dry-run
... --cli --save-set 修为=9999 --allow-meta      :: 局外加 --allow-meta，否则退出码 2
... --cli --save-add 34 / --save-del 34 / --save-replace 11 34
... --cli --save-restore backups\game_20261225-120000.db
... --cli --save-db "D:\tmp\game.db" --save-backup-dir "D:\tmp\bk"

:: 离线单测（25 项；不扫描游戏、不需要网络；写盘测试只写临时副本）
set PYTHONPATH=src
python -m unittest discover -s tests -t . -v

:: 无人值守截图自检（退出码 0 = 成功；用于打包后验证界面没崩）
python src\main.py --screenshot out\ui_preview_save.png                    :: 默认页 = 存档管理
python src\main.py --screenshot out\ui_preview.png --screenshot-page db    :: 数据库（灵俑）
:: --screenshot-page 还支持 difficulty / relic / offering / fanzhong / role / achievement / talent / shuyu

:: 打包（单文件 exe，约 30 MB；build.bat 调用 LingYongTable.spec 做精简过滤）
build.bat
LingYongTable.exe --version / --screenshot ... / --cli ...
```

- 预览图：`docs/images/` 下——`database_page.png`（数据库页）、`save_page.png`（存档管理页，默认页）、`baoling_picker.png`（牌灵 / 宝牌选择窗口）、`database_baoling.png`（宝牌与牌灵页签）、`saved_dialog.png`（保存成功弹窗），重打包或大改界面后应更新。
- 打包脚本 `build.bat` 用 `PYTHON` 环境变量或 PATH 上的 `python` 调用 PyInstaller，并加载项目根 **`LingYongTable.spec`**（不要再改回 `--collect-all` 命令行写法）；`LingYongTable.spec` 里 `collect_all` 列表（`UnityPy texture2ddecoder etcpak astc_encoder lz4 brotli archspec fmod_toolkit pyfmodex`）缺一个都会让 exe 里的图标提取失败（表现为报告警告「图标导出失败 / 没有匹配到任何灵俑图标」），源码运行不受影响。
- **精简打包的过滤器不能删错东西**（v2.1.0，exe 58.5 MB → 约 29.7 MB）：`LingYongTable.spec` 仅做打包文件过滤，不改运行逻辑。可继续剔除：`astc_encoder/etcpak` 的 `.iobj/.ipdb` 调试符号、`PySide6/translations/*.qm`、`PySide6/opengl32sw.dll`（软件 OpenGL）、`QtNetwork/QtSvg`、除 `qwindows`/`qico` 外的 Qt 插件、`PIL` 的 `_avif/_webp/_imagingft/_imagingcms/_imagingtk`、`libcrypto/libssl`（`ssl/_ssl/_hashlib` 已排除，`hashlib.sha1` 回退内置 `_sha1`）、`collect_all` 重复的 `.py` 数据与 `*.dist-info`。**不能剔除**：`fmod_toolkit` / `pyfmodex` / `fmod.dll`（`import UnityPy` 阶段就会加载，缺了图标导出直接为 0）、`PIL/_imaging`、`PySide6` 的 `Qt6Core/Qt6Gui/Qt6Widgets` 与对应 `.pyd`、`plugins/platforms/qwindows.dll`、`plugins/imageformats/qico.dll`、`pypinyin` 的 `phrases_dict.json`。改动过滤器后必须用 exe 实跑 `--cli --out <tmp>`（图标 381/494、无警告）+ `--screenshot` + `--cli --save-show`（验证 hashlib）。
- 临时验证放在 `<临时目录>\probe*` 之类的工作目录，用完清理。

---

## 3. 代码地图与运行逻辑

```
src/main.py                  入口 → lingyong.app.main()
src/lingyong/
  app.py      参数解析：GUI / 数据库 CLI（--deep --force --no-icons）/ 存档 CLI（--save-*）；_print_overview / _print_stats / _parse_set / _load_base_info（读 database.json）
  ui.py       MainWindow（头部、导航 存档管理→数据库、QStackedWidget 两页）、数据库页、Worker 线程、图标缓存 icon()/icon_pixmap()、run_gui
  theme.py    全部 QSS 字符串 QSS（改外观优先改它）
  dialogs.py  统一主题弹窗 MsgDialog（替代原生 QMessageBox）：info / success / warn / error / ask / show_rich；ask 返回 bool 且默认焦点在取消侧；QSS 选择器 #MsgDialog / #MsgBadge / #MsgTitle / #MsgBody / #MsgInfoCard / #MsgFactKey / #MsgFactVal / #DlgPrimary / #DlgDanger / #DlgGhost（在 theme.py）
  db.py       ★ 数据库数据层：KINDS / KEY_RE / scan_file / collect / build / _build_items / _build_difficulty / count_regressions / CacheRegression / load_cache / cached_to_result / payload_to_result / write_outputs / generate
  icons.py    灵俑图标：pinyin_of / pick_icon_name / find_bundle / extract / load_index（UnityPy → out/icons/<id>.png + index.json）
  save_ui.py  SavePage（存档管理页，默认首页）、LingYongPicker（灵俑选择窗口，带图标）、BackupDialog、SlotCard、MultiLineLabel
  save.py     存档数据层：FIELDS、load_save/SaveData、extract_info、Draft、rewrite_raw、apply_draft、restore_backup、备份/清单
  roles.py    角色名表：scan_roles / scan_and_save / load_role_names（RoleAvatar 词条 → out/role_names.json）
  core.py     共用底层工具：TOOL_VERSION / TERM_RE / _parse_values / _normalize_text / categorize / tidy_text / _clean_name / _clean_desc / 目录定位与校验 / _candidate_data_files / _bundle_files（递归）/ current_data_mtime / cache_stale / find_save_db / save_coverage
  gamedir.py  游戏目录探测（配置 → Epic 清单 → Steam → 常见路径 → 有限扫描）
  paths.py    app_root() / res_path()：源码运行与打包后（sys._MEIPASS）的路径差异
src/tools/make_icon.py      生成 src/assets/app.ico / app.png
tests/                      离线单测：test_db.py / test_icons.py / test_save_draft.py（unittest）
```

> v2.0.0 起 `core.py` 不再有 `generate / scan_file / collect_entries / load_cache / cached_to_result` 等旧函数——这些都在 `db.py`。若在旧笔记里看到 `core.generate` 之类，一律以本表为准。

### 3.1 数据库链路（db.py / icons.py）

1. `core.validate_game_dir(game_dir)` 返回 `Demonic Mahjong_Data`；`core._candidate_data_files` 取 `sharedassets*.assets / level* / resources.assets / globalgamemanagers.assets`（>10KB）；`--deep` 时追加 `core._bundle_files`（`StreamingAssets/aa/StandaloneWindows64/**/*.bundle`，**递归子目录**，新版共享资源拆进了子包）。
2. `db.KEY_RE` 一条正则覆盖全部命名空间，命名组前缀见 `db.GROUP_PREFIX`：`LingYong/(Individual/)?<id>_<hex>/(Name|Description)`（**短命名空间也要匹配**：10088 蚀梦蝶、10089 引梦蝶、30044 回魂）、`Relic/Individual/...`、`Offering/Individual/...`、`FanXing/<id>_<拼音>/...`、`ShuYu/<id>_<hex>/...`、`RoleAvatar/<id>_<拼音>/...`、`Achievement/<id>/...`、`Talent/<id>/Name`、`Difficulty/Level<N>/(RewardDescription|PunishmentDescription)`、`BaoLing/Individual/<id>/(Name|Description)`（牌灵 10014–10038 缺 10029/10033–10035、宝牌 1–12/29/33–35/37/9999）。`bytes` 命名组必须 `.decode("ascii", "replace")` 后再作 dict 键（否则 JSON 不可序列化 / 合并键对不上）。
3. `db.scan_file(path)` 用 mmap 定位键、校验键前 4 字节 == 键长、`core._parse_values` 解析长度前缀 UTF-8 字符串数组；键对但值解析失败 / 全空计入 `failed_by_kind`（不是静默丢弃）。读文件异常在 `collect` 里进 `skipped` 并转成 `warnings`。
4. `db.collect(data_dir, ...)` 合并所有命中，同一 `(类别, id, slug, 子键)` 取有效语言最多的一条；`db.build(merged, data_dir)`：
   - 灵俑：同一 id 可有多个 slug（各等级变体），主记录取等级最高（`_lv_of`）、语言最全（`_nonempty` 按**去重后的非空文本数**计，避免「繁体缺省=简体」把单语词条算成多语）；`variant_list` 保留全部 slug；`category = core.categorize(id)`（base 1–999 / lv 10000+ / fake 20000+ / other 30000+）。
   - 非灵俑类别主记录取语言最全者；`role` 额外生成 `aliases`（不同中文名）。
   - `difficulty` 不进 9 类，`_build_difficulty` 输出 `{ "0": {reward, punishment, reward_en, punishment_en}, ... }`。
5. `db.generate(game_dir, out_dir, log, progress, deep=False, force=False, with_icons=True)`：校验目录 → `load_cache` 旧缓存 → `collect` → `build` → **若旧缓存存在且非 force，`count_regressions` 发现骤降就抛 `CacheRegression`（不写任何文件）** → 汇总 warnings（跳过文件 / 零类别 / 结构不符异常）→ `save_coverage` → `icons.extract`（异常只记 warning）→ 写 `payload`（`schema=2`，含 `counts / categories / difficulty_rules / icons / warnings / scanned / source_mtime_max / save_coverage / failed_by_kind`）→ `write_outputs`（`database.json` 原子替换、`database.csv` UTF-8-BOM、`report.txt`；自动删旧版 `lingyong_id_name.json/.csv`）→ `payload_to_result`。
6. `out/database.json` 是界面唯一数据源：`db.load_cache(out_dir)` 要求 `schema == 2` 且 `categories.lingyong.items` 非空，否则返回 None；`db.payload_to_result(payload, out_dir, from_cache, elapsed)` 产出界面 / CLI 使用的 `result`：`kinds / kind_order / counts / items(=灵俑 items) / categories(=灵俑子类计数) / difficulty_rules / coverage / generated_at / game_dir / scanned / source_mtime_max / warnings / icons / failed / failed_by_kind / files{csv,json,report}`。
7. 界面启动 `MainWindow._try_load_cache()` → `_apply_result(res)`（`by_id`、`icons = icons.load_index(out_dir)`、清空图标缓存、解锁按钮）→ `_populate(res)`。只有缓存不存在且游戏目录有效时，`QTimer.singleShot(250, _auto_generate_if_idle)` 自动生成一次；之后一律用户手动点「更新数据库」（`Worker(db.generate)`）。`Worker` 捕获 `db.CacheRegression` 发 `regressed` 信号，`_on_regressed` 弹窗询问 → 是则 `_on_generate(force=True)`。
8. 图标：`icons.find_bundle` 在 `aa/**/*.bundle` 里找名字或父目录含 `ui_icons` 的最大包；`extract` 读 `Sprite` 对象，命名 `ID<id><拼音>` 建 `id_names`，其余纯拼音建 `plain_names`；`pick_icon_name(name_cn, ident, id_names, plain_names)` 先按 ID，再 `pinyin_of(中文名)` / +`1` / 唯一最短前缀（歧义返回 None）；导出 RGBA PNG（最长边 128），清理孤儿 png，写 `out/icons/index.json`（`{icons: {id: "<id>.png"}}`）。缺依赖 / 包缺失 / 解包异常 → 写空索引 + `warning`，不抛异常。

### 3.2 存档管理链路（save.py / save_ui.py）

- 路径：`save.find_save_db()`；`save.is_game_running()`（`tasklist` 输出 gbk 解码，注意别改回 utf-8）。
- `save.load_save(path)` → `SaveData`：
  - `raw`（slot 行 `jsonString`）+ `raw_sha1`、`row_id/slot_index/user_account`、`version`、`slot_num`（`LingYongSlotNum`）
  - `owned`（`AllXcp`）、`xcp`（`Xcp` dict）、`xcp_keys`、`repository`、`unlocked`
  - `bindings`（`WorkbenchPaiMianBindList` 解析后的 list[dict]）、`bindings_valid`（字段缺失或结构异常时降级为只读，不写坏存档）
  - `stats`（15 个可编辑字段的当前值）、`missing_stats`、`problems`（任一异常 → `read_only` 只读降级）
  - `info`（`extract_info(doc)` 仍提取 29 个只读字段；**v2.0.0 起界面与 `--save-show` 只展示 当前角色 / 当前对局 / 存档时间**，原战绩 / 图鉴与收集 / 最高纪录不再显示）
  - `mtime`、`size`
- 字段定义集中在 `save.FIELDS`（`FieldSpec`: key/label/path/kind/group/lo/hi/hint/color/preset）；`RUN_KEYS`（6 个对局内）、`META_KEYS`（修为、精魄）、`ADV_KEYS`（7 个更多设置）。**v2.0.0 起 `lingyong_slot` 与 `offering_slot` 范围收紧为 1–8**（官方文案「灵俑槽 +1 上限为 8」「祭品槽 +1 上限为 8」）。界面、CLI、校验、预览共用同一份定义——新增可编辑字段只改 `FIELDS` 即可被 `load_save` / `Draft.set_stat` / `rewrite_raw` / CLI 自动支持（界面卡片由 `RUN_KEYS/META_KEYS/ADV_KEYS` 驱动生成）。
- `save.Draft(data, base_ids=None, name_of=None, allow_meta=False, baoling_ids=None)`：统一草稿（灵俑 `add/remove/replace/undo/discard/slot_state/owned_map/xcp_cleared`；数值 `set_stat/revert_meta/meta_changes/preview_lines/dirty`；牌面绑定 `set_binding / remove_binding / binding_preview_lines / finalize_bindings`，`bindings_base / bindings / binding_changes`；`finalize()` → `(new_owned, new_xcp, slot_num)`）。牌面绑定注意：`LingId` 与 `BaoId` 互斥，`LingId` 必须是数据库 `baoling` 类里的牌灵 ID（`PAI_LING_IDS`），`BaoId` 必须是 `BAO_PAI_IDS`；`PaiMian` 用 `"huaSe-number-feng-jian"` 归一为稳定键（`pai_mian_key`）。`rewrite_raw` 只替换 `WorkbenchPaiMianBindList` 的顶层文本区间并做反向还原校验，绝不整份重序列化。注意 `Draft._validate_final` 的兜底范围仍写 1..64，真正生效的上限来自 `FIELDS["lingyong_slot"].hi = 8`（`_coerce_stat` 卡住 `set_stat`）。
- `save.apply_draft(data, draft, backup_dir, check_process=True, log=None)`：快照比对 → 进程检测 → 备份 → `rewrite_raw` → `BEGIN IMMEDIATE` UPDATE → `integrity_check` → 读回逐项校验 → `manifest.json`；异常自动回滚备份。
- `save.restore_backup(db, backup_file, backup_dir, check_process=True)`：只写备份的 `slot` 行（保留 `config` 等表），还原前自动 `pre-restore` 备份。
- 角色名：`roles.load_role_names(out_dir, game_dir)` 读 `out/role_names.json`（`{version, generated_at, source_mtime_max, count, roles: {"10": {"name","en","pinyin","aliases"}}}`），缺失或 `core.cache_stale` 为真时 `scan_roles` 重扫（只扫 `_candidate_data_files`，命中 44 个 id；同一 id 多条时取非空语言数最多者为主名，其余中文名进 `aliases`）。`game_dir=None` 时只读缓存不扫描。角色名同样存在于数据库 `role` 类别（44 条）。
- `SavePage.ensure_items()`：优先 `main.by_id`，否则读 `out/database.json` 缓存；`base_items` 只取 `category=="base" and 1<=id<=999`（283 条）；`baoling_by_id` 从 `main.result["kinds"]["baoling"]` 或缓存 `payload["categories"]["baoling"]` 取牌灵 / 宝牌词条（37 条），供牌面绑定卡片与 `BaoLingPicker` 使用；**不要在 UI 里再读旧文件 `lingyong_id_name.json`**。

### 3.3 CLI（app.py）

- 数据库：`--cli [--game-dir] [--out] [--deep] [--force] [--no-icons]`。退出码：0 成功、2 业务失败、**3 被条目骤降护栏拦下（未写入）**。`_load_base_info(out_dir)` 从 `db.load_cache(out_dir)` 的灵俑 items 取基础段 id 集合与名称。
- 存档：`--save-list / --save-show / --save-add / --save-del / --save-replace / --save-set KEY=VALUE（可多次，KEY 支持字段 key 或中文 label）/ --save-dry-run / --save-restore / --allow-meta / --save-db / --save-backup-dir`。`--save-show` 先 `_print_overview`（当前角色 / 当前对局 / 最后保存，角色名取 `roles.load_role_names(out_dir, None)`）再 `_print_stats`。退出码：0 成功、2 业务失败（含 `SaveError`、局外未允许、只读）。
- GUI 参数：`--game-dir`、`--screenshot PATH`、`--screenshot-page {save(默认), db, difficulty, lingyong, relic, offering, fanzhong, role, achievement, talent, shuyu, baoling}`、`-h/--help`、`--version`。

---

## 4. 存档结构速查（Version=9）

| 类别 | 字段 | 备注 |
| --- | --- | --- |
| 灵俑（可编辑） | `AllXcp`(list[int])、`Xcp`(dict)、`LingYongSlotNum`(int) | `Xcp` 稀疏，无记录 = 无成长；槽位上限在「更多设置」可调（**1–8**，官方文案上限 8，且不能小于已拥有数） |
| 对局内数值（可编辑） | `Coin`(float)、`Hp`、`HpMax`、`Soul`、`SoulMax`、`SoulRestore` | 只对当前进行中的对局有效，需退出游戏、改完重进「继续游戏」 |
| 局外数值（默认锁定） | `AccountGameData.currency.lowTokenCount`(修为)、`premiumTokenCount`(精魄) | 天赋 / 技能养成货币；`allow_meta` / 界面开关 / `--allow-meta` + 二次确认 |
| 更多设置（可编辑） | `ShopPriceMulti`(float)、`MapShopRefreshPrice`、`MapShopRefreshIncrementalPrice`、`InGameCoinsMulti`(float)、`OutGameCoinsMulti`(float)、`LingYongSlotNum`、`OfferingSlot` | `OfferingSlot` 同限 1–8；进游戏可能被难度重算，界面已注明不保证生效 |
| 概览只读 | `LastUsedCharacterID`、`PreTeamList`、`ownedRoleSet`、`MapHasUncompletedGame`、`MapCurLevelNo/SectionNo/LayerNo`、`CurDifficulty`、`LastSaveTimestamp` 等 | `save.extract_info` 仍提取 29 个字段；界面只展示 3 块 + 用 `CurDifficulty` 高亮难度规则；缺失 = None，界面显示「—」 |
| 不碰 | `UnlockedLingYongList`、`AllXcpRepository`、`AllFakeXcp`、`FakeXcp`、`achievements.*`、`Version`、角色等级 / 技能、`PlayTimeScale`，以及存档内其它 100+ 顶层字段 | 红线 |

存档编辑区域与只读区可通过 SQL 自行核验：`SELECT jsonString FROM slot WHERE slotIndex=0`，`config` 表保存 `SaverSlotIndex` 等设置。

---

## 5. UI 结构（做重构 / 美化时看这里）

### 5.1 窗口骨架（`ui.py::MainWindow`）

```
QMainWindow (1120×900，最小 920×640；_fit_screen 按屏幕收缩)
└─ QWidget#Root  (QVBoxLayout, margins 28/20/28/24, spacing 12)
   ├─ 头部第 1 行 QHBoxLayout: QLabel#TitleMark 牌印小标(22×28) + QLabel#Title("灵俑数据库", 26px/700) + stretch + QLabel#Pill（v{core.TOOL_VERSION} · 存档管理 / 只读数据库，当前 v2.1.0）
   ├─ QFrame#NavBar 顶部横排导航（QHBoxLayout，底边 1px $border）：QPushButton#NavTab nav_save("存档管理") + nav_db("数据库") [checkable，默认 nav_save 选中，文字+2px 底部青绿线] + QLabel#Subtitle（右对齐，可换行）
   └─ QStackedWidget stack
      ├─ index 0: SavePage      （存档管理页，默认首页，见 5.3）
      └─ index 1: QWidget#PageTable page_db  （数据库页，见 5.2）
```

- `_switch_page(idx)`：切页 + 导航选中态 + 更新 `pill`；`idx==0` 时调用 `save_page.activate()`（内部 `ensure_items()` → `reload()` 或保留未保存草稿）。
- 属性：`win.result`（数据库 result dict，含 `kinds / counts / items / difficulty_rules / icons / generated_at…`）、`win.by_id`（灵俑 id → item）、`win.icons`（id → png 绝对路径，来自 `icons.load_index`）、`win.out_dir`、`win.root`、`win.pill`、`win.cache_hint`、`win.btn_generate`（「更新数据库」）、`win.table`、`win.kind`（当前类别 key，含 `"difficulty"`）、`win.sub_filter`（`all/base/lv/fake/other`）、`win.cur_items / cur_by_id`、`win.kind_btns / sub_btns`、`win.nav_save / nav_db`、`win.page_db`、`win.save_page`。
- 图标方法：`win.icon(ident, size=26) -> QIcon|None`、`win.icon_pixmap(ident, size=26) -> QPixmap|None`（带 `_icon_cache / _pix_cache`；`_apply_result` 时清空）。`SavePage` 与 `LingYongPicker` 通过 `self.main.icon` / `main.icon_pixmap` 使用。
- `run_gui(start_dir, screenshot_path, screenshot_page="save")`：设 `app.setStyleSheet(QSS)`；`--screenshot` 时先 `run_generate_sync()`（`db.generate`），再按 `screenshot_page` 切页 / 选行后 `grab().save(path)` 退出（`save`→存档页、`db/table`→数据库并选中 id 112貔貅、`difficulty` 或任一类别 key → 对应标签页）。

### 5.2 数据库页（`ui.py::MainWindow._build_ui` 内，第 1 页）

- 目录区（`QFrame#Card` + `setProperty("tone", "plain")`，无框平面分区）：`path_edit`（`QLineEdit#PathEdit`）+ `btn_detect`「自动检测」+ `btn_browse`「浏览…」+ 第二行 `dir_state`（`DirState` / `DirStateBad`）。
- 操作区（`Card` + `tone="plain"`，无框）：`btn_generate`（`Primary`，文案「更新数据库 / 读取中…」）+ `cache_hint`（`CacheHint` / `CacheHintStale`，stretch 1）+ `btn_csv` + `btn_json` + `deep_check`（深度扫描）；下一行 `progress`（`Progress`，仅更新时可见，完成/失败自动隐藏）+ `status`（`Status` / `StatusError`）。
- 统计读数带 `QFrame#StatBand`（一张白底面板，内含 4 个 `QFrame#Stat` 以 `border-right` 分隔，第 4 格设 `pos="last"`；标签在上 `StatCaption` 12px、数字在下 `StatValue` 28px/700，格高 96）：`stat_total`（全库条数 1302）、`stat_desc`（含描述 `1271/1302`）、`stat_cats`（`9 类`）、`stat_cov`（随存档进度变化，如 `275/275`）。`f._value` 引用不变。
- 表格卡（`Card` 白瓷大面板）自上而下：
  - 标题行：`SectionTitle("数据库")` + `count_label`（Hint，stretch 1）+ 右侧 `search`（`QLineEdit#Search`，固定宽 240，当前类别内过滤）。
  - 类别标签栏 `QFrame#KindBar`：`kind_btns[kind]`（`QPushButton#KindTab`，checkable，文案 `灵俑 494 / … / 难度规则 10`，由 `_update_kind_labels()` 填充）。
  - 灵俑子类筛选 `sub_bar`：`sub_btns[sub]`（`QPushButton#SubTab`，`全部 / 基础段 / 等级变体 / 假灵俑 / 其他变体`），仅 `kind=="lingyong"` 显示。
  - `table`（`QTableWidget#Table`，默认行高 44）：灵俑 4 列 `ID / 中文名(带 26px 图标) / 分类 / 效果描述`；其余类别 `ID / 中文名 / 英文名 / 描述`；`kind=="difficulty"` 时 `ID / 难度 / 奖励说明 / 惩罚说明` 并隐藏第 4 列。第 0 列 `UserRole` 存数字 id（难度为等级号），`SEARCH_ROLE` 存搜索串。
  - `detail`（外层 `QFrame#Detail` 浅玉底左 3px 玉条笺注区，内嵌 `QTextBrowser#DetailBody`，高度 96–186 自适应）：`_detail_html(it)` 通用类别（徽标用 `_cat_label` / `_cat_style`，灵俑列 `variant_list`，角色列别名）；`_diff_detail_html(it)` 展示难度奖励 / 惩罚中英文。
- 底部：`log_view`（`QPlainTextEdit#Log`，默认折叠）+ `btn_log`（`Link`）+ `footer` + `btn_open_out`（`Link`「打开输出目录」）。
- 关键方法：`_try_load_cache()`、`_apply_result(res)`、`_populate(result)`、`_update_kind_labels()`、`_sync_tabs()`、`_on_kind(kind)`、`_on_sub_filter(sub)`、`_populate_kind(kind)`、`_fill_kind_table(kind)`、`_fill_diff_table()`、`_apply_filter(text)`、`_on_selection_changed()`、`_show_detail(it)`、`_on_generate(force=False)`、`_on_done(result)`、`_on_regressed(exc)`、`_on_failed(msg)`、`_update_cache_hint(payload)`、`run_generate_sync()`。
- 颜色映射：灵俑子类 `CAT_COLORS/CAT_BG`（`SUB_LABELS` = 基础段 / 等级变体 / 假灵俑 / 其他变体）；其它类别 `KIND_COLORS/KIND_BG`（含 `difficulty`）。**注意**：`item["category_label"]` 来自数据库（base 叫「灵俑」），界面徽标与表格统一用 `_cat_label(it)` 转成「基础段」等叫法，避免同一个词既指大类又指子类。

### 5.3 存档管理页（`save_ui.py::SavePage`，默认首页）—— 重构时保持属性名

自上而下（`_build`）：

```
QVBoxLayout
├─ Card（存档条）: QLabel("存档") + QLineEdit#PathEdit db_edit(只读) + Ghost 按钮 btn_choose_db("选择存档…") / btn_refresh("刷新存档") / btn_backup("备份与还原")
│                  第二行: state_dot(DirState / DirStateBad) + slot_meta(Hint)
├─ QScrollArea#SlotScroll page_scroll → QWidget#SlotHost scroll_host (QVBoxLayout, spacing 9)
│   ├─ Card 存档概览: SectionTitle("存档概览") + Hint("从存档只读读取：当前角色、对局进度、存档时间") + QGridLayout ov_grid（3 列 × 1 行 InfoTile）
│   │     self.ov_tiles[key] = {"value": QLabel, "sub": QLabel}，key ∈ character / run / saved（OVERVIEW_TILES 只有这三块）
│   ├─ Card 难度规则（只读，v2.0.0）: SectionTitle("难度规则") + diff_tag(GroupTag: "只读" / "只读 · 当前难度 N")
│   │     + Hint + diff_label(DiffRulesLabel(QLabel#DiffRules), RichText, wordWrap, 可选中文本；默认 1 行摘要「难度 N ◀ 当前难度  展开全部 10 条」，点击 toggled 信号 / _toggle_diff_rules() 展开全部 10 行奖励 / 惩罚并高亮当前难度，再点收起；只读，.text() 始终非空)
│   ├─ Card 基础数值（对局内）: run_grid（2 列，6 张 StatCard，按 save.RUN_KEYS）
│   ├─ QFrame#MetaCard 局外成长数值: SectionTitle + meta_tag(GroupTag / GroupTagOn) + btn_meta(MetaToggle, checkable)
│   │     + 说明 Hint + meta_grid（2 张 StatCard，save.META_KEYS；默认 locked）
│   ├─ Card 更多设置: btn_fold(FoldToggle, checkable "▸ 更多设置") + Hint + adv_body(QWidget, 默认隐藏; adv_grid 2 列，save.ADV_KEYS)
│   ├─ Card 灵俑栏: SectionTitle("灵俑栏") + slot_hint + Hint + host(QWidget#SlotHost) + grid（4/3/1 列，SlotCard 已占用 / SlotEmpty 空位）
│   └─ Card 牌面绑定（牌灵 / 宝牌，v2.1.0）: SectionTitle + bind_tag(GroupTag) + Hint + btn_add_bind("添加绑定") + bind_host(QWidget#SlotHost) + bind_grid（4/3/1 列 SlotCard；每张显示牌面中文名与编码、牌灵/宝牌类型与 ID、中文名、效果摘要、点击提示）
├─ QFrame#PendingBar: pending_label(PendingLabel) + 行: msg_label(Hint) + btn_undo("撤销上一步") + btn_discard("放弃更改") + btn_save#Primary("保存到存档")
└─ QLabel#Footer footer
```

- 数值卡 `_build_stat_card(key)`：`StatCard`（锁定态 `StatCardLocked`）内含 `StatName`、`StatCur`（"当前 35 → 9999"）、`QLineEdit#StatEdit`、Mini 快捷按钮、`↺` 还原按钮；可选控件存进 `stat_edits / stat_cur / stat_revert / stat_preset / stat_cards` 五个 dict。
- 关键状态：`data`(SaveData) / `draft`(Draft) / `_editable` / `_lock_reason` / `meta_unlocked` / `db_path` / `_role_names` / `by_id` / `base_items` / `baoling_by_id`(dict[int, dict]，来自数据库 `baoling` 类)。
- 关键刷新入口（重构后必须仍能调用）：`reload()`（读取存档 → 角色名 → 状态 → 草稿 → `_sync_meta_ui()` / `_sync_stats()` / `_render_grid()` / `_render_bindings()` / `_refresh_overview()` / `_refresh_pending()`）、`activate()`、`ensure_items()`、`on_database_updated()`（数据库更新后刷新名表 / 牌灵词条 / 图标 / 难度规则 / 灵俑栏 / 牌面绑定）、`_set_state()`、`_on_save()`、`_on_discard()`、`_on_undo()`、`_on_refresh()`、`_on_choose_db()`、`_on_backup()`、`_on_meta_toggled()`、`_refresh_diff_rules()`。
- 卡片与选择窗口的图标：`SlotCard` 固定高 180（44px 图标 + 名称 + 标签 + 2 行摘要 + 底部提示）；`_build_occupied` 用 `self.main.icon_pixmap(ident, 44)`，取不到则退回纯文字；`LingYongPicker(..., icons=self.main.icon)` 给名称列加 24px 图标。
- 存档页外观分层（墨玉牌桌）：存档路径卡 `Card[tone="plain"]`（无框）；概览 `Card` 白卡内的 3 个 `InfoTile` 为平面栏（`pos="first"` 无左边线，`InfoValue` 20px/600）；难度规则 `Card[tone="soft"]`（浅玉底小卡，仍可折叠展开，`diff_label` 契约不变）；基础数值 / 更多设置里的 `StatCard` 与锁定的 `StatCardLocked` 是平面行（透明底 + `border-bottom` 1px 细线，`run_grid` 上下间距 0、左右 32）；局外 `MetaCard` 为浅玉底 + 左 4px 玉条。各处长 `Hint` 均 `setWordWrap(True)` 且带弹性拉伸，防止撑大窗口最小宽度（已实测 1280×800 / 1120×900 / 920×640 窗口实际尺寸不被撑大、无横向裁切）。
- 弹窗：
  - `LingYongPicker(QDialog#Picker)`：5 列（ID / 名字 / 分类 / 效果 / 状态）、搜索（名字 + 效果）、`hide_owned` 复选框、底部 `QTextBrowser#DetailBody` 完整效果；`mode="add" | "replace"`、`old_item`、`icons=None`；`pick(parent, items, owned_map, mode="add", old_item=None, icons=None)` 返回所选 item 或 None（这是测试会 monkeypatch 的入口）。
  - `BaoLingPicker(QDialog#Picker)`：4 列（ID / 名称 / 类型 / 效果描述）+ 搜索 + 详情；`pick(parent, items, title)` 返回所选 `baoling` 条目或 None。
  - `PaiMianPicker(QDialog#Picker)`：34 种牌面（3×9 数牌 + 4 风 + 3 箭），已绑定置灰；`pick(parent, used_keys)` 返回 `PaiMian` 字典或 None。
  - `BackupDialog`：备份表 + `btn_restore` + `hint`。
  - 所有系统 `QMessageBox` 已替换为 `dialogs.py` 的统一主题弹窗：`MsgDialog(QDialog#MsgDialog)`（徽标 + 标题 + 正文 + 可选浅灰信息卡 + 主题按钮组）；`dialogs.info / success / warn / error / ask / show_rich`。确认弹窗默认焦点留在取消侧，防回车误确认；标题与按钮文案保持原样（测试会按标题或按钮文案断言，改文案要同步改测试习惯）。
  - 保存确认：`dialogs.ask(...)`（「保存到存档」/「取消」）；含局外改动时再弹一个「二次确认：修改局外数值」。
  - 数据库骤降确认（在 `ui.py::_on_regressed`）：按钮「强制覆盖本地缓存」（危险侧）/「保留旧缓存」（保留侧）。

### 5.4 主题与样式（**外观美化的主战场**）

- 全部 QSS 在 `src/lingyong/theme.py` 的 `QSS` 字符串，由 `run_gui` 里 `app.setStyleSheet(QSS)` 应用。**只改这个文件就能做换肤 / 配色 / 圆角 / 字体 / 阴影（QSS 不支持真阴影，可用边框或 QGraphicsDropShadowEffect）**。
- 选择器 ↔ objectName 对应见 `theme.py` 顶部注释（Root / Title / Subtitle / Pill / Card / SectionTitle / Hint / Footer / **KindBar / KindTab / SubTab** / NavTab / InfoTile / InfoCap / InfoValue / InfoSub / **DiffRules** / StatCard / StatCardLocked / MetaCard / StatName / StatCur / StatEdit / Mini / GroupTag / GroupTagOn / MetaToggle / FoldToggle / SlotCard / SlotEmpty / SlotIndex / SlotId / **SlotIcon** / SlotName / SlotWarn / SlotHint / EmptyPlus / EmptyHint / PendingBar / PendingLabel / Primary / Ghost / Link / Table / Detail / DetailBody / Progress / Log / CacheHint / CacheHintStale / DirState / DirStateBad / Picker）。
- 当前配色（v2.0.0「墨玉牌桌 · 顶部导航」重构，参考 frontend-design skill；用户反馈只有两个子功能不需要左侧竖轨，已改回顶部横排；**不要再改回左侧导航轨**；v2.1.0 沿用并补弹窗 QSS）：全部集中在 `theme.py` 的模块级 `PALETTE` 与 `FONT_STACK`，`QSS = Template(...).substitute(PALETTE)`；方向是**顶部紧凑横排导航 + 冷调纸灰台面通宽铺开**，不层层套白卡：
  - token：纸面底 `bg #F3F5F4`、白卡 `card #FFFFFF`、描边 `border #E1E7E4`、行分隔 `row_line #EDF1EF`、主文 `text #14211F`、次文 `muted #5D6D69`、弱化 `faint #8A9994`、强调青玉 `accent #0F766E`（hover `#0A5E57`、浅底 `accent_soft #E7F3F0`、浅描边 `accent_line #BFE0D9`）、警告 `#B45309`、危险 `#B91C1C`。无紫色系、无阴影、无深色侧轨。
  - 圆角分级：大面板 12、按钮/输入/小槽位卡 8、徽标/子标签 4–6（不再用 999 大胶囊）；字号全项目 ≥12px（页标题 30/700、小标题 16/600、统计数字 28/700、正文 14）。
  - 字体栈：`"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif`（英文与数字 Segoe UI，中文回退雅黑 UI；详情 HTML 内联 font-family 同步）。
  - 动态属性选择器：`QFrame#Card[tone="plain"]`（无框平面分区）、`QFrame#Card[tone="soft"]`（浅玉底小卡）、`QFrame#Stat[pos="last"]`（去右边线）、`QFrame#InfoTile[pos="first"]`（去左边线）——改代码用 `setProperty(...)` 后如遇样式不刷新需 repolish。
- **动态改 objectName / checked 后要 repolish**：`w.style().unpolish(w); w.style().polish(w); w.update()`（`_sync_meta_ui` 改 `GroupTag↔GroupTagOn`、`_set_state` 改 `DirState↔DirStateBad`、`_sync_tabs` 改 KindTab/SubTab 选中态、`_update_cache_hint` 改 CacheHint↔CacheHintStale、导出按钮解锁、`_sync_stats` 改 StatCard↔StatCardLocked 都是这么做的）。
- 控件里还有少量内联样式/颜色（如 `_detail_html` / `_diff_detail_html` 的 HTML、`SlotCard` 里的小标签、`QTextBrowser` 字体、`CAT_COLORS/CAT_BG/KIND_COLORS/KIND_BG/SUB_LABELS`、部分 setStyleSheet 调用）。重构时统一搜 `setStyleSheet(`、`color:`、`#` 开头的色值清理。
- 画布/自绘：`SlotCard`（悬停光标 + 点击信号）、`MultiLineLabel`（QTextLayout 手绘多行文字，纯代码绘制）；灵俑图标是运行期从游戏资源提取的 PNG（`out/icons`），不要打包进 exe；`src/assets/app.ico|png` 是窗口图标与资源目录图标，换图标可改 `src/tools/make_icon.py` 重新生成。
- 字体：统一走 `theme.py` 的 `FONT_STACK`（`Segoe UI` 在前用于西文/数字，中文自动回退微软雅黑 UI）；如需换字体改 `theme.py` 的 `FONT_STACK`。
- 弹窗统一走 `dialogs.py`（已替代全部 `QMessageBox`）；改样式时改 `dialogs.py` 与 `theme.py` 的 `#MsgDialog` 系列 QSS，不要改掉按钮文案 / 默认取消焦点 / `ask` 的 bool 返回值契约。

### 5.5 截图与自检

```bat
:: 打包后 / 源码均可：无人值守截图（退出码 0，耗时约 7 s，因为会重跑一次 db.generate）
LingYongTable.exe --screenshot D:\tmp\save.png                          :: 默认 = 存档管理页
LingYongTable.exe --screenshot D:\tmp\table.png --screenshot-page db    :: 数据库（灵俑）
LingYongTable.exe --screenshot D:\tmp\diff.png --screenshot-page difficulty
LingYongTable.exe --screenshot D:\tmp\role.png --screenshot-page role

:: 离屏逻辑测试模板（环境变量 QT_QPA_PLATFORM=offscreen 或直接跑真实平台）：
::   app = QApplication([]); app.setStyleSheet(QSS)
::   win = MainWindow(start_dir="D:\\Game\\Epic\\DemonicMahjongKPsYK")   # 有缓存时不会自动生成
::   等 1.5 s → win._switch_page(0) → win.save_page.db_path = 副本路径 → win.save_page.reload()
::   断言 win.nav_save.text()=="存档管理"、ov_tiles 只有 character/run/saved、save_page.diff_label.text() 非空 等
::   切数据库：win._switch_page(1) → win._on_kind("difficulty") / win._on_sub_filter("base") / win._select_id(112)
::   截图：win.grab().save(...)
```

- 首次真实写盘验收请用副本 `game.db`；GUI 里可通过 `save_page.db_path = 副本` 再 `reload()` 注入。`SavePage._on_save` 走 `dialogs.ask` 确认框，测试时可 monkeypatch `dialogs.ask`（注意它可能被调用两次：保存确认 + 局外二次确认），或直接测数据层 `save.apply_draft(..., check_process=False)`（`tests/test_save_draft.py` 的做法）。
- 打包后自检：`./LingYongTable.exe --screenshot ...`（存档页 + 数据库页）退出码应为 0；`--cli --out <临时目录>` 应生成 `database.json / database.csv / report.txt / icons/` 且 `report.txt` 里无「警告」，图标数 381/494；`--cli --save-show --save-db 副本` 应输出精简概览。
- 每次改动后核对真实存档 sha1 未变；临时 `out`/备份目录用完删除。

---

## 6. 全面重构 / 美化建议（下一步换模型做界面时按这里来）

**可以放心做的事**

1. **换肤 / 新配色 / 圆角 / 间距 / 字体 / 图标**：只改 `theme.py`，必要时在 `theme.py` 里把颜色提成常量（如 `PALETTE = {...}` 再拼 QSS）；`ui.py` 里不再定义 `QSS`，不要重复定义。
2. **重排布局 / 拆组件**：可把 `_build()` 里的块抽成 `components.py` / `views/` 下的独立 Widget 类；可给卡片加 `QGraphicsDropShadowEffect`、分隔线、空状态插画（建议用 QPainter/内联 SVG，不引入图片依赖；灵俑图标继续走 `main.icon()`）。
3. **改进配色与视觉层级**：当前为「墨玉牌桌 · 顶部导航」方向（顶部横排下划线页签 NavTab + 右冷调纸灰台面，白瓷大面板仅留给主容器，设置/数值项走平面细线分区）。用户明确反馈：只有两个子功能，**不要左侧竖向导航轨**，导航放上面。用户对界面要求：浅色为主、中文、清晰、专业；偏好「浅色卡片 + 青绿主色」风格、无紫色系。若继续重构可沿此方向微调（如灵俑栏图标卡视觉、键盘焦点态），但不要再加回左侧导航轨、层层圆角白卡或紫蓝配色。
4. **难度规则卡的密度（已折叠）**：默认 1 行摘要「难度 N ◀ 当前难度  展开全部 10 条」，点击 `diff_label` 展开全部 10 条奖励 / 惩罚（末尾「收起全部 10 条」）；保持只读 + 当前难度高亮，`diff_label` 属性名与 `.text()` 非空契约不变。
5. **新窗口尺寸 / 响应式**：`_fit_screen()`、`setMinimumSize(920, 640)`、滚动区均按容器自适应；改布局后请至少检查 1280×800、1120×900、以及高 DPI 下的观感。

**必须保持的契约（改了会连测试 / CLI / 文档一起废）**

- 数据库层：`db.KIND_ORDER / KINDS / KIND_LABELS / SCHEMA(=2) / CACHE_NAME(=database.json) / CacheRegression / count_regressions / scan_file / collect / build / load_cache / cached_to_result / payload_to_result / write_outputs / generate / cache_path`；`icons.extract / load_index / pick_icon_name / pinyin_of / find_bundle`；`core.validate_game_dir / _candidate_data_files / _bundle_files / _parse_values / _normalize_text / categorize / tidy_text / _clean_name / _clean_desc / current_data_mtime / cache_stale / find_save_db / save_coverage`。
- 存档层：`save.FIELDS / RUN_KEYS / META_KEYS / ADV_KEYS / BINDINGS_FIELD / PAI_LING_IDS / BAO_PAI_IDS / BAO_LING_IDS / pai_mian_key / parse_pai_mian_key / pai_mian_name / parse_bindings / load_save / SaveData / Draft / apply_draft / restore_backup / extract_info / describe_xcp / list_backups / load_manifest / object_spans / rewrite_raw`；`Draft.set_binding / remove_binding / binding_preview_lines / finalize_bindings`；`roles.load_role_names / scan_roles`；`ui.MainWindow / run_gui`、`theme.QSS`。
- `MainWindow` 属性：`nav_save`、`nav_db`、`stack`、`save_page`、`page_db`、`result`、`by_id`、`icons`、`kind`、`sub_filter`、`cur_items`、`cur_by_id`、`kind_btns`、`sub_btns`、`pill`、`out_dir`、`root`、`table`、`cache_hint`、`btn_generate`；方法 `_switch_page(idx)`、`_try_load_cache()`、`_load_config()`、`_apply_result(res)`、`_populate(result)`、`_on_kind(kind)`、`_on_sub_filter(sub)`、`_select_id(ident)`、`icon()/icon_pixmap()`、`_on_generate(force=False)`、`_on_regressed(exc)`。
- `SavePage` 属性/方法：`db_path`、`data`、`draft`、`_editable`、`meta_unlocked`、`_role_names`、`by_id`、`base_items`、`ov_tiles`（dict key→{value,sub}，key 仅 `character/run/saved`）、`diff_label / diff_tag`、`stat_edits / stat_cur / stat_cards`、`btn_meta / btn_save / btn_undo / btn_discard / slot_hint / pending_label / state_dot`、`reload() / activate() / ensure_items() / on_database_updated() / _refresh_diff_rules() / _on_save() / _on_discard() / _on_undo() / _on_refresh() / _on_meta_toggled() / _on_slot_clicked()`；弹窗 `LingYongPicker.pick(...)` 签名与返回值、`BackupDialog(parent, backup_dir, db_path)`。
- 导航文案与顺序「存档管理（默认） → 数据库」、数据库 10 个标签页（9 类 + 难度规则）与灵俑子类筛选、页内区块存在性（存档页：三块概览 + 难度规则只读 + 基础数值 6 + 局外 2 项 + 锁定开关 + 更多设置 7 项折叠 + 灵俑栏 + **牌面绑定（牌灵 / 宝牌）** + 统一保存栏）、局外二次确认流程、只读降级提示、存档概览**不显示**战绩 / 图鉴与收集 / 最高纪录（用户明确要求）。
- 牌面绑定契约：`LingId` 与 `BaoId` 互斥；只编辑 `WorkbenchPaiMianBindList`，不碰 `DiscoveredPaiLing / DiscoveredBaoPai`；草稿统一撤销 / 放弃 / 保存，与灵俑栏和数值共用同一份备份写入链。
- 数据库缓存语义：启动只读缓存、手动更新；骤降必须询问不得静默覆盖。
- CLI 参数与 `--screenshot / --screenshot-page` 行为、`--version`、退出码（0 / 2 / 3）。
- 存档安全的红线（第 1 节全部）。

**如果确实要改契约**：同步更新本文件（`AGENTS.md`）、`docs/USAGE.md` / `README.md` 与 `CHANGELOG.md`，并交付说明里写清改动点。

**重构后的验收清单**

1. `python -m compileall -q src/lingyong` 通过；`PYTHONPATH=src python -m unittest discover -s tests -t .` 25 项全绿。
2. 源码冒烟：启动 → 等缓存载入 → 存档页（默认）`reload()` 后断言 `ov_tiles` 只有 3 块且有值、`diff_label` 非空、`_editable` 为真、灵俑卡片数量 = 槽位数；切数据库页 → 断言 `kind_btns` 9 个、`count_label` 形如 `共 494 条…`、`_select_id(112)` 后详情含「貔貅」、`_on_kind("difficulty")` 后详情含「难度 0」；`_on_sub_filter("base")` 后行数 283、`_on_sub_filter("lv")` 后 129。
3. 数据层回归（临时 out）：`--cli --out <tmp> --no-icons` 输出 1302 条 / 9 类（宝牌与牌灵 37）/ 难度规则 10；完整 `--cli --out <tmp>` 图标 381/494、无警告；篡改旧缓存 counts 后再跑应退出码 3 且缓存不变，`--force` 后覆盖成功。
4. 打包：`build.bat` → `./LingYongTable.exe --screenshot ...`（save 页 + db 页，exit 0）→ 检查截图里的图标与文字；exe `--cli --out <tmp>` 应能提取图标（381/494、报告无警告）。
5. 更新 `docs/images/` 下的 `database_page.png`、`save_page.png`、`database_baoling.png`；真实存档 sha1 未变；清理临时目录与测试备份。
6. 把改动写进 `CHANGELOG.md`（未发布段落）并 bump `core.TOOL_VERSION`；用户可见变化同步 `README.md` / `docs/USAGE.md`。

---

## 7. 已知细节与坑

- **高精度浮点**：任何涉及整份 JSON 的 `loads→dumps` 都会截断 `MaxSumScore` 等；只读展示用 `json.loads` 没问题，写盘必须走 `rewrite_raw` 区间替换。
- **`Xcp` 稀疏**：没有记录的灵俑 = 初始状态，删除/替换/添加都要处理 `Xcp` 键且不能建新键。
- **槽位上限**：来自 `LingYongSlotNum`（随对局变化，实测 5/7）；改「灵俑栏上限」后灵俑栏会立即出现空位，但保存后进游戏是否生效取决于游戏。允许范围 1–8 来自官方文案（「灵俑槽 +1 上限为 8」「祭品槽 +1 上限为 8」）。
- **`bytes` 不能当 JSON dict 键**：`db.scan_file` 的 slug / sub 由正则命名组（bytes）解出，务必 `.decode()`；不然合并键对不上、类别会静默变 0。
- **`_nonempty` 要按去重后语言数**：`core._normalize_text` 在缺少繁体时令 `tw = cn`、缺少英文时令 `en = cn`，简单计数会把单语词条算成 3 语，角色主名会错选成单语别名（已由 `tests/test_db.py::test_other_kinds_and_aliases` 锁住）。
- **角色名表**：`RoleAvatar` 词条里 id 40–44 各有两条（真身为 曼荼罗/龙蜒草/荼蘼/水晶兰/彼岸花，另一条是 DLC 转职头像名 占卜师·米拉 等，仅中文一栏）；`roles.scan_roles` 与 `db._build_items` 均取有效语言多为准，别名存 `aliases`。若游戏后续改名导致主名不对，改这两处的选取规则即可。数据库 `role` 类别现有 44 条，其中 5 条带别名。
- **数据库短命名空间**：灵俑有 `LingYong/Individual/<id>_<hex>/...` 与 `LingYong/<id>_<hex>/...` 两套；`KEY_RE` 已合并匹配（`LingYong/(?:Individual/)?`），改正则时不要丢掉短命名空间。
- **结构不符跳过（failed）是正常的**：资源里大量元数据 / 空词条键会命中正则但值解析失败（当前约 3084 条，各表都有），`report.txt` 已注明「通常是空词条或元数据表，属正常」；只有某类 failed 数 > max(20, 命中数×2) 才进 warnings。真正的读取异常（文件锁 / 权限）走 `skipped` → warnings。
- **图标提取依赖与打包**：源码环境 `UnityPy 1.25.4` 依赖 `texture2ddecoder / etcpak / astc_encoder / lz4 / brotli / fmod_toolkit / pyfmodex / archspec`；exe 里缺任一都会在 `d.img.image` 阶段抛 `No module named ...` / `Failed to load dynlib` / `No such file ...microarchitectures.json`，被 `icons.extract` 捕获后表现为「图标导出失败（已跳过图标）：…」警告且导出 0 张。`build.bat` 的 `--collect-all` 列表已覆盖，若升级 UnityPy 后图标在 exe 里失效，先按新报错补 `--collect-all`。`icons.extract` 的 errors 列表会带上前 3 条真实原因，别把它改回静默 continue。
- **游戏运行检测**：`tasklist` 输出需按 gbk 解码；检测到 `Demonic Mahjong.exe` 时存档页整页只读，`--screenshot-page save` 期间若游戏开着（用户很可能开着）界面会是锁定态，属预期。
- **QSS 后改 objectName 不刷新**：必须 repolish（见 5.4）。
- **`QDialog.exec()` 返回值**：`dialogs.MsgDialog.ask()` 内部用 `clickedButton() is yes` 判断并返回 bool（默认焦点在取消侧）；测试中用 `exec` 的 monkeypatch 需注意 `LingYongPicker`、`BaoLingPicker`、`PaiMianPicker`、`BackupDialog`、`MsgDialog` 都继承 `QDialog.exec`。
- **默认页是存档页**：离屏 / 冒烟测试里要操作存档页直接默认（或用 `_switch_page(0)`）；要数据库页用 `_switch_page(1)`。`MainWindow(screenshot_path=非 None)` 时不会自动生成数据库（截图模式自己调 `run_generate_sync`），普通启动在有缓存时也不会自动生成。
- **`ui.py` 启动顺序**：`_build_ui()` 里先创建 `SavePage`（此时 `result` 还空）→ `_load_config()` 载入缓存 → `_switch_page(0)` 触发 `save_page.activate()`。因此 `SavePage` 构造期不要访问 `main.result["…"]`；要数据时走 `ensure_items()`（会读 `main.by_id` 或 `out/database.json`）。
- **PyInstaller**：`build.bat` 可用环境变量 `PYTHON` 指定解释器，否则用 PATH 上的 `python`（建议先激活虚拟环境并 `pip install -r requirements-build.txt`）；`paths.app_root()` 在打包后是 exe 所在目录（`out/`、`backups/`、`config.json` 都在那），源码运行是项目根；`res_path` 处理 `_MEIPASS` 里的图标。窗口子系统的 exe 在 bash 里 `--cli` 时控制台中文输出可能有 GBK 乱码（仅显示问题，文件内容 UTF-8 正常）。
- **`out/` 与 `backups/`**：缓存文件 `database.json`（+ `database.csv`、`report.txt`）、`icons/`（`<id>.png` + `index.json`）、`role_names.json`；备份与 `manifest.json`。`write_outputs` 会自动删除旧版 `lingyong_id_name.json/.csv`，不要把它们加回来。
- **测试期间游戏 / 用户可能改存档**：`SaveStale` 是正常保护，不是 bug；`load_save` 每次都会校验当前存档并据此更新概览。
- **`out/icons` 的孤儿清理**：`icons.extract` 结束时会删掉 index 里不再列出的 png；手动复制 / 改动图标文件后记得重新生成索引。

---

## 8. 暂时不做 / 可扩展点

- 不做：角色等级满级、游戏速度、解锁全图鉴、自动胜利 / 实时无敌（存档类改不了实时）、成长数值逐项编辑、仓库 / 假灵俑编辑、多档存档切换（当前只读写 `SaverSlotIndex` 指向的 slot）。
- 已做（v2.1.0）：数据库扩至 9 类（新增「宝牌与牌灵」37 条）；存档管理新增「牌面绑定（牌灵 / 宝牌）」编辑，共用草稿与统一保存 / 备份链；`BaoLingPicker / PaiMianPicker`；统一主题弹窗 `dialogs.py`；顶部横排导航；数据库缓存与手动更新、骤降护栏、灵俑图标、上限对齐官方（1–8）、离线单测。
- 可扩展且已有数据基础：`save.FIELDS` 加字段即自动进界面 / CLI；数据库新增类别只需在 `db.KINDS` / `GUARDED_KINDS` / `KEY_RE` / `GROUP_PREFIX` 加一项并补 `_build_items` 的别名 / 变体特例；`db` 各类别的 `desc_tw/ja/ko` 已在 payload 中，可用于详情多语言展示；角色 `aliases` 可用于角色详情；图标可扩到遗物 / 祭品（若资源包里有对应精灵）；`out/icons` 目前只存 PNG，可按需加尺寸档。
- 界面侧可选：顶部角色头像、灵俑卡片显示效果完整文本的 tooltip、深浅色主题切换（QSS 全集中在 `theme.py`，做第二套 QSS 很自然）、难度规则卡改成折叠 / 双列。

---

## 9. 最小冒烟脚本（复制到临时目录运行，用完删除）

```python
# 数据库层：只读扫描合成小样本（也可直接对 out/database.json 做断言）
import sys
sys.path.insert(0, r"<项目根目录>\src")
from pathlib import Path
from lingyong import db
payload = db.load_cache(Path(r"<项目根目录>\out"))
assert payload is not None and payload["schema"] == 2
res = db.cached_to_result(payload, Path(r"<项目根目录>\out"))
print(res["counts"], len(res["difficulty_rules"]), res["icons"])
```

```python
# 存档数据层（副本）
import shutil, sys
from pathlib import Path
sys.path.insert(0, r"<项目根目录>\src")
from lingyong import save

base = Path(r"C:\Users\<你的用户名>\AppData\LocalLow\Boxed Lightning Games\Demonic Mahjong\game.db")
work = Path(r"<临时目录>\_smoke\game.db"); work.parent.mkdir(exist_ok=True)
shutil.copyfile(base, work)
d = save.load_save(work)
assert d.info["character_id"] is not None and "save_ts" in d.info
dr = save.Draft(d)
dr.set_stat("coin", 9999)
print(dr.preview_lines())
res = save.apply_draft(d, dr, Path(r"<临时目录>\_smoke\bk"), check_process=False)
assert save.load_save(work).stats["coin"] == 9999.0
print("data layer ok", res["backup"])
```

```python
# 界面自检（真实平台截图；Windows 上默认平台即可）
import sys
sys.path.insert(0, r"<项目根目录>\src")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEventLoop, QTimer
app = QApplication(sys.argv)
from lingyong.ui import MainWindow
from lingyong.theme import QSS
app.setStyleSheet(QSS)
win = MainWindow(start_dir=r"<游戏安装目录>")
win.show()
loop = QEventLoop(); QTimer.singleShot(1500, loop.quit); loop.exec()
sp = win.save_page   # 默认页
print({k: (v["value"].text(), v["sub"].text()) for k, v in sp.ov_tiles.items()})
print("diff rules loaded:", bool(sp.diff_label.text()))
win.grab().save(r"<临时目录>\_smoke\save.png")
win._switch_page(1); win._select_id(112)
loop = QEventLoop(); QTimer.singleShot(300, loop.quit); loop.exec()
print("db rows:", win.table.rowCount(), "icons:", len(win.icons))
win.grab().save(r"<临时目录>\_smoke\db.png")
```

（更省事的等价方式：`LingYongTable.exe --screenshot <png> [--screenshot-page save|db|difficulty|…]`。）

---

*最后更新：v2.1.0（2026-12-25）。后续若修改了模块职责、公开接口、objectName 或存档安全逻辑，请同步更新本文件。*
