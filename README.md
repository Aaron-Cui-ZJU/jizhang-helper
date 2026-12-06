# 记账助手：支付宝 / 微信 账单 → ezBookkeeping / 随手记

自动解析你导出的支付宝、微信月度账单，学习你过去的分类习惯，逐笔让你确认分类后再导出成**ezBookkeeping 可直接导入的 CSV（默认）**，或**随手记可导入的 Excel(.xls)**（列与 `template.xls` 一致）。

> 重要说明：支付宝和微信都没有面向个人用户的官方 API，因此本项目的「自动获取」= 自动识别并解析你**从 App 导出**的账单文件（放到 `data/inbox` 即可，程序自动识别格式、编码并解析）。支持支付宝 ZIP 包、微信 Excel (.xlsx) / CSV 文件，以及支付宝亲情卡消费记录截图（图片 OCR）。
> 
> 想改程序/维护代码：先读 **`DEVELOPER.md`**（目录结构、数据流转、各模块职责、改代码的陷阱与落点速查）。用户操作说明跟随本文。`python -m unittest discover -s tests` 可跑全部测试。

---

## 完整流程

```
支付宝/微信 App 导出账单 → data/inbox
      ↓  run.py fetch        （自动识别、解析、去重）
   标准化账单
      ↓  run.py learn        （从历史账单学习你的分类习惯，越快越准）
   分类模型
      ↓  run.py classify     （按模型 + 手工规则生成建议分类）
   建议分类
      ↓  run.py review       （逐笔确认/修改，确认结果自动成为新的学习样本）
   最终账单
      ↓  （自动导出，export_format 默认 csv）
   data/output/ezbookkeeping_YYYYMM.csv
      ↓  手动导入
   ezBookkeeping（也可以切成 xls 导入随手记）
```

## 图形界面（推荐）

不想敲命令就用界面，功能与下面的命令行完全一致（同一套代码）：

```
python gui.py            # 双击 gui.bat 也可以；默认 http://127.0.0.1:8765 并自动打开浏览器
python gui.py --port 8770 --no-browser
```

左侧是操作面板，右侧是主区域，所有操作都是按钮：

- **导入账单**：选择文件（支付宝 CSV/ZIP、微信 .xlsx/.csv、亲情付长截图 .jpg/.png），自动放进 `data/inbox`
- **一键处理**：解析 → 训练 → 生成建议一条龙；也可分开点「解析账单」「训练模型」「生成建议」
- **开始确认**：逐笔确认。界面上方的「最近使用」最多 10 个分类，点一下直接确认这笔；
  使用次数超过 5 次的会**常驻**并带 ★（最多占 7 格），其余按最近使用排序，兼顾高频和近期习惯
- **接受所有非空建议**：一次接受所有已有建议的账单，没有建议的保留在确认页等你手动选
- **清空待确认**：删除还在等确认的账单（已确认的保留），删除前自动备份一份 `pipeline_backup_时间.json`
- **导出 CSV**：按月生成 `data/output/ezbookkeeping_YYYYMM.csv`（默认）；需要随手记的 xls 时把 `export_format` 改成 `xls` 或 `both`
- **打开导出文件夹**：在资源管理器里直接打开 `data/output`
- **退出服务**：页面右上角的按钮；退出后关掉页面即可。重复启动 `gui.py` 会被自动拦截（检测到服务已在运行就直接打开浏览器，不再起第二个进程）
- **同步分类 / 预览同步**：从 `data/history` 的随手记账本同步分类到 `config.json`（预览只打印不写回）

顶部显示待确认 / 已确认 / 跳过 / 月份 / 收件箱文件数，底部日志记录每次操作的输出；确认页支持
`Enter`（接受建议）、`S`（跳过）、`U`（上一笔）。服务只监听本机 `127.0.0.1`，数据不会上传。

## 1. 首次准备

1. 确认 `python --version` 为 3.9+。
   > 首次运行会自动从 `config.example.json` 生成 `config.json`（含示例商户规则）。你的个性化配置都改 `config.json`——它已被 `.gitignore` 忽略，不会提交到仓库。
2. 同步你在随手记里真正使用的分类（推荐）：从随手记导出账本（Excel .xlsx / CSV / ZIP，见第 6 节）
   放进 `data/history`，然后运行 `python run.py sync [--dry-run]`，
   `categories` 和 `subcategory_map` 会自动改成账本里实际用过的分类/子分类
   （按使用频次排序；只用过才算，定义过但从未使用的分类不会出现）。
   不方便导出时也可以直接编辑 `config.json`：
   
   - `categories`：改成你在随手记里**真正使用的分类**（这是确认环节的候选列表）。
   
   - `subcategory_map`：`{分类: [该分类的所有子分类, ...]}`（sync 会生成，按使用频次排序，
     第一个是默认值）。确认时若该分类有多个子分类会询问选用哪个，回车用默认。
   
   - `account_map`：支付方式 → 目标记账软件的账户映射（按你的实际账户调整，sync 会列出账本里的真实账户供你核对）。
   
   - `manual_rules`：你最有把握的关键词规则，优先级最高，无需训练就能用。
     目标可以是**分类名**、**子分类名**（如 `"美团": "早午晚餐"`，命中时自动归到
     父分类「食品酒水」并直接选好子分类），或完整的**「分类/子分类」**（如
     `"浙江乡村基": "食品酒水/早午晚餐"`，子分类不属于该分类时只记分类）。
   
   - `pinned_subcategories`：手动加好、但账本里还没用过的「分类/子分类」（如
     `"居家物业/娃"`）。`sync` / 界面的「同步分类」按账本重写 `subcategory_map` 时
     会保留它们，不会把新加的子分类删掉。

## 2. 把账单放进收件箱

**支付宝**（导出 CSV/ZIP）：

1. 支付宝 App → 我的 → 账单
2. 右上角 `...` → 开具交易流水证明/查询记录 → 按时间选择月份 → 发送到邮箱
3. 从邮箱下载文件（可能是 CSV 或 ZIP 包），放到 `data/inbox`
   
   - CSV 文件：直接支持，文件名随意，以 `alipay_` 开头便于区分
   
   - ZIP 包：程序会自动解压并解析其中的 CSV 文件

**微信**（导出 Excel/CSV）：

1. 微信 → 我 → 服务 → 钱包 → 账单 → 常见问题 → 下载账单 → 用于个人对账
2. 选择月份 → 发送到邮箱
3. 从邮箱下载文件（可能是 Excel (.xlsx) 或 CSV），放到 `data/inbox`
   
   - Excel 文件：程序会自动解析，支持微信标准格式
   
   - CSV 文件：直接支持，程序会自动识别格式

**亲情卡消费记录截图**（可选，图片 OCR）：
支付宝账单里的亲情卡记录只显示金额、看不到具体消费内容。把亲情卡消费记录页的长截图（文件名随意，如 `26年11月-1.jpg`、`亲情付202606.jpg`）也放进 `data/inbox`，程序会用离线 OCR 识别出商品名，并按「日期 + 金额」补全到支付宝的亲情卡记录上：

- 截图里的**部分退款**会从金额中扣除，**已全额退款**的记录不再计入；
- 截图里没有的亲情卡记录会保留支付宝原始记录（无商品名）并给出提示；
- 识别图片需要安装 `rapidocr-onnxruntime` 和 `pillow`（见 `requirements.txt`）；
- **首次识别一张长截图约需 10~20 秒、CPU 占用较高**（程序会先把宽图缩到 960 宽再识别以降低开销），结果会缓存到 `data/output/ocr_cache/`，图片没变时后续运行直接读缓存（不到 1 秒）。换了图片（大小或修改时间变化）会自动重新识别；想强制重识别，删掉 `data/output/ocr_cache/` 即可。

放好之后运行：

```
python run.py all --month 2025-01
```

处理多个月份：`--month` 可以重复传，也可以用逗号分隔（也可在 `config.json` 里把 `month` 设为列表）：

```
python run.py all --month 2025-01 --month 2025-02
python run.py all --month 2025-01,2025-02,2025-03
```

不传 `--month` 则处理收件箱里所有月份的账单。导出时按月分别生成文件：默认 `ezbookkeeping_202606.csv`、`ezbookkeeping_202607.csv`；`export_format` 设为 `xls` 时生成 `suishouji_202606.xls`，设为 `both` 时两种都生成。

> **处理完会自动归档**：`fetch` 成功后，**文件里所有月份都被本次处理**的输入文件会被移动到 `data/inbox/done/`，下次不用手动清理、也不会重复处理。未识别、或只处理了部分月份的文件会保留（例如一个文件同时含 6、7 月，你只跑了 `--month 2026-06`，它会留下，等你处理 7 月）。想关掉这个行为，在 `config.json` 里设 `"archive_done": false`。程序只扫描 `data/inbox` 根目录、不递归，所以 `done/` 里的文件不会再次被处理；若要重新处理，把它们移回 `data/inbox` 即可。

> **一个文件可以含多个月份**：支付宝/微信的导出文件若跨月也没问题，程序按每笔的日期自动归属月份；不传 `--month` 时全部处理，导出时按月分别生成 `ezbookkeeping_YYYYMM.csv`（或 `suishouji_YYYYMM.xls`，取决于 `export_format`）。

如果只想分步执行：

```
python run.py sync         # 从随手记导出的账本同步真实分类到 config.json
python run.py fetch          # 只解析，输出 data/output/pipeline.json
python run.py learn          # 用 data/history 里的历史账单重新训练模型
python run.py classify       # 给 pipeline.json 里的账单生成建议分类
python run.py review         # 逐笔确认分类，确认后自动导出（默认 ezBookkeeping CSV）
```

## 3. 确认环节的操作

```
[1/42] 01-05 支出 ¥12.50 美团外卖  [花呗] → 餐饮 (89%) [美团]
>
```

- 直接回车：接受建议分类
- 输入分类名（如 `行车交通`）：手动指定分类
- 输入「分类/子分类」（如 `食品酒水/早午晚餐`）：直接指定分类和子分类
- 输入子分类名（如 `早午晚餐`）：自动识别父分类
- `u`：撤销上一笔，重新填写
- `a`：接受剩余所有建议
- `s`：跳过这笔（不导出）
- `q`：退出（已确认的部分会保存）

> 输入的分类/子分类必须是 `config.json` 里已知的，否则会提示并要求重新输入，不会误记。

**直接指定子分类示例：**

- `食品酒水/早午晚餐` → 分类：食品酒水，子分类：早午晚餐
- `行车交通/打车租车` → 分类：行车交通，子分类：打车租车
- `居家物业/水电煤气` → 分类：居家物业，子分类：水电煤气

每一笔「确认」的结果都会自动累计到 `data/history/confirmed.csv`，同一商户下次会自动给出更准的建议。

## 4. 如何导入记账软件

默认只导出 ezBookkeeping 的 CSV；`config.json` 里把 `export_format` 设为 `xls` 会只出随手记 xls，`both` 则两种都出。

### 4.1 导入 ezBookkeeping（推荐，使用 CSV）

1. 打开 ezBookkeeping → 交易明细页 → 点「导入」
2. 文件类型选 **ezbookkeeping Data Export File**，选择 `data/output/ezbookkeeping_YYYYMM.csv`
3. 文件是 ezBookkeeping 自己的 14 列格式（`Time,Timezone,Type,Category,Sub Category,Account,Account Currency,Amount,...,Description`），
   **不需要再做列映射**，直接点「下一步」核对即可
4. 分类（一级/二级）、账户会按名字匹配；第一次导入时在检查页里把新名字指到你已有的分类/账户，或让 ezBookkeeping 新建

时区默认 `+08:00`、币种默认 `CNY`，可在 `config.json` 的 `ezbookkeeping` 里改。

### 4.2 导入随手记（使用 xls）

1. 打开随手记 App → 设置 → 数据管理 → 数据导入 → 导入账单
2. 选择 `data/output/suishouji_202501.xls`
3. 文件列与官方模板 `template.xls` 完全一致：`交易类型、日期、一级分类、二级分类、支出账户、金额、成员、商家、项目、备注`（成员/项目留空），工作表名为「支出」。无需再手工调整列。

## 5. config.json 配置说明

`config.json` 是项目的核心配置文件，包含以下主要字段：

```json
{
  "_说明": "运行前先读 README...",
  "data": {
    "inbox_dir": "data/inbox",
    "history_dir": "data/history",
    "output_dir": "data/output"
  },
  "month": null,
  "keep_neutral_rows": false,
  "keep_zero_amount": false,
  "categories": ["食品酒水", "行车交通", "居家物业", ...],
  "subcategory_map": {
    "食品酒水": ["早午晚餐", "水果零食", "买菜"],
    "行车交通": ["私家车费用", "公共交通", "打车租车", ...],
    ...
  },
  "manual_rules": {
    "美团": "早午晚餐",
    "滴滴": "打车租车",
    "地铁": "公共交通",
    ...
  }
}
```

**字段说明：**

- `categories`：你在随手记里真正使用的分类（确认环节的候选列表）
- `subcategory_map`：`{分类: [该分类的所有子分类, ...]}`（sync 会生成，按使用频次排序）
- `manual_rules`：关键词规则，目标可以是分类名、子分类名，或「分类/子分类」（如 `"浙江乡村基": "食品酒水/早午晚餐"`）
- `pinned_subcategories`：形如 `"居家物业/娃"` 的手动子分类，`sync` 重写 `subcategory_map` 时保留它们
- `keep_zero_amount`：是否保留金额为 0 的记录（默认 `false`，即跳过）
- `archive_done`：处理完后是否把输入文件归档到 `data/inbox/done/`（默认 `true`）
- `export_fields`：导出列与随手记模板的对应关系（默认已按 `template.xls` 配好，一般无需改）
- `export_format`：导出哪种格式，`csv`（默认，ezBookkeeping）/ `xls`（随手记）/ `both`
- `ezbookkeeping`：ezBookkeeping CSV 的币种与时区，如 `{"currency": "CNY", "timezone": "+08:00"}`

## 6. 让分类越来越准

学习来源（放到 `data/history`，程序自动识别）：

| 文件格式                     | 识别方式                       | 说明                                     |
| ------------------------ | -------------------------- | -------------------------------------- |
| 本程序自动生成的 `confirmed.csv` | 含 `chosen` 列               | 每次确认后自动追加（含 `chosen_sub` 子分类），最有效      |
| 随手记导出的历史账本 Excel/CSV     | 含 `分类`/`一级分类` + `商家/明细/备注` | 最直接的训练数据，**强烈建议放一份**；带 `二级分类` 时还能学习子分类 |
| 支付宝历史账单 CSV              | 含 `交易分类` + `交易对方` 列        | 用支付宝自带分类做信号                            |

模型会**同时学习父分类和子分类**：预测出父分类后，会在该分类的子分类里再挑一个最匹配的作为默认子分类（确认时仍可改）。手工规则能直接指定子分类，优先级最高。

随手记历史账本导出方法：网页版随手记（suishouji.com）或 App 设置里可导出账本，把导出的 Excel（.xlsx）或 CSV 放进 `data/history`。
（读取 xlsx 需先 `pip install -r requirements.txt` 安装 openpyxl；分类列支持「分类」或随手记导出常见的「一级分类」。）
若列名不是默认的「分类/一级分类、商家/备注」，修改 `config.json` 里的 `history_csv_mapping`。

学习质量可以通过 `python run.py learn` 打印的验证准确率直观看到；每个分类学到的高频关键词会输出到 `data/output/keywords.json`，供你检查是否有跑偏。

## 7. 常见问题

- **乱码/解析不到**：支付宝旧版导出是 GBK 编码，程序已自动尝试 UTF-8/GB18030；仍失败请确认文件不是加密的 PDF。
- **一笔交易两边都出现**：程序按「时间+商户+说明+金额」自动去重。
- **退款记录**：微信退款行（金额为负）自动记为收入。
- **收入类**（工资、转账）也会正常解析并进入确认环节。
- **0 元记录**：金额为 0 的记录（如医保全额支付、0 元订单）默认跳过；如需保留，在 `config.json` 里设 `"keep_zero_amount": true`。
- **只想处理某些月份**：`--month 2025-01` 只处理该月；多个月份用 `--month 2025-01,2025-02` 或 `--month 2025-01 --month 2025-02`；不传则处理全部。
- **想重新处理已归档的文件**：把 `data/inbox/done/` 里的文件移回 `data/inbox` 再运行即可；或设 `"archive_done": false` 关闭自动归档。
- **微信 Excel 文件解析失败**：确保文件是标准的微信账单格式（包含「交易时间」、「交易对方」、「金额(元)」等列）。
- **支付宝 ZIP 包解析失败**：确保 ZIP 包内包含 CSV 或 TXT 格式的账单文件。
- **亲情卡看不到消费内容**：把亲情卡消费记录页的长截图放进 `data/inbox`（文件名随意），程序会自动 OCR 补全商品名并处理退款。
- **亲情卡截图识别不到/装不上 OCR**：确认已 `pip install -r requirements.txt`（rapidocr-onnxruntime、pillow）。不装也能正常运行，只是亲情卡记录会保留支付宝原始信息、没有商品名。
- **运行很慢、CPU 很高**：多半是首次 OCR 亲情卡长截图（约 10~20 秒），识别结果会缓存到 `data/output/ocr_cache/`，之后运行秒过。若每次都慢，检查图片是否在变（如被重新保存导致修改时间变化）。
- **ezBookkeeping CSV 导不进**：确认用的是 `data/output/ezbookkeeping_YYYYMM.csv`，导入时文件类型选 **ezbookkeeping Data Export File**；如果之前手动改过导出列，先在 `config.json` 里恢复默认的 `export_fields`。CSV 里的 `Timezone`/`Category` 可在 `config.json` 的 `ezbookkeeping` 和分类里调整。
- **随手记 xls 导不进去**：先把 `export_format` 设为 `xls` 或 `both`，程序导出的是 `data/output/suishouji_YYYYMM.xls`，列与官方模板 `template.xls` 一致；请用「导入账单」选择该 `.xls`。若报缺少依赖，先 `pip install -r requirements.txt`（导出 xls 需要 xlwt）。若某行子分类不属于其一级分类，导出时会自动改成该分类的默认子分类并提示，避免整份文件被拒。
- **支付宝交易状态**：只记录成功的流水（`交易成功`/`支付成功`），`交易关闭`等未完成的会跳过。
- **支付宝退款**：账单里的「成功退款（元）」会从支出金额中扣除，**全额退款**的记录不再计入；亲情卡截图里的退款也会一并扣除。