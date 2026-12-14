# TDD 测试设计文档：边界异常（横切层）

> 工程视角的测试设计，回答"怎么验证全栈边界条件、并发竞态、非法状态迁移与外部依赖降级行为正确"。**给 Coding Agent 消费**：它按优先级从 P0 起逐条翻译成可执行测试、逐条勾绿。
>
> **本文档只含交付内容。**

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 边界异常（L6 横切层） |
| 单元短码 | `EDGE`（用例编号 `B-EDGE-01` ~ `B-EDGE-20`） |
| 对应上游产物 | `output/PRD详细版.md`（§3.2, §3.3, §4.2, §5, §8.2）、`output/技术方案.md`（§1.2, §4.2, §5.1, §6, §7.5, §8.1–§8.2）、`output/测试决策蓝图.md`（§1–§3）、`output/pages/阶段1_审单工作流_新建审单与上传瞬检.md`（§7–§8, §11）、`output/pages/阶段1_审单工作流_双栏审单与红框溯源台.md`（§7–§8, §11）、`output/pages/阶段1_主数据资产_客户抬头与HS编码库.md`（§7–§8）、`output/pages/阶段1_账户与合规_配额计费与隐私设置.md`（§7–§8, §11）、`fixtures/golden/manifest.json` |
| 所属产品 / 模块 | TradeDocGuard / 全栈横切边界与异常韧性（文件门检 · 规则引擎 · 审单工作台 · 主数据 · 配额计费） |
| 覆盖范围（横切层填） | 跨 `/audits`、`/audits/new`、`/audits/[id]`、`/masters`、`/settings` 全部受保护页面与 `/api/v1/audits/*`、`/api/v1/masters/*`、`/api/v1/settings/*`、`/api/v1/billing/*` 接口，以及 `packages/doc_core` 解析门检与 `backend/trade_domain` 30 条确定性规则引擎 |
| 技术栈（可选） | Python 3.11 + FastAPI 0.168 + SQLAlchemy 2.1 + pytest 9.2 + httpx 0.29；Next.js 16.5 + React 19.3 + TypeScript 7.0 + Vitest 5.1 + Playwright 1.66 |
| 复杂度（内控判定结果，可省） | L |

---

## 2. 测试策略

### 2.1 测试优先级

> 从 PRD 验收标准重要度 + 《测试决策蓝图》交付门禁（全部 P0 + P1 必须 100% 转绿，P2 尽力）推导。

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| **P0** | 文件安全/损坏门禁零扣额、体积/数量/页数硬上限、`Decimal` 精确算术与 35 SKU 临界、双击防重扣、并发擦除冲突、外部 B/L 禁洗绿、401 保活不丢草稿、MoR/L2 未配 Key 优雅降级 | PRD §3.2, §3.3, §5, §8.2；技术方案 §4.2, §6, §8.2；测试决策蓝图 §1–§3 | 直接守住“不冤枉扣费、不错算漏检、不误洗绿外部提单、不崩溃丢稿、核心 L1 离线可用”的商业与工程底线 |
| **P1** | 缺省可选单据 `SKIPPED` 与未缓存公式 Excel 拦截、同规则 >5 条折叠校准、ZIP 炸弹数值边界与 PDF 页码切分边界、最后 1 票并发争抢与 10% 弹性缓冲边界、人工复核与 `GATE_FAILED` 状态机门禁、主数据删除后历史票次只读解耦 | PRD §3.3, §4.2, §5；各页面文档 §7.2 & §8.2 | 覆盖真实外贸脏单证高频异常、状态机绕过与跨模块数据生命周期边界，防止生产假阳性刷屏与脏状态 |
| **P2** | 多标签页并发重跑 `revision` 乐观锁防旧覆盖、上传中断局部重试与右栏 PDF 分片流超时局部降级 | 页面 `新建审单与上传瞬检` §7.2；页面 `双栏审单与红框溯源台` §7.2 & U-07 | 提升弱网与多窗口协作场景下的前端操作韧性与局部容错体验 |

### 2.2 不测什么

- **不测**：30 条确定性规则 `R01–R30` 的逐条常规正反向业务逻辑 —— 由 L1 单元层（`unit/`）与黄金样本集成层（`integration/`）负责，本层仅聚焦边界数值临界（如 35 SKU 第 22 行 `$0.10`、0/负数/极大 `Decimal`、缺单据 `SKIPPED`、同规则 >5 条折叠）。
- **不测**：跨租户水平越权（Workspace A/B）、RBAC 垂直越权（Member→Admin）、SQL 注入、XSS 注入、CSRF、密码爆破限流与 `WeasyPrint` SSRF/本地文件读取 —— 全部归属 L5 安全鉴权层（`crosscut/安全鉴权_TDD.md`），避免横切层职责重叠。
- **不测**：WCAG 2.2 AA 对比度、焦点环与 ARIA 标签完整度 —— 归属 L7 无障碍层（`crosscut/无障碍_TDD.md`）。
- **不测**：P95 响应耗时基准（3 文件 ≤2.5s / 35 SKU ≤5s）与内存泄漏压力曲线 —— 归属 L8 性能基线层（`crosscut/性能基线_TDD.md`）。
- **不测**：阶段 2/3 未纳入 MVP 的功能（邮件自动收单、多成员邀请审批、原产地证 CO / 检验证书扩展）—— 按 PRD §0 与《测试决策蓝图》仅锚定阶段 1（MVP）。

---

## 3. 测试用例清单

> 每条用例三件套齐全：**稳定 ID**（`B-EDGE-01` ~ `B-EDGE-20`）+ **预期失败原因**（红阶段可核验的具体失败表现）+ **来源**（精准追溯上游规范与黄金样本）。

### 3.1 [空值与缺省]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `B-EDGE-01` | 加密 PDF 瞬检拦截且不扣票次 | P0 | 已登录工作区剩余额度为 `2/2` 票；已创建待上传票次 `audit_id`；准备真实黄金样本 `fixtures/golden/case_05_corrupt_and_scanned/CI_encrypted.pdf`（含密码保护） | 通过 `POST /api/v1/audits/{id}/documents`（及 `/audits/new` 拖拽）上传 `CI_encrypted.pdf` | 瞬检门禁立即拦截并返回 `gate_status="BLOCKED"`、`gate_error_code="ENCRYPTED_PDF"`；前端卡片标红并展示「请移除密码后重新上传」及「本次拦截不扣除票次额度」；服务端不写入有效存储键、即时清理临时文件，且 `subscription_quotas.audits_used` 保持 `0` 不变 | 未在 `packages/doc_core` 解析前校验 `pypdf`/`pdfplumber` 加密标记，调用抛出未捕获 `PasswordRequiredError`/`PDFPasswordIncorrect` 导致接口返回 HTTP 500，或未阻止后续流程误扣 1 票并残留临时文件 | PRD §3.2, §5, §8.2；页面 `新建审单与上传瞬检` §7.2 & F-02；`fixtures/golden/manifest.json` (`case_05`) |
| `B-EDGE-02` | 截断损坏 PDF 与零字节空文件瞬检拦截且不扣票次 | P0 | 已登录工作区剩余额度为 `2/2` 票；准备真实黄金样本 `fixtures/golden/case_05_corrupt_and_scanned/PL_corrupt.pdf`（50 字节截断文件）、1 份 0 字节 `empty.pdf` 及 1 份合法 `CI_2026_001.pdf` | 依次上传 `PL_corrupt.pdf`、`empty.pdf` 与合法 `CI_2026_001.pdf` 至同一待审票次 | `PL_corrupt.pdf` 与 `empty.pdf` 均被瞬检拦截返回 `gate_status="BLOCKED"`、`gate_error_code="CORRUPT_PDF"`（HTTP 200/422 结构化门检结论而非 500），提示重新导出且不扣票次；同批次合法 `CI_2026_001.pdf` 仍正常通过并返回 `gate_status="PASSED_L1"`；`audits_used` 保持 `0` | 缺少文件长度 `> 0` 与 PDF EOF/xref 结构完整性预检，`pdfplumber.open()` 直接抛出 `PDFSyntaxError`/`EmptyFileError` 未被捕获返回 500，或单个坏文件异常中断整批上传流程 | PRD §5, §8.2；页面 `新建审单与上传瞬检` §7.2 & §8.2；`fixtures/golden/manifest.json` (`case_05`) |
| `B-EDGE-03` | 零文本层扫描 PDF 双分支处置（跳过先审电子单 vs 显式授权 L2 兜底） | P0 | 已登录付费工作区（含 L2 页额 `30` 页，已用 `0`）；上传合法 `CI_2026_001.pdf` + `PL_2026_001.xlsx` + 真实零文本层扫描样本 `fixtures/golden/case_05_corrupt_and_scanned/Draft_BL_scanned_no_text.pdf`（1 页、`text_chars=0`） | ① 上传后未处置直接尝试 `POST /run`；② 分支 A：调用 `PATCH /documents/{doc_id}` 设 `parse_tier="SKIPPED"` 后启动审单；③ 分支 B（新票）：勾选显式授权调用 `PATCH` 设 `l2_authorized=true`（`parse_tier="L2"`）后启动审单（L2 外部适配器返回模拟结构化字段） | 瞬检精准标记 `gate_status="SCANNED_PENDING"`、`gate_error_code="NO_TEXT_LAYER_REQUIRES_L2_OCR"`；① 未决前 `POST /run` 返回 422 且按钮禁用；② 分支 A 仅审 CI+PL，`l2_pages_used` 保持 `0`，依赖 B/L 的跨单规则（如 R14/R15 B/L 侧）标 `SKIPPED` 不误报红灯；③ 分支 B 启动后 `l2_pages_used` 精确 `+1`，L2 抽取字段全部携带 `source="L2_OCR"` 与琥珀「需人工复核」标识，且 30 条规则算术仍由 Python `Decimal` 引擎完成 | 文本层字符密度探测缺失导致将扫描件误作 L1 空文本送入规则引擎引发全套误报 `FAIL`；或未拦截未决态 `SCANNED_PENDING` 允许静默触发 L2 偷扣页额；或分支 A 错误扣减 `l2_pages_used` | PRD §3.1 FR-04/05, §8.2；技术方案 §6, §8.2；页面 `新建审单与上传瞬检` §5.1 & F-05；`fixtures/golden/manifest.json` (`case_05`) |
| `B-EDGE-04` | 缺省可选单据 `SKIPPED` 降级、缺省参考号回填与未缓存公式 Excel 拦截 | P1 | 已登录工作区；场景 A：T/T 模式仅上传 CI + PL + 不含净重列的 Draft B/L，且 `reference_no` 留空（并验证提取不到单号与买家名时的回退）；场景 B：构造含公式 `=B2*C2` 但未写入 cached value（`openpyxl(..., data_only=True)` 读出 `None`）的 `PL_uncached_formula.xlsx` | 场景 A 提交审单并查询 `/audits/{id}` 与 `/audits` 列表；场景 B 上传 `PL_uncached_formula.xlsx` | 场景 A：`R08/R21/R26/R28/R29` 及 `R16`（B/L 缺净重侧）均输出 `severity="SKIPPED"` 而非 `FAIL`；`reference_no` 自动回填 CI/B/L 编号（均缺失时列表降级显示系统 `audit_id`，缺失买家显 `—`）；场景 B：`doc_core` 瞬检识别未缓存公式并返回 `gate_status="BLOCKED"`、`gate_error_code="UNCACHED_FORMULA"`，提示用 Excel 打开保存一次重传，严禁按 `0` 静默计算且不扣票次 | 规则前置条件判断缺失导致无 L/C 或 B/L 缺净重时抛出 `NoneType` 异常或误报 `P0 FAIL`；Excel 解析器仅以 `data_only=True` 读取并将 `None` 静默转为 `Decimal('0')`，导致错误触发 R11 或放过算术错误 | PRD §3.1 FR-05, §3.3 (R08/R16/R21/R26/R28/R29)；技术方案 §4.2；页面 `新建审单与上传瞬检` §8.2；页面 `审单任务列表` §7.2 |

### 3.2 [边界值与大文件]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `B-EDGE-05` | 单文件体积临界：20.0MB 放行 vs 20.1MB 拦截（零扣额） | P0 | 已登录工作区有可用票次；构造两份结构合法的 PDF：文件 A 精确为 `20,971,520` 字节（`20.0MB`），文件 B 为 `21,076,378` 字节（`20.1MB`）及 `20,971,521` 字节（`20MB + 1B`） | 分别通过 `POST /api/v1/audits/{id}/documents` 与前端拖拽上传文件 A 和文件 B | 文件 A（精确 `20.0MB`）通过体积校验并进入 L1 瞬检返回 `PASSED_L1`；文件 B（`20.1MB` 及 `20MB + 1B`）在流式读盘超限时立即被前后端拒绝，返回 HTTP `413` 或 `422`（`gate_error_code="FILE_TOO_LARGE"`），提示「单文件超过 20MB 上限，本次拦截不扣除票次额度」，临时分片已清理且 `audits_used` 未增加 | 边界条件误写为 `< 20MB` 导致精确 `20.0MB` 被误杀，或后端未实施流式字节计数上限校验导致将超大文件完整读入内存后再报错（甚至直接放行超限文件） | PRD §3.2, §5；技术方案 §7.1；页面 `新建审单与上传瞬检` §8.2 & F-02 |
| `B-EDGE-06` | 单票文件数与总页数临界：4 文件/30 页放行 vs 5 文件/31 页拦截（含一文件多单切分） | P0 | 已登录工作区有可用票次；准备：① 恰好 4 份有效单据且合计 30 页的组合（含 1 份 35 页合订 PDF 通过 `page_range="1-20"` 剔除 15 页无关条款后总有效页 = 30）；② 5 份物理文件组合；③ 3 份物理文件但将双 Sheet Excel 与多页 PDF 拆分为 5 份逻辑单据；④ 4 份单据合计有效 31 页组合 | 依次在 `/audits/new` 与 `POST /api/v1/audits/{id}/documents`、`PATCH /documents/{doc_id}`、`POST /run` 执行上传、切分与提交 | ① 4 逻辑单据 / 30 有效页顺利放行启动预检并精确扣 1 票；② 第 5 份物理文件与 ③ 拆分出第 5 份逻辑单据均被前后端拦截返回 `422`（`MAX_DOCUMENTS_EXCEEDED`）；④ 有效总页数 = 31 页时禁用提交且后端 `POST /run` 返回 `422`（`MAX_PAGES_EXCEEDED`），引导通过 `page_range` 剔除附页，均不扣票次 | 校验仅统计物理文件数未统计“一文件多单”拆分后的逻辑单据数，允许拆出 5 份逻辑单据绕过上限；或总页数校验按原始 `page_count` 未按 `page_range` 有效页数计算（误杀剔除附页后的 30 页组合），或放行 31 页 | PRD §3.2, §5；页面 `新建审单与上传瞬检` §7.2, §8.2, §8.3 & F-04 |
| `B-EDGE-07` | 35 SKU 跨页表第 22 行 `$0.10` 舍入临界与 R01/R02/R04 容差两侧校验 | P0 | 准备真实黄金样本 `fixtures/golden/case_04_multipage_complex/`（`CI_2026_004_MultiPage.pdf` 2 页 35 SKU、`PL_2026_004_MultiPage.xlsx` 44 行、`Draft_BL_2026_004.pdf`）；另构造容差临界合成单据：R01 行差 `$0.02` vs `$0.03`、R02 总额差 `$0.05` vs `$0.06`、R04 毛重加总差 `0.10 kg` vs `0.11 kg` | ① 将真实 `case_04` 三文件走完上传瞬检与 `POST /run` 全链路；② 分别运行容差临界两侧数据集 | ① `doc_core` 完整跨页续表抽取全部 35 行 SKU 并保留第 2 页归一化 `PdfNormRect` 锚点；`R01` 精准命中第 2 页第 22 行 `+$0.10` 算术误差（`P0 FAIL`），其余 34 行零误报，`/audits/[id]` 点击该项右栏准确切至第 2 页红框定位；② 容差两侧精确生效：`0.02 / 0.05 / 0.10` 全为 `PASS`，`0.03 / 0.06 / 0.11` 全为 `P0 FAIL`（无 IEEE-754 浮点误差导致的临界漂移） | `pdfplumber` 跨页续表未拼接第 2 页无重复表头行导致漏检第 22 行；或容差比较使用 `float` 造成 `abs(sum - total) <= 0.10` 在 `0.10` 临界因 `0.10000000000000009` 误判失败；或 `PdfNormRect` 丢失第 2 页 `page=2` 映射 | PRD §3.3 (R01/R02/R04/R05)；技术方案 §1.2, §4.2；页面 `双栏审单与红框溯源台` F-04；`fixtures/golden/manifest.json` (`case_04`) |
| `B-EDGE-08` | 单行 0 值、负数、极大金额（`999,999,999.99`）`Decimal` 精度与多币种混用 | P0 | 构造三组边界单证数据：① 异常值组：非赠品行含 `qty=0`、`unit_price=-12.50`、`cartons=0`、`gw=0`、`nw=-1.00`、`cbm=-0.05`；② 极大值高精度组：单行 `qty=1000000`、`unit_price=999.99999999`、行总价 `999,999,999.99`（多行合计超 50 亿）且末位差 `0.03` vs `0.02`；③ 同份 CI 内混用 `USD` 与 `EUR` | 通过规则引擎与 `POST /run` 执行全量 30 条确定性校验 | ① `R11`（及 `R09`）精准逐行标红 `P0 FAIL`，指出具体 0 值/负数坐标与字段，不触发 `ZeroDivisionError` 或静默跳过；② 极大金额与长小数全程以 Python `Decimal` 运算无精度截断（`999,999,999.99` 差 `0.02` 为 `PASS`、差 `0.03` 为 `P0 FAIL`），JSON 序列化保留精确字符串/十进制位不转科学计数法；③ `R12` 精准拦截单内多币种混用报 `P0 FAIL` | 后端解析或 Pydantic Schema 将数值字段声明为 `float` 导致大额 `999,999,999.99` 运算出现二进制浮点舍入失真或科学计数法；`R11` 未覆盖 `0` 值与负数分支，或在单价/数量为 0 时出现除零/空值崩溃 | PRD §3.3 (R01/R02/R09/R11/R12)；技术方案 §1.2, §4.2；测试决策蓝图 §1 |
| `B-EDGE-09` | 同规则命中 >5 条雪崩折叠校准边界（5 条平铺 vs 6 条折叠与免费重跑） | P1 | 已登录工作区；构造两套箱单 Excel：① 场景 A 精确命中 `R09`（净重>毛重）5 行；② 场景 B 将箱单毛重列与净重列对调，导致 `R09` 连续命中 6 行（及 12 行） | 分别进入 `/audits/[id]` 查看左栏渲染；对场景 B 点击聚合卡「校准列映射」，在弹窗交换毛重/净重列并点击「保存并免费重跑 30 条规则」 | 场景 A（`count == 5`）：左栏逐条平铺显示 5 张标准 `R09` 卡片，不触发折叠；场景 B（`count == 6` / `12`）：左栏自动折叠为 1 张高亮聚合卡「检测到批量同类异常，建议先校准列映射」，提供「校准列映射」与「展开全部明细」双按钮；保存列映射重跑后 `R09` 全部转绿清零，且工作区 `subscription_quotas.audits_used` 增量严格为 `0` | 折叠阈值条件误写为 `>= 5` 导致 5 条被错误折叠，或未实现聚合组件导致 12 条报错直接刷屏；列映射校准重跑接口误走新建计费路径导致重复扣减 1 票 | PRD §3.2, §3.3（级联报错折叠机制）；页面 `双栏审单与红框溯源台` §5.1, §7.2 & F-06 |
| `B-EDGE-10` | ZIP 压缩炸弹数值边界（50.0MB/200 条目 vs 50.1MB/201 条目）与 PDF 页码切分越界/重叠 | P1 | 已登录工作区；准备：① 合法 `.xlsx`（ZIP Central Directory 展开总和 = `50.0MB` 且条目 = `200`）；② 超体积 `.xlsx` 压缩炸弹（压缩后仅 80KB，展开声明 `50.1MB`）；③ 超条目 `.xlsx`（内部条目 = `201`）；④ 10 页合订 PDF，尝试提交 `page_range="5-2"`、`1-11`、`abc` 以及两逻辑单据重叠区间 `1-4` + `4-8` | 分别上传 ①②③ 至 `POST /api/v1/audits/{id}/documents`；对 ④ 执行前端失焦校验与 `PATCH /documents/{doc_id}` 提交 | ① 边界内放行进入 L1；②③ 在调用 `openpyxl` 解压前由 `zipfile.infolist()` 头部校验拦截返回 `422`（`ZIP_BOMB_DETECTED`），零磁盘解压展开、零扣票次；④ 所有非法/越界/重叠页码在失焦及服务端均被拦截返回 `422`（`INVALID_PAGE_RANGE`），阻止提交审单 | 直接将上传流交给 `openpyxl.load_workbook()` 而未在解压前检查 `zipfile` 的 `file_size` 累加和与 `len(infolist())`，导致触发内存/磁盘耗尽；页码解析正则未校 `start <= end <= total_pages` 或未检区间重叠 | PRD §5；技术方案 §1.2, §4.2；页面 `新建审单与上传瞬检` §7.2 & §8.2 |

### 3.3 [并发与幂等]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `B-EDGE-11` | 双击与并发重复提交「开始 30 项预检」幂等防重扣 2 票 | P0 | 已登录工作区剩余可用票次 = `2` 票；已上传通过瞬检的 `case_01` 三份单证，就绪待审 | ① 前端 50ms 内连续双击「开始 30 项预检」按钮；② 并发层使用 `asyncio.gather` 同时向 `POST /api/v1/audits/{id}/run` 发送 2 个携带相同幂等键（或同一 `audit_id`）的请求 | 前端首次点击后按钮立即进入禁用态（`预检执行中…`）；后端事务级状态锁 + 幂等键校验保证仅执行 1 次解析与规则计算，`subscription_quotas.audits_used` 精确 `+1`（绝不扣 2 票），仅生成 1 套 `rule_findings`，后到达请求返回同一票次结果或幂等 200/409 状态且无数据库锁死 500 | 前端按钮未在 `onClick` 同步置 `disabled`；后端 `POST /run` 采用“先查状态再扣额”非原子读写，两个并发请求同时通过 `status == UPLOADING` 检查导致重复扣减 2 票并写入重复 `rule_findings` | PRD §3.2；页面 `新建审单与上传瞬检` §7.2, §8.3 & S-05；测试决策蓝图 §1 |
| `B-EDGE-12` | 并发擦除与编辑/导出竞态冲突（已擦除票次拒绝再纠偏、重跑、导出或拉流） | P0 | 已登录工作区中存在已完成审单票次 `audit_id`（含红灯与 CI/PL 原件）；用户 A 打开 `/audits/[id]` 正在编辑纠偏表单，同时用户 B（或并发请求）触发擦除 | ① 用户 B 调用 `POST /api/v1/audits/{id}/wipe` 完成擦除后，用户 A 提交 `POST /findings/{fid}/resolve`、`POST /export/draft-pdf` 并请求 `GET /documents/{doc_id}/stream`；② 两个并发请求同时调用 `POST /api/v1/audits/{id}/wipe`（及管理员全量擦除恰遇 `PARSING` 票次） | ① 票次一旦转入 `WIPED`（磁盘文件物理删、明文清空、写 `WipeReceiptLog`），用户 A 的纠偏、导出、PDF 拉流请求 100% 被后端拒绝返回 HTTP `409 Conflict` 或 `410 Gone`（`AUDIT_WIPED`），绝不写回明文或生成残缺 PDF，前端温和提示并切换至「已安全擦除存证态」；② 并发双删互斥幂等：磁盘已删不抛 `FileNotFoundError` 500，且仅产生 1 条 `WipeReceiptLog`；遇到 `PARSING` 中票次安全跳过或等待后回报，不产生半擦除脏态 | 纠偏/导出/流端点未校验 `audit_run.wiped_at is not None` 或 `status == WIPED`，导致在明文已清空后执行重跑报 500 或输出空白草稿 PDF；并发 `wipe` 缺少行锁/幂等检查导致第二次 `os.remove()` 抛 `FileNotFoundError` 500 或写入重复存证日志 | PRD §4.2, §5；技术方案 §8.1–§8.2；页面 `审单任务列表` §7.2；页面 `双栏审单与红框溯源台` §7.2 & S-04；页面 `配额计费与隐私设置` §7.2 |
| `B-EDGE-13` | 最后 1 票配额并发争抢原子扣减与 80%/100%/110% 弹性缓冲边界 | P1 | ① 场景 A：免费试用工作区已用 `1/2` 票（仅剩最后 1 票，无弹性缓冲）；② 场景 B：付费 `Exporter` 工作区（上限 40 票，10% 弹性缓冲上限 = `44` 票），分别置为 `31/40`→`32/40`（80%）、`40/40`（100%）、`43/40`（剩最后 1 票缓冲） | ① 对场景 A 与场景 B(`43/40`) 各自并发发起 2 个不同新票次的 `POST /api/v1/audits/{id}/run`；② 到达 `2/2`（免费）或 `44/40`（付费缓冲满）后，再次新建票次并同时对已有未擦除旧票次执行 `PARSER_FIX` 重跑 | ① 并发争抢中数据库原子条件更新保证恰好 1 个成功、另 1 个返回 HTTP `402/409`（`QUOTA_EXHAUSTED`），`audits_used` 绝不超过 `2`（免费）或 `44`（付费），失败侧前端保留已传文件与配置；② 付费 `32/40` 触发 80% 预警、`40/40`–`43/40` 允许进入弹性缓冲；免费 `2/2` 严格无弹性缓冲禁止第 3 票；额度耗尽后**禁止新建票次但允许对已有未擦除票次免费纠偏重跑** | 配额检查在 Python 内存中执行 `if used < limit:` 再另行 `UPDATE`，高并发下发生 TOCTOU 竞态超扣；或错误给免费体验层叠加 10% 弹性缓冲；或额度耗尽拦截器误拦截已有票次的免费 `resolve` 重跑 | PRD §3.1 FR-12, §3.2；页面 `新建审单与上传瞬检` §7.2, §8.3 & S-05；页面 `配额计费与隐私设置` §7.2, §8.3 & F-01 |
| `B-EDGE-14` | 多标签页并发解析纠偏重跑（`revision` 乐观锁防旧响应覆盖与零扣额） | P2 | 已登录用户在两个浏览器标签页（Tab A / Tab B）同时打开同一票次 `/audits/[id]`（当前 `revision = 1`） | Tab A 先提交 `PARSER_FIX`（带 `revision=1`）成功并使票次推进至 `revision=2`（规则转绿）；随后 Tab B 使用过期 `revision=1` 提交另一项 `PARSER_FIX`（或模拟前端慢响应乱序返回） | 后端基于 `audit_runs.revision` 乐观锁校验拒绝 Tab B 过期写入，返回 HTTP `409 Conflict`（`STALE_REVISION`，附带最新 `revision`）；前端丢弃过期版本的响应并提示「该票次已有更新，请刷新获取最新结果」，防止旧红灯覆盖新绿灯；且合法重跑全程 `audits_used` 增量 = `0` | 纠偏接口未校验请求体 `revision` 与数据库当前 `revision` 一致性，导致后提交的旧表单静默覆盖较新解析修正；前端未对比响应版本号导致乱序响应回写旧状态 | 页面 `双栏审单与红框溯源台` §7.2（并发重跑与请求竞态）, §8.1 (`revision`), §8.3 |

### 3.4 [非法状态迁移]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `B-EDGE-15` | 外部 B/L 非法尝试 `PARSER_FIX` 洗绿与 P0 非法 `WAIVE` 拦截 | P0 | 已登录工作区存在加载 `case_02` 的票次 `audit_id`，其中 `R14`（跨单箱数 120 vs 122）异常归属外部只读单据 `DRAFT_BL`（另验证 `LC`/`PO` 外部单） | 绕过前端 UI 限制，直接调用 `POST /api/v1/audits/{id}/findings/{finding_id}/resolve` 依次发送：① `{"mode": "PARSER_FIX", "target_doc_id": "<draft_bl_id>", "corrected_value": "120"}` 企图改外部 B/L 值重跑洗绿为 `PASS`；② `{"mode": "DOCUMENT_DEFECT", "target_doc_id": "<draft_bl_id>", "apply_to_draft_pdf": true}`；③ 对 `P0` 规则提交 `{"mode": "WAIVE", "waive_reason": "ignore"}` | 后端业务状态机对 ①②③ 全部强制拦截返回 HTTP `422 Unprocessable Entity`（对应 `EXTERNAL_DOC_PARSER_FIX_FORBIDDEN` / `EXTERNAL_DOC_READONLY` / `P0_WAIVE_FORBIDDEN`）；数据库中 `rule_findings.status` 不得变为 `RESOLVED_PARSER` 或 `PASS`，外部 B/L 仅允许走 `mode="DOCUMENT_DEFECT"` 且只读写入《勘误清单》 | 仅在前端 UI 禁用外部单据改绿控件，后端 `/findings/{finding_id}/resolve` 未校验 `target_doc.doc_type in {"DRAFT_BL", "LC", "PO"}` 禁止 `PARSER_FIX` 洗绿或未校 `finding.severity != "P0"` 禁止 `WAIVE`，导致直接 API 调用把外部提单真错洗成绿灯 | PRD §2.3 US-05, §3.1 FR-08；技术方案 §8.2 (`resolve`)；页面 `双栏审单与红框溯源台` §7.2, §8.2 & S-05 |
| `B-EDGE-16` | 未签人工复核导出草稿 PDF 与 `GATE_FAILED`/空文件票次非法强跑拦截 | P1 | 已登录工作区存在两票：① 票次 A 已审完毕含 CI/PL 内部修正，但未勾选人工复核（另构造仅含外部 B/L 无 CI/PL 的票次 A2）；② 票次 B 处于 `GATE_FAILED`（含未移除加密/损坏拦截文件）或 `UPLOADING` 零有效单据态 | ① 绕过前端直接调用 `POST /api/v1/audits/{A}/export/draft-pdf` 传 `human_verified=false` 或缺省该字段（以及对无 CI/PL 的 A2 请求导出）；② 直接调用 `POST /api/v1/audits/{B}/run` | ① 后端均返回 HTTP `422`（`HUMAN_VERIFICATION_REQUIRED` / `NO_INTERNAL_DOC_FOR_DRAFT`），不调用 PDF 渲染器、不写入 `human_verified_at`；② 票次 B 拒绝非法迁移至 `PARSING`，返回 HTTP `422`（`INVALID_STATE_TRANSITION` / `BLOCKED_DOCUMENTS_PRESENT`），票次状态不变且 `audits_used` 增量 = `0` | 导出接口仅靠前端复选框禁按钮，服务端 Pydantic 模型未强制 `human_verified: Literal[True]` 导致跳过合规留痕直接出 PDF；`POST /run` 未阻断含 `BLOCKED` 文件或 0 有效文件的状态迁移导致运行空审单并扣减 1 票 | PRD §3.1 FR-09, §4.2, §7.1；技术方案 §8.2 (`export/draft-pdf`)；页面 `新建审单与上传瞬检` §8.2；页面 `双栏审单与红框溯源台` §8.3 & S-06 |
| `B-EDGE-17` | 主数据被删除后旧历史票次正常只读展示与擦除原件不误删主数据 | P1 | 已登录工作区在 `/masters` 存在标准收货人抬头 M1 与 HS 编码 H1；① 票次 A 绑定 M1 完成审单并生成 `R24` 基线比对快照；② 票次 B 审单后一键沉淀新抬头 M2 与 H2 至 `/masters` | ① 在 `/masters` 二次确认删除 M1 与 H1 后，重新加载 `GET /api/v1/audits/{A}` 及前端 `/audits/{A}` 页面；② 对票次 B 执行 `POST /api/v1/audits/{B}/wipe`（及 Admin 全量擦除）后查询 `/masters` 列表并点击 M2 的已擦除来源票号 | ① 删除 M1/H1 后，旧票次 A 返回 HTTP `200` 正常只读展示历史 `R24` 结论、快照基线值与字符 Diff（不因外键 `JOIN` 丢失或 `CASCADE DELETE` 导致 500/白屏/历史数据被删），仅温和标记「原绑定主数据已移除」；② 擦除票次 B 原件后，`/masters` 中的 M2 与 H2 完好保留零误删，点击关联票号安全跳转至票次 B 的已擦除存证态（或归档提示） | ORM 在 `audit_runs` 与 `master_parties` 间错误配置了强制外键 `ON DELETE CASCADE` 或非空内连接导致删主数据后历史票次崩溃/丢失；或全量擦除逻辑错误清除了 `master_parties`/`master_hs_codes` 表 | 页面 `客户抬头与HS编码库` §6.2 流程 4, §7.2（主数据变更与历史审单隔离）, §8.3；页面 `配额计费与隐私设置` §9.2 & F-07 |

### 3.5 [外部依赖降级与网络异常]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `B-EDGE-18` | 401 会话过期页内重登弹窗保活不丢未保存草稿并自动重放请求 | P0 | 已登录用户在 `/audits/[id]` 展开某红灯双轨纠偏面板并已录入未提交草稿（同步写入按 `workspace_id + audit_id` 隔离的 `sessionStorage`；同时覆盖 `/audits/new` 已传文件配置态与 `/settings` 预约填表态）；后端使当前会话 Cookie 失效 | 用户点击「保存并免费重跑」触发后端返回 `401 Unauthorized` → 在弹出的重登窗先输错 1 次密码 → 再输入正确密码点击「重新登录并继续」 | ① 捕获 401 时严禁硬跳转 `/login`，页面路由、底层输入框草稿与滚动位置 100% 保留，上层弹出不可点遮罩误关的「页内重登保活弹窗」（邮箱只读预填）；② 密码错误仅在弹窗内提示重试且不清空草稿；③ 正确重登刷新 HttpOnly Cookie 后弹窗关闭，自动重放被 401 中断的原保存请求并成功落库（退出切换其他账号时自动清理旧账号草稿防串号） | 前端全局 fetch/axios 拦截器遇到 401 直接执行 `window.location.href = '/login'` 冲毁未保存表单草稿；或重登成功后未重放挂起的原请求导致用户修改静默丢失 | PRD §3.1 FR-02, §5, §8.2；页面 `新建审单与上传瞬检` §7.2 & U-05；页面 `双栏审单与红框溯源台` §6.2 流程 6, §7.2 & U-04；页面 `配额计费与隐私设置` §7.2 & U-05 |
| `B-EDGE-19` | MoR 收款与 L2 视觉 API 未配置密钥或上游超时优雅降级 | P0 | ① 环境未配置 MoR 收款密钥（`MOR_API_KEY=""`），或已配置但外部 MoR 结账接口返回 503/超时；海外 USD 区 Admin 访问 `/settings`；② 环境未配置 L2 视觉 API Key（`L2_VISION_API_KEY=""`），或已配置但 L2 视觉上游请求超时；用户上传含扫描件票次 | ① Admin 在 `/settings` 查看套餐并点击「预约升级开通 / 立即升级」提交预约表单；② 用户在 `/audits/new` 处理 `Draft_BL_scanned_no_text.pdf`，并模拟 L2 上游超时提交 | ① 后端能力探测接口返回 HTTP `200` 及 `checkout_mode="reservation"`，响应与前端 UI 严禁暴露密钥名、内部异常堆栈或 500 报错；Admin 平滑打开升级预约表单并成功提交返回预约单号，核心 L1 审单 100% 离线可用；② 未配 L2 Key 时前端禁用 L2 授权勾选并提示「当前环境未启用 L2 视觉兜底，可跳过扫描件先审电子单」；L2 上游超时返回 `L2_PROVIDER_TIMEOUT` 可自救提示，**不扣减票次与 L2 页额**，允许原地改为跳过扫描件重试 | 后端启动或请求时对缺失环境变量直接 `os.environ["MOR_API_KEY"]` 抛 `KeyError` 导致 500 崩溃；或将第三方供应商原始异常报文透传至前端；或 L2 调用超时前已预扣配额且未在异常处理块回滚 | PRD §5（外部依赖降级）；技术方案 §6, §7.5；页面 `新建审单与上传瞬检` §7.2；页面 `配额计费与隐私设置` §6.2 流程 A, §7.2, F-05 & S-03 |
| `B-EDGE-20` | 上传中途断网与右栏 PDF 分片流局部闪断非阻塞恢复 | P2 | ① 已登录用户在 `/audits/new` 拖入 3 份文件并配置切分；② 已登录用户在 `/audits/[id]` 核销含 PDF 与 Excel 的票次 | ① 模拟第 3 份文件上传中断网，以及点击「开始 30 项预检」时触发网络超时，随后恢复网络点击重试；② 在 `/audits/[id]` 模拟 `GET /api/v1/audits/{id}/documents/{doc_id}/stream` 返回 504/网络闪断，期间在左栏执行 `J/K` 切错、`Space` 标已核销并复制《勘误清单》，最后恢复网络点击右栏「重试加载」 | ① 上传中断仅对应文件卡标「上传中断（不扣票次）」并支持单卡重传；启动审单超时后保留全部已传合规文件与切分配置、明确声明未扣票次且重试成功；② 右栏 PDF 闪断仅在右栏局部呈现「原文加载失败 + 重试加载」占位，**左栏不符点阅读、键盘流核销与三态勘误单复制完全不受阻塞**；网络恢复后点击重试右栏 PDF 与红框正常恢复 | 上传失败触发全局错误边界清空整页表单；启动超时未处理导致按钮永久卡死在加载态或重复扣额；右栏 `pdf.js` 流加载异常向上抛出导致 `/audits/[id]` 整页 ErrorBoundary 白屏，阻塞左栏核心核销流程 | 页面 `新建审单与上传瞬检` §7.2 & U-05；页面 `双栏审单与红框溯源台` §7.1（局部预览异常态）& U-07 |

---

## 4. Mock 策略

> 只 mock 外部边界，不 mock 内部单元。原则：**测真实行为，不测 mock 行为。** 全部黄金脏样本必须吃 `fixtures/golden/` 下真实文件跑通真解析与真校验。

### 4.1 必须 Mock 的外部依赖

| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| L2 视觉模型外部 API（`L2VisionAdapter` 外部 HTTP 端点） | 通过依赖注入/HTTP Mock（`respx` / `httpx.MockTransport`）返回：① 未配置 Key 状态（空环境变量）；② 完整镜像真实结构的 OCR JSON（含 `source="L2_OCR"`、`confidence`、字段值与 `PdfNormRect` 锚点）；③ 连接超时 / HTTP 503 | 外部视觉模型依赖公网与付费 Key，且需确定性复现超时降级与人工复核标记 | `B-EDGE-03`, `B-EDGE-19` |
| MoR 收款网关外部 API（Paddle / Lemon Squeezy 结账创建接口） | 通过环境变量清空与 `BillingProvider` 外部 HTTP Mock 分别模拟未配置密钥（探测返回 `checkout_mode="reservation"`）与外部通道 503/超时 | 测试环境严禁调用真实海外收款网关扣款或泄露生产密钥 | `B-EDGE-19` |
| 浏览器网络故障与 401 响应注入（Playwright `page.route`） | 在 E2E 层定点拦截并中止单文件上传请求、将 `GET /documents/{doc_id}/stream` 置为 504 闪断，或在提交纠偏前吊销会话 Cookie 触发真实后端 401 | 精准复现断网、局部流超时与中途会话过期，且重登校验仍走真实认证接口 | `B-EDGE-18`, `B-EDGE-20` |

### 4.2 禁止 Mock 的内部单元

| 单元 | 理由 |
| :--- | :--- |
| `packages/doc_core` 文件安全门禁与 L1 解析器（魔数、ZIP Central Directory、加密/损坏/零文本层/未缓存公式探测、35 SKU 跨页表解析） | 被测对象本身；必须直接喂入 `fixtures/golden/case_04`、`case_05` 及真实构造的 20.0MB/20.1MB、30/31 页、50.0MB/50.1MB ZIP 边界文件，Mock 等于假绿灯 |
| `backend/trade_domain` 30 条 `Decimal` 确定性规则引擎与双轨纠偏状态机 | 核心防错与防洗绿业务逻辑，禁止绕过 `Decimal` 计算、容差边界及外部 B/L `PARSER_FIX` 状态机拦截 |
| SQLAlchemy 真实测试数据库（SQLite WAL + `PRAGMA secure_delete=ON` / PostgreSQL 测试库）与事务并发锁 | 双击幂等防重扣、最后 1 票原子争抢、并发擦除互斥、`revision` 乐观锁与主数据删除外键解耦必须由真实 DB 事务证明 |
| 前端 401 拦截器、`sessionStorage` 草稿暂存、同规则 >5 条折叠组件与双轨面板状态机 | 真实前端状态流转逻辑，Mock 会掩盖草稿丢失、折叠阈值偏差或局部异常导致整页崩溃的问题 |

> **Mock 结构保真红线**：所有外部 Mock 响应必须完整镜像真实契约结构（含状态码、错误码、时间戳、完整元数据字段），禁止只填当前断言所需的单个字段。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序逐条实现，每条用例严格走红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 → **确认失败**（失败方式与"预期失败原因"一致）
> 2. 写最小实现 → 跑 → **确认通过**
> 3. **回退实现** → 跑 → **确认再次失败**（证明不是假绿灯）
> 4. 恢复实现 → 跑 → **确认通过**

**P0 实现顺序**：
`B-EDGE-01 → B-EDGE-02 → B-EDGE-05 → B-EDGE-06 → B-EDGE-03 → B-EDGE-08 → B-EDGE-07 → B-EDGE-15 → B-EDGE-11 → B-EDGE-12 → B-EDGE-19 → B-EDGE-18`

**P1 实现顺序**：
`B-EDGE-10 → B-EDGE-04 → B-EDGE-16 → B-EDGE-13 → B-EDGE-09 → B-EDGE-17`

**P2 实现顺序**：
`B-EDGE-14 → B-EDGE-20`
