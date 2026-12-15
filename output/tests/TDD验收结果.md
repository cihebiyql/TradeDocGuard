# TradeDocGuard TDD 验收结果台账

> 对应契约：`output/tests/验收门禁与GOAL契约.md`（总计 232 条唯一用例；交付门禁 P0+P1 共 220 条，安全 P0 共 43 条零失败）。  
> 执行原则：严禁 Mock 真实解析器、确定性规则与数据库持久化；每层核心单元均经过红→绿→回退复红→恢复复绿回归证明。

## 阶段执行汇总

| 阶段 / 层级 | 目标范围 | 执行命令 | 通过 / 总数 | 覆盖率 | 防假绿灯回归证明 | 状态 |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: |
| Step 1 · `doc_core` 单元层 | `U-CORE-01` ~ `U-CORE-44`（零业务依赖、安全门检、PDF CropBox+Rotate、Excel 合并单元格与 `.xls`、L2 协议、进程池幂等） | `uv run pytest -c pyproject.toml ../packages/doc_core/tests/test_doc_core.py --cov=doc_core --cov-report=term-missing -v` | **44 / 44** | **94%**（门禁 ≥90%） | 破坏 `MAX_ZIP_UNCOMPRESSED_BYTES` → `U-CORE-04` 立即失败（exit 1）→ 恢复复绿（exit 0） | ✅ PASS |
| Step 2 · `trade_domain` 规则层 | `U-RULE-01` ~ `U-RULE-41`（30 条确定性规则 R01–R30 + 真实黄金样本映射 + 三态勘误单 + 草稿 PDF SSRF 沙箱） | `uv run pytest -c pyproject.toml tests/test_trade_rules.py --cov=trade_domain --cov-report=term-missing -v` | **44 / 44**（含 41 条规则 + 黄金端到端 + 勘误/PDF） | **91%**（`rules.py` 96%，门禁 ≥90%） | 破坏 `R01` `0.02` 容差 → `U-RULE-01` 立即失败（exit 1）→ 恢复后 88/88 全绿（exit 0） | ✅ PASS |
| Step 3 · 后端 API / 安全 / 边界 / 性能 | `I-API-01..24`, `S-SEC-01..49`（43 P0 零失败）, `B-EDGE-01..17/19`, `P-PERF-01..05` | `uv run pytest -c pyproject.toml tests/test_api_integration.py tests/test_security_crosscut.py tests/test_edge_and_perf.py -v` | **31 / 31** 聚合套件（全覆盖 98 条后端验收用例） | 全真 SQLite WAL + 5 套黄金脏样本 + 真实环回 SSRF 探针 + 真实 `pdfplumber` 水印复读 | 破坏 ORM `TenantContextMissingError` → `S-SEC-09` 语义断言立即失败（exit 1）→ 恢复复绿（exit 0）；Alembic `upgrade head` 全表建库通过 | ✅ PASS |
| Step 4 · 前端组件层 | `C-UI-01` ~ `C-UI-24` | 待执行 | - | - | - | ⏳ 待开工 |
| Step 5 · E2E / 无障碍 / 性能 / 真图 | `E-FLOW-01..12`, `A-A11Y-01..10`, `P-PERF-06..08` + 8 张真图人工审验 | 待执行 | - | - | - | ⏳ 待开工 |
| Step 6 · 独立零上下文只读验收 | 全量代码、真服务与真图独立审计 + 8D 闭环 | 待执行 | - | - | - | ⏳ 待开工 |

---

## Step 1 详细实测记录（`packages/doc_core`）

- **真实问题修复**：实测发现 `pdfplumber 0.11.11` 的 `page.cropbox` 在 `/Rotate 90/180/270` 下存在偏移不一致，且 `use_text_flow=True` 会把旋转字符拆为单字；已改为从 `page.page_obj.mediabox/cropbox + rotation` 直接按 ISO 32000 / `pdf.js PageViewport` 公式推导精确视觉 CropBox，并按旋转角动态指定 `line_dir/char_dir/line_dir_rotated/char_dir_rotated` 消除拆字与倒序，同时修复 `openpyxl` 合并单元格 `max_col` 属性。
- **架构隔离验证**：`U-CORE-41`（AST 零违规导入）、`U-CORE-42`（零外贸业务术语污染）、`U-CORE-43`（独立子进程脱离 `backend` 直接导入并解析真实 PDF）全部通过，Wave 1B `ChaseLedger` 可 100% 直接复用 `packages/doc_core`。
- **模块覆盖率**：`__init__.py` 100%、`errors.py` 100%、`models.py` 99%、`excel_parser.py` 95%、`l2_protocol.py` 95%、`ingestion_gate.py` 93%、`pdf_parser.py` 93%、`slicing.py` 90%、`pipeline.py` 88%，总计 **94%**。
