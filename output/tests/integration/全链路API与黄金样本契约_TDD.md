# TDD 测试设计文档：全链路 API 与黄金样本契约

> 工程视角的测试设计，回答"怎么验证这个单元行为正确"。**给 Coding Agent 消费**：它按优先级从 P0 起逐条翻译成可执行测试、逐条勾绿。
>
> **本文档只含交付内容。** Gate 线索提取、ISTQB 推导、覆盖率自检等内控步骤由测试单元设计师在生成时执行，不在本文档体现。

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 集成契约 |
| 单元短码 | `API`（全量用例编号：`I-API-01` ~ `I-API-24`） |
| 对应上游产物 | `output/PRD详细版.md`（§3–§5, §8）、`output/技术方案.md`（§4–§5, §7.5, §8.1–§8.2）、`fixtures/golden/manifest.json`、`output/测试决策蓝图.md`、`output/pages/阶段1_*.md`（§8 & §10 数据需求） |
| 所属产品 / 模块 | TradeDocGuard / 全链路 REST API（`/api/v1`）、持久化层与黄金脏样本集成闭环 |
| 覆盖范围（横切层填） | `/api/v1/demo/*`、`/api/v1/auth/*`、`/api/v1/audits/*`、`/api/v1/masters/*`、`/api/v1/settings/*`、`/api/v1/billing/*` 全量 9 张核心表与本地隔离文件存储 |
| 技术栈（可选） | Python 3.11 + `uv` + FastAPI 0.168 + Pydantic 2.14 + SQLAlchemy 2.1（SQLite WAL + `foreign_keys=ON` + `secure_delete=ON` / PostgreSQL 16）+ `packages/doc_core`（`pdfplumber` / `openpyxl` / `xlrd` / `pypdf`）+ `WeasyPrint`（安全 `url_fetcher` / 本地 `ReportLab` 确定性回退）+ `pytest` + `httpx` |
| 复杂度（内控判定结果，可省） | L |

---

## 2. 测试策略

### 2.1 测试优先级
> 从 PRD 验收标准重要度 + 测试决策蓝图门禁推导。**集成层硬红线：严禁 Mock 解析器（`packages/doc_core` / `backend/trade_domain`）与数据库；全部主链路必须直接消费 `fixtures/golden/` 下 5 套真实 PDF/XLSX 文件，经真实 FastAPI ASGI 应用 ↔ 真实 SQLite WAL / PostgreSQL 数据库 ↔ 真实隔离磁盘存储闭环验证。**

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| P0 | 5 套黄金脏样本真解析与 30 条规则契约、零扣票次瞬检闸门、鉴权 PDF `Range` 206 流、Excel 表格预览、双轨纠偏与外部单禁洗绿、三态勘误与白牌/署名页脚、草稿水印 PDF 真实产出与 `pdfplumber` 复读验真（含人工复核闸与 SSRF 拦截）、主数据沉淀闭环、单票物理擦除+明文清空+180 天存证、MoR Webhook HMAC 验签解锁额度、注册登录初始权益落库 | `PRD详细版.md` §3.3/§5/§8.1–§8.5、`技术方案.md` §8.1–§8.2、`测试决策蓝图.md` §2–§3、`manifest.json` | 构成 MVP 核心价值交付与商业/安全底线，任一回归均会导致错单漏检、误扣费、外部单误洗绿、商业机密残留或计费漏洞，必须 100% 转绿 |
| P1 | 免登录演示只读契约、审单列表分页与筛选、文档改类型/选 Sheet/切页码/跳过扫描件及重跑幂等、PDF 流 416/401/403 边界、主数据手工 CRUD 与唯一性冲突、管理员留存策略/全量擦除/存证日志与 Member 403 拦截、国内对公开票预约落库与跨币种拦截及脱敏老板代付链接 | `技术方案.md` §7.5/§8.2、`pages/阶段1_*.md` §8 & §10–§11 | 保障生产 API Schema 稳定性、角色与结算区约束、并发幂等及降级可用性，属交付门禁必过项 |
| P2 | 勘误单非法 `lang` 校验与全绿零缺陷票放行摘要边缘响应 | `pages/阶段1_审单工作流_双栏审单与红框溯源台.md` §8.2 & §11.1 | 提升契约防御完整性与空缺陷场景体验细节 |

### 2.2 不测什么
- **不测**：30 条规则 `R01–R30` 逐条微粒边界公式、纯 `Decimal` 舍入边界穷举、PDF 0/90/180/270° 旋转数学矩阵单元测试 —— 由单元层（`unit/*_TDD.md`）独立高速覆盖。
- **不测**：前端 React 组件 DOM 渲染、Tailwind 样式、键盘 `J/K`/`Space` 快捷键与 1280px 响应式布局 —— 由组件层（`component/*_TDD.md`）与 E2E 层（`e2e/*_TDD.md`）负责。
- **不测**：系统化全矩阵水平/垂直越权枚举、SQL 注入/XSS Payload 攻击库、暴力登录限流压测 —— 由横切安全鉴权层（`crosscut/安全鉴权_TDD.md`）专项全覆盖（本层仅校验关键 API 契约内的鉴权/角色/签名返回码）。
- **不测**：单票 P95 耗时基准（≤2.5s / ≤5s）与并发吞吐压测 —— 由性能基线层（`crosscut/性能基线_TDD.md`）专项度量。
- **不测**：阶段 2 邮箱自动收单、多成员邀请流、货代 ERP API 与阶段 3 原产地证（CO） —— 属于 MVP 裁剪范围（`PRD详细版.md` §0 & §2.1）。

---

## 3. 测试用例清单

> 每条用例三件套不可省：**ID**（全局唯一，Coding Agent 勾绿锚点）+ **预期失败原因**（功能未实现时的具体失败方式）+ **来源**（追溯上游产物）。

### 3.1 认证初始化、公开演示与审单列表契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-01 | 注册登录闭环与初始工作区、2票配额及7天留存落库契约 | P0 | 全新空测试数据库（SQLite WAL + `foreign_keys=ON` + `secure_delete=ON`），邮箱 `ops@nova-export.test` 尚未注册 | 依次调用 `POST /api/v1/auth/register`（提交合法邮箱、含字母数字 10 位密码、工作区名、`terms_accepted=true`）→ 携带返回的 `Set-Cookie` 调用 `GET /api/v1/auth/me` 与 `GET /api/v1/settings/quota` | 注册返回 `201` 且响应头下发 `HttpOnly`、`SameSite=Lax` 的 JWT 会话 Cookie；数据库 `users.password_hash` 为 Argon2id 哈希而非明文且 `role="ADMIN"`；`workspaces` 落库 `plan_tier="FREE"`、`retention_days=7`；`subscription_quotas` 落库 `audits_limit=2`、`audits_used=0`；`/auth/me` 与 `/settings/quota` 均返回 `200` 且字段与库值一致 | 认证路由或工作区初始化事务未实现，调用 `/api/v1/auth/register` 返回 `404`，或未原子写入 `subscription_quotas(audits_limit=2)` 与 `workspaces(retention_days=7)` 导致 `/settings/quota` 断言配额或留存天数失败 | `技术方案.md` §7.2/§8.1–§8.2、`PRD详细版.md` §3.1 FR-02、`阶段1_账号门禁_登录与注册.md` §8.3 |
| I-API-02 | 免登录公开演示票只读 API 契约与零写副作用验证 | P1 | 未携带任何认证 Cookie 或 Authorization 头，测试库中 `audit_runs` 与 `subscription_quotas` 初始均为 0 行 | 发送 `GET /api/v1/demo/audit` | 返回 `200`，响应含完整内置脱敏陷阱演示票元数据（`is_demo=true`）、多单据摘要、`rule_findings`（至少包含 `R01`/`R09`/`R14` 异常及其完整 `SourceAnchor`），且查询数据库确认 `audit_runs`、`uploaded_documents`、`subscription_quotas` 行数增量均为 `0` | `/api/v1/demo/audit` 未注册返回 `404`，或误挂鉴权依赖返回 `401`，或缺少 `SourceAnchor` 坐标字段导致 Schema 断言失败 | `技术方案.md` §8.2、`PRD详细版.md` §3.1 FR-01/§8.1、`阶段1_公开门面_落地页与免费试跑.md` §8.3 |
| I-API-03 | 审单任务列表 20 条分页、状态筛选、关键词搜索与列表脱敏契约 | P1 | 已登录工作区在真实数据库中已落盘 23 条 `audit_runs`（涵盖 `AUDITED_FAIL`/`AUDITED_WARN`/`AUDITED_PASS`/`WIPED` 状态，含发票号 `INV-2026-002` 与买家名 `PACIFIC BUILD SUPPLY LLC`） | 依次请求 `GET /api/v1/audits?page=1&page_size=20`、`GET /api/v1/audits?page=2&page_size=20`、`GET /api/v1/audits?status=AUDITED_FAIL` 及 `GET /api/v1/audits?q=pacific`（大小写不敏感） | 第 1 页返回 20 条、第 2 页返回 3 条且 `total=23` 并返回准确各状态聚合计数；状态与关键词筛选结果精确匹配对应记录；列表响应严格不包含 `extracted_payloads` 逐行单价/明细或 `SourceAnchor` 重载荷 | `/api/v1/audits` 分页切片、状态聚合或 `func.lower()` 跨库兼容搜索未实现，返回全量 23 条未分页、大小写匹配失败或错误下发 `structured_json` 明文字段 | `技术方案.md` §5.1/§8.2、`阶段1_审单工作流_审单任务列表.md` §8.1/§10.1–§10.3 |

### 3.2 五套黄金脏样本端到端真解析与 30 条规则落库契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-04 | 黄金样本 `case_01_clean_tt` 端到端真解析全绿放行与精准扣减 1 票 | P0 | 已登录工作区（`plan_tier="FREE"`，`audits_used=0`，`audits_limit=2`），真实文件取自 `fixtures/golden/case_01_clean_tt/`（`CI_2026_001.pdf`、`PL_2026_001.xlsx`、`Draft_BL_2026_001.pdf`） | 依次调用 `POST /api/v1/audits`（`trade_mode="TT"`）→ 分别通过 `POST /api/v1/audits/{id}/documents` 上传 3 份真文件 → 调用 `POST /api/v1/audits/{id}/run` → 调用 `GET /api/v1/audits/{id}` 并核查数据库 | 上传瞬检全部返回 `parse_tier="L1"`、`gate_status="PASSED_L1"` 与真实 64 位 SHA-256；运行后 `audit_runs.status="AUDITED_PASS"`，`rule_findings` 中 `P0` 与 `P1` 命中数均为 `0`，信用证专属规则（`R08`/`R21`/`R26`/`R28`/`R29`）均为 `SKIPPED`；`extracted_payloads` 落库真实总额 `15450.00`、75 箱、GW `670.00`、NW `600.00`；`subscription_quotas.audits_used` 精确由 `0` 变为 `1` | L1 真实 PDF/XLSX 解析或 30 条规则编排链路未打通，调用 `/run` 返回 `404`/`500`，或误把缺 L/C 规则报为 `FAIL`，或 `audits_used` 未从 `0` 递增为 `1` | `fixtures/golden/manifest.json` (`case_01_clean_tt`)、`PRD详细版.md` §3.3/§8.5、`技术方案.md` §8.1–§8.2 |
| I-API-05 | 黄金样本 `case_02_math_and_weight_trap` 端到端命中 R01/R09/R14 与双模态锚点落库 | P0 | 已登录且额度充足的工作区，真实文件取自 `fixtures/golden/case_02_math_and_weight_trap/`（`CI_2026_002.pdf`、`PL_2026_002.xlsx`、`Draft_BL_2026_002.pdf`） | 创建 T/T 票次并上传全部 3 份真文件 → 调用 `POST /api/v1/audits/{id}/run` → 调用 `GET /api/v1/audits/{id}` | `status="AUDITED_FAIL"`；`rule_findings` 精确命中 3 条 P0 规则：`R01`（CI 第 1 行 `1250 × 14.80 = 18500.00` vs 标注 `18550.00`，差 `+$50.00`）、`R09`（PL 第 2 行净重 `420.5` > 毛重 `410.0`）、`R14`（CI/B/L 总箱数 `120` vs PL 总箱数 `122`）；每条命中均持久化非空 `anchors_json`，其中 PDF 锚点满足 `PdfNormRect`（`page=1` 且 `0<=x0<x1<=1`、`0<=y0<y1<=1`），Excel 锚点满足 `ExcelCellRef`（`sheet="Packing List"` 且指向第 2 明细行/汇总单元格） | 规则引擎未消费真实 `doc_core` 抽取结果或 `Decimal` 校验漏判，导致 `R01`/`R09`/`R14` 缺失任意一项，或 `anchors_json` 坐标越界 `[0,1]` / 缺少 `Packing List` 工作表单元格坐标 | `fixtures/golden/manifest.json` (`case_02_math_and_weight_trap`)、`PRD详细版.md` §3.3/§8.1、`技术方案.md` §1.2/§8.1–§8.2 |
| I-API-06 | 黄金样本 `case_03_lc_entity_date_drift` L/C 模式命中 R20/R24/R27(P1)/R28 与字符级 Diff 契约 | P0 | 已登录且额度充足的工作区，真实文件取自 `fixtures/golden/case_03_lc_entity_date_drift/`（`CI_2026_003.pdf`、`PL_2026_003.xlsx`、`Draft_BL_2026_003.pdf`、`LC_MT700_2026_003.pdf`） | 创建票次（`trade_mode="LC"`，`lc_tolerance_pct=0`）并上传全部 4 份真文件 → 调用 `POST /api/v1/audits/{id}/run` → 调用 `GET /api/v1/audits/{id}` | `status="AUDITED_FAIL"`；精确命中：`R20`（`severity="P0"`，CI `FOB SHANGHAI` vs B/L 与 L/C `CIF SINGAPORE`）、`R24`（`severity="P0"`，`detail_json` 含字符级 Diff 词元准确标出 `PVT LTD` vs `PRIVATE LIMITED`）、`R27`（**`severity="P1"` 而非 P0**，发票日 `2026-12-18` > 装船日 `2026-12-15`，对齐 UCP 600 实务）、`R28`（`severity="P0"`，装船日 `2026-12-15` > L/C 最晚装运期 `2026-12-10`） | MT700 L/C 解析器未抽取字段、实体双层 Diff 未捕捉后缀漂移、或错将 `R27` 定为 `P0` 而非 `P1`，导致规则 ID 集合、`severity` 断言或 `detail_json` 字符 Diff 结构失败 | `fixtures/golden/manifest.json` (`case_03_lc_entity_date_drift`)、`PRD详细版.md` §3.3 (`R20`/`R24`/`R27`/`R28`)、`阶段1_审单工作流_双栏审单与红框溯源台.md` §11.1 F-05 |
| I-API-07 | 黄金样本 `case_04_multipage_complex` 2页35SKU 跨页缝合精准命中第2页行22($0.10) | P0 | 已登录且额度充足的工作区，真实文件取自 `fixtures/golden/case_04_multipage_complex/`（2 页 35 SKU 的 `CI_2026_004_MultiPage.pdf`、44 行的 `PL_2026_004_MultiPage.xlsx`、`Draft_BL_2026_004.pdf`） | 创建票次上传 3 份真文件 → 调用 `POST /api/v1/audits/{id}/run` → 调用 `GET /api/v1/audits/{id}` 并查询 `extracted_payloads` | `CI_2026_004_MultiPage.pdf` 识别 `page_count=2`，跨页表缝合完整抽取全部 35 行 SKU（自动过滤第 2 页重复表头）；`rule_findings` 仅在行 22（`SKU-022`：`320 × 6.75 = 2160.00` vs 标注 `2160.10`，差 `+$0.10`）命中 `R01`（P0），且该条锚点 `PdfNormRect.page == 2`；其余 34 行及跨单箱数/毛净重/CBM 规则全部 `PASS` 零误报 | 多页 PDF 表格未缝合第 2 页、重复表头被误解析为数据行、或浮点精度/容差实现错误，导致抽取行数不足 35、漏检第 2 页行 22 的 `$0.10` 差值，或 `PdfNormRect.page` 错标为 `1` | `fixtures/golden/manifest.json` (`case_04_multipage_complex`)、`PRD详细版.md` §3.3/§8.5、`阶段1_审单工作流_双栏审单与红框溯源台.md` §11.1 F-04 |
| I-API-08 | 黄金样本 `case_05_corrupt_and_scanned` 加密/损坏/无文本层瞬检拦截且严格零扣票次 | P0 | 已登录工作区（记录上传前 `subscription_quotas.audits_used = N`，`l2_pages_used = 0`），真实文件取自 `fixtures/golden/case_05_corrupt_and_scanned/`（`CI_encrypted.pdf`、`PL_corrupt.pdf`、`Draft_BL_scanned_no_text.pdf`） | 创建票次后逐份调用 `POST /api/v1/audits/{id}/documents` 上传 3 份真文件 → 尝试在未移除/未处置前直接调用 `POST /api/v1/audits/{id}/run` | 3 份上传瞬检分别返回：`CI_encrypted.pdf` → `parse_tier="REJECTED"`, `gate_error_code="ENCRYPTED_PDF"`；`PL_corrupt.pdf` → `parse_tier="REJECTED"`, `gate_error_code="CORRUPT_PDF"`；`Draft_BL_scanned_no_text.pdf` → `gate_error_code="NO_TEXT_LAYER_REQUIRES_L2_OCR"` 且状态为待决定扫描件；直接调用 `/run` 返回 `422` 拒绝启动；核查数据库 `subscription_quotas.audits_used` 仍严格等于 `N`（零扣额）、`l2_pages_used=0`，且被拒绝的临时坏文件已从磁盘清理 | 上传瞬检门禁未调用真实 `pypdf`/`pdfplumber` 探测导致 500 崩溃、错误码未对齐 `manifest.json` 枚举，或未在扣额前拦截导致 `audits_used` 变为 `N+1` | `fixtures/golden/manifest.json` (`case_05_corrupt_and_scanned`)、`PRD详细版.md` §3.2/§8.2、`阶段1_审单工作流_新建审单与上传瞬检.md` §8.2–§8.3 |
| I-API-09 | 文档元信息更新（改类型/选 Sheet/切页码/跳过扫描件）、L2 未配置降级与 `/run` 幂等防双扣 | P1 | 已登录工作区（`audits_used=0`），已创建票次并上传 `CI_2026_001.pdf`、`PL_2026_001.xlsx` 与 `Draft_BL_scanned_no_text.pdf`；测试环境未配置外部 L2 视觉 API Key | ① 调用 `PATCH /api/v1/audits/{id}/documents/{scan_doc_id}` 尝试授权 L2 → 验证降级响应；② 调用 `PATCH` 将扫描件设为 `SKIPPED`、为 PL 显式指定 `sheet_selector="Packing List"`、为 CI 指定 `page_range="1-1"` 并校正 `doc_type="CI"`；③ 携带相同幂等键连续两次（或并发）调用 `POST /api/v1/audits/{id}/run` | ① 未配置 L2 Key 时优雅返回业务受控错误 `l2_unavailable`（`400`/`422`，绝非 `500` 且不泄露密钥名）；② `PATCH` 持久化 `parse_tier="SKIPPED"`、`sheet_selector` 与 `page_range`；③ `/run` 仅对 CI+PL 执行校验（缺 B/L 的跨单规则标 `SKIPPED`），且连续/并发重复提交仅扣减 **1 票**（`audits_used == 1`，非 `2`） | `PATCH /documents/{doc_id}` 未实现、未配置 L2 凭据时抛出未捕获异常返回 `500`，或 `/run` 缺少幂等/状态锁导致重复请求扣减 2 票 | `技术方案.md` §6/§8.2、`PRD详细版.md` §5.5、`阶段1_审单工作流_新建审单与上传瞬检.md` §7.2/§8.3 |

### 3.3 鉴权原文流与 Excel 表格预览契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-10 | 鉴权 PDF 分片流 `Range` 请求返回 206 + `Accept-Ranges: bytes` 与字节精确一致 | P0 | 已登录工作区已上传真实 2 页 `CI_2026_004_MultiPage.pdf`（磁盘真实长度 `5812` 字节）并持有对应 `audit_id` 与 `doc_id` | ① 携带有效会话 Cookie 请求 `GET /api/v1/audits/{id}/documents/{doc_id}/stream`（无 `Range` 头）；② 携带 `Range: bytes=0-1023` 请求同一端点；③ 携带 `Range: bytes=1024-2047` 请求同一端点 | ① 无 `Range` 返回 `200`，响应头含 `Content-Type: application/pdf`、`Accept-Ranges: bytes`、`Content-Length: 5812`，字节与源文件 100% 相同；②③ 带 `Range` 均返回 `206 Partial Content`、`Accept-Ranges: bytes`、`Content-Range: bytes 0-1023/5812`（及 `1024-2047/5812`）、`Content-Length: 1024`，响应体与原 PDF 文件对应字节切片逐字节一致 | `/stream` 端点未实现 HTTP `Range` 分片解析而始终返回 `200` 全量字节、缺失 `Accept-Ranges: bytes` 或 `Content-Range` 格式错误，导致 `status_code == 206` 或切片字节比对失败 | `技术方案.md` §7.5/§8.2、`PRD详细版.md` §5.3、`阶段1_审单工作流_双栏审单与红框溯源台.md` §10.1/§11.1 F-04 |
| I-API-11 | 鉴权 PDF 流越界 `Range`（416）、未登录（401）与跨租户（403/404）契约 | P1 | Workspace A 已上传 `CI_2026_004_MultiPage.pdf`（5812 字节）；另已注册隔离的 Workspace B 用户 | ① Workspace A 发送越界头 `Range: bytes=99999-100500` 请求 `/stream`；② 不带 Cookie 请求 `/stream`；③ 携带 Workspace B Cookie 请求 Workspace A 的 `/stream` | ① 越界 Range 返回 `416 Range Not Satisfiable` 且含 `Content-Range: bytes */5812`；② 未登录返回 `401`；③ 跨工作区访问返回 `403` 或 `404`（由 SQLAlchemy `do_orm_execute` 租户锁拦截），响应体零 PDF 字节泄露 | 未校验 `Range` 边界导致抛出 `ValueError` 返回 `500`，或路由漏挂鉴权/租户过滤中间件导致跨租户返回 `200` 泄露原件流 | `技术方案.md` §5.1/§7.5/§8.2、`PRD详细版.md` §5.3/§8.3、`阶段1_审单工作流_双栏审单与红框溯源台.md` §11.3 S-01/S-02 |
| I-API-12 | 鉴权 Excel 结构化表格预览接口真实网格与坐标契约 | P0 | 已登录工作区已上传 `case_02` 的 `PL_2026_002.xlsx`（Sheet `"Packing List"`，11 行 × 8 列）与 `CI_2026_002.pdf` | ① 携带有效 Cookie 请求 `GET /api/v1/audits/{id}/documents/{pl_doc_id}/sheet-preview`；② 对 PDF 文档 `ci_doc_id` 调用 `/sheet-preview` | ① 返回 `200`，JSON 包含 `sheets` 列表（含 `"Packing List"`）、冻结表头行索引、完整 11 行 × 8 列结构化单元格网格，且第 10 行（第 2 明细行）净重单元格为 `420.5`、毛重单元格为 `410`（与 `R09` 的 `ExcelCellRef` 行列坐标精准对齐）；② 对 PDF 文档调用返回 `400`/`422` 业务错误码 | `/sheet-preview` 未通过 `packages/doc_core` 真实读取 `.xlsx` 返回结构化网格，或行列索引采用 0-based/1-based 不一致导致与 `ExcelCellRef` 定位脱节，或对非 Excel 文件报 `500` | `技术方案.md` §8.2、`PRD详细版.md` §3.1 FR-07、`阶段1_审单工作流_双栏审单与红框溯源台.md` §5.1/§10.1 |

### 3.4 双轨纠偏、三态勘误单与草稿水印 PDF 导出契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-13 | 双轨纠偏轨道 A（`PARSER_FIX`）免费重跑转绿、零扣额、不入勘误与乐观锁冲突 | P0 | 已运行完成的 `case_02` 票次（命中 `R01`/`R09`/`R14`，当前 `revision=1`，`subscription_quotas.audits_used=1`） | ① 对 `R01` 调用 `POST /api/v1/audits/{id}/findings/{r01_id}/resolve`，传入 `mode="PARSER_FIX"`、将 CI 第 1 行 `line_total` 解析值修正为 `"18500.00"` 并附 `revision=1`；② 使用过期 `revision=1` 再次提交 `PARSER_FIX`；③ 提交负数/空值修正值 | ① 返回 `200`，`extracted_payloads.parser_overrides_json` 落盘修正值并重跑 30 条确定性规则，`R01` 转为 `status="RESOLVED_PARSER"`（通过），`revision` 递增为 `2`，`subscription_quotas.audits_used` 仍严格为 **`1`（免费不扣额）**，且随后查 `/amendment` **绝不包含**该 `R01` 条目；② 过期 `revision` 返回 `409 Conflict`；③ 非法负数或空值返回 `422` | `/findings/{finding_id}/resolve` 未触发真规则重跑、重跑错误二次扣减 `audits_used`、误将 `PARSER_FIX` 写入勘误单，或缺失乐观锁校验导致过期请求覆盖最新状态 | `技术方案.md` §8.1–§8.2、`PRD详细版.md` §3.1 FR-08/§3.2、`阶段1_审单工作流_双栏审单与红框溯源台.md` §8.2–§8.3 |
| I-API-14 | 双轨纠偏轨道 B（`DOCUMENT_DEFECT`）外部单禁洗绿入勘误、内部单草稿修正与 P1 豁免边界 | P0 | 已运行完成的 `case_03` 票次（含外部单 `Draft B/L` 命中的 P0 `R24`、P1 `R27`、P0 `R28`）与 `case_02` 票次（含内部单 `PL` 命中的 `R14`） | ① 对 `case_03` 外部单 `Draft B/L` 的 `R24` 调用 `/resolve`（`mode="DOCUMENT_DEFECT"`, 建议更正值 `"APEX GLOBAL TRADING PVT LTD"`）；② 试图绕过前端对外部单 `Draft B/L` 提交 `apply_to_draft_pdf=true` 或强制将外部单原件错改绿；③ 对 `case_02` 内部单 `PL` 的 `R14` 提交 `DOCUMENT_DEFECT` + 内部草稿修正箱数 `120`；④ 分别对 `case_03` 的 P1 `R27` 与 P0 `R28` 提交 `mode="WAIVE"` | ① 外部单 `R24` 状态落库 `CONFIRMED_DEFECT`（严禁变为 `PASS`），持久化 `document_defects_json` 且写入 `/amendment`；② 外部单试图改绿或生成草稿 PDF 覆盖一律返回 `400`/`422` 拒绝；③ 内部单 `PL` 成功记录缺陷并保存内部草稿修正值供后续导出草稿 PDF；④ P1 `R27`（附 ≥2 字理由）成功置为 `status="WAIVED"`，而对 P0 `R28` 请求 `WAIVE` 被拒绝返回 `422` | 后端未校验单据内外部只读边界导致外部 `Draft B/L` 被洗绿为 `PASS` 或写入草稿覆盖，或未限制 `WAIVE` 仅允许 `severity=="P1"` | `技术方案.md` §8.2、`PRD详细版.md` §3.1 FR-08/§3.3 (`R27`)、`阶段1_审单工作流_双栏审单与红框溯源台.md` §8.2/§11.3 S-05 |
| I-API-15 | 三态勘误清单接口（`en`/`zh`/`bilingual`）内容隔离与套餐白牌/署名页脚契约 | P0 | 两个隔离工作区分别完成 `case_02` 纠偏（`R01` 已走 `PARSER_FIX` 转绿，`R09` 与 `R14` 已走 `DOCUMENT_DEFECT` 确认原件错）：Workspace A 为 `plan_tier="EXPORTER"`，Workspace B 为 `plan_tier="FORWARDER"` | 分别对两工作区依次调用 `GET /api/v1/audits/{id}/amendment?lang=en`、`?lang=zh`、`?lang=bilingual` | 均返回 `200`；正文精确包含 `R09` 与 `R14` 的单据名、锚点坐标、错值与建议更正值，**严格不包含**已走 `PARSER_FIX` 的 `R01`；`en` 含英文书信指令、`zh` 含中文指令、`bilingual` 含中英双语对照；Workspace A（`EXPORTER`）响应标注 `footer_brand_mode="BRANDED"` 且正文含 `TradeDocGuard` 轻署名页脚；Workspace B（`FORWARDER`）响应标注 `footer_brand_mode="WHITE_LABEL"` 且正文**不含** `TradeDocGuard` 品牌页脚 | `/amendment` 未按 `lang` 参数切换语态模板、误把 `RESOLVED_PARSER` 混入勘误单，或未按 `workspaces.plan_tier` 区分轻署名与白牌页脚 | `技术方案.md` §8.2、`PRD详细版.md` §1.3/§3.1 FR-09、`阶段1_审单工作流_双栏审单与红框溯源台.md` §5.1/§8.3/§11.1 F-08 |
| I-API-16 | 草稿水印 CI/PL PDF 真实生成、`human_verified_at` 留痕与 `pdfplumber` 复读验水印 | P0 | 已登录工作区完成 `case_02` 审单，并对内部单据 `CI`/`PL` 录入草稿修正值（箱数 `120`） | 调用 `POST /api/v1/audits/{id}/export/draft-pdf`（请求体含 `human_verified=true`、`include_docs=["CI", "PL"]`、`include_audit_summary=true`）→ 使用真实 **`pdfplumber.open(BytesIO(resp.content))`** 逐页解析返回的 PDF 字节并查询 `audit_runs` 表 | 接口返回 `200`、`Content-Type: application/pdf` 且二进制头为 `%PDF-`；数据库 `audit_runs.human_verified_at` 持久化为非空 UTC 时间戳；`pdfplumber` 成功打开且 `len(pdf.pages) >= 1`（无损坏），**每一页**抽取文本均包含不可移除草稿水印 `DRAFT REFERENCE`（如 `DRAFT REFERENCE — VERIFY BEFORE SUBMISSION`），且包含修正后箱数 `120` 及 30 项审计摘要信息 | `/export/draft-pdf` 未接入真实 `WeasyPrint`/确定性 `ReportLab` 渲染器返回空体或假字节，或渲染模板漏加草稿水印导致 `pdfplumber` 逐页复读断言 `"DRAFT REFERENCE" in page_text` 失败，或未写入 `human_verified_at` | `技术方案.md` §4.3/§8.1–§8.2、`PRD详细版.md` §3.1 FR-09/§7.1、`阶段1_审单工作流_双栏审单与红框溯源台.md` §8.3/§11.1 F-09 |
| I-API-17 | 草稿 PDF 导出未勾选复核拦截（422）与安全 `url_fetcher` 防 SSRF/`file://` 读取契约 | P0 | 已登录工作区完成 `case_02` 审单；另准备一条含恶意标签 `<img src="file:///etc/passwd"><img src="http://169.254.169.254/latest/meta-data/">` 的内部草稿修正备注 | ① 调用 `POST /api/v1/audits/{id}/export/draft-pdf` 传入 `human_verified=false` 及缺省 `human_verified`；② 在 `human_verified=true` 下携带恶意注入内容导出草稿 PDF，并用 `pdfplumber` 复读生成结果 | ① 未签收人工复核一律返回 `422` 且数据库中 `audit_runs.human_verified_at` 保持 `NULL`；② 导出时 HTML 模板安全转义叠加白名单 `url_fetcher` 彻底阻断 `file://` 与外网 HTTP 请求，无任何本地系统文件内容（如 `root:x:0:0`）或外部元数据被渲染入 PDF，且不触发外网连接 | 导出接口未在后端强制校验 `human_verified is True` 导致绕过前端直调成功下载，或 `WeasyPrint` 未注入白名单 `url_fetcher` 导致尝试读取本地 `file://` 或外网资源 | `技术方案.md` §1.2/§4.3/§8.2、`PRD详细版.md` §5.2/§8.3、`阶段1_审单工作流_双栏审单与红框溯源台.md` §11.3 S-03/S-06 |
| I-API-18 | 三态勘误单非法 `lang` 校验与全绿零缺陷票（`case_01`）放行摘要契约 | P2 | 已登录工作区存在已完成全绿放行的 `case_01` 票次（`AUDITED_PASS`，0 条不符点） | ① 调用 `GET /api/v1/audits/{id}/amendment?lang=jp`；② 调用 `GET /api/v1/audits/{id}/amendment?lang=en` | ① 非法语言枚举返回 `422`；② 全绿票次返回 `200`，勘误缺陷分组为空数组（`sections=[]`）并附清晰无不符点放行摘要文本，无除零或空指针异常 | `lang` 查询参数未做 Pydantic Literal 校验导致静默回退或 `500`，或空缺陷列表在模板组装时抛出 `IndexError`/`KeyError` | `技术方案.md` §8.2、`阶段1_审单工作流_双栏审单与红框溯源台.md` §5.1/§7.1 |

### 3.5 主数据沉淀飞轮与 CRUD 契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-19 | 审单台一键沉淀标准抬头与 HS 编码入库及跨票 R24 基线挂载闭环 | P0 | 已登录工作区刚完成 `case_01_clean_tt` 真实审单（含 Shipper `SHENZHEN NOVA ELECTRO-TECH CO., LTD.`、Consignee `HARBORLINE AUTOMATION GMBH` 及 HS `8504.40.99`、`8544.42.21`），当前主数据库为空 | ① 调用 `POST /api/v1/audits/{id}/promote-masters` 沉淀所选抬头与 HS；② 再次对同票调用 `/promote-masters` 验证去重；③ 查询 `GET /api/v1/masters/parties` 与 `GET /api/v1/masters/hs-codes`；④ 新建一票绑定已沉淀 Consignee 基线并对抬头后缀漂移单据执行 `/run` | ① 返回 `200`/`201`，`master_parties` 持久化 `source="AUTO_PROMOTED"` 的标准抬头、`master_hs_codes` 持久化去点归一化后的 8 位数字 `85044099` 与 `85444221`；② 重复沉淀自动去重跳过，表内无重复脏行；③ `/masters/*` 准确查出对应记录；④ 新票次挂载基线后 `R24` 准确拦住相对主数据基线的抬头漂移 | `/promote-masters` 未落库至 `master_parties`/`master_hs_codes`、未做 HS 去点归一化或重复沉淀产生 `IntegrityError` 500，或新票次规则引擎未消费绑定的主数据基线 | `技术方案.md` §8.1–§8.2、`PRD详细版.md` §3.1 FR-10/§8.1、`阶段1_主数据资产_客户抬头与HS编码库.md` §8.3 |
| I-API-20 | 主数据手工 CRUD、HS 6–10 位校验与同工作区唯一性冲突契约 | P1 | 已登录工作区 | ① 调用 `POST /api/v1/masters/parties` 与 `POST /api/v1/masters/hs-codes`（输入带点格式 `8504.40.9990`）手工建档；② 分别提交重复同名同角色抬头、重复 HS 编码、5 位过短 HS 编码（`85044`）、含字母 HS（`8504AB`）及含 `<script>` 抬头；③ 执行 `PATCH` 更新与 `DELETE` 删除并复查数据库 | ① 手工新建返回 `201` 且 `source="MANUAL"`，HS 归一化存为 `8504409990`；② 重复记录返回 `409 Conflict`，非法 HS 位数/字母/危险标签一律返回 `422`；③ `PATCH` 持久化新值并保留原 `source`、`DELETE` 从库中真删除（再次 `PATCH`/`DELETE` 返回 `404`），且全程 `subscription_quotas.audits_used` 零变化 | `/masters/*` CRUD 路由缺少唯一性约束处理（返回 `500` 而非 `409`）、未在后端复用 R13 的 6–10 位纯数字 HS 正则校验，或误把删除标记为未持久化 | `技术方案.md` §8.1–§8.2、`阶段1_主数据资产_客户抬头与HS编码库.md` §8.1–§8.3 |

### 3.6 原件物理擦除、180 天存证回执与隐私设置契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-21 | 单票立即擦除真删磁盘文件、清空 `ExtractedPayload` 明文、写入 180 天 `wipe_receipt_logs` 与幂等性 | P0 | 已登录工作区完成 `case_02` 真实审单并已将抬头沉淀至 `/masters`；核验 3 份源文件在隔离存储目录中均真实存在，且 `extracted_payloads.structured_json` 存有商业单价/总额/客户地址明文 | ① 调用 `POST /api/v1/audits/{id}/wipe`（`confirmed_irreversible=true`）；② 查磁盘文件系统、SQLite/PG 数据库全部相关表及 `PRAGMA secure_delete` 状态；③ 依次复调 `/stream`、`/sheet-preview`、`/resolve`、`/export/draft-pdf`、`GET /api/v1/audits?q=PACIFIC` 与 `GET /api/v1/masters/parties`；④ 再次重复调用 `POST /api/v1/audits/{id}/wipe` | ① 返回 `200` 含完整脱敏存证回执；② 3 份源盘文件物理不存在（`exists() == False`），`uploaded_documents.storage_key` 置空，`extracted_payloads.structured_json` 商业敏感明文清空，`audit_runs.status="WIPED"` 且 `wiped_at` 非空（SQLite 会话 `PRAGMA secure_delete=1`）；③ `wipe_receipt_logs` 新增恰好 1 条记录，含 3 份真实 64 位 SHA-256、`trigger_mode="MANUAL_SINGLE"` 与 `wiped_at + 180 天` 存证到期日；④ `/stream`、`/sheet-preview`、`/resolve`、`/export/draft-pdf` 返回 `410`/`404`/`409`，列表搜索 `PACIFIC` 不再命中已擦除明文，但 `/masters/parties` 已沉淀抬头完整保留；⑤ 重复 `/wipe` 幂等返回 `200` 且不新增重复 `wipe_receipt_logs` 行 | `/wipe` 仅做软删除未物理删除磁盘文件、遗漏清空 `extracted_payloads.structured_json` 明文、未写入 180 天 `wipe_receipt_logs`、误删主数据表，或重复调用写入两条冗余存证日志 | `技术方案.md` §5.1/§7.3/§8.1–§8.2、`PRD详细版.md` §3.1 FR-11/§5.4/§8.1、`阶段1_审单工作流_双栏审单与红框溯源台.md` §11.1 F-11/§11.3 S-04 |
| I-API-22 | 管理员留存周期更新、全量历史擦除、180 天存证查询与 Member 越权拦截契约 | P1 | Workspace A 存在 1 名 `ADMIN` 与 1 名 `MEMBER`（以及 2 票未擦除历史票次与已沉淀主数据），另有隔离的 Workspace B（含 1 票未擦除票次） | ① `MEMBER` 调用 `PATCH /api/v1/settings/retention` 与 `POST /api/v1/settings/wipe-all`；② `ADMIN` 提交非法周期 `retention_days=15` 与合法周期 `retention_days=1`；③ `ADMIN` 错输确认口令（`"wipe"`）与精确输入 `confirm_text="WIPE ALL"` 调用 `/settings/wipe-all`；④ `ADMIN` 调用 `GET /api/v1/settings/wipe-logs?trigger_mode=MANUAL_ALL` 并检索 SHA-256 前缀 | ① `MEMBER` 调用两个写接口均返回 `403 Forbidden`；② 非法周期 `15` 返回 `422`，合法周期 `1` 返回 `200` 并落库更新 `workspaces.retention_days=1` 与重算 `audit_runs.expires_at`；③ 错口令返回 `422`，正确口令仅物理擦除 Workspace A 全部 2 票并写入 `trigger_mode="MANUAL_ALL"` 存证日志，**Workspace B 票次及 Workspace A 主数据丝毫未受影响**；④ `/wipe-logs` 分页返回脱敏存证且零商业明文 | 后台未校验 `role=="ADMIN"` 导致 Member 越权成功、留存天数枚举未校验、全量擦除缺失 `workspace_id` 租户锁误伤其他工作区，或漏验 `WIPE ALL` 口令 | `技术方案.md` §8.1–§8.2、`PRD详细版.md` §2.1/§8.3、`阶段1_账户与合规_配额计费与隐私设置.md` §8.2/§11.1 F-06–F-08/§11.3 S-01 |

### 3.7 MoR Webhook HMAC 验签、国内开票预约与配额/代付契约

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| I-API-23 | MoR Webhook HMAC-SHA256 验签解锁额度、重放幂等与篡改签名拒绝契约 | P0 | 已注册海外美元区工作区（`billing_region="INTL_USD"`，`plan_tier="FREE"`，`audits_limit=2`，`l2_pages_limit=0`），测试环境配置已知 `MOR_WEBHOOK_SECRET` | ① 构造完整镜像真实 MoR 订阅支付成功事件载荷（升级至 `FORWARDER`，带唯一 `event_id`），以错误签名及缺失签名头分别调用 `POST /api/v1/billing/webhooks/mor`；② 使用真实 `MOR_WEBHOOK_SECRET` 计算正确 HMAC-SHA256 签名提交该事件；③ 原样重放相同 `event_id` 的已签名 Webhook 请求 | ① 错签与缺签均返回 `401`/`403`，`workspaces.plan_tier` 仍为 `"FREE"`、`audits_limit` 仍为 `2`；② 正确签名返回 `200`，数据库原子更新 `workspaces.plan_tier="FORWARDER"`、`subscription_quotas.audits_limit=200`、`l2_pages_limit=150`、`seats_limit=5` 并记录 `provider_customer_id`；③ 重放同 `event_id` 幂等返回 `200`，不重置已用额度也不重复写入计费流水 | `/billing/webhooks/mor` 未对原始请求体执行常量时间 HMAC-SHA256 验签（放行伪造请求）、未原子更新 `workspaces` 与 `subscription_quotas`，或未按 `event_id` 去重导致重放覆盖用量 | `技术方案.md` §7.5/§8.1–§8.2、`PRD详细版.md` §1.3/§3.1 FR-12、`阶段1_账户与合规_配额计费与隐私设置.md` §8.3 |
| I-API-24 | 国内对公开票预约落库、跨结算区串价拦截、未配 MoR 平滑降级与脱敏代付链接契约 | P1 | 已注册两个工作区：Workspace CN（`billing_region="CN_CNY"`）与 Workspace US（`billing_region="INTL_USD"`，已拦截 3 处 P0），测试环境故意清空海外 MoR 结账 API Key | ① Workspace CN 调用 `POST /api/v1/billing/cn-invoice-request` 提交合法专票预约（企业全称、18 位统一社会信用代码、`VAT_SPECIAL`、`FORWARDER_CNY`、联系人与手机号）及提交 10 位非法税号；② Workspace US 尝试提交 `FORWARDER_CNY` 跨区套餐并调用 `GET /api/v1/settings/quota`；③ Workspace US 调用 `POST /api/v1/billing/boss-pay-link` 生成老板代付链接并读取返回/分享摘要 | ① 合法预约返回 `201` 含唯一预约编号并持久化至数据库，10 位税号返回 `422`；② Workspace US 跨区提交 `CNY` 套餐返回 `422` 拦截；未配 MoR 密钥时 `/settings/quota` 返回 `200` 且明确指示预约降级模式（零 `500`、响应不含任何密钥名或堆栈）；③ `/billing/boss-pay-link` 返回高熵 Token 与 7 天有效期，摘要仅含脱敏 P0 拦截计数与估算挽损区间，**零单据文件名、买家名或发票金额明文** | `/billing/cn-invoice-request` 缺少税号格式校验或未落库、未强制校验目标套餐归属当前 `billing_region` 导致跨币种串价、缺少 MoR Key 时抛出配置异常返回 `500`，或代付链接返回商业明文 | `技术方案.md` §7.5/§8.2、`PRD详细版.md` §1.3/§5.5、`阶段1_账户与合规_配额计费与隐私设置.md` §7.2/§8.2–§8.3/§11.3 S-03/S-05/S-06 |

---

## 4. Mock 策略

> 只 mock 外部边界，不 mock 内部单元。原则：**测真实行为，不测 mock 行为。** 集成契约层严守“零解析 Mock、零数据库 Mock”底线。

### 4.1 必须 Mock 的外部依赖

| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| 外部 L2 视觉模型 API（OpenAI / Gemini / DeepSeek 兼容端点） | 测试环境默认不配置 API Key 验证未配置降级分支；如需测试授权 L2 路径，仅在 `L2VisionAdapter` 出站 HTTP 边界返回完整镜像真实结构的字段与置信度 JSON | 集成测试必须离线稳定可复现，避免产生外部按量计费与公网波动 | `I-API-09` |
| 外部 MoR（Paddle / Lemon Squeezy）结账会话创建出站 HTTP | 通过依赖注入/环境变量置空验证降级预约态，或仅在外部 HTTP 客户端层返回镜像真实结构的 Checkout URL 响应 | 真实支付商沙箱不可控且涉及外部密钥；**注：入站 Webhook 验签（`I-API-23`）严禁 Mock，必须跑真实 HMAC-SHA256 签名与验签代码** | `I-API-24` |
| 墙上时钟（可选，仅时间推进断言） | 通过可注入时钟/Freezegun 固定基准 UTC 时间核验 `wiped_at + 180 天` 与代付链接 `7 天` 有效期 | 避免跨午夜运行导致的日期边界抖动，不 Mock 数据库自身写入行为 | `I-API-21`, `I-API-22`, `I-API-24` |

### 4.2 禁止 Mock 的内部单元

| 单元 | 理由 |
| :--- | :--- |
| `packages/doc_core` 真实文档门检与 L1 解析器（`pdfplumber`、`openpyxl`、`xlrd`、`pypdf`、ZIP 压缩炸弹/加密/无文本层探测） | 本层核心硬红线：必须直接读取 `fixtures/golden/` 下 5 套真实 PDF/XLSX 二进制文件，Mock 解析器等于彻底失去集成验证意义 |
| `backend/trade_domain` 30 条确定性规则引擎（`R01–R30`、`Decimal` 计算、双层字符 Diff、三态勘误组装） | 被测核心业务逻辑本体，必须对真实抽取结果执行全链路确定性比对 |
| SQLAlchemy 2.1 ORM、Alembic 迁移表结构、真实 SQLite（`WAL` + `foreign_keys=ON` + `secure_delete=ON`）/ PostgreSQL 测试库及 `do_orm_execute` 租户锁 | 验证 9 张表真实外键、唯一索引、乐观锁、明文擦除落盘与多租户行级隔离的真实数据库行为 |
| FastAPI 路由、Pydantic v2 Schema 校验、Argon2id 密码哈希、HttpOnly JWT 会话认证与 RBAC 依赖 | 契约层直接验证 HTTP 状态码、响应头（`Set-Cookie`、`Accept-Ranges`、`Content-Range`）与序列化契约 |
| 本地隔离磁盘存储读写与物理文件删除 | `I-API-10` 字节切片比对与 `I-API-21` 物理删盘验证必须作用于真实临时目录文件 |
| `PdfRendererProtocol`（`WeasyPrint` + 自定义白名单 `url_fetcher` / Windows 本地 `ReportLab` 确定性回退）与 `pdfplumber` 复读验真 | `I-API-16`/`I-API-17` 必须产出真实可读 PDF 并以 `pdfplumber` 逐页回读确认草稿水印与防 SSRF 效果 |
| MoR Webhook HMAC-SHA256 验签函数与幂等账本逻辑 | 安全与计费核心防线，必须对真实原始请求字节跑真实 HMAC 计算与常量时间比对 |

> Mock 数据必须完整镜像真实响应结构，不能只填当前用例需要的字段（否则静默通过=假绿灯）。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序实现，每条用例走红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 → **确认失败**（失败方式与"预期失败原因"一致）
> 2. 写最小实现 → 跑 → **确认通过**
> 3. **回退实现** → 跑 → **确认再次失败**（证明不是假绿灯）
> 4. 恢复实现 → 跑 → **确认通过**

**P0 实现顺序**：`I-API-01 → I-API-04 → I-API-05 → I-API-06 → I-API-07 → I-API-08 → I-API-10 → I-API-12 → I-API-13 → I-API-14 → I-API-15 → I-API-16 → I-API-17 → I-API-19 → I-API-21 → I-API-23`

**P1 实现顺序**：`I-API-02 → I-API-03 → I-API-09 → I-API-11 → I-API-20 → I-API-22 → I-API-24`

**P2 实现顺序**：`I-API-18`
