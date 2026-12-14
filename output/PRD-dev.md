# TradeDocGuard · 研发速查规格（PRD-dev）

> 面向全栈实现与 TDD 编写的紧凑工程契约；完整细节见 `output/PRD详细版.md`。

## 1. 模块切分（强制单向依赖）
- `packages/doc_core/`（**严禁导入任何外贸业务代码，Wave 1B ChaseLedger 直接复用**）：
  - `ingestion_gate.py`：魔数检验、ZIP 压缩炸弹防线（展开 ≤50MB、文件 ≤200）、加密/损坏/无文本层检测；
  - `extractors.py`：L1 `pdfplumber`（归一化 `PdfNormRect` 相对 CropBox & Rotate）+ `openpyxl`/`xlrd`（合并单元格前向填充、未缓存公式拦截、`ExcelCellRef`）；
  - `l2_protocol.py`：可插拔扫描件视觉/OCR 接口（需显式授权，输出置信度）。
- `backend/trade_domain/`：
  - `mapper.py`：异构文档块/表 → 统一 `TradeDocumentSchema`（含列映射校准与模板指纹记忆）；
  - `rules.py`：30 条纯 `Decimal` 确定性规则 `R01–R30`（含分层容差、UCP 600 实务开关、双层实体 Diff）；
  - `amendment.py`：EN / 中文 / 双语三态勘误单生成器 + 分级品牌页脚；
  - `pdf_export.py`：带 `DRAFT REFERENCE` 水印的 CI/PL PDF 生成（强制白名单 `url_fetcher` 禁 `file://` 与外网）。
- `backend/app/`：FastAPI API、Argon2id + HttpOnly JWT、SQLAlchemy `do_orm_execute` 强制 `workspace_id` 租户隔离、鉴权 PDF 流式分片端点（`Accept-Ranges: bytes`）、原件删除 + `ExtractedPayload` 明文擦除 + 180 天 SHA-256 存证、MoR Webhook 验签适配层。
- `frontend/`：Next.js (App Router, TypeScript strict) + Tailwind + `pdfjs-dist` + `next-intl`（7 页 MVP；审单台自动 56px 窄侧栏 + `J/K`/`Space` 键盘流 + 401 页内重登保活）。

## 2. 必过核心闸门
1. 全部 30 条规则 `R01–R30` 必须有对应单测 + `fixtures/golden/` 真实文件端到端集成测试（禁 Mock 解析结果）。
2. 安全层 P0 零失败：跨 Workspace 水平越权、Member 垂直越权、ZIP 炸弹、WeasyPrint `file://`/SSRF、未鉴权 PDF 访问均必须 100% 被拦截。
3. 导出草稿 PDF 前必须校验 `human_verified_at` 留痕；原件删除后 `ExtractedPayload` 敏感字段置空、磁盘文件不存在、仅留 180 天脱敏哈希存证。
