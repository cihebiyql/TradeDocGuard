# TDD 测试设计文档：30 条确定性外贸审单规则引擎（trade_domain）

> 工程视角的测试设计，回答"怎么验证这个单元行为正确"。**给 Coding Agent 消费**：它按优先级从 P0 起逐条翻译成可执行测试、逐条勾绿。
>
> **本文档只含交付内容。** Gate 线索提取、ISTQB 推导、覆盖率自检等内控步骤由测试单元设计师在生成时执行，不在本文档体现。

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 单元 |
| 单元短码 | `RULE`（编号前缀 `U-RULE-01` 起顺序递增） |
| 对应上游产物 | `output/PRD详细版.md`（§1.1、§3.1 FR-06、§3.2、§3.3 R01–R30、§8.1、§8.5）；`output/技术方案.md`（§1.2、§4.2、§6、§8.1、§8.2）；`output/测试决策蓝图.md`（§1–§3）；`fixtures/golden/manifest.json` |
| 所属产品 / 模块 | TradeDocGuard / `backend/trade_domain`（30 条确定性审单规则引擎、双层字符 Diff、UCP 600 日期与容差引擎） |
| 覆盖范围（横切层填） | 不适用（独立领域单元；覆盖单票 `AuditRun` 在 T/T 与 L/C 两种贸易模式下的 `R01–R30` 首次校验与行内 `PARSER_FIX` 重跑全链路） |
| 技术栈（可选） | Python 3.11 + `uv` + Pydantic 2.14.4 + `decimal.Decimal` + RapidFuzz 3.14.7 + `pytest 9.2.0` |
| 复杂度（内控判定结果，可省） | L |

---

## 2. 测试策略

### 2.1 测试优先级
> 从 PRD 验收标准重要度 + 测试决策蓝图门禁推导。交付门禁要求全部 P0 + P1 用例 100% 转绿，核心规则模块覆盖率 ≥ 90%，P0 用例须经红→绿→回退复红→恢复复绿回归证明。

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| P0 | 23 条 P0 致命外贸硬规则（R01–R05、R07–R12、R14–R16、R18、R20–R21、R23–R26、R28–R29）、全 `Decimal` 精度守卫、L/C ±5%/±10% 容差开关、35 字符提单折行零红灯噪音、缺单据 `SKIPPED` 防误报、非法格式/恶意载荷零崩溃 | PRD §1.1、§3.3、§8.1、§8.5；测试决策蓝图 §3 | 直接决定外贸商是否避免提单改单费、银行 L/C 不符点拒付与目的港查验罚金；任何漏检、浮点误差或误报均破坏产品核心护城河 |
| P1 | 7 条 P1 预警规则（R06、R13、R17、R19 UCP 600 统称货描、R22、R27 UCP 600 可豁免预警、R30 倒签与跨年错打）、Consignee 主数据基线对照、同规则 >5 条级联折叠、Fail-Closed 非法状态/配置拦截、部分单据跳过与 `L2_OCR` 待复核标志透传、35-SKU 并发幂等与溯源锚点保留 | PRD §3.1 FR-06/FR-08/FR-10、§3.3 级联折叠、§6；技术方案 §4.2、§6、§8.1–§8.2；测试决策蓝图 §3 | 保障 UCP 600 实务准确度、防止批量报错刷屏与非法改绿绕过，并支撑 35-SKU 多页及 L2 扫描降级场景，属于 MVP 交付必过门禁 |
| P2 | 歧义外贸日期（`04/05/2026`）人工确认提示与多时区无关性、超长实体/货描文本（>1000 字符）双层 Diff 防 ReDoS 退化与双语 `title_key` / 并排摘要结构完整性 | PRD §3.2；技术方案 §8.1 | 提升审单可读性与极端长文本下的鲁棒性体验细节，不阻塞核心防错主链 |

### 2.2 不测什么
> 从"不做什么 / 排除数据 / 其它层负责"推导，避免越界重复。

- **不测**：PDF / `.xlsx` / `.xls` 原始字节流解析、ZIP 压缩炸弹扫描、Excel 合并单元格前向填充与 `PdfNormRect`（CropBox + Rotate）归一化矩阵计算 —— 由共享底座单元层（`packages/doc_core` 对应 TDD）与集成层黄金样本真实文件回归负责。
- **不测**：FastAPI HTTP 路由鉴权、SQLAlchemy `do_orm_execute` 租户 `workspace_id` 行级隔离、配额扣减事务与磁盘原件安全擦除 —— 由集成契约层与横切安全鉴权层（`crosscut/安全鉴权_TDD.md`）负责。
- **不测**：双栏审单台 PDF 红框叠加、Excel 表格滚动高亮、键盘 `J/K` 导航、`WeasyPrint` 草稿 PDF 渲染与三态勘误单前端复制 —— 由组件层与 E2E 业务流层负责。
- **不测**：LLM 算术或外部 L2 视觉模型 OCR 识别精度 —— PRD §1.1 / §3.3 明确严禁 LLM 介入算术与红绿灯终判；L2 外部 API 通信与降级错误码由适配器集成测试负责。
- **不测**：阶段 2 扩展特性（邮件收件箱自动收单、企业版私有规则插件、原产地证 CO 与检验证书规则） —— PRD §0 与测试决策蓝图 §1 明确本轮锚定阶段 1（MVP）。

---

## 3. 测试用例清单

> 每条用例三件套不可省：**ID**（全局唯一，Coding Agent 勾绿锚点）+ **预期失败原因**（功能未实现时的具体失败方式）+ **来源**（追溯上游产物）。

### 3.1 单内算术规则（R01–R08）与 Decimal 精度守卫

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-RULE-01 | R01 CI 行金额核验——±0.02 容差边界与黄金样本误差捕获 | P0 | 构造 4 组 CI 明细行（均附 `SourceAnchor`）：① 边界通过行 `qty=Decimal('10'), unit_price=Decimal('12.345'), line_total=Decimal('123.47')`（差 `0.02`）；② 边界失败行 `line_total=Decimal('123.48')`（差 `0.03`）；③ `case_02` 误差行 `qty=Decimal('100'), unit_price=Decimal('15.00'), line_total=Decimal('1550.00')`（多算 `$50.00`）；④ `case_04` 第 2 页第 22 行差 `$0.10` | 调用 30 条规则引擎执行 `R01` 校验 | ① 返回 `PASS`；②③④ 各自生成 `rule_id='R01'`、`severity='P0'`、`status='OPEN'` 的 finding，`detail_json` 准确记录期望值、单面值与精确差值（`0.03` / `50.00` / `0.10`），并原样携带对应行 `anchors_json` | `R01` 校验函数未实现或容差误写为 `< Decimal('0.02')` / `== 0`，导致返回空列表、误将差值 `0.02` 标红为 `P0`，或漏报 `$0.10` 微小差异与缺失 `anchors_json` | PRD §3.3 R01; PRD §8.1; fixtures/golden/manifest.json |
| U-RULE-02 | 全 `Decimal` 精度防二进制浮点误差（IEEE 754 陷阱免疫） | P0 | 构造两处经典二进制 `float` 精度陷阱单据：① CI 行 `qty='100', unit_price='1.15', line_total='115.02'`（IEEE 754 `float` 算得 `100*1.15=114.99999999999999`，差 `0.020000000000010232 > 0.02` 会误判 FAIL；`Decimal` 精确差 `0.02`）；② CI 明细 `line_totals=['0.10', '0.20'], charges='0', discounts='0', grand_total='0.25'`（`float` 算得 `0.1+0.2=0.30000000000000004`，差 `0.050000000000000044 > 0.05` 会误判 FAIL；`Decimal` 精确差 `0.05`） | 以字符串/十进制载荷调用规则引擎执行 `R01` 与 `R02` | `R01` 与 `R02` 均严格判定为 `PASS` 且零 `P0/P1` 告警；中间计算全程无二进制 `float` 强转精度漂移 | 规则实现误用 Python `float()` 转换金额字段，导致 `abs(100*1.15 - 115.02) > 0.02` 与 `abs((0.1+0.2) - 0.25) > 0.05` 触发假阳性 `P0 FAIL`，断言 `severity == 'PASS'` 失败 | PRD §1.1; PRD §3.3 R01, R02; 技术方案 §1.2 |
| U-RULE-03 | R02 CI 总额加总核验——含杂费折扣与 ±0.05 容差边界 | P0 | 构造 3 组 CI 总额场景：行总计之和为 `Decimal('10000.00')`，`charges=Decimal('250.00')`，`discounts=Decimal('100.00')`（理论总额 `10150.00`）；分别设 `grand_total` 为 ① `Decimal('10150.05')`（差 `0.05`）；② `Decimal('10150.06')`（差 `0.06`）；③ 漏扣折扣导致 `grand_total=Decimal('10250.00')`（差 `100.00`） | 调用规则引擎执行 `R02` 校验 | ① 返回 `PASS`；②③ 均命中 `rule_id='R02'`、`severity='P0'`，且 `detail_json` 完整列出行合计、`charges`、`discounts`、理论总额与单面总额 | `R02` 未实现、遗漏 `charges - discounts` 项，或容差误用 `0.02`/`0.10`，导致场景 ① 误报 FAIL 或场景 ②③ 未生成 `P0` finding | PRD §3.3 R02 |
| U-RULE-04 | R03 PL 总箱数精确加总核验（零容差） | P0 | 构造 2 组 PL 箱数明细：`row_cartons=[40, 35, 45]`（合计 `120`）；① `stated_total_cartons=120`；② `stated_total_cartons=121`（仅差 1 箱） | 调用规则引擎执行 `R03` 校验 | ① 返回 `PASS`；② 返回 `rule_id='R03'`、`severity='P0'`，指明明细加总 `120` 与单面声明总箱数 `121` 不等（零容差） | `R03` 未实现或套用了重量容差阈值，导致差 1 箱被误放行为 `PASS` 而未产出 `P0` finding | PRD §3.3 R03 |
| U-RULE-05 | R04 PL 总毛重加总核验——±0.10 kg 容差边界两侧 | P0 | 构造 PL 逐行毛重之和为 `Decimal('1520.30') kg`；分别设 `stated_total_gw` 为 ① `Decimal('1520.40')`（差 `0.10`）；② `Decimal('1520.20')`（差 `-0.10`）；③ `Decimal('1520.41')`（差 `0.11`） | 调用规则引擎执行 `R04` 校验 | ①② 返回 `PASS`；③ 命中 `rule_id='R04'`、`severity='P0'`，`detail_json` 报告绝对差值 `0.11 kg` 超出 `0.10 kg` 容差 | `R04` 未实现或未取绝对值/容差边界写成 `< 0.10`，导致 ② 漏检负向偏差或 ① 误报 FAIL、③ 漏报 P0 | PRD §3.3 R04 |
| U-RULE-06 | R05 PL 总净重加总核验——±0.10 kg 容差边界两侧 | P0 | 构造 PL 逐行净重之和为 `Decimal('1380.00') kg`；分别设 `stated_total_nw` 为 ① `Decimal('1379.90')`（差 `0.10`）；② `Decimal('1379.89')`（差 `0.11`） | 调用规则引擎执行 `R05` 校验 | ① 返回 `PASS`；② 命中 `rule_id='R05'`、`severity='P0'`，记录明细总净重 `1380.00` 与单面总净重 `1379.89` 的偏差 | `R05` 未实现或误读毛重字段计算净重，导致 ② 返回 `PASS` 或比对字段错误 | PRD §3.3 R05 |
| U-RULE-07 | R06 PL 总体积（CBM）加总核验——±0.05 容差与 P1 级别 | P1 | 构造 PL 逐行体积之和为 `Decimal('18.500') CBM`；分别设 `stated_total_cbm` 为 ① `Decimal('18.550')`（差 `0.05`）；② `Decimal('18.551')`（差 `0.051`） | 调用规则引擎执行 `R06` 校验 | ① 返回 `PASS`；② 命中 `rule_id='R06'` 且级别严格为 `severity='P1'`（非 `P0`），`detail_json` 显示差值 `0.051 CBM` | `R06` 未实现、容差误设为 `0.10` 或严重级别误标为 `P0`，导致 ② 漏检或断言 `severity == 'P1'` 失败 | PRD §3.3 R06 |
| U-RULE-08 | R07 CI 与 PL 总数量核验——计量单位归一化与不符拦截 | P0 | 构造 3 组 CI + PL 数量数据：① CI 明细总数量 `500 PCS`、PL 明细总数量 `500 PIECES`（同单位归一化一致）；② CI `500 EA`、PL `500 PCS`；③ CI `500 PCS`、PL `498 PCS`；④ CI `10 DOZ`（120 PCS）、PL `10 PCS`（不同量纲且换算不等） | 调用规则引擎执行 `R07` 校验 | ①② 归一化单位后返回 `PASS`；③④ 均命中 `rule_id='R07'`、`severity='P0'`，明确展示双方归一化数量与原始单位差异 | `R07` 未实现计量单位同义词归一化（`PCS/PIECES/EA`）导致 ①② 误报，或仅比裸数字忽略单位导致 ④ 将 `10 DOZ` 与 `10 PCS` 误判为 `PASS` | PRD §3.3 R07 |
| U-RULE-09 | R08 CI 总额不超 L/C 或 PO 上限——默认 0% 严苛上限 | P0 | `trade_mode='LC'`、`lc_tolerance_pct=Decimal('0')` 且 L/C 未标 `ABOUT`，`lc.max_amount=Decimal('100000.00')`（另测仅上传 PO `po.max_amount=Decimal('50000.00')` 的 T/T 场景）：① CI 总额 `100000.00`；② CI 总额 `100000.01`；③ T/T+PO 下 CI 总额 `50000.01` | 调用规则引擎执行 `R08` 校验 | ① 返回 `PASS`；②③ 均命中 `rule_id='R08'`、`severity='P0'`，明确指出超额 `0.01` 违反 UCP 600 Art. 18(b) / PO 上限 | `R08` 未实现、未覆盖 PO 上限路径，或默认错误放宽了容差导致 ②③ 超 `$0.01` 仍返回 `PASS` | PRD §3.3 R08; 技术方案 §8.1 |
| U-RULE-10 | R08 L/C ±5% 溢短装开关与 `ABOUT` ±10% 容差边界 | P0 | `trade_mode='LC'`，`lc.max_amount=Decimal('100000.00')`：① 开启 ±5% 溢短装开关（`lc_tolerance_pct=Decimal('0.05')`），CI 总额分别为 `105000.00`（刚好 +5%）与 `105000.01`（+5.00001%）；② L/C 条款标注 `ABOUT` 且开启 ±10% 容差（`lc_tolerance_pct=Decimal('0.10')`），CI 总额分别为 `110000.00`（刚好 +10%）与 `110000.01` | 分别以对应 `lc_tolerance_pct` 与 L/C `ABOUT` 标志调用规则引擎执行 `R08` | ① `105000.00` 返回 `PASS`、`105000.01` 返回 `P0 FAIL`；② `110000.00` 返回 `PASS`、`110000.01` 返回 `P0 FAIL`；`detail_json` 透明记录生效容差比例与计算上限 | 引擎硬编码容差为 `0%` 忽略 `lc_tolerance_pct`（导致 `105000.00`/`110000.00` 误报 `P0`），或公式写错/用 `float` 乘法导致边界 `+0.01` 漏检 | PRD §3.3 R08; 技术方案 §8.1 |

---

### 3.2 物理合规与格式标准规则（R09–R13）

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-RULE-11 | R09 逐行净重不大于毛重与正值刚性约束 | P0 | 构造 4 行 PL/CI 明细：① 正常行 `nw=Decimal('380.0'), gw=Decimal('410.0')`；② 相等边界行 `nw=Decimal('410.0'), gw=Decimal('410.0')`；③ `case_02` 倒挂行 `nw=Decimal('420.5'), gw=Decimal('410.0')`；④ 零值行 `nw=Decimal('0'), gw=Decimal('10.0')` | 调用规则引擎执行 `R09` 校验 | ①② 返回 `PASS`；③④ 均命中 `rule_id='R09'`、`severity='P0'`，③ 指出净重超出毛重 `10.5 kg`，④ 指出净重不满足 `> 0` 物理约束 | `R09` 未实现、错误将 `nw <= gw` 写成 `<`（误杀 ②），或遗漏 `nw > 0 and gw > 0` 校验（放过 ④） | PRD §3.3 R09; PRD §8.1; fixtures/golden/manifest.json |
| U-RULE-12 | R10 单内总净重不大于总毛重（CI / PL / B/L 各自独立校验） | P0 | 构造同票三单各自声明总重：CI `total_nw=1000, total_gw=1100`（合规）；PL `total_nw=1150, total_gw=1100`（倒挂）；Draft B/L `total_nw=1100, total_gw=1100`（边界相等合规） | 调用规则引擎执行 `R10` 校验 | CI 与 B/L 单内通过；PL 精确产出 `rule_id='R10'`、`severity='P0'`，并标注失配单据为 `PL` 及其 `anchors_json` | `R10` 未按单据逐份独立检查（仅查 PL 或混查跨单总重），导致漏检或错误归因到 CI/B/L | PRD §3.3 R10 |
| U-RULE-13 | R11 正数与非零字段校验（负数拦截 + 赠品行单价 0 豁免） | P0 | 构造 4 组已抽取数值行：① 非赠品行 `unit_price=Decimal('0')`；② 非赠品行 `qty=Decimal('-5')` 或 `cbm=Decimal('-0.2')`；③ 明确标注赠品行（`is_free_of_charge=True` / 品名含 `FOC / FREE SAMPLE`）且 `unit_price=Decimal('0'), qty=Decimal('10'), gw=Decimal('5.0'), nw=Decimal('4.5')`；④ 赠品行但 `qty=Decimal('-1')` | 调用规则引擎执行 `R11` 校验 | ①②④ 均命中 `rule_id='R11'`、`severity='P0'`；③ 赠品行 `unit_price=0` 获合法豁免返回 `PASS` | `R11` 未实现赠品行豁免（误杀 ③），或未校验负数与箱数/体积/单价全部 6 个数值字段（放过 ①②④） | PRD §3.3 R11 |
| U-RULE-14 | R12 ISO 4217 币种代码合法性与单内币种唯一性校验 | P0 | 构造 3 组 CI/L/C 币种场景：① 合法单一币种 `USD`（含 `EUR/CNY/GBP/JPY/SGD` 白名单测试）；② 非法币种代码 `RMB` / `US$` / `XXX`；③ 同一份 CI 中第 1 行标 `USD`、第 2 行标 `EUR`（单内多币种混用） | 调用规则引擎执行 `R12` 校验 | ① 返回 `PASS`；② 命中 `rule_id='R12'`、`severity='P0'` 提示非合法 ISO 4217 代码；③ 命中 `R12`、`severity='P0'` 提示单内币种不唯一 | `R12` 仅做非空检查未校验 ISO 4217 合法集（放过 `RMB`/`US$`），或未聚合行级与抬头级币种唯一性检查（放过 ③） | PRD §3.3 R12 |
| U-RULE-15 | R13 Incoterms 2020 11 项术语校验与 HS 编码格式核验 | P1 | 构造 4 组术语与 HS 编码组合：① 合法 `DPU`（Incoterms 2020 新增）+ `HS=8504.40.99`（去点后 8 位纯数字）；② 废弃术语 `DAT`（Incoterms 2010 已废除）或拼错 `FOBB`；③ HS 编码 `8504.4`（去点仅 5 位）与 `8504.40.99.123`（11 位）；④ 含非法字符 HS 编码 `8504.4A.99` | 调用规则引擎执行 `R13` 校验 | ① 返回 `PASS`；②③④ 均命中 `rule_id='R13'`、`severity='P1'`，分别指明不属于 Incoterms 2020 11 项或去点后非 6–10 位纯数字 | `R13` 误将废弃术语 `DAT` 留在白名单、未对 HS 编码先去点号再测长度（误杀 `8504.40.99`），或严重级别误标为 `P0` | PRD §3.3 R13 |

---

### 3.3 跨单钩稽规则（R14–R22）

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-RULE-16 | R14 跨单总箱数/件数一致与包装单位差异提示 | P0 | 构造 3 组 CI + PL + Draft B/L 件数场景：① 三单均为 `120 CTNS`；② `case_02` 陷阱：CI `120 CTNS`、PL `120 CTNS`、Draft B/L `122 CTNS`；③ 数量同为 `20`，但 CI/PL 标 `20 CTNS` 而 B/L 标 `20 PALLETS` | 调用规则引擎执行 `R14` 校验 | ① 返回 `PASS`；② 命中 `rule_id='R14'`、`severity='P0'` 并列展示三单件数（`120 / 120 / 122`）；③ 明确触发 `R14` 包装单位差异提示（区分 `CTNS` 与 `PALLETS`），不得因裸数字同为 `20` 而静默放行 | `R14` 未实现三单两两一致性比对，或只比整数忽略包装单位导致 ③ 静默 `PASS` | PRD §3.3 R14; PRD §8.1; fixtures/golden/manifest.json |
| U-RULE-17 | R15 跨单总毛重一致——`kg/lbs` 换算与 ±0.50 kg 容差边界 | P0 | 构造 3 组跨单总毛重：① CI `1000.00 kg`、PL `1000.50 kg`、Draft B/L `2204.62 lbs`（换算 `999.9988 kg`，两两差值均 `<= 0.50 kg`）；② CI `1000.00 kg`、PL `1000.00 kg`、B/L `1000.51 kg`（差 `0.51 kg`）；③ CI `1000.00 kg`、B/L `2206.00 lbs`（换算 `1000.6248 kg`，差 `0.6248 kg`） | 调用规则引擎执行 `R15` 校验 | ① 经 `Decimal('0.45359237')` 换算后返回 `PASS`；②③ 均命中 `rule_id='R15'`、`severity='P0'`，并在 `detail_json` 展示换算后 `kg` 值与超限差值 | `R15` 未实现 `lbs→kg` 换算（误杀 ① 合法 `2204.62 lbs`），或未检查三单两两最大差值导致 ②③ 漏报 | PRD §3.3 R15 |
| U-RULE-18 | R16 跨单总净重一致——B/L 省略净重自动跳过不误报与 ±0.50 kg 边界 | P0 | 构造 3 组跨单总净重：① CI `850.00 kg`、PL `850.50 kg`、Draft B/L `total_nw=None`（提单未标净重）；② CI `850.00 kg`、PL `850.51 kg`、Draft B/L `total_nw=None`；③ 仅 CI 标 `850.00 kg`，PL 与 B/L 均无总净重 | 调用规则引擎执行 `R16` 校验 | ① 自动跳过未标净重的 B/L，仅比对 CI 与 PL（差 `0.50 kg`）返回 `PASS` 零误报；② 命中 `rule_id='R16'`、`severity='P0'`；③ 含净重单据 `< 2` 份，返回 `severity='SKIPPED'`（缺单据） | `R16` 将 `B/L.total_nw=None` 误转为 `0` 参与比对（导致 ① 误报差 `850 kg` 的假阳性 `P0`），或单据不足 2 份时抛 `IndexError`/误报 `FAIL` | PRD §3.3 R16 |
| U-RULE-19 | R17 跨单总体积（CBM）一致——±0.05 CBM 容差边界 | P1 | 构造 2 组跨单总 CBM：① CI `12.40 CBM`、PL `12.45 CBM`、B/L `12.42 CBM`（两两最大差 `0.05`）；② PL `12.40 CBM`、B/L `12.46 CBM`（差 `0.06`） | 调用规则引擎执行 `R17` 校验 | ① 返回 `PASS`；② 命中 `rule_id='R17'`、`severity='P1'`，标明差值 `0.06 CBM` 超出 `0.05` 容差 | `R17` 未实现、容差误套用重量 `0.50`（放过 ②），或严重级别误标为 `P0` | PRD §3.3 R17 |
| U-RULE-20 | R18 起运港（POL）与目的港（POD）归一化一致与异港标红 | P0 | 构造 3 组港口数据：① CI POL=`SHANGHAI, CHINA` / POD=`ROTTERDAM, NETHERLANDS`，B/L POL=`CNSHA`（或 `SHANGHAI`） / POD=`ROTTERDAM`；② CI POL=`SHANGHAI`、B/L POL=`NINGBO`；③ CI POD=`ROTTERDAM`、L/C POD=`HAMBURG` | 调用规则引擎执行 `R18` 校验 | ① 归一化港口名与 UN/LOCODE 后返回 `PASS`；②③ 均命中 `rule_id='R18'`、`severity='P0'`，明确区分 POL 冲突还是 POD 冲突并列出各单原值 | `R18` 仅做原始字符串全等比对（误杀 ① 合法同港），或仅校验 POL 遗漏 POD 与 L/C 港口（漏检 ③） | PRD §3.3 R18 |
| U-RULE-21 | R19 货描与品名一致性（UCP 600 Art. 14(e)：B/L 允许统称、矛盾告警） | P1 | 构造 3 组货描场景：① CI 与 PL 逐行 SKU 与品名一致（`MTR-24V: Brushless DC Motor 24V`、`MTR-48V: Brushless DC Motor 48V`），Draft B/L 使用统称 `ELECTRIC MOTORS`；② CI 含 `SKU-A / Steel Bolts`，PL 对应行误写 `SKU-B / Copper Nuts`；③ CI 货描为 `BRUSHLESS ELECTRIC MOTORS`，Draft B/L 写完全矛盾品名 `PLASTIC CHILDREN TOYS` | 调用规则引擎执行 `R19` 校验 | ① 严格遵循 UCP 600 Art. 14(e) 放行 B/L 统称，返回 `PASS`；②③ 均命中 `rule_id='R19'`、`severity='P1'`，② 指出 CI↔PL 行级 SKU/品名不符，③ 指出 B/L 货描与 CI 实质矛盾 | `R19` 强求 B/L 与 CI 逐行文字一致（误杀 ① 合法统称），或对 B/L 完全不做语义/关键词冲突检查（漏检 ③） | PRD §3.3 R19 |
| U-RULE-22 | R20 贸易术语跨单一致与运费条款（PREPAID / COLLECT）冲突拦截 | P0 | 构造 4 组术语与运费场景：① CI/B/L 均为 `FOB SHANGHAI` 且 B/L 标 `FREIGHT COLLECT`；② `case_03` 陷阱：CI `FOB SHANGHAI` vs B/L `CIF ROTTERDAM`；③ CI/B/L 均为 `FOB SHANGHAI` 但 B/L 标 `FREIGHT PREPAID`；④ CI/B/L 均为 `CIF ROTTERDAM` 但 B/L 标 `FREIGHT COLLECT` | 调用规则引擎执行 `R20` 校验 | ① 返回 `PASS`；②③④ 均命中 `rule_id='R20'`、`severity='P0'`，分别指出跨单 Incoterms 冲突、`FOB/EXW/FCA` 不应配 `FREIGHT PREPAID` 及 `CIF/CFR/CIP/DDP` 不应配 `FREIGHT COLLECT` | `R20` 仅比对术语字符串一致而未实现运费条款自洽矩阵（漏检 ③④），或忽略大小写/港口后缀差异误报 ① | PRD §3.3 R20; fixtures/golden/manifest.json |
| U-RULE-23 | R21 CI 与 PO / L/C 跨单币种严格一致校验 | P0 | 构造 2 组含 L/C 或 PO 的币种场景：① CI `USD`、L/C `USD`；② CI `USD`、L/C `EUR`（另测 CI `USD`、PO `CNY`） | 调用规则引擎执行 `R21` 校验 | ① 返回 `PASS`；② 两种跨单币种不符均命中 `rule_id='R21'`、`severity='P0'`，明确展示 CI 币种与 L/C/PO 币种 | `R21` 未实现或仅查 L/C 忽略 PO，导致币种不符未触发 `P0` finding | PRD §3.3 R21 |
| U-RULE-24 | R22 麦头（Shipping Marks）主体一致与发票号交叉引用核验 | P1 | 构造 3 组麦头与交叉编号场景：① CI/PL/B/L 麦头均为 `ACME / C/NO. 1-120`（或均归一为 `N/M`），且 PL/B/L 引用 `INV-2026-001` 与 CI 一致；② CI 麦头 `ACME-EU` 而 B/L 麦头误写 `ACME-US`；③ CI 发票号 `INV-2026-001` 而 PL 或 B/L 引用为 `INV-2026-009` | 调用规则引擎执行 `R22` 校验 | ① 返回 `PASS`；②③ 均命中 `rule_id='R22'`、`severity='P1'`，精确指出麦头差异或交叉引用发票号不符 | `R22` 仅核对麦头忽略 PL/B/L 发票号交叉引用（漏检 ③），或未忽略纯空白/换行差异导致 ① 误报 | PRD §3.3 R22 |

---

### 3.4 实体双层字符 Diff 与主数据基线规则（R23–R26）

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-RULE-25 | R23 Shipper 双层字符比对——35 字符提单折行与多余空格零红灯噪音 | P0 | CI Shipper 为 `"SHENZHEN PRECISION MOTOR MANUFACTURING CO., LTD.\nNO. 88 KEJI SOUTH ROAD, NANSHAN, SHENZHEN, CHINA"`；Draft B/L 因提单 35 字符定宽折行且含双空格为 `"SHENZHEN PRECISION MOTOR\nMANUFACTURING CO., LTD.\nNO. 88  KEJI SOUTH ROAD,\nNANSHAN, SHENZHEN, CHINA"`（实质词元 100% 相同） | 调用规则引擎执行 `R23` 双层字符比对 | 第一层剥离 35 字符折行与多空格后判定无实质词元差异；**严禁标为 `P0` 红灯**，仅产出 `severity='INFO'`（或无红灯提示），`detail_json` 标注 `diff_kind='LINE_WRAP_ONLY'` | 双层引擎未先执行第一层折行/空白归一化，直接做原始字符串比对导致产生大量 `P0 FAIL` 假阳性红灯 | PRD §3.3 R23 |
| U-RULE-26 | R23 / R24 双层字符 Diff 精准捕捉实质漂移（`Pvt Ltd` vs `Private Limited`、邮编与门牌号） | P0 | 构造 3 组实质词元漂移：① `case_03` Consignee 漂移：CI/L/C 为 `"APEX INDUSTRIAL IMPORTS PVT LTD, 42 HARBOUR ST, MUMBAI 400001"`，Draft B/L 为 `"APEX INDUSTRIAL IMPORTS PRIVATE LIMITED, 42 HARBOUR ST, MUMBAI 400001"`；② Consignee 门牌/邮编漂移：`42 HARBOUR ST, 400001` vs `43 HARBOUR ST, 400002`（或 `INC.` vs `LLC`）；③ Shipper 地址门牌号漂移：`NO. 88` vs `NO. 89` | 调用规则引擎执行 `R23` 与 `R24` 校验 | ①② 命中 `rule_id='R24'`、`severity='P0'`，③ 命中 `rule_id='R23'`、`severity='P0'`；三者的 `detail_json` 均包含非空字符/词元级 Diff 片段数组，精准高亮 `PVT LTD`↔`PRIVATE LIMITED`、`42/400001`↔`43/400002` 与 `88`↔`89` | 第二层实质词元比对错误引入了过度宽松的模糊相似度阈值（如 RapidFuzz ratio > 85% 即放行），导致 `Pvt Ltd`/`Private Limited` 或单个门牌/邮编数字漂移被误判 `PASS` | PRD §3.3 R23, R24; PRD §8.1; fixtures/golden/manifest.json |
| U-RULE-27 | R24 Consignee 绑定标准抬头主数据（`master_parties`）基线对照防双单同漂 | P1 | 工作区绑定标准 Consignee 主数据基线（`party_role='CONSIGNEE'`, `canonical_name='APEX INDUSTRIAL IMPORTS PVT LTD'`, `canonical_address='42 HARBOUR ST, MUMBAI 400001'`）；但本票 CI 与 Draft B/L **双双**把邮编误打为 `400009`（两单彼此一致但共同偏离主数据基线） | 传入绑定的 `MasterPartyBaseline` 调用规则引擎执行 `R24` 校验 | 尽管 CI 与 B/L 彼此相同，引擎仍同步对照主数据基线并产出 `rule_id='R24'` 告警（含 `baseline_source='MASTER_PARTY'` 与 `400001`↔`400009` 字符 Diff），防双单同错漏检 | `R24` 仅做票内单据两两比对，未将传入的 `master_parties` 纳入基线比对集合，导致双单同漂时返回 `PASS` | PRD §3.3 R24; PRD §3.1 FR-10; 技术方案 §8.1 |
| U-RULE-28 | R25 Notify Party 严格字符比对与 `SAME AS CONSIGNEE` 语义归一 | P0 | 构造 3 组 Notify Party 场景：① CI Notify Party 为 `"APEX IMPORTS PVT LTD, 42 HARBOUR ST"`（与 Consignee 一致），Draft B/L Notify Party 写 `"SAME AS CONSIGNEE"`（另测 `"Same as consignee."` 标点/大小写变体）；② CI 与 B/L Notify Party 地址与电话号码实质不符（`+91-22-1234` vs `+91-22-9999`）；③ B/L 写 `"SAME AS CONSIGNEE"` 但 CI Notify Party 为完全不同的第三方货代公司 | 调用规则引擎执行 `R25` 校验 | ① 语义归一展开为 Consignee 后与 CI 一致，返回 `PASS`；②③ 均命中 `rule_id='R25'`、`severity='P0'` 并输出字符级 Diff | `R25` 未实现 `SAME AS CONSIGNEE` 语义展开（误杀 ①），或遇到 `SAME AS CONSIGNEE` 直接无条件跳过不与 CI 比对（漏检 ③） | PRD §3.3 R25 |
| U-RULE-29 | R26 信用证号（L/C No.）跨单逐字符严格一致（防 `0/O`、`1/I` 错打） | P0 | L/C 模式全套单据引用 L/C 编号：① L/C 原文 `LC20260O1I88`，CI/PL/B/L 均逐字符一致；② L/C 为 `LC2026001188`，Draft B/L 错打为 `LC20260O1188`（数字 `0` 误打字母 `O`）；③ CI 错打为 `LC2026001I88`（数字 `1` 误打字母 `I`） | 调用规则引擎执行 `R26` 校验 | ① 返回 `PASS`；②③ 均命中 `rule_id='R26'`、`severity='P0'`，`detail_json` 字符级 Diff 精确标出第 8 位 `0`↔`O` 与第 10 位 `1`↔`I` 差异 | `R26` 使用模糊相似度匹配或 OCR 容错替换规则将 `0/O`、`1/I` 归同，导致 ②③ 漏检返回 `PASS` | PRD §3.3 R26 |

---

### 3.5 日期不等式与 UCP 600 实务规则（R27–R30）

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-RULE-30 | R27 发票日晚于装船日——UCP 600 P1 琥珀预警（严禁标 P0，支持人工豁免） | P1 | 构造 3 组 CI 发票日与 B/L 装船日：① `invoice_date='2026-12-08'`, `on_board_date='2026-12-10'`；② 边界相等 `invoice_date='2026-12-10'`, `on_board_date='2026-12-10'`；③ `case_03` 场景 `invoice_date='2026-12-12'`, `on_board_date='2026-12-10'`（发票日晚于装船日 2 天） | 调用规则引擎执行 `R27` 校验，并对 ③ 校验其可豁免元数据 | ①② 返回 `PASS`；③ 命中 `rule_id='R27'`，**严格标为 `severity='P1'`（绝非 `P0`）** 且标志 `waivable=True`，提示按 UCP 600 实务人工复核其不晚于交单日与效期 | `R27` 误按机械直觉标为 `severity='P0'` 不可豁免（违反 UCP 600 实务修正），或比较符号写反导致 ① 误报 | PRD §3.3 R27; fixtures/golden/manifest.json |
| U-RULE-31 | R28 装船日不晚于 L/C 最晚装运期（含多格式无时区纯日历日解析） | P0 | `trade_mode='LC'`，`lc.latest_shipment_date='15 DEC 2026'`（外贸英文日期格式）：① `on_board_date='2026-12-15'`（ISO 格式，边界刚好相等）；② `case_03` 迟装场景 `on_board_date='16/12/2026'`（`DD/MM/YYYY` 格式，晚 1 天） | 调用规则引擎执行 `R28` 校验 | 两种外贸格式均正确解析为无时区纯日历日 `YYYY-MM-DD`：① 返回 `PASS`；② 命中 `rule_id='R28'`、`severity='P0'`，明确标明迟装 1 天 | 日期解析器不支持 `15 DEC 2026` 或 `DD/MM/YYYY` 抛 `ValueError`，或 `R28` 不等式误写为 `<` 导致 ① 边界相等误报 `P0` | PRD §3.2; PRD §3.3 R28; fixtures/golden/manifest.json |
| U-RULE-32 | R29 装船日与交单期不超 L/C 效期（UCP 600 Art. 14(c) 默认 21 天双边界） | P0 | 注入固定基准日与 `trade_mode='LC'`：① `lc.expiry_date='2026-12-31'`, `on_board_date='2026-12-01'`, 默认 `presentation_days=21`，测 `presentation_date='2026-12-22'`（刚好第 21 天）与 `'2026-12-23'`（第 22 天，未超效期但超 21 天）；② `lc.expiry_date='2026-12-15'`, `on_board_date='2026-12-01'`, `presentation_date='2026-12-16'`（未超 21 天但超效期）；③ `on_board_date='2027-01-01' > lc.expiry_date='2026-12-31'`；④ L/C 显式指定 `presentation_days=15`，`presentation_date='2026-12-17'`（第 16 天） | 注入对应交单日/基准日调用规则引擎执行 `R29` 校验 | ① `'2026-12-22'` 返回 `PASS`、`'2026-12-23'` 返回 `P0 FAIL`；②③④ 均命中 `rule_id='R29'`、`severity='P0'`，精确区分超 L/C 效期还是超交单期限 | `R29` 仅检查 `on_board_date <= expiry_date` 而漏掉 `min(expiry_date, on_board_date + presentation_days)` 交单期不等式，或写死 `21` 天忽略 L/C 自定义交单天数导致 ④ 漏检 | PRD §3.3 R29 |
| U-RULE-33 | R30 提单签发日倒签预警与未来超 30 天 / 跨年错打年份拦截 | P1 | 注入固定参考日 `today=date(2026, 12, 14)`：① 正常 `bl.on_board_date='2026-12-10'`, `bl.issue_date='2026-12-10'`，CI 日期 `'2027-01-13'`（刚好未来 +30 天）；② 预借/倒签提单 `bl.issue_date='2026-12-09' < bl.on_board_date='2026-12-10'`；③ 未来超限日期 `ci.invoice_date='2027-01-14'`（未来 +31 天）；④ 跨年错打去年年份场景：`today=date(2026, 1, 5)`，PL/B/L 为 `2026-01-05` 但 CI 错打为 `2025-01-05` | 注入固定参考日调用规则引擎执行 `R30` 校验 | ① 返回 `PASS`；②③④ 均命中 `rule_id='R30'`、`severity='P1'`，分别输出预借提单、未来日期超 30 天与跨年年份异常提示 | `R30` 漏掉 30 天边界判断（误杀 +30 天或放过 +31 天）、未检测跨年错打去年年份（漏检 ④），或直接调用实时系统时钟导致测试随日期变化失败 | PRD §3.3 R30 |

---

### 3.6 引擎全局编排、折叠、缺单降级与健壮性边界

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-RULE-34 | 缺失前置单据统一标 `SKIPPED` 与 T/T 全绿基准（`case_01` 零误报） | P0 | 构造与 `fixtures/golden/case_01_clean_tt` 一致的 100% 洁净 T/T 单据集（含 CI + PL + Draft B/L，**未上传 L/C 与 PO**，`trade_mode='TT'`） | 调用规则引擎全量执行 `R01–R30` | ① 所有 30 条规则均产出确定结果且 `P0/P1` 失败总数为 `0`（总体态 `PASS`）；② 依赖 L/C 或 PO 的 5 条规则（`R08`、`R21`、`R26`、`R28`、`R29`）全部明确标为 `severity='SKIPPED'` 且附原因 `缺单据`（绝不误报 `FAIL`） | 引擎对缺失可选单据未执行前置门控，导致访问 `lc.max_amount`/`lc.expiry_date` 抛 `AttributeError`，或把缺失 L/C 误报为 `P0 FAIL` | PRD §3.3 前提声明; PRD §8.5; fixtures/golden/manifest.json |
| U-RULE-35 | 同规则命中 `>5` 条级联报错折叠标志（5 条展开 vs ≥6 条折叠） | P1 | 构造 2 组因表格列错位导致的批量异常 CI 明细：① 恰好 `5` 行触发 `R01` 行金额错误；② `6` 行（以及 `12` 行）触发 `R01` 行金额错误 | 调用规则引擎全量校验并检查输出分组结果 | ① 命中 5 条时保持 5 条独立展开（`collapsed=False`）；② 命中 6 条与 12 条时自动折叠为 1 条高亮组对象，设置 `collapsed=True`、`hit_count=6/12`、`hint_key='SUGGEST_CALIBRATE_COLUMN_MAPPING'`，同时在 `children` 中保留全部逐行明细与锚点不丢数 | 未实现级联折叠聚合器，或阈值误写成 `>= 5`（误折叠 5 条）/`> 10`（漏折叠 6 条），断言 `collapsed` 与 `hit_count` 失败 | PRD §3.3 级联报错折叠机制 |
| U-RULE-36 | 非法格式、空值与恶意载荷安全处理（`NaN`/`Infinity`/空明细/XSS 与 SQLi 字符串零崩溃） | P0 | 构造 3 组异常/恶意内存载荷：① 全部文档 `line_items=[]` 且抬头字段均为 `None`；② 数值字段注入非法字符串 `"NaN"`、`"Infinity"`、`"-Infinity"`、`"N/A"`、`"$1,250.50abc"`；③ Shipper/Consignee/货描字段注入 `"<script>alert(1)</script>"` 与 `"'; DROP TABLE rule_findings;--"` | 调用规则引擎全量执行 `R01–R30` | ① 优雅返回 `SKIPPED` 不触发 `ZeroDivisionError`/`AttributeError`；② 拦截非有限数与非法数值字符串并转为结构化校验失败/跳过，不抛出未捕获 `decimal.InvalidOperation`；③ 注入文本仅作为纯数据字符串参与双层 Diff 比对并原样转义/封存进 `detail_json`，无代码执行或异常崩溃 | 规则函数直接执行 `Decimal(raw)` 未过滤 `is_nan()`/`is_infinite()` 与异常格式导致进程崩溃，或空明细导致除零与空列表索引越界 | PRD §3.3; 技术方案 §1.2; 测试决策蓝图 §1 |
| U-RULE-37 | 非法交易模式、越界容差与非法纠偏状态 Fail-Closed 拦截 | P1 | 构造 4 组非法配置与状态迁移操作：① `trade_mode='OPEN_ACCOUNT'`（非 `TT`/`LC` 枚举）；② `lc_tolerance_pct=Decimal('-0.05')`（负数）或 `Decimal('0.80')`（超出外贸合理上限）；③ 尝试对 `R01`/`R14`/`R28` 等 `P0` 不可豁免规则执行 `WAIVE` 状态转换；④ 尝试以 `PARSER_FIX` 直接将外部单据（`doc_type='BL'` 或 `'LC'`）已确认原件错误静默洗绿而不走 `CONFIRMED_DEFECT` | 分别传入规则引擎配置校验器与单条 Finding 状态迁移校验器 | 4 组操作全部 Fail-Closed 抛出显式领域校验异常（`DomainValidationError` / `ValueError`），拒绝静默降级或非法转绿 | 引擎未校验枚举/容差边界（允许负容差缩窄上限或静默当作 `0`），或状态迁移函数未区分可豁免规则（如 `R27`）与不可豁免 `P0`/外部只读单据 | PRD §3.1 FR-08; 技术方案 §8.1, §8.2 |
| U-RULE-38 | 部分单据跳过（扫描件无文本层）与 `L2_OCR` 待复核标志透传 | P1 | 构造混合解析层级票据：CI（`parse_tier='L1'`）与 PL（`parse_tier='L1'`）正常解析且 CI 第 1 行含 `R01` 错算，而 Draft B/L 标记为 ① `parse_tier='SKIPPED'`（用户跳过无文本层扫描件）；② `parse_tier='L2'`（OCR 兜底，含 `source='L2_OCR'` 及 `confidence=0.82`）且总箱数与 PL 不符 | 调用规则引擎全量执行 `R01–R30` | ① CI/PL 规则（`R01–R13` 及 CI↔PL 跨单钩稽）照常运行并精准检出 `R01`，强依赖 B/L 的规则（如 `R27`/`R30`）优雅标为 `SKIPPED`；② 凡引用 `L2_OCR` 字段产出的 Finding 均透传 `requires_human_review=True` 与置信度元数据，且规则判定仍由 `Decimal` 确定性得出 | 引擎假设三单全为 `L1` 导致跳过 B/L 时整体中止（漏检 CI 错算），或未把 `L2_OCR` 字段来源标记透传到 Finding | PRD §3.1 FR-04; 技术方案 §6, §8.1 |
| U-RULE-39 | 35-SKU 多页大单据并发幂等性与全量 `SourceAnchor` 锚点保留 | P1 | 构造 20 份独立并发输入（含 `case_04` 规模 35-SKU 2 页 CI + 44 行 PL + B/L，及交错的 `TT`/`LC` 与 `0%/5%/10%` 容差配置，第 2 页第 22 行预设 `$0.10` 差值并绑定 `PdfNormRect(page=2, ...)` 与 `ExcelCellRef(sheet='PL', row=25, col='F')`） | 在多线程/进程池下并发执行 20 次规则校验，并对同份输入连续重复执行 2 次（模拟 `PARSER_FIX` 重跑） | ① 20 次并发任务互不串态、零共享全局缓存污染；② 重复执行产出逐字节一致的确定性 `rule_findings` 集合；③ 第 22 行 `R01` Finding 准确保留第 2 页 `PdfNormRect` 与对应 `ExcelCellRef` 锚点且 `35-SKU` 单次纯计算耗时 `< 200ms` | 规则引擎使用模块级可变全局字典/列表缓存容差或临时汇总状态导致并发串单，或在汇总规约时丢失多页行级 `SourceAnchor` | PRD §3.1 FR-05; PRD §6; 技术方案 §4.2; fixtures/golden/manifest.json |
| U-RULE-40 | 歧义外贸日期（`04/05/2026`）人工复核提示与多时区无关性 | P2 | 构造两类日期场景：① 无法唯一区分日月与月日的歧义日期字符串 `"04/05/2026"`（既可为 5 月 4 日也可为 4 月 5 日）；② 明确日期 `"2026-12-15"` 分别在模拟宿主机时区 `UTC-8`、`UTC+0` 与 `UTC+8` 环境下与 L/C 最晚装运日 `"2026-12-15"` 比对 | 调用单证日期解析器与 `R28` 日期比较函数 | ① 歧义日期不静默按美式/欧式硬猜，输出非阻塞 `ambiguous_date=True` 人工确认提示标记；② 三个时区下纯日历日比对结果 100% 一致均为 `PASS`，零跨日偏移 | 日期解析器使用 `datetime.strptime` 静默假设 `MM/DD/YYYY` 或先转本地带时区 `datetime` 再转 UTC 导致西八区/东八区相差 1 天引发误判 | PRD §3.2 |
| U-RULE-41 | 超长实体/货描文本（>1000 字符）双层 Diff 防 ReDoS 退化与双语 `title_key` 元数据完整性 | P2 | 构造含 `1500` 字符重复标点/折行的超长 Shipper/Consignee 与多段落货描（末尾 1 处邮编不同），并运行全量 30 条规则 | 调用双层字符 Diff 与全量规则引擎，校验输出结构与单次耗时 | ① 双层 Diff 在 `< 50ms` 内完成无正则回溯卡顿（防 ReDoS），精准定位末尾邮编差异；② 每条产出 Finding 均具备规范 `title_key`（如 `rule.R24.consignee_drift`）、`category` 与结构化多单并排值，满足前端 EN / `zh-CN` 双语渲染契约 | 折行/词元清洗正则存在灾难性回溯导致超长文本耗时激增，或部分规则遗漏 `title_key` / `category` 字段导致前端双语映射缺键 | PRD §3.2; 技术方案 §8.1 |

---

## 4. Mock 策略

> 只 mock 外部边界，不 mock 内部单元。原则：**测真实行为，不测 mock 行为。**

### 4.1 必须 Mock 的外部依赖
| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| 系统时钟（`reference_date` / `today`） | 通过依赖注入传入固定 `datetime.date`（如 `date(2026, 12, 14)`、`date(2026, 1, 5)`） | 消除宿主机实时时间变化导致的 flaky 测试，稳定验证 R29 交单期与 R30 未来 +30/+31 天及跨年错打边界 | `U-RULE-32`, `U-RULE-33`, `U-RULE-40` |
| 主数据存储读取（`master_parties` DB 查询） | 构造完整镜像 `master_parties` 全部字段（`id`, `workspace_id`, `party_role`, `canonical_name`, `canonical_address`, `source`）的内存 `MasterPartyBaseline` 模型作为参数传入 | 单元层不触碰 SQLite/PostgreSQL 数据库 I/O；真实库读写契约由集成层验证 | `U-RULE-27` |
| 上游文件 I/O 与外部 L2 视觉 API（`L2VisionAdapter`） | 构造完整镜像 `ExtractedPayload`（含 `doc_type`, `parse_tier`, `structured_json`, `anchors_json`, `confidence_json`）的内存领域对象传入规则引擎；真实 PDF/XLSX 端到端链路交由集成层直接跑 `fixtures/golden/` | 规则引擎为纯确定性领域计算单元，隔离外部视觉 API 凭据与文件 I/O，确保单测毫秒级离线可重复 | `U-RULE-01` ~ `U-RULE-41`（重点镜像 `L2_OCR` 见 `U-RULE-38`） |

### 4.2 禁止 Mock 的内部单元
| 单元 | 理由 |
| :--- | :--- |
| 30 条审单规则函数自身（`R01–R30`）与规则调度编排器 | 被测对象本身，Mock 它等于没测 |
| `Decimal` 算术运算与计量/重量单位换算器（`kg↔lbs`、`PCS/PIECES/EA/DOZ`） | 浮点精度防错与单位归一化是核心护城河，严禁替换或降级 |
| 双层字符 Diff 引擎（35 字符提单折行剥离器 + 实质词元比较器 + RapidFuzz 字符级 Diff） | 区分"零红灯噪音折行"与"`Pvt Ltd` 实质漂移"的核心算法，必须真实执行 |
| 外贸纯日历日解析器、港口归一化映射、`Incoterms 2020` / `ISO 4217` 校验表、级联折叠聚合器 | 均为纯内存确定性内部领域子模块，Mock 会掩盖边界解析与聚合缺陷 |

> Mock 数据必须完整镜像真实响应结构，不能只填当前用例需要的字段（否则静默通过=假绿灯）。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序实现，每条用例走红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 → **确认失败**（失败方式与"预期失败原因"一致）
> 2. 写最小实现 → 跑 → **确认通过**
> 3. **回退实现** → 跑 → **确认再次失败**（证明不是假绿灯）
> 4. 恢复实现 → 跑 → **确认通过**

**P0 实现顺序（27 条，先立防崩溃基座与 Decimal 底座，再按规则分组逐条勾绿）**：
`U-RULE-36 → U-RULE-34 → U-RULE-02 → U-RULE-01 → U-RULE-03 → U-RULE-04 → U-RULE-05 → U-RULE-06 → U-RULE-08 → U-RULE-09 → U-RULE-10 → U-RULE-11 → U-RULE-12 → U-RULE-13 → U-RULE-14 → U-RULE-16 → U-RULE-17 → U-RULE-18 → U-RULE-20 → U-RULE-22 → U-RULE-23 → U-RULE-25 → U-RULE-26 → U-RULE-28 → U-RULE-29 → U-RULE-31 → U-RULE-32`

**P1 实现顺序（12 条，补齐全部 P1 规则、UCP 600 特例、主数据基线与折叠/容错编排）**：
`U-RULE-07 → U-RULE-15 → U-RULE-19 → U-RULE-21 → U-RULE-24 → U-RULE-27 → U-RULE-30 → U-RULE-33 → U-RULE-35 → U-RULE-37 → U-RULE-38 → U-RULE-39`

**P2 实现顺序（2 条，完善歧义日期体验与超长文本 Diff 鲁棒性）**：
`U-RULE-40 → U-RULE-41`
