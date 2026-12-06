# DEVELOPER.md — 程序全貌（改代码前先读这里）

面向维护者。说明数据怎么流转、每个模块干什么、改哪里会影响什么。
用户使用说明见 `README.md`。

---

## 0. 一句话概括

从 `data/inbox` 读支付宝/微信导出文件（自动解码、OCR 亲情卡截图、按「时间+商户+说明+金额」去重）→
`fetch` 规范化成统一 `Bill` → `learn` 从 `data/history` 历史账本学出分类模型 →
`classify` 给每笔记「建议分类/子分类」（手工规则优先，其次模型）→ `review` 逐笔人工确认 →
`export` 按月导出 `export_format` 指定的格式：默认 ezBookkeeping 可导入的 `ezbookkeeping_YYYYMM.csv`，也可切成随手记 `suishouji_YYYYMM.xls`（列与根目录 `template.xls` 一致）。

入口只有 `run.py`，阶段可整体跑（`all`）也可分步跑（`fetch/learn/classify/review/sync`）。

---

## 1. 目录结构

```
F:\Project\记账\
├── run.py              入口：argparse 分发 6 个子命令；缺 config.json 时从示例自动生成
├── gui.py              图形界面入口：启动本地 HTTP 服务并打开浏览器（python gui.py）
├── gui.bat             Windows 双击启动图形界面
├── config.json         本地核心配置（分类/子分类/账户/手工规则/导出列）——已 .gitignore
├── config.example.json 脱敏示例配置，首次运行自动复制成 config.json
├── template.xls        随手记导入模板（列顺序/格式的唯一基准）
├── README.md           用户使用说明
├── DEVELOPER.md        本文件（开发者全貌）
├── LICENSE             开源许可证（MIT）
├── .gitignore          排除 data/ 与 config.json 等个人数据
├── requirements.txt    依赖清单
├── jz\
│   ├── config.py       Config 类：读 config.json，合并默认值，路径解析
│   ├── models.py       Bill 数据类（全流程唯一的数据结构）
│   ├── fetch\
│   │   ├── base.py     扫描收件箱、识别格式、去重、退款、归档（流程编排）
│   │   ├── alipay.py   解析支付宝 CSV（宽松找列、状态过滤）
│   │   ├── wechat.py   解析微信 CSV/Excel（退款行转收入）
│   │   └── family_card.py 亲情卡截图 OCR（切片识别、缓存、明细解析）
│   ├── learn\
│   │   └── trainer.py  从历史账本学模型，写 model.json / keywords.json
│   ├── classify\
│   │   └── labeler.py  生成建议分类：规则优先 → 父分类模型 → 子分类模型
│   ├── confirm\
│   │   └── reviewer.py 逐笔人工确认，累计到 confirmed.csv
│   ├── sync\
│   │   └── syncer.py   从随手记导出的账本回写 config.json 分类
│   ├── target\
│   │   ├── xls_export.py 按月导出随手记 .xls（xlwt），含日期规范与子分类修复
│   │   ├── ezbookkeeping_export.py 按月导出 ezBookkeeping 14 列 CSV
│   │   └── exporter.py 按 config.export_format 选择导出哪种格式
│   ├── ui\
│   │   ├── server.py   本地 HTTP JSON API（仅标准库）+ 静态文件服务
│   │   ├── usage.py    最近使用分类排行（confirmed.csv → 10 个快捷选项）
│   │   └── static\     index.html / style.css / app.js（原生 JS，无外部依赖）
│   └── util\
│       └── text.py     clean / ngrams / to_amount / month_of 等小工具
├── data\
│   ├── inbox\          输入文件放这里（只扫根目录，不递归）
│   │   └── done\       fetch 成功后自动归档到这里
│   ├── history\        历史账本 + 本程序确认记录（训练样本来源）
│   └── output\         pipeline.json / model.json / keywords.json / *.xls / ocr_cache\
└── tests\              50+ 个单测（python -m unittest discover -s tests）
```

---

## 2. Bill：全流程唯一的数据模型

`jz/models.py` 里的 `@dataclass Bill`，字段按阶段分组：

| 阶段 | 字段 |
|---|---|
| 解析（fetch 填） | `source`('alipay'/'wechat')、`tx_time`('YYYY-MM-DD HH:MM:SS')、`month`('YYYY-MM')、`bill_type`('支出'/'收入')、`amount`、`refund`、`merchant`、`description`、`pay_method`、`status`、`platform_category` |
| 分类（classify 填） | `predict`(父分类)、`predict_sub`、`confidence`、`reason`(命中关键词) |
| 确认（review 填） | `chosen`、`chosen_sub`、`chosen_account`、`skipped`、`done` |

关键约定：
- **金额一律为正数**（`abs`），收支方向靠 `bill_type` 区分；退款在净额计算中体现。
- `to_dict()/from_dict()` 用于序列化到 `pipeline.json`；加字段会自动带上。

---

## 3. 运行链路（run.py）

`run.py` 的子命令（带 `--month`，可重复/逗号分隔，归一化见 `_want_months`）：

- `fetch` → `fetch_all`，结果存 `data/output/pipeline.json`
- `learn` → `train`，结果存 `model.json` + `keywords.json`
- `classify` → 读 pipeline.json + model.json + manual_rules，回写 pipeline.json
- `review` → 读 pipeline.json，确认后**自动导出** .xls
- `all` → 依次 fetch → learn → classify → review（一次全流程）
- `sync [--dry-run]` → 从 `data/history` 回写 config.json

---

## 4. 各模块职责与关键函数

### 4.1 fetch —— 解析成统一 Bill（`jz/fetch/base.py`）
`fetch_all(cfg)` 编排，输入文件识别顺序：

- **ZIP** → 解压找内部 `.csv/.txt`，`_decode` 自动试 `utf-8-sig/utf-8/gb18030`
- **.xlsx** → `_parse_excel` 先定位微信表头，把单元格拼成伪 CSV 文本再交给 `parse_wechat`
- **.csv/.txt** → `_parse_text` 依次试 `parse_alipay`、`parse_wechat`

血缘加工（按顺序）：
1. `_apply_family_card(bills, fc_records)`：亲情卡截图明细按「月份+日期+金额」与支付宝亲情卡记录匹配，替换商品名；截图独有记录补成新 Bill（时间拼成 `::00`）；支付宝独有记录保留并提示。
2. `_apply_refunds(bills)`：支出 `amount -= refund`，全额退款（净额≤0）整笔剔除。
3. `_dedup`：key=`(month, tx_time, merchant, description, round(amount,2))` 去重后按时间排序。
4. `_drop_zero_amount`（除非 `keep_zero_amount=true`）。
5. **归档**：`_archive_done` 只在「文件内所有月份都被本次处理」时移动到 `inbox/done/`（跨月文件只处理部分月份会留在 inbox）。

### 4.2 支付宝解析（`alipay.py`）
- 表头 = 第一个含「金额」且不含「当前状态」的行；列名多种候选 + 关键字包含兜底。
- **只保留交易状态含「成功」的记录**（跳过「交易关闭」等）；收/支不在「支出/收入」时默认丢弃（除非 `keep_neutral_rows`）。

### 4.3 微信解析（`wechat.py`）
- 表头多格式兼容；**退款行**（金额为负 + 状态含「退款」）转成收入。

### 4.4 亲情卡 OCR（`family_card.py`）
- `is_family_card_image`：收件箱里所有图片（jpg/png 等）都按亲情卡截图处理，不要求文件名含「亲情」。
- `_ocr_lines`：先把宽图缩到 `_MAX_WIDTH=960`（坐标按比例还原），再按 `_SLICE_HEIGHT=3200`、`_SLICE_OVERLAP=100` 切片，RapidOCR(`use_cls=False`，线程限制)，位置分桶(20px)去重。**切片尽量大是为了减少「每片一次检测」的固定开销**（检测模型是主要耗时；切片太碎会慢很多）。
- **缓存**：`ocr_cache/ocr_{stem}_{md5(文件名|size|mtime_ns)}.json`，图片不变走缓存（秒级）；只用文件名不用目录，文件在 `inbox` 与 `inbox/done` 之间移动缓存仍有效。
- `parse_family_card_lines`：以「MM月DD日HH:MM」为锚点，把上一锚点到当前锚点之间区域归为一笔；金额右对齐优先取 `x>900` 的；识别「全额退款」与「退款 X 元」；商家名做噪音过滤和子串去重。

### 4.5 学习模型（`trainer.py`）
- `iter_history_samples`：扫描 `data/history`，识别三类训练源——
  confirmed（含 `chosen`）、支付宝历史（`交易分类`+`交易对方`）、随手记账本（`分类`/`一级分类`+`商家/明细/备注`，可读 xlsx）。
- `build_model`：对商户+说明文本切 **2~3 字 n-gram**，按「标签内频次 − 他标签频次」×log1p×(1/扩散度) 打分，同时学父分类(`token_scores`)和子分类(`sub_token_scores`)。
- `train`：seed=42 洗牌，80/20 切分，输出验证准确率，写 `model.json`（含 report）+ `keywords.json`。

### 4.6 建议分类（`classify/labeler.py`）
`classify_bills` 优先级：
1. **手工规则** `manual_rules`：目标可指向子分类名（反查父分类填入 `predict`，同时给 `predict_sub`）。
2. **父分类模型** `predict_from_model`。
3. **子分类模型** `predict_sub_from_model`：只在该父分类的候选子分类里打分。

### 4.7 人工确认（`reviewer.py`）
`review` 逐笔交互，操作：回车接受、分类名、`分类/子分类`、单独子分类名、`u`（撤销上一笔）、`a`（接受剩余）、`s`（跳过）、`q`（退出保存）。
- `_parse_category_input`：输入必须命中 `categories` 或 `subcategory_map[分类]`，否则要求重输。
- `_choose_subcategory`：候选≥2 才询问，回车取默认（预测值或该分类第一个子分类）。
- `_account`：`account_map[pay_method]`，缺省 `default_account`。
- `append_confirmed`：确认结果**去重后追加**到 `data/history/confirmed.csv`（UTF-8 BOM），含 `chosen`+`chosen_sub`，是训练样本的主要来源。

### 4.8 导出（`target/`）
- `exporter.export_by_month`：入口，按 `config.export_format`（默认 csv，可选 xls/both）调用下面两种导出。
- `xls_export.export_by_month`：按月分组 → `suishouji_YYYYMM.xls`（`write_xls` 用 xlwt，工作表名「支出」）。
- `ezbookkeeping_export.export_by_month`：按月分组 → `ezbookkeeping_YYYYMM.csv`，14 列固定表头（Time/Timezone/Type/Category/Sub Category/Account/Account Currency/Amount/…/Description），UTF-8 无 BOM、LF 换行；ezBookkeeping 按逗号直接切字段，所以字段里的逗号和换行会先被替换掉。
- `_norm_datetime`：把 `YYYY-MM-DD` / `YYYY-MM-DD HH:MM` 补成 `YYYY-MM-DD HH:MM:SS`（**随手记要求精确到秒，少了会整份拒收**）。
- `build_rows`：跳过未确认/跳过/金额 0；**子分类修复**——若子分类不属于该一级分类，自动改成该分类第一个子分类并打印提示（防止一行非法导致整份失败）。

### 4.9 同步分类（`syncer.py`）
`sync_config` 扫描 `data/history` 里的随手记账本（支持 xlsx/csv/txt/zip），把实际用过的分类按频次回写 `config.json` 的 `categories` 和 `subcategory_map`（第一个=默认子分类）；`account_map` 不动但提示核对；规则目标写成「分类/子分类」也算合法；`pinned_subcategories` 里列出的「分类/子分类」即使账本里没用过也会被保留（分类不存在时会补上）。

### 4.10 config.json（`jz/config.py`）
`Config.load` 合并 `DEFAULTS`（缺字段自动补默认），`path(key)` 把 `data.*` 相对路径转成绝对路径，`get(key, default)` 取任意字段。新增配置项时，先在 `DEFAULTS` 里加默认值。

### 4.11 图形界面（`jz/ui`）
`gui.py` 只做引导：确保 config.json 存在 → `Config.load` → `create_server` → 打开浏览器。服务只监听 127.0.0.1，改写 `pipeline.json`，不打印访问日志。

- `server.py`：`ThreadingHTTPServer` + 标准库 JSON API（`/api/state`、`/api/bills`、`/api/usage`、`/api/import`、`/api/run`、`/api/confirm`、`/api/skip`、`/api/undo`、`/api/accept_rest`、`/api/open_output`、`/api/clear_pending`、`/api/shutdown`），静态文件从 `jz/ui/static` 提供；全部业务逻辑复用上面的 `fetch_all / train / classify_bills / append_confirmed / export_by_month / sync_config`，没有第二套实现。
- `usage.py`：`recent_usage` 读 `confirmed.csv` 聚合「分类/子分类」，按使用次数取常驻项（>5 次）优先、其余按最后使用日期排序，总计 10 个；常驻最多占 7 格（`_PINNED_SLOTS`），保证近期新增习惯也能出现。历史数据里 `chosen` 若写成 `分类/子分类`、`chosen_sub` 为空，会先拆开再统计；子分类如果已经被改到别的分类下（如历史「学习进修/会员充值」，现在「会员充值」属于休闲娱乐），会自动改挂到正确的分类，保证点选时一定合法。
- `static/app.js`：单页原生 JS，确认页点击「最近使用」chip 即 `POST /api/confirm` 并前进到下一笔；`Enter/S/U` 快捷键。

---

## 5. 磁盘中间产物一览

| 文件 | 产生者 | 说明 |
|---|---|---|
| `data/output/pipeline.json` | fetch | **瞬时**，每次 fetch 覆盖；review 结果同存这里 |
| `data/output/model.json` | learn | 分类模型（含 report） |
| `data/output/keywords.json` | learn | 每分类高频关键词，供检查是否学习跑偏 |
| `data/output/ezbookkeeping_YYYYMM.csv` | review 末尾 | 导入 ezBookkeeping 的文件（默认） |
| `data/output/suishouji_YYYYMM.xls` | review 末尾 | 导入随手记的文件（`export_format` 为 `xls`/`both`） |
| `data/output/ocr_cache/` | family_card | OCR 结果缓存，删掉即强制重识别 |
| `data/history/confirmed.csv` | review | 累计确认样本（训练来源） |
| `data/inbox/done/` | fetch | 已处理完的输入文件；移回 inbox 可重处理 |

---

## 6. 改代码必读的陷阱与约定

1. **日期必须 `HH:MM:SS`**：缺秒会整份 .xls 被随手记拒收（曾因此 7 月导入失败）。改 `tx_time` 相关代码时注意 `_norm_datetime` 和 `_record_to_bill`。
2. **子分类必须属于父分类**：`衣服饰品/日常用品` 之类非法组合会导致整份文件导入失败。导出会修复，但生成建议/确认时也应尽量保证合法性。
3. **金额正数、方向在 `bill_type`**：各处都 `abs()`，别破坏这个约定。
4. **存档后改逻辑 = 旧数据丢失**：`pipeline.json` 每次 `fetch` 覆盖；`inbox` 文件处理后进 `done/`。想重处理一个月份，先把文件移回 `inbox`。
5. **编码**：支付宝旧导出是 GBK，全部读取都要过 `_decode`/`_read_lines` 的 `utf-8-sig/utf-8/gb18030` 顺序。
6. **Windows + 中文**：入口和脚本里 `sys.stdout.reconfigure(encoding='utf-8')`；导出 .xls 用 xlwt，别换成 xlsx（随手记模板是 xls）。
7. **文件占用**：`suishouji_YYYYMM.xls` / `ezbookkeeping_YYYYMM.csv` 若在 Excel 里打开，写文件会 `PermissionError` —— 让用户先关掉 Excel。
8. **`--month` 归一化**：命令行 `action="append"` 会产生 `["2025-01,2025-02"]` 这种串，处理月份一律用 `_want_months`（勿自行 split 出错）。
9. **归档条件**：只归档「文件内所有月份都被本次处理」的文件；跨月文件要保留，否则会丢数据。
10. **新增配置项**：`config.json` + `jz/config.py::DEFAULTS` 两处都要加；新开关记得在 README 提一句。

---

## 7. 测试

```
python -m unittest discover -s tests
```

目前 51 个用例：`test_parsers`（支付宝/微信解析）、`test_fetch`（去重/退款/亲情卡合并/归档）、`test_family_card`（OCR 明细解析）、`test_reviewer`（分类输入解析/确认逻辑）、`test_export`（日期规范/子分类修复/列顺序）、`test_trainer`（模型构建/评估）、`test_sync`（账本收集/配置回写）。改逻辑后必须跑通再交付。

---

## 8. 常见改动的落点速查

| 想改什么 | 改哪里 |
|---|---|
| 解析新平台的账单 | `jz/fetch/` 加解析器 + `_parse_text`/`base.py` 注册 |
| 调节点过滤/退款规则 | `base.py::_apply_refunds`、`alipay.py::parse_alipay` |
| 改亲情卡识别 | `family_card.py`（切片参数/缓存键/明细解析） |
| 改分类算法/子分类默认值 | `labeler.py`、`reviewer.py::_subcategory` |
| 改确认环节输入/操作 | `reviewer.py::_parse_category_input`/`review` |
| 改导出列/格式/修复规则 | `exporter.py` 选格式，`xls_export.py`（配合 `template.xls`）或 `ezbookkeeping_export.py` |
| 改训练样本来源/模型结构 | `trainer.py`（`iter_history_samples`/`build_model`） |
| 改分类同步 | `syncer.py` |
| 加 CLI 参数 | `run.py::main` + 对应阶段函数签名 |