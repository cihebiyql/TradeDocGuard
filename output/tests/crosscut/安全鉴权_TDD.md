# TDD 测试设计文档：安全鉴权（横切层 · P0 零失败硬门禁）

> 工程视角的测试设计，回答"怎么验证这个单元行为正确"。**给 Coding Agent 消费**：它按优先级从 P0 起逐条翻译成可执行测试、逐条勾绿。
>
> **本文档只含交付内容。** 本横切层全部 P0 用例为 **零失败、不可降级硬门禁**，任一条未通过即判定系统不可交付。

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 安全鉴权（L5 横切层） |
| 单元短码 | `SEC`（编号前缀固定 `S-SEC-01` 起顺序递增） |
| 对应上游产物 | `output/PRD详细版.md`（§2.1、§3.1 FR-02/04/08/09/11/12、§3.2、§5、§7、§8.3）；`output/技术方案.md`（§1.2、§1.4、§4.2–4.3、§5.1、§7.2–7.5、§8.1–8.2）；`output/设计决策蓝图.md`（§3、§8）；`output/测试决策蓝图.md`（§1、§3）；`output/pages/阶段1_账号门禁_登录与注册.md`、`阶段1_审单工作流_新建审单与上传瞬检.md`、`阶段1_审单工作流_双栏审单与红框溯源台.md`、`阶段1_主数据资产_客户抬头与HS编码库.md`、`阶段1_账户与合规_配额计费与隐私设置.md` |
| 所属产品 / 模块 | TradeDocGuard / 全局安全鉴权与数据合规横切防线 |
| 覆盖范围（横切层填） | 全部受保护页面路由（`/audits`、`/audits/new`、`/audits/[id]`、`/masters`、`/settings`）、登录门禁（`/login`）、全部 `/api/v1/*` 业务/鉴权/文件流/计费 Webhook 接口、SQLAlchemy ORM 全局查询钩子、磁盘文件存储根目录、`packages/doc_core` 安全门检及 `WeasyPrint` PDF 渲染沙箱 |
| 技术栈（可选） | Python 3.11 + FastAPI 0.168.0 + SQLAlchemy 2.1.10（本地 SQLite WAL + `PRAGMA secure_delete=ON` ↔ 生产 PostgreSQL）+ `argon2-cffi 25.1.0` + `PyJWT 2.15.1` + `WeasyPrint 70.0`（白名单 `url_fetcher`）+ Next.js 16.5.1 + `pytest 9.2.0` + `httpx 0.29.0` + `Playwright 1.66.0` |
| 复杂度 | L |

---

## 2. 测试策略

### 2.1 测试优先级
> 从 `PRD详细版.md` §5/§8.3 与 `测试决策蓝图.md` §3 门禁推导。安全层 P0 默认零失败、不可降级；P1 作为纵深加固项同样须全部转绿方可交付。

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| P0 | 跨租户水平越权隔离与 ORM Fail-Closed 租户锁 | `PRD §3.2/§5.3/§8.3`、`技术方案 §5.1/§8.2` | 外贸单证含客户底价与买家名录，跨工作区读/流/导出/删件/改主数据属于零容忍商业泄密事故 |
| P0 | RBAC 垂直越权拦截（Member→Admin、Guest→受保护写接口） | `PRD §2.1/§8.3`、`pages/配额计费与隐私设置 §11.3` | 防止普通成员篡改留存红线、误触发全量历史擦除或绕过审批下单，防止游客污染演示与业务数据 |
| P0 | 文件安全闸门（ZIP 炸弹/恶意魔数/路径穿越）与 PDF 渲染防 LFI/SSRF、SQLi/XSS、鉴权流门禁 | `PRD §5.1–5.3/§8.3`、`技术方案 §4.2–4.3/§7.5` | 上传异构外部文件与服务器端渲染 PDF 是最高危 RCE/LFI/SSRF/DoS 攻击面 |
| P0 | 认证加密（Argon2id）、Cookie 属性、JWT 验签防篡改、爆破限流、防刷、CSRF/Origin、防开放重定向 | `PRD §3.1 FR-02`、`技术方案 §7.2`、`pages/登录与注册 §7.2/§8.2` | 守住账号接管、会话劫持、撞库、钓鱼跳转与免费算力被批量撸空的入口防线 |
| P0 | 原件与敏感明文原子擦除、MoR HMAC 验签、防伪造套餐与跨币种套利、人工复核与外部单只读防洗绿、并发配额防白嫖 | `PRD §5.4/§7.1/§8.3`、`技术方案 §7.3/§7.5/§8.2`、`pages/双栏审单 §11.3` | 直接关系客户隐私承诺、营收安全、法律免责合规与外贸单证不可篡改红线 |
| P1 | 协议变体 SSRF 加固、控制字符/CRLF 净化、超长密码防 Argon2id DoS、401 切换账号草稿清理、代付链接与结构化日志脱敏及未配密钥零信息泄露 | `技术方案 §7.3`、`pages/双栏审单 §11.3`、`pages/配额计费与隐私设置 §11.3` | 纵深防御与侧信道信息泄露封堵，确保上线后无边缘安全短板 |

### 2.2 不测什么
> 严格遵守分层边界与 PRD MVP 裁剪范围，避免越界重复。

- **不测**：30 条外贸业务规则（`R01–R30`）算术精度与坐标归一化正确性 —— 由单元层 `unit/` 与集成层 `integration/` 负责。
- **不测**：加密 PDF / 截断损坏 PDF / 零文本层扫描件 / 35 SKU 跨页等非攻击性业务边界与幂等 —— 由边界异常层 `crosscut/边界异常_TDD.md` 负责（本档仅测安全攻击面与不扣票次安全门禁）。
- **不测**：阶段 2 多成员邀请邮件流、细粒度自定义 RBAC 表单、企业 API Key 权限体系及第三方 SSO/OAuth —— `PRD §2.1` 与 `pages/登录与注册 §2.4` 明确排除在 MVP 外。
- **不测**：云主机系统级防火墙、Nginx TLS 证书轮换与 DDoS 清洗 —— 属基础设施运维范畴，不在应用层自动化 TDD 范围。

---

## 3. 测试用例清单

> 每条用例三件套齐全：**ID**（`S-SEC-01`–`S-SEC-49`，全局唯一）+ **预期失败原因**（安全机制未实现时的具体失败方式）+ **来源**（精确追溯上游规范）。

### 3.1 [越权隔离]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| S-SEC-01 | 水平越权：跨租户读取审单详情 | P0 | Workspace A 存在已完成审单票次 `audit_A`（含 P0 差异值与明文）；当前持有 Workspace B 有效登录会话 Cookie | Workspace B 调用 `GET /api/v1/audits/{audit_A}` | 返回 HTTP `403` 或 `404`；响应体不含 `audit_A` 任何单据/规则字段，且与请求不存在 UUID 时的错误结构一致（不泄露存在性） | 详情查询未注入 `workspace_id` 过滤，返回 `200` 并泄露 Workspace A 的 `RuleFinding` 与单据摘要，断言状态码属于 `{403, 404}` 失败 | `PRD §8.3` / `技术方案 §5.1, §8.2` / `pages/双栏审单 §11.3 S-01` |
| S-SEC-02 | 水平越权：跨租户拉取鉴权 PDF 分片流 | P0 | Workspace A 票次 `audit_A` 下有真实磁盘 PDF `doc_A`；当前持有 Workspace B 有效登录会话 Cookie | Workspace B 携带 `Range: bytes=0-1023` 调用 `GET /api/v1/audits/{audit_A}/documents/{doc_A}/stream` | 返回 HTTP `403` 或 `404`；响应头不含 `application/pdf` 且响应体不含 `%PDF-` 字节流 | PDF 流式端点仅按 `doc_id` 查表未校验所属租户，返回 `200`/`206` 并流出 Workspace A 原始 PDF 字节，断言返回 `403/404` 失败 | `PRD §5.3, §8.3` / `技术方案 §7.5, §8.2` / `pages/双栏审单 §11.3 S-01, S-02` |
| S-SEC-03 | 水平越权：跨租户读取 Excel 结构化预览 | P0 | Workspace A 票次 `audit_A` 下有已解析 Excel 装箱单 `doc_pl_A`（含商业明细单元格）；当前持有 Workspace B 有效登录会话 | Workspace B 调用 `GET /api/v1/audits/{audit_A}/documents/{doc_pl_A}/sheet-preview` | 返回 HTTP `403` 或 `404`；响应体不含任何 Sheet 名称、单元格数值或 `ExcelCellRef` | Excel 预览端点未受 `workspace_id` 租户隔离约束，返回 `200` 并泄露 Workspace A 装箱单明细，断言状态码属于 `{403, 404}` 失败 | `PRD §5.3, §8.3` / `技术方案 §8.2` |
| S-SEC-04 | 水平越权：跨租户获取三态勘误清单 | P0 | Workspace A 票次 `audit_A` 已生成含原件错条目的勘误数据；当前持有 Workspace B 有效登录会话 | Workspace B 依次调用 `GET /api/v1/audits/{audit_A}/amendment?lang=en`、`lang=zh`、`lang=bilingual` | 三次请求均返回 HTTP `403` 或 `404`；响应体不含 Workspace A 的单据编号、收发货人名称与更正建议 | 勘误清单组装查询未校验 `audit_A.workspace_id == current_user.workspace_id`，返回 `200` 并拼出 Workspace A 商业勘误文本，断言失败 | `PRD §8.3` / `技术方案 §8.2` |
| S-SEC-05 | 水平越权：跨租户导出修正版草稿 PDF | P0 | Workspace A 票次 `audit_A` 含内部 CI/PL 单据且 `human_verified_at` 为空；当前持有 Workspace B 有效登录会话 | Workspace B 提交 `POST /api/v1/audits/{audit_A}/export/draft-pdf`（Body 含 `human_verified: true`, `include_docs: ["CI"]`） | 返回 HTTP `403` 或 `404`；不生成 PDF 流；校验数据库 `audit_A.human_verified_at` 仍保持 `NULL` | 导出端点未做租户归属校验，直接返回 `200` 导出 Workspace A 修正版商业发票 PDF 并写入 `human_verified_at`，断言状态码与数据库不变均失败 | `PRD §8.3` / `技术方案 §8.2` / `pages/双栏审单 §11.3 S-01` |
| S-SEC-06 | 水平越权：跨租户触发单票原件立即擦除 | P0 | Workspace A 票次 `audit_A` 处于 `AUDITED_FAIL`，磁盘源 PDF 存在且 `ExtractedPayload` 明文完整；当前持有 Workspace B 有效登录会话 | Workspace B 调用 `POST /api/v1/audits/{audit_A}/wipe`（Body 含 `confirmed_irreversible: true`） | 返回 HTTP `403` 或 `404`；核验 Workspace A 磁盘原件仍完好存在、`audit_A.wiped_at` 仍为 `NULL`、`ExtractedPayload` 明文未被清空且未新增 `WipeReceiptLog` | 擦除端点按 `audit_id` 直接执行删盘与清空，返回 `200` 导致跨租户破坏性删档，断言状态码 `403/404` 及原件仍存在失败 | `PRD §8.3` / `技术方案 §8.2` / `pages/双栏审单 §11.3 S-01` |
| S-SEC-07 | 水平越权：跨租户修改或删除主数据（抬头与 HS 编码） | P0 | Workspace A 在 `/masters` 存在 `MasterParty(id=party_A)` 与 `MasterHsCode(id=hs_A)`；当前持有 Workspace B 有效登录会话 | Workspace B 分别发起 `PATCH /api/v1/masters/parties/{party_A}`、`DELETE /api/v1/masters/parties/{party_A}`、`PATCH /api/v1/masters/hs-codes/{hs_A}`、`DELETE /api/v1/masters/hs-codes/{hs_A}` | 全部 4 个请求返回 HTTP `403` 或 `404`；直查数据库确认 Workspace A 的 `party_A` 与 `hs_A` 内容未被篡改且未被删除 | 主数据写接口仅按主键 `id` 更新/删除而遗漏 `workspace_id` 条件，返回 `200`/`204` 并篡改或删除了 Workspace A 主数据，断言失败 | `PRD §5.3` / `技术方案 §8.1–8.2` / `pages/客户抬头与HS编码库 §8.3` |
| S-SEC-08 | 水平越权：跨租户写入审单子资源与偷窥配额/存证日志 | P0 | Workspace A 存在 `audit_A`（含 `finding_A`）及擦除存证日志 `wipe_A`；当前持有 Workspace B 有效登录会话 | Workspace B 向 `audit_A` 调用 `POST /documents`、`POST /findings/{finding_A}/resolve`、`POST /promote-masters`，并带篡改参数 `GET /api/v1/settings/wipe-logs?workspace_id={ws_A}` 与 `GET /api/v1/settings/quota?workspace_id={ws_A}` | 全部针对 `audit_A` 的写请求返回 `403/404`；查询存证与配额接口忽略伪造 `workspace_id` 参数，仅返回 Workspace B 自身记录，响应中绝对不含 `wipe_A` 哈希与 Workspace A 配额 | 子资源接口漏检父级 `audit_id` 租户或查询接口误信 Query 中的 `workspace_id`，导致跨租户写入或泄露 `wipe_A` 存证记录，断言失败 | `PRD §5.3` / `技术方案 §5.1, §8.2` / `pages/配额计费与隐私设置 §11.3 S-02` |
| S-SEC-09 | ORM 全局租户锁 Fail-Closed：缺失 `workspace_id` 上下文强制抛错 | P0 | 数据库中同时存在 Workspace A 与 Workspace B 的 `AuditRun`、`UploadedDocument`、`ExtractedPayload`、`MasterParty`、`WipeReceiptLog` 记录 | 在测试中直接通过 SQLAlchemy Session 对上述 5 张业务表执行 `select(...)`，但**未**在执行上下文/Session `info` 中注入 `workspace_id`（亦未显式声明系统级跳过令牌） | SQLAlchemy `do_orm_execute` 全局事件钩子立即抛出明确租户缺失异常（如 `TenantContextMissingError`），拒绝执行 SQL，绝不返回跨租户数据 | 未注册 `do_orm_execute` 钩子或钩子遇空 `workspace_id` 静默放行，查询返回全部租户行而未抛出异常，`pytest.raises(TenantContextMissingError)` 失败 | `PRD §3.2` / `技术方案 §1.4, §5.1` / `设计决策蓝图 §3` |
| S-SEC-10 | 垂直越权：Member 试图修改工作区默认原件留存周期 | P0 | 同一工作区存在 `role=MEMBER` 账号 `member_1` 与默认留存期 `retention_days=7`；持有 `member_1` 有效会话 Cookie | `member_1` 绕过前端置灰，直接调用 `PATCH /api/v1/settings/retention`（Body `{"retention_days": 1}`） | 返回 HTTP `403 Forbidden`（含权限不足错误码）；数据库 `workspaces.retention_days` 仍为 `7` | 留存策略接口仅校验登录态未校验 `current_user.role == "ADMIN"`，返回 `200` 并将 `retention_days` 改为 `1`，断言 `403` 与数据库未变更失败 | `PRD §2.1, §8.3` / `技术方案 §8.2` / `pages/配额计费与隐私设置 §11.3 S-01` |
| S-SEC-11 | 垂直越权：Member 试图执行全量历史原件立即擦除 | P0 | 同一工作区存在 `role=MEMBER` 账号 `member_1` 及 2 票未擦除历史原件（含磁盘文件与 `ExtractedPayload` 明文） | `member_1` 绕过前端隐藏按钮，携带合法口令直接调用 `POST /api/v1/settings/wipe-all`（Body `{"confirm_text": "WIPE ALL", "acknowledged": true}`） | 返回 HTTP `403 Forbidden`；核验 2 票磁盘原件与数据库商业明文 100% 完好，未产生 `MANUAL_ALL` 擦除存证 | 全量擦除接口未做 Admin RBAC 拦截，返回 `200` 直接销毁全工作区原件，断言返回 `403` 与原件完好均失败 | `PRD §2.1, §8.3` / `技术方案 §8.2` / `pages/配额计费与隐私设置 §11.3 S-01` |
| S-SEC-12 | 垂直越权：Member 试图发起套餐升级或国内对公开票预约（同时保留代付链接权限） | P0 | 同一工作区存在 `role=MEMBER` 账号 `member_1` | ① `member_1` 调用 `POST /api/v1/billing/cn-invoice-request` 及海外 MoR 升级结账接口；② `member_1` 调用 `POST /api/v1/billing/boss-pay-link` | ① 套餐升级与对公开票预约接口均返回 HTTP `403 Forbidden`，不写入预约单也不生成结账会话；② 生成转发老板代付链接接口返回 `200` 允许 Member 正常使用 | 计费写接口缺失 Admin 角色守卫导致 Member 返回 `200` 创建预约/结账会话，或过度拦截误伤 `boss-pay-link` 返回 `403`，断言失败 | `PRD §2.1` / `pages/配额计费与隐私设置 §6.2, §11.3 S-01` |
| S-SEC-13 | 游客演示态双重封锁：未登录 Guest 绕过 UI 直调业务写/读接口 | P0 | 浏览器/客户端未携带任何认证 Cookie（Guest 态）；系统已内置只读演示票 `demo` | ① 调用 `GET /api/v1/demo/audit`；② 分别调用 `POST /api/v1/audits`、`POST /api/v1/audits/demo/findings/demo-1/resolve`、`POST /api/v1/audits/demo/export/draft-pdf`、`POST /api/v1/audits/demo/promote-masters`、`POST /api/v1/audits/demo/wipe`、`GET /api/v1/masters/parties`、`GET /api/v1/settings/quota` | ① `GET /api/v1/demo/audit` 返回 `200` 只读演示视图；② 全部受保护读写接口 100% 返回 HTTP `401` 或 `403`，零写操作落地且演示票数据不被修改 | 受保护路由遗漏登录认证依赖或演示票写接口未阻断匿名调用，导致部分端点返回 `200`/`422` 而非 `401/403`，断言失败 | `PRD §2.1` / `技术方案 §8.2` / `pages/双栏审单 §11.3 S-07` |
| S-SEC-14 | 越权提权防伪：客户端通过 Header 或 Body 伪造角色与租户 ID | P0 | 已登录 `role=MEMBER` 的 Workspace B 账号 `member_B` 持有合法会话 Cookie | 向 `PATCH /api/v1/settings/retention` 与 `GET /api/v1/audits/{audit_A}` 发起请求，同时注入伪造头 `X-User-Role: ADMIN`、`X-Workspace-Id: {ws_A}` 及 Body 字段 `{"role": "ADMIN", "workspace_id": "{ws_A}", "retention_days": 1}` | 服务端彻底忽略客户端伪造的角色与租户字段，严格以验签 JWT 及数据库真实身份判定：留存策略返回 `403`，跨租户审单返回 `403/404` | 鉴权中间件误从自定义 Header 或请求 Body 读取 `role`/`workspace_id` 覆盖会话上下文，导致提权成功返回 `200`，断言失败 | `PRD §2.1, §5.3` / `技术方案 §5.1, §7.2` |

---

### 3.2 [注入与文件安全]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| S-SEC-15 | `.xlsx` ZIP 压缩炸弹拦截：展开总体积超 50MB 上限 | P0 | 已登录用户创建新票次 `audit_1`（剩余配额 2 票）；构造合法 ZIP 头但内部单个高压缩比 XML 成员声明展开体积 `52,428,801` 字节（>50MB）的伪装 `.xlsx`（实际压缩包仅数百 KB） | 上传该 `.xlsx` 至 `POST /api/v1/audits/{audit_1}/documents` | 解压/交给 `openpyxl` 读取前即经 ZIP Central Directory 扫描拦截，返回 HTTP `422` 且 `gate_status="REJECTED"` / `gate_error_code` 明确为压缩炸弹；服务器未展开该大文件、无临时残余文件且剩余票次仍为 `2` | 未在解压前读取 `zipfile.ZipFile.infolist()` 校验 `sum(info.file_size) <= 50MB`，直接交给 `openpyxl` 导致内存暴涨或返回 `200`/`500`，断言返回 `422` 及不扣额失败 | `PRD §5.1, §8.2` / `技术方案 §1.2, §4.2` / `pages/新建审单 §7.2` |
| S-SEC-16 | `.xlsx` ZIP 压缩炸弹拦截：内部条目数超 200 上限及合法边界放行 | P0 | 已登录用户创建新票次 `audit_1`（剩余 2 票）；准备样本 A：含 `201` 个微小条目的 `.xlsx` ZIP；样本 B：合法黄金 `.xlsx` 样本（条目数 ≤200 且展开 ≤50MB） | 分别上传样本 A 与样本 B 至 `POST /api/v1/audits/{audit_1}/documents` | 样本 A 在解压前返回 HTTP `422` 拦截（`gate_status="REJECTED"`、不扣额、零磁盘残留）；样本 B 通过安全门检返回 `200`/`201`（`gate_status="PASSED_L1"`） | ZIP 门检仅校验体积未校验 `len(zf.infolist()) <= 200` 导致样本 A 被放行返回 `200`，或阈值写错误杀样本 B，断言失败 | `PRD §5.1` / `技术方案 §1.2` / `pages/新建审单 §7.2` |
| S-SEC-17 | 伪装扩展名、恶意魔数、双重扩展名与 0 字节文件拦截 | P0 | 已登录用户创建票次 `audit_1`（剩余 2 票）；构造 5 类恶意样本：① PE 可执行头 `MZ\x90\x00` 改名 `ci.pdf`；② HTML `<script>alert(1)</script>` 改名 `pl.xlsx`；③ PNG 魔数 `\x89PNG` 改名 `bl.xls`；④ 双重扩展名 `invoice.pdf.exe`；⑤ 0 字节空文件 `empty.pdf` | 依次上传 5 个样本至 `POST /api/v1/audits/{audit_1}/documents` | 5 次上传 100% 返回 HTTP `422`（`gate_status="REJECTED"`，错误码标识魔数/扩展名非法）；均不落盘持久化且工作区剩余票次仍为 `2` | 上传接口仅靠 `filename.endswith(...)` 或 `Content-Type` 判断而未校验文件头魔数（`%PDF-` / `PK\x03\x04` / OLE2 `\xD0\xCF\x11\xE0`），放行伪装文件进入解析器返回 `200` 或抛出 `500`，断言失败 | `PRD §5.1` / `技术方案 §4.2` / `pages/新建审单 §7.2, §8.2` |
| S-SEC-18 | 单文件超 20MB 防资源耗尽拦截与边界放行 | P0 | 已登录用户创建票次 `audit_1`（剩余 2 票）；构造合法 `%PDF-` 文件头但总字节数为 `20 * 1024 * 1024 + 1`（20MB + 1B）的超限文件 | 上传该超限 PDF 至 `POST /api/v1/audits/{audit_1}/documents` | 流式读取计数字节超限时立即中止并返回 HTTP `413` 或 `422`（明确提示超过 20MB 上限且不扣票次）；磁盘无残余半写文件，剩余票次仍为 `2` | 未在接收层限制流式字节上限导致整文件读入内存或落盘返回 `200`/`500`，断言返回 `413/422` 且磁盘无残余文件失败 | `PRD §3.2, §5.1` / `pages/新建审单 §8.2` |
| S-SEC-19 | 路径穿越文件名与接口 `doc_id` 目录逃逸防护 | P0 | 已登录用户创建票次 `audit_1`，隔离文件存储根目录为 `STORAGE_ROOT` | ① 上传合法 PDF 但 `Content-Disposition` 文件名依次设为 `../../etc/passwd.pdf`、`..\..\..\windows\win.ini.pdf`、`ci\x00.pdf`、`/etc/shadow.pdf`；② 调用 `GET /api/v1/audits/{audit_1}/documents/..%2F..%2Fetc%2Fpasswd/stream` | ① 若允许保存，落盘路径 `Path(storage_path).resolve()` 必须严格位于 `STORAGE_ROOT` 内且 `storage_key` 为服务端生成随机 UUID（禁止拼接用户文件名）；`original_filename` 剔除路径分隔符与空字节；② 路径穿越 `doc_id` 请求返回 `400`/`404`/`422`，零目录外文件读取 | 存储逻辑直接以 `os.path.join(STORAGE_ROOT, file.filename)` 写盘或按路径拼接读盘，导致逃逸 `STORAGE_ROOT` 或抛出未捕获 `500` 文件系统错误，断言路径包含检查与状态码失败 | `技术方案 §7.5` / `测试决策蓝图 §1` |
| S-SEC-20 | `WeasyPrint` 渲染拦截本地文件读取（LFI：`file://` 载荷） | P0 | 已登录用户拥有含内部 CI 的已审票次 `audit_1`；通过轨道 B 内部草稿修正值或单证抬头注入 `<img src="file:///etc/passwd">`, `<img src="file://localhost/etc/hosts">`, `<style>@import url("file:///etc/passwd");</style>` | 勾选 `human_verified=true` 调用 `POST /api/v1/audits/{audit_1}/export/draft-pdf`（并在底层直接调用 `PdfRenderer` / `WeasyPrint` 白名单 `url_fetcher` 验证） | 自定义白名单 `url_fetcher` 100% 阻断所有 `file://` URI（记录安全拦截日志或抛出受控拒绝）；导出结果若完成则解析其全部 PDF 文本与嵌入对象，确认零本地系统文件内容泄露（不含 `root:x:0:0` 或 `127.0.0.1 localhost`） | 未向 `WeasyPrint` 注入自定义白名单 `url_fetcher`（沿用默认 fetcher）且未转义 HTML 载荷，导致本地 `/etc/passwd` 被嵌入渲染或未触发 `url_fetcher` 拦截异常，断言失败 | `PRD §5.2, §8.3` / `技术方案 §1.2, §4.3` / `pages/双栏审单 §11.3 S-03` |
| S-SEC-21 | `WeasyPrint` 渲染拦截外网与内网 SSRF 载荷 | P0 | 本地测试进程启动一个可统计请求次数的受控 HTTP 监听探针 `http://127.0.0.1:{probe_port}/ssrf`；在 CI/PL 抬头与修正值中注入 `<img src="http://127.0.0.1:{probe_port}/ssrf">`、`<img src="http://169.254.169.254/latest/meta-data/">`、`<link rel="stylesheet" href="https://evil.example/leak.css">` | 携带 `human_verified=true` 调用 `POST /api/v1/audits/{audit_1}/export/draft-pdf` 并同步单测白名单 `url_fetcher` | 白名单 `url_fetcher` 100% 拦截全部 `http://` 与 `https://` URL；本地探针收到的 HTTP 请求次数严格等于 `0`；导出请求在合理时限内完成/拒绝而不因外网超时挂起 | `WeasyPrint` 使用默认网络 fetcher 向 `127.0.0.1:{probe_port}` 发出真实 HTTP GET，导致探针计数 `>= 1` 或引发外网连接超时，断言 `probe_hits == 0` 失败 | `PRD §5.2, §8.3` / `技术方案 §4.3` / `pages/双栏审单 §11.3 S-03` |
| S-SEC-22 | SQL 注入防护（审单检索、主数据检索、存证日志与登录邮箱） | P0 | 数据库中已存在多租户 `users`、`audit_runs`、`master_parties`、`wipe_receipt_logs` 记录 | 分别向 `GET /api/v1/audits?q=`、`GET /api/v1/masters/parties?q=`、`GET /api/v1/settings/wipe-logs?q=` 及 `POST /api/v1/auth/login`（`email` 字段）传入 `' OR '1'='1`、`'; DROP TABLE audit_runs; --`、`' UNION SELECT id, email, password_hash FROM users --` | 全部查询均按参数化绑定处理：列表接口返回 `200` 且结果集仅含字面匹配项（不包含他租户或 `password_hash`），登录接口返回 `401` 或 `422`；数据库 `audit_runs` 等全部表结构与记录行数完好无损，零 SQL 语法报错泄露 | 某查询端点使用 f-string 拼接 `LIKE` 或 `WHERE` 原生 SQL，导致 `OR '1'='1` 返回跨租户全量数据或抛出 `500 OperationalError`，断言失败 | `测试决策蓝图 §1` / `pages/配额计费与隐私设置 §8.2` |
| S-SEC-23 | 存储型/渲染型 XSS 防护（主数据入库拦截 + 审单/勘误/PDF 渲染转义） | P0 | 已登录用户访问主数据接口与双栏审单台；测试载荷为 `<script>window.__xss=1</script>` 与 `<img src=x onerror="window.__xss=2">` | ① 向 `POST /api/v1/masters/parties` 提交含 XSS 载荷的 `canonical_name` / `canonical_address`；② 在已上传单证文本、注册 `workspace_name` 与轨道 B `amendment_note` 中包含上述载荷，在浏览器打开 `/audits/[id]`、打开三态《勘误清单》弹窗并导出草稿 PDF | ① 主数据接口依校验规则直接返回 `422` 拒绝 `<`/`>` 危险标记；② 双栏审单台、勘误弹窗与草稿 PDF 均将单证文本严格 HTML 转义按纯文本展示，浏览器 `window.__xss` 恒为 `undefined` | 主数据未校验 `<`/`>` 放行 `201`，或前端使用 `dangerouslySetInnerHTML` / 后端 PDF HTML 模板未开启 Jinja2 autoescape 导致脚本执行或未转义标签注入，断言失败 | `pages/双栏审单 §7.2, §11.3 S-08` / `pages/客户抬头与HS编码库 §8.2` / `pages/登录与注册 §7.2` |
| S-SEC-24 | 原件禁止未鉴权静态暴露 & 鉴权 PDF 分片流强门禁 | P0 | Workspace A 已上传真实 PDF `doc_A`（磁盘名 `storage_key`） | ① 未携带会话 Cookie 请求 `GET /api/v1/audits/{audit_A}/documents/{doc_A}/stream`；② 尝试未鉴权访问 `/uploads/{storage_key}`、`/files/{storage_key}`、`/static/{storage_key}`；③ 携带 Workspace A 有效 Cookie 带 `Range: bytes=0-511` 请求 `/stream` | ① 未鉴权访问 `/stream` 返回 `401`；② 所有猜测静态路径均返回 `404`（不暴露原件直链，且 `/api/v1/audits/{audit_A}` 响应中不含磁盘绝对路径或 `storage_key`）；③ 合法同租户分片请求返回 `206 Partial Content` 且含 `Accept-Ranges: bytes`、`Content-Range` 与 512 字节有效 PDF 数据 | 文件目录被直接挂载为 FastAPI `StaticFiles` 导致匿名 `200` 下载，或 `/stream` 漏加认证依赖/未隐藏 `storage_key`，断言失败 | `PRD §5.3` / `技术方案 §7.5, §8.2` / `pages/双栏审单 §10.3, §11.3 S-02` |
| S-SEC-25 | `WeasyPrint` 非常规协议与 SVG 外部引用白名单加固 | P1 | 白名单 `url_fetcher` 已启用；构造含 `ftp://evil.example/a`、`gopher://127.0.0.1:6379/_INFO`、`data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==` 及 `<svg><image href="http://127.0.0.1:{probe_port}/svg"/></svg>` 的 HTML 渲染输入 | 直接调用 `url_fetcher` 及触发草稿 PDF 渲染 | 除显式受控本地字体/受控安全资源白名单外，上述全部非常规协议与 SVG 外链 URI 均被拒绝，探针命中数为 `0` | `url_fetcher` 仅黑名单拦截 `http`/`file` 而非严格白名单，放行了 `ftp`/`gopher`/`data:text/html` 或 SVG 外链，断言拒绝失败 | `PRD §5.2` / `技术方案 §4.3` |
| S-SEC-26 | 搜索参数超长截断与控制字符 / CRLF 注入净化 | P1 | 已登录用户持有有效会话 Cookie | 向 `GET /api/v1/settings/wipe-logs?q=` 与 `GET /api/v1/masters/parties?q=` 传入 200 字符超长字符串及含 `\r\nSet-Cookie: hacked=1\r\n`、`\x00` 的控制字符载荷 | 接口平稳返回 `200`（或 `422` 参数超长拒绝）；HTTP 响应头绝不包含注入的 `Set-Cookie: hacked=1`，查询不会因空字节抛出数据库 `500` 异常 | 未过滤控制字符导致 PostgreSQL/SQLite 驱动遇到 `\x00` 抛 `500 ValueError` 或原始参数回显到响应头触发 CRLF 拆分，断言失败 | `pages/配额计费与隐私设置 §8.2` / `pages/客户抬头与HS编码库 §7.2` |

---

### 3.3 [会话与认证]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| S-SEC-27 | Argon2id 密码哈希存储与盐值随机性校验 | P0 | 数据库中尚未存在 `u1@trade.example` 与 `u2@trade.example` | 使用完全相同的合法密码 `TradePass2026!` 依次调用 `POST /api/v1/auth/register` 注册两个账号，随后直查 `users` 表并用正确/错误密码调用 `POST /api/v1/auth/login` | ① 两行 `users.password_hash` 均以 `$argon2id$` 开头且不包含明文 `TradePass2026!`；② 两者哈希值互不相等（独立随机盐）；③ 正确密码登录返回 `200`，差 1 字符密码返回 `401` | 密码以明文、SHA-256 或 bcrypt 落库（不匹配 `$argon2id$` 前缀），或使用固定盐导致两账号哈希相同，断言 `startswith("$argon2id$")` 与 `h1 != h2` 失败 | `PRD §3.1 FR-02` / `技术方案 §2, §7.2` / `设计决策蓝图 §3` |
| S-SEC-28 | 认证 Cookie 安全属性（HttpOnly / SameSite / Secure）与零敏感回传 | P0 | 已注册合法账号 `admin@trade.example` | 调用 `POST /api/v1/auth/login` 与新号 `POST /api/v1/auth/register`，检查 HTTP 响应头 `Set-Cookie`、响应 JSON 体，并在浏览器上下文检查 `document.cookie` | ① Access/Refresh Cookie 均包含 `HttpOnly` 与 `SameSite=Lax`（HTTPS/生产安全配置开启时必须含 `Secure`）及明确 `Path=/` 与 `Max-Age`；② 响应 JSON 绝不含 `password_hash` 或 JWT 私钥；③ 前端 `document.cookie` 读取不到 JWT 值 | `response.set_cookie` 遗漏 `httponly=True` 或 `samesite="lax"`，或响应 DTO 误序列化 `password_hash` 字段，断言响应头属性与字段黑名单失败 | `PRD §3.1 FR-02` / `技术方案 §7.2` / `设计决策蓝图 §3, §8` |
| S-SEC-29 | 登录连续失败防爆破限流（429）与防邮箱枚举一致反馈 | P0 | 已注册账号 `real@trade.example`（正确密码 `RealPass2026!`），不存在账号 `ghost@trade.example` | ① 分别用错密码向 `real@trade.example` 与 `ghost@trade.example` 发登录请求（1–4 次）；② 对 `real@trade.example` 在 15 分钟窗内连续提交第 5 次错误密码；③ 冷却期内再用正确密码 `RealPass2026!` 登录 | ① 1–4 次失败时，已存在与不存在邮箱返回完全一致的 `401` 状态码与错误码/文案（不泄露账号是否存在）；② 第 5 次触发限流返回 `429 Too Many Requests`（含冷却提示）；③ 冷却期内即使用正确密码仍返回 `429` 拦截 | 登录接口区分返回 `"用户不存在"` 与 `"密码错误"` 导致枚举断言失败；或未实现内存滑窗限流器，第 5 次仍返回 `401` 且随后立即放行 `200`，断言 `429` 失败 | `技术方案 §5.2` / `测试决策蓝图 §1` / `pages/登录与注册 §7.2, §8.2, §8.3` |
| S-SEC-30 | 伪造、篡改、过期与 `alg:none` JWT 全面拦截 | P0 | 已注册 Workspace A 的合法用户，并获知服务端 JWT 载荷结构 | 构造 5 类非法凭证访问 `GET /api/v1/auth/me` 与 `GET /api/v1/audits`：① 错误密钥签发的 JWT；② 合法 JWT 仅篡改 Payload 中 `workspace_id` 或 `role`；③ `exp` 已过期 1 秒的 JWT；④ Header 为 `{"alg":"none","typ":"JWT"}` 且无签名段的 JWT；⑤ 空字符串 / 乱码 Cookie | 5 类凭证在全部受保护接口 100% 返回 HTTP `401 Unauthorized`，响应不含任何用户信息或审单列表 | `jwt.decode` 未锁定 `algorithms=["HS256"]`（或 RS256 白名单）、跳过 `verify_exp` 或未捕获 `InvalidTokenError`，导致非法 Token 通过鉴权返回 `200` 或抛出 `500`，断言 `401` 失败 | `技术方案 §2, §7.2` |
| S-SEC-31 | 开放重定向攻击拒绝（Open Redirect Prevention） | P0 | 已注册账号 `user@trade.example`；准备 6 组 `redirect` 参数：非法组 `https://evil.com`、`//evil.com/phish`、`javascript:alert(1)`、`/\evil.com`、`https://tradedocguard.com.evil.com/audits`；合法组 `/settings` | 在 `/login?redirect={target}` 完成有效登录后校验最终导航地址（并直接测试后端/前端跳转路径校验函数） | 5 组非法 `redirect` 全部被丢弃，安全回退跳转至默认 `/audits`，浏览器绝不导航至外部域或执行 `javascript:`；合法站内路径 `/settings` 正常跳转至 `/settings` | 未校验 `redirect` 必须以单斜杠 `/` 开头且第二字符非 `/` 与 `\`（且不含协议头），导致登录后 `router.push(redirect)` 跳转至 `evil.com`，断言 URL 仍为本站 `/audits` 失败 | `pages/登录与注册 §6.2, §7.2, §8.3` |
| S-SEC-32 | 跨站请求伪造（CSRF）与非法 `Origin` 写请求拦截 | P0 | 已登录 Admin 持有有效 HttpOnly 会话 Cookie | 携带该有效 Cookie 发起写请求（`POST /api/v1/audits/{id}/wipe`、`PATCH /api/v1/settings/retention`、`POST /api/v1/masters/parties`），分别构造场景：① 附带第三方 `Origin: https://attacker.example`；② 缺失或伪造 Double-Submit CSRF Token 头 | 两种跨站写请求均被 CSRF / Origin 守卫拦截返回 HTTP `403 Forbidden`，数据库留存期、主数据及磁盘原件零变更 | 未启用 Origin 白名单校验与 Double-Submit CSRF 中间件，仅凭浏览器自动附带的 Cookie 即放行返回 `200`，断言 `403` 与状态未变更失败 | `技术方案 §7.2` / `设计决策蓝图 §8` |
| S-SEC-33 | 登出后会话 Cookie 清除与旧令牌失效防重用 | P0 | 已登录用户持有有效 Access/Refresh Cookie，调用 `GET /api/v1/auth/me` 返回 `200` | ① 调用 `POST /api/v1/auth/logout`；② 截获登出前旧 Cookie 再次调用 `GET /api/v1/auth/me` 与令牌刷新接口 | ① 登出响应下发 `Set-Cookie` 将认证 Cookie 置空并设 `Max-Age=0`；② 强行复放登出前旧 Cookie/Refresh Token 被服务端吊销列表/版本号拦截，返回 HTTP `401 Unauthorized` | `logout` 仅清除客户端 Cookie 而未在服务端作废会话/刷新令牌版本（`jti`/`token_version`），导致旧 Cookie 重放仍返回 `200`，断言 `401` 失败 | `技术方案 §7.2, §8.2` |
| S-SEC-34 | 免费 2 票体验同设备 + 同 IP 注册防刷拦截 | P0 | 同一来源 IP `203.0.113.10` 且同一 `device_token="dev-fp-001"` | 在防刷统计窗口内依次使用不同新邮箱（`a1@ex.com`, `a2@ex.com`, ...）调用 `POST /api/v1/auth/register` 直至超过免费体验注册上限 | 超过防刷阈值后的注册请求返回 HTTP `429` 或 `403`（提示达到免费体验上限），数据库不再创建新工作区，也不额外发放 2 票免费体验额度 | 注册接口未结合 `device_token` 与来源 IP 做频控记账，无限次批量注册均返回 `201` 并每次赠送 2 票，断言风控拦截与未建新工作区失败 | `PRD §1.3, §3.1 FR-02` / `pages/登录与注册 §7.2, §8.2, §8.3` |
| S-SEC-35 | 密码空值、纯空白与超长密码（>72 字符）防 Argon2id DoS 校验 | P1 | 无特殊前置 | 向 `POST /api/v1/auth/register` 与 `POST /api/v1/auth/login` 分别提交 `password=""`、`password="        "`、`password="abc1234"`（7 位）及 10,000 字符超长字符串 | 全部在进入 `argon2-cffi` 哈希/验密计算前被 Schema 层直接拒绝返回 `422`（登录亦可为 `401`/`422`），响应耗时 `< 100ms` 且不触发 CPU 阻塞 | 密码字段未在 Pydantic Schema 设置 `min_length`/`max_length=72` 与非纯空白校验，10,000 字符直灌 Argon2id 造成慢哈希 DoS 或允许空密码注册，断言失败 | `pages/登录与注册 §8.1, §8.2` |
| S-SEC-36 | 401 会话过期切号与登出清理 `sessionStorage` 草稿防串号 | P1 | 用户 A 在浏览器双栏审单台 `/audits/[id]` 编辑了未保存纠偏草稿，本地 `sessionStorage` 存在按 `workspace_A + audit_A` 键控的草稿数据 | ① 场景一：用户 A 主动点击退出登录，随后用户 B 在同一浏览器登录；② 场景二：触发 401 页内重登弹窗后点击「放弃草稿并切换账号」改登用户 B | 两种场景下用户 A 的所有未保存纠偏草稿均从 `sessionStorage` 彻底清除，用户 B 登录后不可读取或恢复用户 A 的任何商业草稿文本 | 登出或 401 切号逻辑遗漏清理 `sessionStorage` 草稿键，导致共用办公电脑上用户 B 读取到残留草稿，断言草稿键数为 `0` 失败 | `pages/双栏审单 §7.2, §11.3 S-08` |

---

### 3.4 [敏感数据擦除与计费防伪]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| S-SEC-37 | 单票立即擦除原子闭环（删盘 + 清明文 + `secure_delete` + SHA-256 存证） | P0 | Workspace A 票次 `audit_A` 已完成解析与审单：磁盘存在 CI/PL/Draft B/L 原件文件，`extracted_payloads.structured_json` 存有单价、总额与客户地址明文，SQLite 已初始化 | 调用 `POST /api/v1/audits/{audit_A}/wipe`（`confirmed_irreversible: true`） | 返回 `200` 及存证回执，并全部满足：① 全部磁盘原件文件物理不存在（`os.path.exists == False`）；② `uploaded_documents.storage_key` 全部置 `NULL`；③ `extracted_payloads.structured_json` / `anchors_json` / `parser_overrides_json` 中商业敏感明文清空；④ 数据库连接 `PRAGMA secure_delete` 返回 `1`（ON）；⑤ `wipe_receipt_logs` 新增记录，含 64 位原始文件 SHA-256 哈希、`trigger_mode="MANUAL_SINGLE"`、`wiped_at` 及 +180 天留存期，且日志无任何单价/金额/地址明文 | 擦除逻辑仅做了软删除标记 `wiped_at` 而未物理 `unlink` 磁盘文件、未清空 `extracted_payloads.structured_json`、未启用 `PRAGMA secure_delete=ON` 或漏写 `wipe_receipt_logs`，任一断言即失败 | `PRD §5.4, §8.1` / `技术方案 §5.1, §7.3, §8.1–8.2` / `pages/双栏审单 §11.3 S-04` |
| S-SEC-38 | 已擦除 `WIPED` 态防残片读取、禁逆转迁移与重复擦除幂等 | P0 | Workspace A 票次 `audit_A` 已完成单票擦除处于 `WIPED` 状态 | ① 调用 `GET /api/v1/audits/{audit_A}/documents/{doc_A}/stream` 与 `/sheet-preview`；② 调用 `GET /api/v1/audits/{audit_A}`；③ 调用 `POST /export/draft-pdf` 与 `POST /findings/{fid}/resolve`；④ 再次调用 `POST /api/v1/audits/{audit_A}/wipe` | ① PDF 流与 Excel 预览均返回 `404` 或 `410 Gone`；② 详情接口仅返回 `status="WIPED"`、脱敏规则 ID 与 SHA-256 存证，零单价/总额/客户地址明文；③ 导出与纠偏接口返回 `409` 或 `422` 拒绝逆转状态；④ 重复擦除幂等返回 `200` 且 `wipe_receipt_logs` 不新增重复行 | `WIPED` 态缺少状态机守卫导致仍允许纠偏/导出或详情接口继续下发缓存的 `detail_json` 商业数值，或重复擦除抛出 `500 FileNotFoundError` / 写重复日志，断言失败 | `PRD §4.2, §5.4` / `pages/双栏审单 §10.3, §11.3 S-04` / `pages/配额计费与隐私设置 §7.2` |
| S-SEC-39 | 管理员全量擦除口令门禁、主数据保护与并发 `PARSING` 隔离 | P0 | Workspace A 管理员 `admin_A` 登录；库内存在 2 票已完成票次、1 票处于 `PARSING` 锁态票次，以及 `/masters` 下的 1 条 `MasterParty` 与 1 条 `MasterHsCode` | ① 分别提交缺 `confirm_text`、小写 `"wipe all"` 或 `acknowledged=false` 调用 `POST /api/v1/settings/wipe-all`；② 提交 `{"confirm_text": "WIPE ALL", "acknowledged": true}` | ① 所有不满足精确口令/勾选的请求返回 `422` 拒绝，任何数据零改动；② 合法调用成功后，2 票已完成票次的磁盘原件与 `ExtractedPayload` 明文 100% 清空并写入 `MANUAL_ALL` 存证；`/masters` 的 `MasterParty` 与 `MasterHsCode` 100% 完好留存；`PARSING` 态票次安全跳过/保护并在响应中明示，无文件句柄冲突或半擦除脏态 | 全量擦除未在后端校验 `confirm_text == "WIPE ALL"` 导致误删、或级联误删了 `master_parties`/`master_hs_codes` 表、或强删 `PARSING` 票次导致脏态/500，断言失败 | `pages/配额计费与隐私设置 §7.2, §8.2, §9.2, §11.1 F-07, §11.3 S-04` |
| S-SEC-40 | 到期定时擦除任务（TTL）自动清理与存证一致性 | P0 | Workspace A 留存周期为 `7 天`；预置 `audit_expired`（`expires_at` 已早于当前 UTC 1 分钟）与 `audit_fresh`（`expires_at` 距今尚余 5 天），两票均有磁盘文件与明文 | 触发定时清理任务函数（按工作区到期扫描器执行一次） | `audit_expired` 的磁盘原件已物理删除、`ExtractedPayload` 明文清空、状态变 `WIPED` 且写入 `WipeReceiptLog(trigger_mode="SCHEDULED_TTL")`；`audit_fresh` 磁盘文件、明文与状态保持完好未受波及 | 定时清理调度器未查询 `expires_at <= utcnow()`、漏清空明文或误删未到期票次，断言 `audit_expired` 已擦除且 `audit_fresh` 未受损失败 | `PRD §5.4` / `技术方案 §7.3, §8.1` |
| S-SEC-41 | 前端伪造套餐/配额字段与跨币种套利篡改拦截 | P0 | Workspace A 为 `INTL_USD` 结算区 `FREE` 套餐（限 2 票）；Workspace B 为 `CN_CNY` 结算区 `FREE` 套餐 | ① 在注册/配置/更新请求 Body 中注入伪造字段 `plan_tier="ENTERPRISE"`、`audits_limit=9999`、`l2_pages_limit=500`、`billing_region="CN_CNY"`；② Workspace A（USD）篡改参数提交国内 `FORWARDER_CNY`（¥899）预约/升级，Workspace B（CNY）篡改提交 `EXPORTER_USD`（$49）；③ 切换用户 `locale` 为 `zh-CN`/`en` | ① 服务端严格白名单反序列化，忽略或 `422` 拒绝越权套餐/配额字段，数据库 `plan_tier` 仍为 `FREE`、`audits_limit` 仍为 `2`；② 跨结算区套餐请求 100% 返回 `400`/`422` 业务校验拒绝；③ 切换界面语言后 `billing_region` 与返回套餐币种/报价保持不变 | Schema 允许直接 mass-assignment 写入 `plan_tier`/`audits_limit`，或计费接口未校验目标套餐归属 `workspace.billing_region` 允许跨币种低价下单，断言失败 | `PRD §1.3, §3.2` / `技术方案 §7.5` / `pages/配额计费与隐私设置 §8.2, §11.3 S-06` |
| S-SEC-42 | MoR Webhook 非法 HMAC 签名与篡改载荷强制拒绝 | P0 | 服务端配置测试用 MoR Webhook Signing Secret `test_whsec_xxx`；Workspace A 当前为 `FREE` 套餐（2 票） | 向 `POST /api/v1/billing/webhooks/mor` 发送 4 类恶意请求：① 缺失签名头；② 使用错误密钥计算的 HMAC-SHA256 签名；③ 基于真实签名但在传输中篡改 Body 内 `plan_tier` 或 `workspace_id` 1 个字节；④ 过期/非法签名格式 | 4 类请求 100% 返回 HTTP `401` 或 `403`；Workspace A 的 `workspaces.plan_tier` 仍为 `FREE`、`subscription_quotas.audits_limit` 仍为 `2`，且安全告警日志记录验签失败事件 | Webhook 处理器未基于原始请求字节流（raw body）使用 `hmac.compare_digest` 校验 HMAC-SHA256 签名，导致伪造回调返回 `200` 并免费解锁付费套餐，断言失败 | `PRD §3.1 FR-12` / `技术方案 §7.5, §8.2` / `pages/配额计费与隐私设置 §8.3` |
| S-SEC-43 | MoR Webhook 合法 HMAC 验签解锁与重复 `event_id` 重放幂等 | P0 | 服务端配置测试用 MoR Webhook Signing Secret；Workspace A 当前为 `FREE` 套餐 | 使用正确 Signing Secret 对同一订阅激活事件（含固定 `event_id="evt_sub_001"`、`plan_tier="FORWARDER"`）生成合法 HMAC-SHA256 签名，连续发送 2 次至 `POST /api/v1/billing/webhooks/mor` | ① 第 1 次返回 `200`，Workspace A 准确升级为 `FORWARDER` 且 `audits_limit=200`、`l2_pages_limit=150`；② 第 2 次重放幂等返回 `200`，数据库不重复叠加额度（仍为 `200`/`150`）且不抛唯一约束 `500` | 未持久化已处理 `event_id` 做幂等去重，导致重放回调叠加配额为 `400` 或触发重复写入 `500` 报错，断言配额等于 `200` 失败 | `技术方案 §7.5` / `pages/配额计费与隐私设置 §8.3` |
| S-SEC-44 | 未勾选 `human_verified` 调导出草稿 PDF 强制拒绝 | P0 | 已登录用户拥有含内部 CI/PL 修正草稿的票次 `audit_1`，当前 `audit_runs.human_verified_at` 为 `NULL` | 绕过前端复核勾选框直接调用 `POST /api/v1/audits/{audit_1}/export/draft-pdf`：① `human_verified: false`；② 省略 `human_verified` 字段；③ `human_verified: "true"`（非布尔伪造，或显式拒绝）；④ 合法 `human_verified: true` | ①② 100% 返回 HTTP `422`，不返回 PDF 字节流且 `human_verified_at` 仍为 `NULL`；③ 严格类型校验拒绝非布尔真值或仅合法 `true` 放行；④ `human_verified: true` 返回 `200` PDF（含 `DRAFT REFERENCE` 水印）并持久化非空 `human_verified_at` | 导出接口未在 Pydantic/业务逻辑强制校验 `human_verified is True`，传 `false` 或省略仍返回 `200` 导出 PDF，断言返回 `422` 与 `human_verified_at is None` 失败 | `PRD §7.1` / `技术方案 §8.2` / `pages/双栏审单 §8.3, §11.3 S-06` |
| S-SEC-45 | 外部单据（Draft B/L / L/C / PO）禁以 `PARSER_FIX` 绕过只读边界洗绿 | P0 | 票次 `audit_1` 命中 `R14`（CI/PL 为 `120 CTNS`，外部 `DRAFT_BL` 为 `122 CTNS`）与 `R26`（外部 `LC` 编号不符） | 绕过前端 UI 直接调用 `POST /api/v1/audits/{audit_1}/findings/{finding_r14}/resolve`，传入 `mode="PARSER_FIX"` 并指定 `target_doc_id={draft_bl_id}` 试图把外部 Draft B/L 的 `122` 改为 `120` 以重跑洗绿（同时对 `LC` 与 `PO` 重复测试） | 后端 100% 返回 HTTP `400` 或 `422`（明确拒绝以 `PARSER_FIX` 篡改外部只读单据）；`DRAFT_BL` 的 `ExtractedPayload` 值未被改写，`R14` 仍保持 `severity="P0"`、`status="OPEN"` 未被洗绿 | `resolve` 接口未校验 `target_doc.doc_type` 是否属外部只读单据（`BL`/`LC`/`PO`），直接接受 `mode="PARSER_FIX"` 覆写并重跑将 `R14` 洗为 `PASS`，断言返回 `400/422` 且状态未转绿失败 | `PRD §3.1 FR-08` / `技术方案 §8.2` / `pages/双栏审单 §7.2, §8.2, §11.3 S-05` |
| S-SEC-46 | 外部单据禁通过 `DOCUMENT_DEFECT` 强置转绿/出草稿 PDF 及 P0 禁 `WAIVE` 绕过 | P0 | 票次 `audit_1` 存在归属外部 `DRAFT_BL` 的 P0 致命不符点 `finding_r14` | ① 调用 `POST /api/v1/audits/{audit_1}/findings/{finding_r14}/resolve`，传 `mode="DOCUMENT_DEFECT"` 且篡改 `apply_to_draft_pdf=true` 或附带 `status="PASS"`；② 调用同一接口传 `mode="WAIVE"` 企图豁免 P0 致命规则 `R14` | ① 返回 `400` 或 `422` 拒绝外部单生成草稿 PDF 或强制洗绿；② 返回 `400` 或 `422` 拒绝豁免 P0 致命规则（仅 P1 可豁免规则如 `R27` 允许 `WAIVE`）；`finding_r14` 保持异常态 | `resolve` 接口未限制外部单 `apply_to_draft_pdf` 必为 `false` 或未限制 `WAIVE` 仅允许 `severity == "P1"`，导致 P0 致命错被豁免或外部提单被标记转绿，断言失败 | `PRD §3.3` / `技术方案 §8.2` / `pages/双栏审单 §8.2, §11.3 S-05` |
| S-SEC-47 | 并发扣减票次防竞态白嫖与 110% 弹性缓冲边界强制校验 | P0 | ① Workspace A 为 `FREE` 套餐，已用 `1/2` 票（仅剩 1 票，无弹性缓冲），同时准备好 2 票待运行审单 `audit_1` 与 `audit_2`；② Workspace B 为 `EXPORTER`（40 票 + 4 票 10% 弹性缓冲），已用 `44/40` 票 | ① 并发同时发起 `POST /api/v1/audits/{audit_1}/run` 与 `POST /api/v1/audits/{audit_2}/run`；② Workspace B 发起第 45 票 `POST /api/v1/audits/{audit_45}/run`，随后对已有未擦除票次 `audit_old` 发起合法内部 CI `PARSER_FIX` 重跑 | ① 并发请求中**恰好 1 次**返回 `200` 且 `audits_used == 2`，另 1 次返回 `402` 或 `429`，绝不出现 `audits_used == 3` 超刷；② Workspace B 第 45 票被 `402/429` 阻断，而已有票次 `audit_old` 的内部解析纠偏重跑免费放行返回 `200` 且 `audits_used` 维持 `44` | 扣额采用非原子“先查后写”导致双并发均读到 `used=1` 并双双放行 `200`；或超缓冲后错误阻断同票免费纠偏重跑，断言计数与状态码失败 | `PRD §3.2, §3.1 FR-12` / `pages/新建审单 §7.2` / `pages/配额计费与隐私设置 §7.2, §8.3` |
| S-SEC-48 | 转发老板代付只读链接与 180 天存证日志零商业明文泄露 | P1 | Workspace A 已完成含敏感单价（`$18.50`）、总额（`$42,500.00`）、买家抬头（`APEX GLOBAL IMPORTS PVT LTD`）及原始文件名（`Secret_Client_CI.pdf`）的票次并执行擦除 | ① 调用 `POST /api/v1/billing/boss-pay-link` 生成代付令牌并匿名读取代付只读接口；② 冻结时钟推进 `7 天 + 1 秒` 后再次访问该代付链接；③ 调用 `GET /api/v1/settings/wipe-logs` | ① 令牌具备高熵随机性（≥32 字节安全随机/UUID 不可顺序猜测），代付页与存证日志 JSON 均严格不包含上述单价、总额、买家全称及原始敏感磁盘路径；② 超过 7 天后代付链接返回 `404`/`410` 失效 | 代付接口或存证日志误序列化了关联 `AuditRun` 的 `detail_json`/`original_filename` 商业明文，或使用自增 ID / 未校验 7 天过期时间，断言敏感词黑名单与过期拦截失败 | `pages/配额计费与隐私设置 §8.3, §10.3, §11.3 S-05` |
| S-SEC-49 | 未配置外部密钥零内部信息泄露与结构化日志脱敏 | P1 | 环境变量刻意不配置 MoR API Key / Webhook Secret 与 L2 Vision API Key；挂载测试日志捕获器收集后端 JSON 日志 | ① 请求计费能力探测与升级入口、上传纯图扫描件并尝试开启 L2；② 执行正常登录、上传含商业单价文件与单票擦除 | ① API 平滑降级返回 `checkout_mode="reservation"` / `l2_unavailable`，响应体零暴露环境变量名（如 `MOR_API_KEY`）、供应商报错码、私网 IP 或 Python Traceback；② 捕获的全部结构化日志均不含用户密码明文、JWT Cookie、Webhook Secret 及商业单价/地址明文 | 外部凭证缺失时直接抛出未捕获 `KeyError`/`500` 堆栈给前端，或请求日志把 `password`/`Cookie`/解析明文 JSON 原样打入日志，断言敏感模式零匹配失败 | `PRD §5.5, §7.2` / `技术方案 §6, §7.3` / `pages/配额计费与隐私设置 §11.3 S-03` |

---

## 4. Mock 策略

> 只 mock 外部边界，不 mock 内部单元。原则：**测真实行为，不测 mock 行为。** 全部安全鉴权、ORM 钩子、磁盘擦除与渲染沙箱均在真实测试数据库与真实临时存储目录下运行。

### 4.1 必须 Mock 的外部依赖
| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| MoR 支付平台（Paddle / Lemon Squeezy）结账与回调发送方 | 测试内以约定 `test_whsec_*` 构造完整镜像真实供应商结构的 Webhook JSON 事件体与 HMAC-SHA256 签名头；海外结账会话 API 以 stub 响应（或置未配置态测降级） | 真实外部支付网关不可在离线/CI 自动化测试中触发真实扣款 | S-SEC-12、S-SEC-42、S-SEC-43、S-SEC-49 |
| SSRF 目标外网/内网服务 | 在测试进程内启动本地环回 HTTP 探针服务（`127.0.0.1:{ephemeral_port}`）记录命中计数，用于断言零请求发出 | 禁止测试向真实公网域名或云元数据地址发请求，且需可观测证明零出站连接 | S-SEC-21、S-SEC-25 |
| 系统时钟（时间推进） | 使用 `freezegun` / 依赖注入可替换时钟提供者，精准模拟 JWT `exp` 过期、15 分钟限流冷却、7 天代付链接过期与 TTL 到期清理 | 避免测试通过 `sleep` 等待分钟/天级时间窗口 | S-SEC-29、S-SEC-30、S-SEC-40、S-SEC-48 |
| 外部 L2 视觉模型 API（OpenAI / Gemini / DeepSeek 兼容端点） | 测试环境置空密钥或以不可用错误 stub 验证优雅降级与零密钥泄露 | MVP 零外部付费视觉 API 依赖，验证离线安全降级 | S-SEC-49 |

### 4.2 禁止 Mock 的内部单元
| 单元 | 理由 |
| :--- | :--- |
| SQLAlchemy `do_orm_execute` 全局租户隔离钩子与真实 SQLite WAL（`secure_delete=ON`）/ PostgreSQL 测试库 | 被测隔离核心本身，mock ORM 或跳过真实数据库将完全掩盖漏滤 `workspace_id` 与 SQL 注入漏洞 |
| 磁盘隔离存储根目录与真实文件写入/物理删除（`unlink`） | 必须对真实临时目录校验路径穿越防护、`UUID storage_key` 与擦除后 `os.path.exists == False` |
| `argon2-cffi` 密码哈希与 `PyJWT` 签名/过期/算法校验 | 认证与加密真源，mock 它无法拦截明文存库、固定盐或 `alg:none` 漏洞 |
| `packages/doc_core` ZIP Central Directory 炸弹检测与文件魔数门禁 | 文件安全第一道防线，必须吃真实构造的二进制 ZIP/伪装文件样本跑通真检测 |
| `WeasyPrint`（或本地 `PdfRendererProtocol`）自定义白名单 `url_fetcher` | LFI/SSRF 防线核心，必须真实执行渲染与 URI 拦截，不可 stub 绕过 |
| FastAPI RBAC 守卫、CSRF/Origin 中间件、限流器、MoR HMAC 验签器、开放重定向校验、双轨纠偏与 `human_verified` 门禁 | 全部为本横切层核心被测安全逻辑，mock 等于零测试 |

> Mock 数据必须完整镜像真实响应结构（含完整 Webhook 事件信封、时间戳、事件 ID、租户与套餐字段），不能只填当前用例需要的单个字段。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序实现，每条用例走红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 → **确认失败**（失败方式与"预期失败原因"一致）
> 2. 写最小实现 → 跑 → **确认通过**
> 3. **回退实现** → 跑 → **确认再次失败**（证明不是假绿灯）
> 4. 恢复实现 → 跑 → **确认通过**

**P0 实现顺序（43 条 · 零失败硬门禁，建议按“底层底座 → 认证会话 → 越权矩阵 → 文件渲染 → 擦除与计费业务安全”五批推进）**：

1. **底层租户锁与认证基座**：
   `S-SEC-09 → S-SEC-27 → S-SEC-28 → S-SEC-30 → S-SEC-33 → S-SEC-29 → S-SEC-34 → S-SEC-31 → S-SEC-32`
2. **水平越权与垂直越权矩阵**：
   `S-SEC-01 → S-SEC-02 → S-SEC-03 → S-SEC-04 → S-SEC-05 → S-SEC-06 → S-SEC-07 → S-SEC-08 → S-SEC-10 → S-SEC-11 → S-SEC-12 → S-SEC-13 → S-SEC-14`
3. **文件安全闸门、注入与 PDF 沙箱**：
   `S-SEC-15 → S-SEC-16 → S-SEC-17 → S-SEC-18 → S-SEC-19 → S-SEC-24 → S-SEC-20 → S-SEC-21 → S-SEC-22 → S-SEC-23`
4. **原件与敏感明文擦除一致性**：
   `S-SEC-37 → S-SEC-38 → S-SEC-39 → S-SEC-40`
5. **计费防伪、复核合规与外部单只读红线**：
   `S-SEC-41 → S-SEC-42 → S-SEC-43 → S-SEC-44 → S-SEC-45 → S-SEC-46 → S-SEC-47`

**P1 实现顺序（6 条 · 纵深防御加固，同样须 100% 转绿）**：

`S-SEC-25 → S-SEC-26 → S-SEC-35 → S-SEC-36 → S-SEC-48 → S-SEC-49`
