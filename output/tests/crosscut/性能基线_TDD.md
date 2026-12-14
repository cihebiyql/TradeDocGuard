# TDD 测试设计文档：性能基线（横切层）

> 工程视角的测试设计，回答"怎么验证 TradeDocGuard 全栈性能与资源水位基线达标"。**给 Coding Agent 消费**：它按优先级从 P0 起逐条翻译成可执行测试、逐条勾绿。

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 性能基线（横切层 · L8） |
| 单元短码 | `PERF` |
| 对应上游产物 | `output/PRD详细版.md`（§6 成功度量、§8.1 主流程、§8.4 兼容性）<br>`output/技术方案.md`（§1.4 非功能性需求、§3 前端选型、§4.2 进程池隔离、§5.1 SQLite WAL、§7.5 鉴权 Range 流、§8.2 REST API 契约）<br>`output/测试决策蓝图.md`（§1 性能基线层、§2 黄金脏样本回归约束、§3 验收门禁）<br>`output/pages/阶段1_审单工作流_双栏审单与红框溯源台.md`（§2.3 页面目标、§7.2 边界与容错、§11.1 F-03/F-04、§11.2 U-01）<br>`output/pages/阶段1_公开门面_落地页与免费试跑.md`（§2.3 演示试跑响应效率）<br>`fixtures/golden/manifest.json`（`case_01_clean_tt`、`case_02_math_and_weight_trap`、`case_04_multipage_complex`） |
| 所属产品 / 模块 | TradeDocGuard / 横切层·全栈性能与资源基线 |
| 覆盖范围（横切层填） | 跨后端解析内核 `packages/doc_core`、规则引擎 `backend/trade_domain`、`ProcessPoolExecutor` 调度、SQLite WAL 持久化层、核心接口（`GET /health`、`GET /api/v1/audits`、`POST /api/v1/audits/{id}/run`、`GET /api/v1/audits/{id}/documents/{doc_id}/stream`、`GET /api/v1/demo/audit`）及前端核心路由（`/`、`/audits/[id]`、`/audits/demo`） |
| 技术栈（可选） | 后端：Python 3.11 + FastAPI 0.168 + Uvicorn 0.57 + SQLAlchemy 2.1（SQLite WAL + `secure_delete=ON`）+ `ProcessPoolExecutor` + `pytest 9.2` + `httpx 0.29` + `psutil`；前端：Next.js 16.5 + React 19.3 + `pdfjs-dist 6.5`（本地 Worker）+ Playwright 1.66 |
| 复杂度（内控判定结果，可省） | M |

---

## 2. 测试策略

### 2.1 测试优先级

> 从 PRD §6/§8 验收标准与《测试决策蓝图》§3 交付闸推导：全部 **P0 + P1** 用例 100% 转绿方可通过交付门禁，P2 作为体验与长时运行稳定性防退化基线尽力达标。性能采样默认在完成 1 次预热后连续采样（如 N=10/20）计算墙钟耗时与 P95，且每次采样必须同时校验业务结果正确性，严禁“快但算错”的假绿灯。

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| P0 | L1 三文件与 35 SKU 多页解析+校验 SLA、解析进程池隔离防事件循环阻塞、单机 5 并发无锁死与 ≤512MB 内存上限、1280×720 双栏首屏无溢出与 0 console error | `PRD §6` / `§8.4`、`技术方案 §1.4` / `§4.2` / `§5.1`、`测试决策蓝图 §1` | 直接决定核心审单链路可用性、单机 VPS 抗 OOM/抗 SQLite 锁死能力与主流办公笔记本首屏可用性，任一退化均构成阻断级故障 |
| P1 | 鉴权 PDF `Range` 分片流首字节 TTFB < 200ms、双栏证据锚点切换与 200+ 行 Excel 虚拟滚动响应 ≤ 200ms | `技术方案 §7.5`、`双栏审单台 §2.3` / `§7.2` / `§11.1 F-03/F-04` | 保障多页单证秒级取证与流畅键盘流核销体验，直接支撑“单票 3 分钟完检”核心承诺，纳入交付强制门禁 |
| P2 | 落地页免登录一键试跑演示票端到端 ≤ 2.0s 与前端连续切换文档/页码内存稳定性 | `PRD §8.1`、`落地页 §2.3`、`测试决策蓝图 §1` | 保护首次访客转化体验与长时间高频审单下的浏览器内存平稳，防止 Canvas/PDF Worker 句柄累积泄漏 |

### 2.2 不测什么

- **不测**：跨机集群海量高并发压测（如每秒百 QPS、分布式多节点负载均衡） —— 产品 MVP 为单机轻型云 VPS 服务首批 10–100 家外贸/货代工作区（单日百票级），按 `技术方案 §1.3` 与 `§5.2` 严禁反过度设计。
- **不测**：外部 L2 视觉模型 API（OpenAI / Gemini / DeepSeek）与海外 MoR（Paddle / Lemon Squeezy）第三方公网 RTT 耗时 —— 外部服务网络波动不受本仓代码控制，L2/MoR 降级与契约行为由集成契约层与边界异常层覆盖。
- **不测**：跨租户越权、ZIP 压缩炸弹安全拦截、`WeasyPrint` SSRF 防护与加密/损坏文件门检功能本身 —— 分别由 `crosscut/安全鉴权_TDD.md` 与 `crosscut/边界异常_TDD.md` 独立负责，本档仅校验合法单证的性能与资源基线。
- **不测**：30 条确定性规则 `R01–R30` 的逐条等价类与容差边界全集 —— 由 `unit/` 单元层与 `integration/` 集成层覆盖；本档仅对黄金样本输出的核心状态与预期命中规则 ID 做防作弊结果一致性断言。

---

## 3. 测试用例清单

> 每条用例三件套齐全：**ID**（`P-PERF-01` 起全局唯一，Coding Agent 勾绿锚点）+ **预期失败原因**（未实现或未达标时的具体失败方式）+ **来源**（追溯上游规范与黄金样本清单）。

### 3.1 [解析与规则引擎 SLA]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `P-PERF-01` | L1 三文件标准票次（`case_01` / `case_02`）全解析与 30 条规则校验 P95 ≤ 2.5s | P0 | 后端服务连接本地原生 SQLite（WAL 模式）并就绪，工作区配额充足；准备 `fixtures/golden/manifest.json` 中真实三文件组合 `case_01_clean_tt`（`CI_2026_001.pdf` + `PL_2026_001.xlsx` + `Draft_BL_2026_001.pdf`）与 `case_02_math_and_weight_trap`（`CI_2026_002.pdf` + `PL_2026_002.xlsx` + `Draft_BL_2026_002.pdf`），完成 1 次预热 | 交替对 `case_01` 与 `case_02` 连续执行 20 次真实端到端审单运行（上传真实文件并调用 `POST /api/v1/audits/{id}/run` 触发 `packages/doc_core` L1 解析 + `trade_domain` 30 条 `Decimal` 规则校验与结果落库），记录每次墙钟耗时 `elapsed_ms` 并计算 P95 | 20 次请求 100% 返回 `200`；实测端到端耗时 `P95 <= 2500ms`；结构化日志记录单票 `elapsed_ms`；且每次结果与 `manifest.json` 完全一致（`case_01` 为 `PASS` 且 0 异常，`case_02` 为 `FAIL` 且准确命中 `R01_LINE_ARITHMETIC`、`R09_NET_WEIGHT_EXCEEDS_GROSS`、`R14_CROSS_DOC_CARTONS_MISMATCH`） | `POST /api/v1/audits/{id}/run` 未贯通真实 L1 解析/30 条规则返回 `404/501` 或规则命中与 `manifest.json` 不符；或解析层反复重开文件/存在 N+1 逐条 SQL 提交导致 `p95_ms > 2500` 触发延迟上限断言失败 | `PRD §6` / `技术方案 §1.4` / `测试决策蓝图 §1 & §2` / `fixtures/golden/manifest.json` |
| `P-PERF-02` | 35 SKU 多页复杂票次（`case_04`）全解析与 30 条规则校验 ≤ 5.0s | P0 | 后端服务与 SQLite WAL 就绪；准备 `fixtures/golden/case_04_multipage_complex` 真实多页大表三文件（2 页 35 SKU `CI_2026_004_MultiPage.pdf`、44 行 8 列 `PL_2026_004_MultiPage.xlsx`、`Draft_BL_2026_004.pdf`），完成 1 次预热 | 连续 10 次上传 `case_04` 真实文件并调用 `POST /api/v1/audits/{id}/run` 完成全量 L1 跨页表解析、坐标归一化与 30 条确定性规则校验，记录每次墙钟耗时与 P95 | 10 次请求 100% 返回 `200`；单次最大耗时及 `P95 <= 5000ms`；每次均精确命中第 2 页第 22 行的 `R01_LINE_ARITHMETIC`（+$0.10 漂移），且返回带 `page=2` 的归一化 `PdfNormRect`（值域 `[0, 1]`）及对应 `ExcelCellRef` | 多页表格解析未按页流式处理或逐行跨单对齐退化为高复杂度循环，导致单次或 `p95_ms > 5000` 触发阈值断言失败；或跨页拼接漏行导致未命中第 2 页第 22 行 `R01_LINE_ARITHMETIC` 或缺少归一化 `PdfNormRect` | `PRD §6` / `技术方案 §1.4` / `双栏审单台 §11.1 F-04` / `fixtures/golden/manifest.json` |

### 3.2 [异步隔离与流式交付]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `P-PERF-03` | 解析进程池隔离——重解析期间 `/health` 与 `/api/v1/audits` 列表 P95 < 150ms 不被阻塞 | P0 | 单 Uvicorn Worker 运行 FastAPI，已按 `技术方案 §4.2` 配置 `ProcessPoolExecutor` 承接 CPU 密集解析任务；工作区内已存在至少 20 条历史审单票次供列表分页查询 | 异步并发触发 3 票 `case_04` 多页真实审单（`POST /api/v1/audits/{id}/run`）；在解析任务活跃执行窗口内，另一异步客户端以 50ms 间隔持续并行请求 `GET /health`（20 次）与带有效会话 Cookie 的 `GET /api/v1/audits?page=1&page_size=20`（20 次），统计两个端点的响应延迟 P95 | 3 票后台解析任务全部成功返回 `200`；解析期间全部 20 次 `GET /health` 与 20 次 `GET /api/v1/audits` 均返回 `200` 且返回有效健康状态与分页 JSON 列表，两接口响应延迟 `P95 < 150ms`，无请求超时或被挂起至解析结束后才批量返回 | 解析逻辑直接在 FastAPI `async def` 路由协程中同步执行而未卸载至 `ProcessPoolExecutor`，阻塞 asyncio 事件循环，导致解析期间 `/health` 与 `/api/v1/audits` 排队挂起至 `>= 150ms`（甚至数秒）触发 P95 断言失败；或未提供 `/health` 端点返回 `404` | `技术方案 §1.4` / `§4.2` / `§8.2` |
| `P-PERF-04` | 鉴权 PDF `Range` 分片流首字节 TTFB < 200ms 与 `206` 规范分片交付 | P1 | 已登录工作区成员拥有已上传 `case_04` 多页 PDF（`CI_2026_004_MultiPage.pdf`）以及 1 份体积约 5MB–10MB 的合法合成多页电子 PDF（处于 ≤20MB 业务上限内），持有有效 HttpOnly JWT 会话 Cookie | 以流式 HTTP 客户端（不缓冲完整响应体）连续 20 次请求 `GET /api/v1/audits/{id}/documents/{doc_id}/stream`，携带有效 Cookie 与请求头 `Range: bytes=0-4095`（及中段分片 `Range: bytes=4096-8191`），精确测量从发出请求到收到首个响应字节的 TTFB | 每次请求均返回 `206 Partial Content`；响应头必含 `Accept-Ranges: bytes`、`Content-Range: bytes 0-4095/{total_size}`（或对应分片区间）及 `Content-Length: 4096`；首字节耗时 `TTFB P95 < 200ms`；接收到的字节切片与源磁盘文件对应偏移字节 SHA-256 完全一致 | 流端点未实现 HTTP `Range` 分片读取而是全文件读入内存后返回 `200 OK`，导致状态码断言 `206` 或 `Accept-Ranges`/`Content-Range` 头断言失败；或同步阻塞磁盘读取/重复鉴权查询耗时过高导致 `ttfb_p95_ms >= 200` | `PRD §5.3` / `技术方案 §7.5` / `§8.2` / `双栏审单台 §7.2` / `§11.1 F-04` |

### 3.3 [单机并发与资源水位]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `P-PERF-05` | 单机 5 并发审单零 SQLite `database is locked` 且进程树内存峰值 ≤ 512MB | P0 | 后端以本地原生 SQLite（启用 `PRAGMA journal_mode=WAL`、`busy_timeout`、`foreign_keys=ON`、`secure_delete=ON`）与受控进程池启动；已预创建 5 个独立工作区用户（或同工作区 5 票额度充足会话），启动独立采样器每 100ms 统计后端主进程及全部 `ProcessPoolExecutor` 子进程总 RSS 内存 | 使用 5 个并发异步客户端同时发起完整审单写链路（建票 `POST /api/v1/audits` → 上传 `case_01`/`case_02`/`case_04` 真实三文件 → 执行 `POST /api/v1/audits/{id}/run` → 读取 `GET /api/v1/audits/{id}`），连续执行 2 轮（共 10 票） | 全部并发请求 100% 成功（`200`/`201`），无任意 `500` 响应；服务端异常与日志中 `database is locked` 出现次数严格为 `0`；5 个并发票次的 `RuleFinding` 落库结果彼此完全隔离且与对应黄金样本一致；整个并发周期内主进程 + 全部解析子进程总 RSS 内存峰值 `<= 512MB` | SQLite 未开启 `WAL` 或缺少合适 `busy_timeout`/锁粒度过大（如持数据库写事务跨越解析耗时），导致并发写入抛出 `sqlite3.OperationalError: database is locked` 返回 `500`；或进程池未限制 worker 上限、`pdfplumber`/`openpyxl` 句柄未及时关闭导致进程树总 RSS 超过 `512MB` 触发内存上限断言失败 | `技术方案 §1.2` / `§4.2` / `§5.1` / `测试决策蓝图 §1` |

### 3.4 [前端渲染与交互稳定性]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `P-PERF-06` | 双栏审单台 `1280×720` 首屏渲染无水平溢出且 `0 console error` | P0 | 前后端全栈真实启动（无 Mock）；已登录成员存在已跑完 `case_02` 真实文件的票次 `/audits/[id]`；Playwright Chromium 视口固定为 `1280×720`（并监听全生命周期 `console` 与 `pageerror` 事件及静态资源响应） | 导航至 `/audits/[id]` 并等待首屏红绿灯计数、左栏首条 P0 不符点卡片与右栏 `pdf.js` 真实画布及朱砂红 `PdfNormRect` 框渲染完成（随后同步校验 `/audits/demo` 只读演示态） | 首屏核心双栏内容就绪且可见；左侧导航自动折叠为 `56px` 窄轨；整页满足 `document.documentElement.scrollWidth <= document.documentElement.clientWidth`（零水平滚动溢出）；左/右栏独立纵向滚动且关键数值无截断；全过程 `console.error` 计数 `=== 0`、`pageerror` 计数 `=== 0`；本地静态 `pdf.worker.min.mjs` 请求返回 `200` 且无外部 CDN 失败请求 | 审单页未在进入时将侧栏从 `220px` 自动折叠为 `56px`，或卡片/表头缺少最小宽度约束与文本截断导致 `1280×720` 下 `scrollWidth > clientWidth` 触发水平溢出断言失败；或 `pdfjs-dist` Worker 配置错误返回 `404`、React 水合警告/运行时未捕获异常导致 `console.error` 或 `pageerror` 计数 `> 0` | `PRD §8.4` / `技术方案 §3.3` / `测试决策蓝图 §1` / `双栏审单台 §2.3` / `§7.2` / `§11.2 U-01` |
| `P-PERF-07` | 右栏证据锚点切换与 200+ 行 Excel 虚拟滚动响应 P95 ≤ 200ms | P1 | Playwright `1280×720` 打开已完成解析的 `case_04` 多页复杂票次（2 页 35 SKU PDF + 44 行 PL）及 1 票含 200 行合成明细的合法 Excel 装箱单审单台，页面已完成首屏渲染且右栏文档已完成初始化 | 在左栏连续 15 次交替点击不同不符点卡片上的 `[CI]`、`[PL]`、`[Draft B/L]` 单据徽章及按下键盘 `J` / `K` 切错，测量每次触发到右栏目标文档/页码激活且对应 `PdfNormRect` 红框或 `ExcelCellRef` 高亮单元格进入视口可见的 UI 耗时；并在 200 行 Excel 视图中执行快速纵向滚动到底部再回到顶部 | 15 次跨文档与跨页锚点切换的 UI 响应耗时 `P95 <= 200ms`；切至 PDF 第 2 页第 22 行时红框准确定位；切至 200 行 Excel 时表头行保持冻结可见且仅渲染视口虚拟行（DOM 实际挂载数据行数远小于 200，如 `<= 60` 行），切换与滚动全过程 `0 console error` | 每次点击徽章都销毁并重新下载整份 PDF 或重建 `pdf.js` 文档实例，或 Excel 预览未使用虚拟滚动一次性挂载全部数百行 DOM，导致锚点定位 P95 超过 `200ms` 触发响应断言失败，或表头未冻结/DOM 行数等于全量行数触发虚拟化断言失败 | `双栏审单台 §2.3` / `§7.2` / `§11.1 F-03 & F-04` |
| `P-PERF-08` | 落地页一键试跑演示票端到端 ≤ 2.0s 且连续切文档/切页内存平稳 | P2 | 未登录游客在 Playwright Chromium（`1280×720`）中访问公开落地页 `/`；后端就绪并提供免登录只读端点 `GET /api/v1/demo/audit`；开启 CDP `Performance.getMetrics` 读取 `JSHeapUsedSize` | 计时点击落地页「一键试跑陷阱演示票」按钮直至 `/audits/demo` 完整呈现 `R01`/`R09`/`R14` 红灯与右栏首条红框；随后在演示台内连续 20 轮循环切换 `CI` / `PL` / `Draft B/L` 标签与 PDF 页码/缩放，在每轮结束后触发 GC 并采样 `JSHeapUsedSize` | 点击试跑至 `/audits/demo` 双栏首屏红框就绪耗时 `<= 2000ms`（且 `GET /api/v1/demo/audit` 接口耗时 `< 300ms`）；20 轮连续文档与页码切换后页面无卡死、`0 console error`，且末轮相对首轮稳定基线的 `JSHeapUsedSize` 净增长 `<= 30%`（无明显 Canvas/PDF Worker 句柄泄漏） | 演示接口每次请求现场重复解析磁盘样本未做只读缓存，导致点击试跑到 `/audits/demo` 就绪耗时 `> 2000ms`；或前端切换文档/页码时未取消未完成 `pdf.js` 渲染任务或未释放旧 Canvas/对象 URL，导致 20 轮切换后 `JSHeapUsedSize` 单调递增超过 `+30%` 阈值 | `PRD §8.1` / `落地页 §2.3` / `技术方案 §8.2` / `测试决策蓝图 §1` |

---

## 4. Mock 策略

> 只 mock 外部边界，不 mock 内部单元。原则：**性能基线必须测真实解析、真实规则、真实 SQLite WAL、真实进程池与真实浏览器渲染，严禁通过 Mock 伪造耗时。**

### 4.1 必须 Mock 的外部依赖

| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| 外部 L2 视觉模型 API（OpenAI / Gemini / DeepSeek 兼容端点） | 保持未配置 Key 或测试双打显式返回 `l2_unavailable`（L1 性能基线用例全程不触发外部视觉调用） | 第三方大模型公网延迟不可控且计费，L1 确定性性能基线必须 100% 本地离线可复现 | `P-PERF-01` ~ `P-PERF-05` |
| 海外 MoR 支付网关（Paddle / Lemon Squeezy） | 本地配置禁用外网回调，由测试夹具直接初始化工作区配额表 `subscription_quotas` | 避免性能测试依赖外部支付沙箱网络连通性 | `P-PERF-01` ~ `P-PERF-05` |

### 4.2 禁止 Mock 的内部单元

| 单元 | 理由 |
| :--- | :--- |
| `packages/doc_core` L1 真实文件解析（`pdfplumber` / `openpyxl` / `xlrd` / `pypdf`） | 黄金脏样本回归红线要求吃真实 `fixtures/golden/` PDF/XLSX 文件跑真解析；Mock 解析耗时等于伪造 P95 基线 |
| `backend/trade_domain` 30 条确定性 `Decimal` 规则引擎 | 规则执行与跨单/字符 Diff 耗时本身是总 SLA 的组成部分，且须验证结果准确防“快但算错” |
| `concurrent.futures.ProcessPoolExecutor` 与 FastAPI 异步事件循环 | `P-PERF-03` 与 `P-PERF-05` 的核心被测对象，Mock 进程池或同步直调会掩盖事件循环阻塞与多进程内存峰值 |
| 本地原生 SQLite 数据库（`WAL` + `busy_timeout` + `secure_delete=ON` + `do_orm_execute` 租户锁） | 5 并发下的真实文件锁竞争（`database is locked`）只有在真实磁盘 SQLite 文件上才能暴露，严禁替换为 `:memory:` 内存库规避并发锁 |
| 后端 `Range` 流式文件读取端点与本地静态 `pdf.worker.min.mjs` + `pdfjs-dist` 渲染 | `P-PERF-04`、`P-PERF-06`、`P-PERF-07`、`P-PERF-08` 需实测真实字节分片 TTFB、真实浏览器布局与 Canvas 内存回收 |

> Mock 数据（若用于初始化测试配额/200 行合成 Excel 夹具）必须完整镜像真实数据库 Schema 与真实 `.xlsx` 结构，不能省去必要字段或跳过真实文件序列化。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序实现，每条性能用例均走红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 → **确认失败**（失败方式与"预期失败原因"一致，例如接口未实现、未启用进程池导致 `/health` 阻塞超 150ms、未开启 SQLite WAL 触发 `database is locked`、未折叠 56px 侧栏触发水平溢出）
> 2. 写最小实现/性能优化 → 跑 → **确认通过**
> 3. **回退关键实现/优化**（例如临时移除 `ProcessPoolExecutor` 卸载、关闭 SQLite `WAL`/`busy_timeout`、将 `Range` 206 回退为全量 200、取消虚拟列表或 56px 窄轨）→ 跑 → **确认再次失败**（证明性能门禁不是假绿灯）
> 4. 恢复实现 → 跑 → **确认通过**

**P0 实现顺序**：`P-PERF-01 → P-PERF-02 → P-PERF-03 → P-PERF-05 → P-PERF-06`

**P1 实现顺序**：`P-PERF-04 → P-PERF-07`

**P2 实现顺序**：`P-PERF-08`
