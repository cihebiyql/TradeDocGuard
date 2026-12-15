# TradeDocGuard TDD 验收结果台账

> **对应契约**：`output/tests/验收门禁与GOAL契约.md`（总计 **232** 条唯一用例；交付门禁 P0+P1 共 **220** 条，安全 P0 共 **43** 条零失败）。  
> **验收时间**：2026-12-15 (UTC+8)  
> **执行原则**：100% 禁 Mock 真实解析器、30 条纯 `Decimal` 确定性规则、SQLite WAL 持久化与真实 Chromium 渲染；核心层均经过「红 → 绿 → 回退复红 → 恢复复绿」回归证明，并经独立零上下文只读审计与 8D 缺陷闭环。

## 全 8 层验收汇总

| 阶段 / 层级 | 覆盖用例范围 | 真实执行命令 | 通过 / 总数 | 覆盖率 / 关键实证 | 防假绿灯回归证明 | 状态 |
| :--- | :--- | :--- | :---: | :--- | :--- | :---: |
| Step 1 · `doc_core` 解析内核 | `U-CORE-01` ~ `U-CORE-44`（零外贸依赖、安全门检、PDF CropBox+Rotate、Excel 合并格/`.xls`、L2 协议、进程池幂等） | `uv run pytest -c pyproject.toml ../packages/doc_core/tests/test_doc_core.py --cov=doc_core -v` | **44 / 44** | **94%**（门禁 ≥90%）；AST & 独立子进程零业务耦合 | 破坏 `MAX_ZIP_UNCOMPRESSED_BYTES` → `U-CORE-04` 立即 exit 1 → 恢复复绿 | ✅ PASS |
| Step 2 · `trade_domain` 30 条规则 | `U-RULE-01` ~ `U-RULE-41`（R01–R30 + 黄金样本端到端映射 + 三态勘误单 + 草稿 PDF SSRF 防火墙） | `uv run pytest -c pyproject.toml tests/test_trade_rules.py --cov=trade_domain -v` | **44 / 44** | **91%**（`rules.py` 96%、`pdf_export.py` 98%，门禁 ≥90%） | 破坏 `R01` `0.02` 容差 → `U-RULE-01` 立即 exit 1 → 恢复 88/88 全绿 | ✅ PASS |
| Step 3 · 后端 API / 安全 / 边界 / 性能 | `I-API-01..24`, `S-SEC-01..49`（43 P0 零失败）, `B-EDGE-01..20`, `P-PERF-01..05` + 审计回归锁 | `uv run pytest -c pyproject.toml tests/test_api_integration.py tests/test_security_crosscut.py tests/test_edge_and_perf.py -v` | **32 / 32**（含 1 组 8D 审计回归全锁，Python 总计 **120 / 120**） | 真 SQLite WAL + 5 套黄金样本 + 真环回 SSRF `0 hits` + 真 `pdfplumber` 水印复读 + 5 并发零锁死 | 破坏 ORM `TenantContextMissingError` → `S-SEC-09` 立即 exit 1 → 恢复复绿；Alembic `upgrade head` 通过 | ✅ PASS |
| Step 4 · 前端核心组件层 | `C-UI-01` ~ `C-UI-24`（语言币种解耦、401 保活、56px/220px 侧栏、30 规则筛选、上传门禁、双轨纠偏、级联折叠、非乐观擦除、权限隔离） | `npm run typecheck && npm test && npm run build` | **12 / 12** 聚合套件（全覆盖 24 条组件用例） | `tsc --noEmit` 0 错误；Next.js 16.5.1 Turbopack 9 路由全量生产构建成功 | 破坏 `sanitizeRedirectPath` → `C-UI-05` 开放重定向断言立即 exit 1 → 恢复复绿 | ✅ PASS |
| Step 5 · E2E / 无障碍 / 前端性能 / 真图 | `E-FLOW-01..12`, `A-A11Y-01..10`, `P-PERF-06..08` + 10 张真机截图逐张验收 | `npx playwright test --reporter=list` | **4 / 4** 端到端全栈套件（14.2s 全绿） | 真浏览器 `0 console.error`、`0 pageerror`、7 路由 `@axe-core/playwright` `color-contrast` **0 违规**、`1280×720` 与 `375×667` **0 水平溢出**、本地 `pdf.worker.min.mjs` 200 | 捕获并修复多文件并发上传创建重复草稿单竞态、公开页 401 控制台报错、未登录直访 `/masters` 误弹重登窗及 5 处实看真图视觉瑕疵 | ✅ PASS |
| Step 6 · 独立零上下文只读审计与 8D 闭环 | 独立隔离只读子代理穿透审计全仓代码、真服务与 10 张真图 | 独立子代理只读审计 + 针对性 RED→GREEN 8D 修复 + 全量 120 Python + 12 Vitest + 4 Playwright 复测 | **1 P0 + 7 P1 + 5 P2 全部闭环清零** | 补齐 `audits.py` 漏导入 `reject_dangerous_html`（P0）、`/run` 绑定主数据租户校验与快照、`CO., LTD.` 智能抬头切分、ORM `UPDATE/DELETE` 租户锁、`calibrate-columns` 外部单只读锁、CI+PL 多页草稿 PDF、`WIPED` 禁勘误、`EXPORTED` 计数与筛选 | `test_audit_remediation_p0_p1_regressions` 专测全部 P0/P1 闭环；二次逐图复验 7 张刷新截图 0 瑕疵 | ✅ PASS |

---

## 真机渲染截图人工审美复核清单（`output/tests/visual/`）

1. `01_landing_desktop_1280.png` — ✅ 桌面 1280×720 暖纸浅色基调、右侧陷阱证据卡、30 规则筛选零溢出、0 对比度违规。
2. `02_landing_mobile_375.png` — ✅ 移动端 375×667 顶栏单行不折行、`7-Day Auto-Wipe` 不截断、首屏 CTA 完整可见、0px 横向溢出。
3. `03_login_1280.png` — ✅ `?from=demo` 回流引导自动激活注册 Tab，全卡片一屏完整可见。
4. `04_audits_list_1280.png` — ✅ 220px 展开侧栏、单行唯一状态徽章、`All (1)` 与 `Exported (1)` 精确闭环、搜索图标零重叠。
5. `05_audits_new_1280.png` — ✅ 真实 `case_02` 三文件 L1 OK、单证类型下拉零截断、底部 7 天自动擦除承诺条清晰。
6. `06_workbench_demo_pdf_1280.png` — ✅ 56px 自动收起窄侧栏、45/55 双栏、真实 `pdf.js` 矢量发票 + 按单归属过滤的 `R01`/`R14`/`R17`/`R22` 朱砂红框（零遮挡上一行文字）、干净可读跨单摘要与 A1 锚点胶囊。
7. `07_workbench_excel_1280.png` — ✅ 点击 `R09` 秒切 `2. PL` 标签并横纵双轴自动居中高亮红框 `410`（`Packing List!G10`）、左侧 `#` 行号列冻结可见。
8. `08_masters_1280.png` — ✅ 切回 220px 宽侧栏、沉淀抬头完整保留 `NINGBO PRECISION FASTENERS CO., LTD.` 零截断。
9. `09_settings_1280.png` — ✅ 美元区报价锁死、Enterprise 口径对齐 PRD（600 票 / 500 L2 页）、单屏实心 `--accent` 按钮遵循 `DESIGN.md` ≤2 纪律、180 天存证日志可查。
10. `10_wiped_receipt_1280.png` — ✅ `R01` 轨道 A 免费纠偏转绿、原件安全擦除后右栏切换 180 天 SHA-256 存证回执（标准 UTC 时间戳）、`Amendment List` 与 `Draft PDF` 全部锁定禁用。
