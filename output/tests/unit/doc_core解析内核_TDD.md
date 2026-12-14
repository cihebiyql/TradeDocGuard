# TDD 测试设计文档：doc_core 解析内核

> 工程视角的测试设计，回答"怎么验证 `packages/doc_core/` 解析内核行为正确"。**给 Coding Agent 消费**：按优先级从 P0 起逐条翻译为 `pytest` 可执行测试并逐条勾绿。
>
> **禁 Mock 实证红线**：本单元全部核心解析与门禁测试**严禁 Mock 真实解析器（`pdfplumber`、`openpyxl`、`xlrd`、`pypdf`、`zipfile`）及其解析输出**，必须直接消费 `fixtures/golden/` 下真实 PDF/XLSX 文件以及由真实底层库构造的二进制测试夹具。

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 单元（L1） |
| 单元短码 | `CORE`（用例编号 `U-CORE-01` ~ `U-CORE-44`） |
| 对应上游产物 | `output/PRD详细版.md`（§0, §3.1 FR-04/FR-05, §3.2, §4.2, §5, §7.3, §8.2, §8.5, §10）、`output/技术方案.md`（§1.2, §1.4, §2, §4.2, §6, §7.4, §8.3）、`output/测试决策蓝图.md`（§1–§3）、`output/pages/阶段1_审单工作流_新建审单与上传瞬检.md`（§5.1, §7.2, §8.2, §8.3）、`output/pages/阶段1_审单工作流_双栏审单与红框溯源台.md`（§2.3, §5.1）、`fixtures/golden/manifest.json` |
| 所属产品 / 模块 | TradeDocGuard / `packages/doc_core/`（零业务依赖共享文档解析内核，同步复用至 Wave 1B `ChaseLedger`） |
| 覆盖范围（横切层填） | 非横切层（模块级单元；支撑全部文档准入、PDF/Excel L1 解析与坐标归一、L2 视觉协议适配与架构解耦边界） |
| 技术栈（可选） | Python 3.11 + `uv` + `pytest 9.2.0` + `pdfplumber 0.11.11` + `openpyxl 3.1.5` + `xlrd` + `pypdf 7.3.1` + `Pydantic 2.14.4` |
| 复杂度 | L |

---

## 2. 测试策略

### 2.1 测试优先级

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| **P0** | 安全与格式门禁（魔数检验、ZIP 压缩炸弹 50MB/200 条目、单文件 20MB、加密/损坏/零文本层扫描 PDF）、L1 真实 PDF 跨页表与 `PdfNormRect`（含 CropBox 与 90°/180°/270° 旋转归一）、L1 Excel（`.xlsx`/`.xls`）合并格前向填充与未缓存公式拦截、`L2VisionProtocol` 显式授权与离线/异常降级、`packages/doc_core/` 零外贸依赖架构断言 | `PRD §3.1 FR-04/FR-05`、`PRD §5`、`PRD §7.3/§8.5`、`技术方案 §4.2/§6`、`测试决策蓝图 §2/§3` | 决定解析准确性、红框坐标零偏移、防 OOM/恶意文件安全底线与共享底座复用使命，须 100% 转绿且核心 P0 覆盖率 ≥ 90% |
| **P1** | 空文件/空白页/ZIP Slip/路径穿越容错、页码区间与多 Sheet 切分验证、非法状态绕过门禁拦截、CropBox+旋转复合叠加、非连续表格防误拼、Excel 浮点/日期/公式错误值保真、稀疏空样式尾行裁剪、L2 畸形响应与按页切片控制、多进程并发确定性 | `pages/新建审单与上传瞬检 §7.2/§8.2`、`技术方案 §1.4/§4.2/§6`、`测试决策蓝图 §3` | 封堵真实脏单证高频边界与并发确定性漏洞，属于交付门禁（全部 P0 + P1 转绿 = 交付） |
| **P2** | `PdfNormRect` 微小字形越界安全夹紧、`ExcelCellRef` 多字母列 A1 格式化（`Z`/`AA` 与含空格表名）、L2 低置信度统计摘要 | `PRD §10`、`pages/双栏审单与红框溯源台 §5.1`、`技术方案 §6` | 提升极端排版的健壮性与溯源展示友好度，P0/P1 全绿后补齐 |

### 2.2 不测什么

- **不测**：30 条确定性外贸规则 `R01–R30`、异构外贸字段语义映射（CI/PL/Draft B/L/L/C 字段抽取）与字符级实体 Diff —— 属于 `backend/trade_domain/`，由独立领域规则单元 TDD 负责。
- **不测**：FastAPI HTTP 上传路由（状态码 `422/401/403`）、月度票次/L2 页额数据库扣减原子性、SQLAlchemy `workspace_id` 多租户拦截与磁盘物理擦除 —— 由集成契约层（`I`）与安全鉴权层（`S`）负责。
- **不测**：前端 `pdf.js` 画布渲染、Excel 虚拟表格冻结表头交互与红框点击跳转 —— 由组件层（`C`）与 E2E 业务流层（`E`）负责。
- **不测**：调用真实外部付费视觉大模型 API（OpenAI/Gemini/DeepSeek 实时联网推理）—— 单元测试仅测 `L2VisionProtocol` 契约、授权闸、超时/畸形/未配置降级与字段标注，真实网络隔离于边界 Stub。
- **不测**：端到端单票 SLA（3 文件 ≤ 2.5s / 35 SKU ≤ 5s）压测 —— 由性能基线层（`P`）负责。

---

## 3. 测试用例清单

### 3.1 `ingestion_gate` 安全门禁、魔数检验、压缩炸弹与文件探测

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-CORE-01 | 合规黄金 PDF 与 XLSX 全量通过门禁并抽取元数据 | P0 | 直接读取 `fixtures/golden/case_01_clean_tt/` 真文件：`CI_2026_001.pdf`（2907B, 1 页, 769 字符）、`PL_2026_001.xlsx`（5441B, 11×8, Sheet `Packing List`）、`Draft_BL_2026_001.pdf`（2579B, 1 页, 785 字符） | 依次调用 `ingestion_gate.inspect_file()` | 3 份文件均返回 `gate_status="PASSED_L1"` 与 `gate_error_code=None`；正确回填 64 位小写十六进制 `sha256_hash`、PDF `page_count=1`、XLSX `sheet_names=["Packing List"]` 且 `extracted_text_chars` 与真文件匹配（769 / 785） | `ingestion_gate.inspect_file()` 未实现或缺少 PDF/XLSX 元数据探测逻辑，调用抛 `ImportError`/`NotImplementedError`，或返回 `gate_status=None`、`sheet_names=[]`、`sha256_hash=""` | `PRD §3.1 FR-04/FR-05`；`技术方案 §4.2`；`fixtures/golden/manifest.json (case_01_clean_tt)` |
| U-CORE-02 | 文件魔数一致性校验（合规 `.xls` OLE2 放行 vs 伪装后缀拦截） | P0 | 准备 3 份二进制输入：① 合法 BIFF8 `.xls`（文件头 `\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1`）；② HTML/脚本文本改名为 `fake.pdf`；③ 纯文本改名为 `spoof.xlsx` | 依次调用 `ingestion_gate.inspect_file()` | ① 魔数匹配 OLE2 并通过格式校验；② 与 ③ 在调用任何底层解析库前即返回 `gate_status="BLOCKED"`、`gate_error_code="INVALID_MAGIC_OR_FORMAT"` | 门禁仅按文件名后缀分支而未校验文件头魔数（`%PDF-`、`PK\x03\x04`、OLE2），导致 `fake.pdf`/`spoof.xlsx` 逃逸魔数检查并落入底层解析器抛出未捕获异常 | `PRD §5.1`；`pages/新建审单与上传瞬检 §8.2`；`技术方案 §4.2` |
| U-CORE-03 | 扩展名白名单强拦截（拒绝 `.exe`/`.csv`/`.docx`/`.zip`） | P0 | 将合法 `CI_2026_001.pdf` 字节分别命名为 `invoice.exe` 与 `invoice.zip`，另准备标准 `packing.csv` 与 `quote.docx` | 依次调用 `ingestion_gate.inspect_file()` | 4 份文件全部被拒绝，返回 `gate_status="BLOCKED"`、`gate_error_code="UNSUPPORTED_EXTENSION"` | 未强制执行 `{".pdf", ".xlsx", ".xls"}` 扩展名白名单或仅靠魔数放行了改名为 `.exe` 的 PDF 载荷 | `PRD §5.1`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-04 | ZIP 压缩炸弹防线 — 展开体积边界（精确 50MB 放行 vs 50MB+1B 拦截） | P0 | 使用 `zipfile` 构造两份合法 `.xlsx` 压缩包（高压缩比全零内容，压缩体积 <100KB）：A 内部所有条目 `file_size` 总和精确为 `50 * 1024 * 1024` 字节；B 总和为 `50 * 1024 * 1024 + 1` 字节 | 调用 `ingestion_gate.inspect_file()` 执行解压前门检 | A 通过 ZIP 体积阈值校验（不触发 `ZIP_BOMB`）；B 仅通过读取 ZIP Central Directory 元数据即拦截，返回 `gate_status="BLOCKED"`、`gate_error_code="ZIP_BOMB_SIZE_EXCEEDED"`，且未触发任何成员解压读取 | 未在解压前扫描 `ZipFile.infolist()` 汇总展开体积，或误用严格 `<` 导致精确 50MB 被误杀，导致 B 直接传入 `openpyxl` 解压或未返回 `ZIP_BOMB_SIZE_EXCEEDED` | `PRD §3.1 FR-04`；`PRD §5.1`；`技术方案 §1.2/§4.2` |
| U-CORE-05 | ZIP 压缩炸弹防线 — 内部条目数边界（精确 200 条目放行 vs 201 条目拦截） | P0 | 使用 `zipfile` 构造两份 `.xlsx` 容器（展开总大小均 <1MB）：A 含精确 `200` 个 ZIP 条目；B 含 `201` 个 ZIP 条目 | 调用 `ingestion_gate.inspect_file()` | A 通过条目数上限检查；B 在解压前立即拦截，返回 `gate_status="BLOCKED"`、`gate_error_code="ZIP_BOMB_TOO_MANY_ENTRIES"` | 门禁未检查 `len(zf.infolist()) <= 200` 或边界写为 `<= 201`，导致 201 条目压缩包逃逸门禁 | `PRD §3.1 FR-04`；`PRD §5.1`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-06 | 加密 PDF 精准拦截（直连 `case_05` 真文件） | P0 | 直接读取 `fixtures/golden/case_05_corrupt_and_scanned/CI_encrypted.pdf`（2798B，已密码加密） | 调用 `ingestion_gate.inspect_file()` | 返回 `gate_status="BLOCKED"`、`gate_error_code="ENCRYPTED_PDF"`，不抛未捕获 `FileNotDecryptedError`，不调用 `pdfplumber` 文本抽取 | 未先以 `pypdf.PdfReader.is_encrypted` 检测加密态，直接传入 `pdfplumber.open()` 抛底层密码异常或错误归类为 `CORRUPT_PDF` | `PRD §8.2`；`fixtures/golden/manifest.json (case_05_corrupt_and_scanned)`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-07 | 截断损坏 PDF 精准拦截（直连 `case_05` 真文件） | P0 | 直接读取 `fixtures/golden/case_05_corrupt_and_scanned/PL_corrupt.pdf`（50B，含 `%PDF-1.7` 头部但主体截断） | 调用 `ingestion_gate.inspect_file()` | 识别结构损坏并优雅返回 `gate_status="BLOCKED"`、`gate_error_code="CORRUPT_PDF"`，不向外泄漏裸 `PdfStreamError`/`PDFSyntaxError` | 仅校验 `%PDF-` 魔数而未打开校验页树与交叉引用表，导致误判 `PASSED_L1` 或向上抛未捕获解析异常 | `PRD §8.2`；`fixtures/golden/manifest.json (case_05_corrupt_and_scanned)`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-08 | 零文本层纯图扫描 PDF 识别与 L2 分流标记（直连 `case_05` 真文件） | P0 | 直接读取 `fixtures/golden/case_05_corrupt_and_scanned/Draft_BL_scanned_no_text.pdf`（55100B，1 页，0 有效文本字符） | 调用 `ingestion_gate.inspect_file()` | 返回 `gate_status="SCANNED_PENDING"`、`gate_error_code="NO_TEXT_LAYER_REQUIRES_L2_OCR"`、`page_count=1`、`extracted_text_chars=0`、`requires_l2=True`（保持非 `BLOCKED` 以支持跳过或显式授权 L2） | 未检测 `pdfplumber` 提取字符数或将 0 文本扫描件误放行为 `PASSED_L1`（产出空文档）或误判为 `CORRUPT_PDF` | `PRD §8.2`；`技术方案 §6`；`fixtures/golden/manifest.json (case_05_corrupt_and_scanned)` |
| U-CORE-09 | 单文件字节上限边界值校验（精确 20MB 放行 vs 20MB+1B 拦截） | P0 | 准备两份合法结构 PDF 字节流：A 精确 `20 * 1024 * 1024` 字节；B 为 `20 * 1024 * 1024 + 1` 字节 | 调用 `ingestion_gate.inspect_file()` | A 通过体积门检进入格式探测；B 在解析前立即拦截，返回 `gate_status="BLOCKED"`、`gate_error_code="FILE_TOO_LARGE"` | 缺少 20MB 前置大小检验，或使用 `<` 误杀精确 20MB 边界样本，或未返回 `FILE_TOO_LARGE` 错误码 | `PRD §5.1`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-10 | 空文件、截断 ZIP、ZIP Slip 路径穿越与恶意文件名防御 | P1 | 准备 4 份异常输入：① 0 字节 `empty.pdf`；② 仅 64B 截断的 `PK\x03\x04` 损坏 `.xlsx`；③ 含内部条目 `../../evil.xml` 的 ZIP Slip `.xlsx`；④ 文件名为 `../../etc/passwd.pdf` 的合规 PDF 字节流 | 依次调用 `ingestion_gate.inspect_file()` | ① 返回 `BLOCKED`（`EMPTY_FILE`）；② 返回 `BLOCKED`（`CORRUPT_ARCHIVE`）；③ 解压前拦截返回 `BLOCKED`（`ZIP_PATH_TRAVERSAL`）；④ 剥离目录路径仅保留安全文件名或拒绝路径分隔符，绝不读写外部磁盘路径 | 未显式处理 0 字节、捕获 `zipfile.BadZipFile` 或校验 `ZipInfo.filename` 中的 `..`/绝对路径，导致抛未捕获异常或存在路径穿越漏洞 | `PRD §5.1`；`技术方案 §7.5`；`测试决策蓝图 §1` |
| U-CORE-11 | 仅含不可见空白字符的扫描 PDF 防欺骗检测 | P1 | 构造真实 1 页 PDF，内嵌一张全页光栅图且文本层仅写入 12 个空格与换行符（`strip()` 后 0 可见字符） | 调用 `ingestion_gate.inspect_file()` | 剔除空白后判定有效文本字符为 `0`，准确返回 `gate_status="SCANNED_PENDING"`、`gate_error_code="NO_TEXT_LAYER_REQUIRES_L2_OCR"` | 字符探测直接判定 `len(text) > 0` 未执行空白字符清理，导致纯空白层扫描件被误判为 `PASSED_L1` | `技术方案 §6`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-12 | PDF 页码切分范围校验（单页、多段、越界、倒序与重叠拦截） | P1 | 针对 `total_pages=5` 的 PDF，测试 6 组切分输入：① `"2"`；② `["1-2", "3-5"]`；③ `"5-2"`（倒序）；④ `"0-2"`（非正页码）；⑤ `"4-6"`（超总页数）；⑥ `["1-3", "3-5"]`（第 3 页重叠） | 调用 `doc_core.slicing.parse_and_validate_page_ranges()` | ① 解析为 `[2]`；② 解析为 `[[1, 2], [3, 4, 5]]` 且有效页数合计 `5`；③④⑤⑥ 分别抛出结构化 `InvalidPageRangeError`（携带 `REVERSED_RANGE`、`OUT_OF_BOUNDS`、`OVERLAPPING_RANGES` 码） | 未实现页码解析与重叠检验器，或仅用简单字符串分割放行倒序/0 页/重叠区间，导致下游切页 `IndexError` 或重复计页 | `PRD §3.1 FR-04`；`pages/新建审单与上传瞬检 §7.2/§8.2` |
| U-CORE-13 | 非法状态迁移拦截 — 禁止对 `BLOCKED` 门禁结果强行调用 L1 解析器 | P1 | 对 `CI_encrypted.pdf` 与 `PL_corrupt.pdf` 运行 `ingestion_gate.inspect_file()` 得到 `gate_status="BLOCKED"` 的 `GateReport` | 绕过上层流转直接将该 `GateReport` 传入 `doc_core.pdf_parser.parse_pdf()` | 解析入口立刻拒绝对已拦截文件执行解析，抛出 `GateRejectionError` 并携带原始 `gate_error_code`，绝不强行打开文件或静默输出空文档 | `parse_pdf()` 未前置校验 `GateReport.gate_status`，导致非法状态绕过门禁直接触发底层崩溃或伪成功空输出 | `PRD §4.2 状态机`；`技术方案 §4.2` |

### 3.2 `pdfplumber` L1 解析、跨页表拼接与 `PdfNormRect` 坐标归一化

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-CORE-14 | 单页黄金 PDF 真实全文与表格抽取（`case_01` CI/BL 与 `case_03` L/C） | P0 | 直接读取 `fixtures/golden/case_01_clean_tt/CI_2026_001.pdf`、`Draft_BL_2026_001.pdf` 与 `fixtures/golden/case_03_lc_entity_date_drift/LC_MT700_2026_003.pdf` | 使用真实 `pdfplumber` 执行 `doc_core.pdf_parser.parse_pdf()` | 返回标准 `ParsedDocument`（`parse_tier="L1"`）；CI 准确抽出 8 行元信息表与 2 数据行 + 1 `TOTAL` 行（含 `"11,250.00"`、`"15,450.00"`）；B/L 准确抽出 14 行键值表；L/C 抽出 10 行 MT700 键值表；所有文本块与单元格均携带非空 `PdfNormRect` 锚点 | `parse_pdf()` 未接入真实 `pdfplumber` 表格/词元提取或未绑定单元格坐标框，导致输出表格为空、数值丢失或 `anchor is None` | `PRD §3.1 FR-05`；`技术方案 §4.2`；`fixtures/golden/manifest.json (case_01, case_03)` |
| U-CORE-15 | 多页 PDF 跨页表无缝拼接与重复表头去重（直连 `case_04` 35-SKU 真文件） | P0 | 直接读取 `fixtures/golden/case_04_multipage_complex/CI_2026_004_MultiPage.pdf`（2 页，35 行 SKU 跨页分布，第 2 页带有 `repeatRows=1` 重复表头） | 调用 `doc_core.pdf_parser.parse_pdf()` 开启跨页表格拼接 | ① 跨页拼接后的主明细逻辑表精确包含 `35` 条连续数据行（Line `1`–`35`）+ `1` 条 `TOTAL` 行，第 2 页重复表头被自动识别去重（不成为脏数据行）；② 第 22 行（`SKU-022`）保留其真实物理页码 `page=2` 及对应精确金额文本与第 2 页 `PdfNormRect` 框 | 未实现跨页表列数与重复表头指纹匹配拼接，导致两页表被拆成两张孤立表、重复表头混入数据行使行数变 36，或拼接后把第 2 页行锚点误覆写为 `page=1` | `PRD §3.1 FR-05`；`技术方案 §4.2`；`fixtures/golden/manifest.json (case_04_multipage_complex)` |
| U-CORE-16 | `PdfNormRect` 标准直立页（Rotate=0, CropBox=MediaBox）归一化 `[0, 1]` 精度验证 | P0 | 直接读取 `fixtures/golden/case_02_math_and_weight_trap/CI_2026_002.pdf`（A4 直立，`Rotate=0`），定位目标数字 `"18,550.00"` 与顶部标题 `"COMMERCIAL INVOICE"`、底部 `"TOTAL"` | 调用 `doc_core.pdf_parser.parse_pdf()` 提取对应 `PdfNormRect(page, x0, y0, x1, y1)` | 满足 `page == 1`、`0.0 <= x0 < x1 <= 1.0`、`0.0 <= y0 < y1 <= 1.0`；坐标系与 `pdf.js` 视觉左上原点一致（标题 `y0` 严格小于 `"18,550.00"` 的 `y0`，后者严格小于 `"TOTAL"` 的 `y0`），反算绝对 pt 坐标误差 `<= 1e-4` | 坐标未除以页宽高归一化（返回 >1.0 的 pt 值），或直接暴露 PDF 原生左下原点坐标系导致 `y0/y1` 上下倒置 | `PRD §10 术语表`；`技术方案 §1.2/§4.2`；`pages/双栏审单与红框溯源台 §5.1` |
| U-CORE-17 | `PdfNormRect` 非零 `CropBox` 裁剪偏移归一化验证 | P0 | 用 `reportlab` + `pypdf` 生成真实 1 页 PDF：`MediaBox=[0, 0, 612, 792]`、`CropBox=[72, 100, 540, 700]`（可视裁剪区 468×600 pt），在已知点位绘制特征词元 `"CROP-ANCHOR-01"` | 调用 `doc_core.pdf_parser.parse_pdf()` 提取 `"CROP-ANCHOR-01"` 的 `PdfNormRect` | 归一化严格扣除 `CropBox` 左下原点偏移 `(72, 100)` 并除以裁剪宽高 `(468, 600)`，计算结果与理论视觉归一化坐标误差 `<= 0.005`，不按 `MediaBox` 缩放 | 归一化逻辑直接使用 `MediaBox` 宽高且忽略 `CropBox` 偏移量，导致实测 `x0`/`y0` 相对理论视口坐标偏移超过 10% | `PRD §10 术语表`；`技术方案 §4.2`；`pages/双栏审单与红框溯源台 §2.3` |
| U-CORE-18 | `PdfNormRect` 90° 顺时针旋转页（`/Rotate 90`）旋转矩阵归一化验证 | P0 | 基于 `CI_2026_001.pdf` 使用 `pypdf` 施加真实 `/Rotate 90` 旋转生成宽版面 PDF，确认顶部标题 `"COMMERCIAL INVOICE"` 在顺时针 90° 视觉视口中移至右侧区域 | 调用 `doc_core.pdf_parser.parse_pdf()` 提取特征词元 `PdfNormRect` | 施加 90° 旋转矩阵后所有框均满足 `0.0 <= x0 < x1 <= 1.0`、`0.0 <= y0 < y1 <= 1.0`；原顶部标题归一化后 `x0 > 0.70`，且视觉纵横宽高已正确互换，映射误差 `<= 0.005` | 未读取页面 `/Rotate` 属性或旋转矩阵符号错误，导致 90° 旋转页锚点仍落在原竖版顶部（`y0 < 0.15`）而非视觉右侧 | `PRD §10 术语表`；`技术方案 §4.2` |
| U-CORE-19 | `PdfNormRect` 270°（`/Rotate 270`）与 180°（`/Rotate 180`）旋转矩阵归一化验证 | P0 | 分别基于真实单页 PDF 使用 `pypdf` 生成 `/Rotate 270` 与 `/Rotate 180` 两份真实测试文件 | 调用 `doc_core.pdf_parser.parse_pdf()` 提取特征词元 `PdfNormRect` | `/Rotate 270` 下原顶部标题映射至视觉左侧区域（`x1 < 0.30`）且满足 `x0 < x1`、`y0 < y1`；`/Rotate 180` 下原顶部标题映射至视觉底部区域（`y0 > 0.70`）且与原坐标满足中心对称 `x'_0 ≈ 1 - x_1`、`y'_0 ≈ 1 - y_1`（误差 `<= 0.005`） | 仅硬编码处理 `Rotate=90` 漏掉 180°/270°，或旋转后未对矩形角点重排 `min/max` 导致输出 `x0 > x1` 或负高度矩形 | `技术方案 §4.2`；`PRD §10 术语表` |
| U-CORE-20 | `CropBox` 非零偏移与 `90°/270°` 旋转复合叠加归一化验证 | P1 | 构造同时具有非零 `CropBox=[40, 50, 540, 750]` 与 `/Rotate 90`（及另一份 `/Rotate 270`）的真实 PDF，在 `CropBox` 正几何中心绘制 `"CENTER-MARK"` | 调用 `doc_core.pdf_parser.parse_pdf()` 提取 `"CENTER-MARK"` 的 `PdfNormRect` | 90° 与 270° 两份样本的中心点 `((x0+x1)/2, (y0+y1)/2)` 均落在 `(0.50, 0.50)` 容差 `±0.02` 内，且四角严格落于 `[0, 1]` | 先按 `MediaBox` 旋转再扣减 `CropBox` 或旋转后未互换裁剪宽高，导致复合变换中心点大幅偏移 | `技术方案 §4.2`；`pages/双栏审单与红框溯源台 §2.3` |
| U-CORE-21 | PDF 按页码范围切片抽取保持原始物理页号 | P1 | 直接读取 `fixtures/golden/case_04_multipage_complex/CI_2026_004_MultiPage.pdf`（共 2 页），传入 `page_range="2-2"` | 调用 `doc_core.pdf_parser.parse_pdf(page_range="2-2")` | 仅返回第 2 页行项目（不含第 1 页 `SKU-001`），且所有返回文本与单元格的 `PdfNormRect.page` 保持原始物理页号 `2`（绝不重置为 `1`） | 切片遍历时误用 `enumerate(sliced_pages, start=1)` 覆盖页码，导致前端依据锚点跳页时错跳第 1 页 | `PRD §3.1 FR-04`；`pages/新建审单与上传瞬检 §7.2/§8.2` |
| U-CORE-22 | 同页异构表格防误拼接（2 列元信息表 vs 7 列明细表隔离） | P1 | 直接读取 `fixtures/golden/case_04_multipage_complex/CI_2026_004_MultiPage.pdf`（第 1 页先后包含 2 列元信息表与 7 列 SKU 明细表，第 2 页续接 7 列 SKU 表） | 调用 `doc_core.pdf_parser.parse_pdf()` | 第 1 页 2 列元信息表保持独立（8 行 2 列），仅第 1 页与第 2 页的 7 列明细表拼接为 1 张逻辑表，绝不发生跨构误拼 | 拼接算法粗暴合并全部表格未核对列数与表头结构，导致 2 列表与 7 列表错位混排 | `PRD §3.1 FR-05`；`技术方案 §4.2` |
| U-CORE-23 | 字形边界框轻微溢出 `CropBox` 时的 `[0, 1]` 安全夹紧 | P2 | 构造真实 PDF，令页面边缘某字符字形 bbox 左端轻微超出 `CropBox` 2pt（未夹紧时 `x0 = -0.004`） | 调用 `doc_core.pdf_parser.parse_pdf()` | 输出 `PdfNormRect` 自动夹紧至合法闭区间 `0.0 <= x0 <= x1 <= 1.0` 与 `0.0 <= y0 <= y1 <= 1.0`，整份文档正常完成解析无校验崩溃 | 归一化结果未执行 `max(0.0, min(1.0, v))` 夹紧，导致 Pydantic `ge=0.0, le=1.0` 约束抛出 `ValidationError` 中断解析 | `PRD §10 术语表`；`技术方案 §4.2` |

### 3.3 `openpyxl`/`xlrd` 表格解析、合并单元格前向填充、未缓存公式拦截与 `ExcelCellRef`

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-CORE-24 | 黄金 `.xlsx` 真实解析与 `ExcelCellRef(sheet, row, col)` 精确坐标溯源 | P0 | 直接读取 `fixtures/golden/case_02_math_and_weight_trap/PL_2026_002.xlsx`（11×8，Sheet `Packing List`）与 `case_04_multipage_complex/PL_2026_004_MultiPage.xlsx`（44×8） | 使用真实 `openpyxl` 执行 `doc_core.excel_parser.parse_excel()` | 准确抽出全部有效行及单元格原值；`PL_2026_002.xlsx` 第 10 行净重 `420.5` 锚点精确为 `ExcelCellRef(sheet="Packing List", row=10, col=6)`、毛重 `410.0` 为 `(row=10, col=7)`、第 11 行总箱数 `122` 为 `(row=11, col=5)`；44 行多页箱单零漏行 | `parse_excel()` 未集成真实 `openpyxl` 或行列下标采用 0-based 未转 1-based，导致单元格坐标偏移或缺失 `sheet` 名 | `PRD §3.1 FR-05`；`技术方案 §4.2`；`fixtures/golden/manifest.json (case_02, case_04)` |
| U-CORE-25 | 合并单元格前向填充（纵向、横向与二维矩形区块） | P0 | 使用 `openpyxl` 构造真实 `.xlsx`，包含：① 纵向合并 `A2:A4`（主格值 `"BATCH-01"`）；② 横向合并 `B1:D1`（主格值 `"MEASUREMENTS"`）；③ 矩形合并 `E5:F6`（主格值 `"PALLET-X"`） | 调用 `doc_core.excel_parser.parse_excel()` | ① `A2`/`A3`/`A4` 均前向填充为 `"BATCH-01"`，`B1`/`C1`/`D1` 均为 `"MEASUREMENTS"`，`E5`/`E6`/`F5`/`F6` 均为 `"PALLET-X"`；② 被填充子格均标明 `is_merged_fill=True` 与主格坐标 `merged_origin=ExcelCellRef(sheet, origin_row, origin_col)`，同时保留自身精确 `ExcelCellRef(sheet, row, col)` | 直接遍历 `ws.iter_rows(values_only=True)` 而未遍历 `ws.merged_cells.ranges` 做前向填充，导致除左上角外的被合并格全部读成 `None` | `PRD §3.1 FR-05`；`技术方案 §4.2`；`pages/双栏审单与红框溯源台 §5.1` |
| U-CORE-26 | 未缓存计算结果的公式单元格拦截与坐标定位 | P0 | 使用 `openpyxl` 构造真实 `.xlsx`，在单元格写入 `=D9*E9` 与 `=SUM(E9:E10)` 后直接保存（XML 中仅有 `<f>` 无 `<v>` 缓存值） | 执行 `ingestion_gate.inspect_file()` 与 `doc_core.excel_parser.parse_excel()` | 双重比对 `data_only=False`（公式串）与 `data_only=True`（值为 `None`），立即拦截并返回 `gate_status="BLOCKED"`、`gate_error_code="UNCACHED_FORMULA"`，且错误详情精准列出违规 `ExcelCellRef(sheet, row, col)`，绝不静默返回 `0` 或 `None` | 仅以 `data_only=True` 打开工作簿而未检查未缓存公式，导致公式列被静默读为 `None` 进入下游算术引擎 | `PRD §3.1 FR-05`；`技术方案 §4.2`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-27 | 已缓存计算结果的公式单元格正常放行并取缓存值 | P0 | 构造真实 `.xlsx`，令单元格 XML 同时包含公式 `<f>SUM(B2:B3)</f>` 与 Excel 保存生成的缓存值 `<v>1250.50</v>` | 执行 `ingestion_gate.inspect_file()` 与 `doc_core.excel_parser.parse_excel()` | 门禁返回 `PASSED_L1`（不误报 `UNCACHED_FORMULA`）；解析器输出缓存数值 `"1250.50"` 而非原始公式文本 `"=SUM(B2:B3)"` | 公式检测误判"凡公式必拦截"而未核验 `data_only=True` 缓存值是否非空，导致正常 Excel 保存的带公式箱单被全量误杀 | `PRD §3.1 FR-05`；`pages/新建审单与上传瞬检 §8.2` |
| U-CORE-28 | 旧版 `.xls`（BIFF8）真实 `xlrd` 解析、合并格填充与 1-based `ExcelCellRef` | P0 | 构造真实 BIFF8 `.xls` 二进制工作簿（含 2 个工作表、数值/文本单元格及纵向合并区 `A3:A4`） | 经门禁放行后使用真实 `xlrd` 调用 `doc_core.excel_parser.parse_excel()` | 成功产出与 `.xlsx` 同构的 `ParsedDocument`（`parse_tier="L1"`）；`A3` 与 `A4` 均前向填充主格值；`ExcelCellRef(sheet, row, col)` 正确由 `xlrd` 0-based 转为 1-based（首格为 `row=1, col=1`） | 未实现 `xlrd` 解析分支或未对 `xlrd` 0-based 行列索引 `+1` 转换，导致 `.xls` 报不支持格式或所有单元格锚点整体偏 1 | `PRD §1.1/§3.1 FR-04/FR-05`；`技术方案 §2/§4.2` |
| U-CORE-29 | 多 Sheet 工作簿按 `sheet_selector` 精准切片（支撑一文件多单） | P1 | 构造含 3 个工作表的真实 `.xlsx`：`Sheet_A`（5 行）、`Sheet_B`（8 行）、`Empty_C`（0 行） | 分别传入 `sheet_selector="Sheet_A"` 与 `sheet_selector="Sheet_B"` 调用 `parse_excel()` | 两次调用各自仅抽取目标工作表的网格与对应 `sheet` 名的 `ExcelCellRef`，互不串表；门禁元数据准确汇报全部 3 张表名与行列数 | 解析器写死读取 `wb.active` 忽略 `sheet_selector` 参数，导致合订多 Sheet 工作簿无法按单拆审 | `PRD §3.1 FR-04`；`pages/新建审单与上传瞬检 §5.1/§8.2` |
| U-CORE-30 | 不存在的 `sheet_selector` 与全空白工作表容错 | P1 | 使用多 Sheet 真实 `.xlsx`，分别测试：① `sheet_selector="MissingSheet"`；② `sheet_selector="Empty_C"`（0 行 0 列） | 调用 `doc_core.excel_parser.parse_excel()` | ① 抛出结构化 `SheetNotFoundError`（附可用工作表清单，不抛裸 `KeyError`）；② 正常返回空网格 `rows=[]` 且无下标越界崩溃 | 未捕获 `wb[sheet_selector]` 的 `KeyError`，或对空表执行 `rows[0]` 表头访问触发 `IndexError` | `pages/新建审单与上传瞬检 §8.2` |
| U-CORE-31 | 单元格数值精度、纯日期与 Excel 公式错误字面量保真 | P1 | 构造真实 `.xlsx`，单元格包含：缓存浮点 `0.3`、10 位纯数字编码 `"8504409900"`、Excel 日期格 `2026-12-08`、以及错误值 `#REF!` 与 `#DIV/0!` | 调用 `doc_core.excel_parser.parse_excel()` | 数值转十进制文本无 IEEE-754 尾差（不出现 `0.30000000000000004` 或科学计数法 `8.5044e+09`）；日期转为无时区纯日历日 `"2026-12-08"`；`#REF!`/`#DIV/0!` 标注 `cell_error` 标记而不中止解析 | 直接调用 `str(cell.value)` 引入二进制浮点尾差或 `2026-12-08 00:00:00` 时间戳后缀，或遇 `#REF!` 数值强转崩溃 | `PRD §3.2/§3.3`；`技术方案 §4.2` |
| U-CORE-32 | 稠密长表完整性与尾部全空带样式占位行裁剪 | P1 | 构造真实 `.xlsx`：前 500 行含有效数据，第 501–5000 行仅设置了单元格边框样式但内容全为 `None` | 调用 `doc_core.excel_parser.parse_excel()` | 精确保留全部 500 行有效数据，自动裁剪尾部全空样式行（输出行数 `== 500`），避免产生 4500 条空噪声行 | 机械按 `ws.max_row` 遍历输出全部空样式行，导致内存暴涨且下游表格出现数千空行 | `技术方案 §1.4`；`测试决策蓝图 §1` |
| U-CORE-33 | `ExcelCellRef` A1 地址格式化边界（`Z`/`AA` 进位、含空格 Sheet 名与非法行列拒收） | P2 | 构造 `ExcelCellRef`：`("PL", 1, 1)`、`("PL", 14, 7)`、`("PL", 10, 26)`、`("PL", 10, 27)`、`("Packing List", 2, 28)`，以及非法 `(row=0, col=1)` 与 `(row=1, col=-1)` | 调用 `to_a1()` 与模型实例化 | 合法样本依次输出 `"PL!A1"`、`"PL!G14"`、`"PL!Z10"`、`"PL!AA10"`、`"'Packing List'!AB2"`；非法非正行列在构造阶段立即触发 Pydantic `ValidationError` | 列号转字母错误使用 `chr(64 + col)` 未做 26 进制循环导致第 27 列输出非法字符 `[`，或缺少 `row >= 1, col >= 1` 校验 | `PRD §10 术语表`；`pages/双栏审单与红框溯源台 §5.1` |

### 3.4 `L2VisionProtocol` 契约、授权门禁、降级容错与置信度标明

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-CORE-34 | 未显式授权（`l2_authorized=False`）严禁调用 `L2VisionProtocol` | P0 | 直接读取 `fixtures/golden/case_05_corrupt_and_scanned/Draft_BL_scanned_no_text.pdf`，注入带调用计数器的 Stub `L2VisionProtocol`，配置 `l2_authorized=False` | 调用 `doc_core.pipeline.parse_document()` | 返回 `parse_tier="SKIPPED"`（保留 `NO_TEXT_LAYER_REQUIRES_L2_OCR` 门禁信号），Stub 被调用次数严格等于 **`0`**，彻底杜绝静默偷扣 L2 页额 | 调度流水线对无文本层扫描件自动回退触发 L2 而未检查 `l2_authorized` 布尔开关，导致 Stub 调用次数为 `1` | `PRD §3.1 FR-04`；`技术方案 §6`；`pages/新建审单与上传瞬检 §8.3/§11.3 S-04` |
| U-CORE-35 | 显式授权 L2 解析契约 — `source="L2_OCR"`、置信度与强制人工复核标明 | P0 | 直接读取 `fixtures/golden/case_05_corrupt_and_scanned/Draft_BL_scanned_no_text.pdf`，注入返回完整结构化视觉响应的 Stub `L2VisionProtocol`（含文本块、`PdfNormRect` 与置信度 `0.88`），配置 `l2_authorized=True` | 调用 `doc_core.pipeline.parse_document()` | ① Stub 收到真实渲染页载荷并被调用 1 次；② 返回的 `ParsedDocument` 强制标明 `parse_tier="L2"`、`requires_human_review=True`；③ 每个抽取元素均带有 `source="L2_OCR"`、`confidence=0.88` 及有效 `[0, 1]` `PdfNormRect` 锚点 | `parse_document()` 未把 L2 产物强制标注 `source="L2_OCR"` 与 `requires_human_review=True`，或丢弃 `confidence` 字段导致上游无法展示琥珀复核提示 | `技术方案 §6`；`pages/双栏审单与红框溯源台 §5.1`；`pages/新建审单与上传瞬检 §8.3` |
| U-CORE-36 | 未配置 L2 适配器（离线/无 API Key）优雅降级为 `l2_unavailable` | P0 | 读取 `Draft_BL_scanned_no_text.pdf`，L2 适配器传入 `None`（或 `NullL2VisionAdapter` 模拟未配置外部 API Key），调用方传 `l2_authorized=True` | 调用 `doc_core.pipeline.parse_document()` | 不抛出未捕获异常；返回结构化降级响应 `status="l2_unavailable"`、`error_code="L2_UNAVAILABLE"`、`parse_tier="SKIPPED"`；且随后调用解析 `CI_2026_001.pdf` 仍 100% 离线成功 | 未实现 `NullL2VisionAdapter` 或缺少 `l2_adapter is None` 保护，直接解引用抛 `AttributeError` 或因缺 Key 抛 `RuntimeError` 中断整票 | `PRD §5.5`；`技术方案 §6`；`pages/新建审单与上传瞬检 §7.2` |
| U-CORE-37 | L2 外部视觉 API 网络异常（超时 / HTTP 503 / 断连）安全降级 | P0 | 读取 `Draft_BL_scanned_no_text.pdf`，分别注入抛出 `TimeoutError` 与模拟 HTTP 503 外部错误的 Stub `L2VisionProtocol`，配置 `l2_authorized=True` | 调用 `doc_core.pipeline.parse_document()` | 捕获外部故障并降级返回结构化结果 `status="l2_failed"`、`error_code="L2_TIMEOUT"` 或 `"L2_PROVIDER_ERROR"`，绝不向上冒泡裸异常，也不伪造任何抽取文本或空成功态 | 未在 L2 适配器调用边界封装异常转换，导致超时直接崩溃任务或异常被吞掉后误返回空 `PASSED` 文档 | `PRD §5.5`；`技术方案 §6` |
| U-CORE-38 | L2 外部响应畸形载荷与越界置信度/坐标拦截 | P1 | 注入 Stub `L2VisionProtocol` 依次返回：① 越界置信度 `confidence=1.35` 与 `-0.1`；② 越界锚点 `PdfNormRect(x0=-0.5, x1=1.8)`；③ 非法结构/空类型载荷 | 调用 `doc_core.pipeline.parse_document(l2_authorized=True)` | 全部被 `doc_core` Pydantic 契约校验拦截，安全降级返回 `status="l2_failed"`、`error_code="L2_INVALID_RESPONSE"`，绝不向文档树写入脏置信度或越界坐标 | 直接信任并透传外部视觉 API 原始 dict，未经过强类型模型校验，导致越界值污染下游并引发前端画布异常 | `技术方案 §4.2/§6` |
| U-CORE-39 | 多页扫描件按 `page_range` 仅向 L2 适配器发送选中页 | P1 | 构造 3 页纯图无文本层扫描 PDF，传入 `page_range="1-2"` 且 `l2_authorized=True` | 调用 `doc_core.pipeline.parse_document()` 并断言 Stub 接收的页集合 | Stub 仅收到物理第 `1` 页与第 `2` 页（共 2 页，未发送第 3 页），输出元数据准确记录 `l2_pages_processed=2` | 未在渲染送检前按 `page_range` 过滤扫描页，导致用户裁剪附页后仍全量送入 L2 多扣页额 | `pages/新建审单与上传瞬检 §8.3`；`技术方案 §6` |
| U-CORE-40 | L2 低置信度块分级标记与文档级置信度汇总 | P2 | Stub `L2VisionProtocol` 返回 3 个块，置信度分别为 `0.95`、`0.78`、`0.52`（默认低置信阈值 `0.80`） | 调用 `doc_core.pipeline.parse_document(l2_authorized=True)` | 全部 3 块均标 `requires_human_review=True`；`0.78` 与 `0.52` 额外标记 `low_confidence=True`（`0.95` 为 `False`）；文档级置信度摘要满足 `min_confidence == 0.52` 且 `avg_confidence == 0.75` | 未实现块级低置信标记或文档级置信度统计聚合，导致审单工作台无法高亮极低置信字段 | `技术方案 §6`；`pages/双栏审单与红框溯源台 §5.1` |

### 3.5 `packages/doc_core/` 零外贸业务依赖架构边界与并发确定性

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| U-CORE-41 | AST 静态导入隔离断言 — 零业务域与零 ORM/Web 框架依赖 | P0 | 遍历 `packages/doc_core/` 下全部 `.py` 源文件并解析 Python AST（覆盖顶层与函数内部延迟 `import`/`from ... import`） | 扫描全部导入目标并比对禁入列表 `{"backend", "trade_domain", "sqlalchemy", "alembic", "fastapi", "starlette", "weasyprint"}` | 违规导入数量严格等于 **`0`**，确保 `packages/doc_core/` 维持严格单向可复用架构边界 | `packages/doc_core/` 任意模块图省事导入了 `backend.trade_domain`、`sqlalchemy` 或 FastAPI `UploadFile`，测试断言直接输出违规文件、行号与非法模块名并失败 | `PRD §0/§3.1 FR-05/§7.3/§8.5`；`技术方案 §1.2/§4.2/§7.4` |
| U-CORE-42 | 公开符号零外贸业务名词污染断言（反哺 Wave 1B `ChaseLedger`） | P0 | 反射遍历 `packages/doc_core/` 全部公开模块导出符号、枚举成员与 Pydantic 模型字段名（`model_fields.keys()`） | 比对外贸业务与租户禁词集 `{"shipper", "consignee", "notify_party", "incoterms", "hs_code", "carton", "bill_of_lading", "letter_of_credit", "lc_no", "commercial_invoice", "packing_list", "workspace_id", "audit_run"}` | 命中禁词数为 **`0`**，仅暴露行业无关文档原语（`ParsedDocument`、`TableGrid`、`TextBlock`、`SourceAnchor`、`PdfNormRect`、`ExcelCellRef`、`GateReport`、`L2VisionProtocol`） | 在 `doc_core` 契约中硬编码 `doc_type="CI"` 或 `workspace_id`/`hs_code` 字段导致底座被外贸业务耦合，断言列出具体污染类名与字段名并失败 | `PRD §0/§7.3`；`技术方案 §1.2/§4.2/§8.3` |
| U-CORE-43 | 脱离 `backend/` 的独立子进程导入与真文件运行验证 | P0 | 启动全新隔离 Python 子进程，仅将 `packages/doc_core` 加入 `PYTHONPATH`（显式排除 `backend/` 目录） | 在独立子进程中执行 `import doc_core` 并真实解析 `fixtures/golden/case_01_clean_tt/CI_2026_001.pdf` 与 `PL_2026_001.xlsx` | 子进程退出码为 `0`，成功输出包含合法 `PdfNormRect` 与 `ExcelCellRef` 的序列化 `ParsedDocument` JSON | `packages/doc_core` 存在对 `backend/` 配置、异常基类或工具模块的隐式运行时依赖，在独立子进程中抛出 `ModuleNotFoundError` | `PRD §8.5`；`技术方案 §7.4/§8.3` |
| U-CORE-44 | 进程池/并发解析字节级确定性与零全局状态串扰 | P1 | 读取 `fixtures/golden/case_01` ~ `case_04` 全部 13 份合规 PDF/XLSX 真文件，在 `concurrent.futures.ProcessPoolExecutor`（4 worker）下并发连续解析 3 轮 | 比对同一文件在不同 worker 与不同轮次产出的 `ParsedDocument` 规范化 JSON（含全文、表格、所有 `SourceAnchor` 与 `sha256_hash`） | 同一文件各轮次输出 **100% 字节级一致**，零竞态异常、零跨文档坐标串扰 | 解析器内部使用模块级可变全局状态、非确定性字典/集合遍历顺序或非线程/进程安全缓存，导致并发输出锚点顺序抖动或相互污染 | `技术方案 §1.4/§4.2`；`测试决策蓝图 §1` |

---

## 4. Mock 策略

> **铁律**：只 Mock 外部网络视觉边界（`L2VisionProtocol` 远端模型 API）；**严禁 Mock 任何真实文档解析器与文件读取链路**，全部核心解析与门禁测试必须直接消费 `fixtures/golden/` 下真实 PDF/XLSX 文件及真实二进制夹具。

### 4.1 必须 Mock 的外部依赖

| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| 外部按量视觉模型 API（`L2VisionProtocol` 远端 HTTP 实现） | 在单元测试中注入符合 `L2VisionProtocol` 的本地内存 Stub 实现，按用例返回：① 完整镜像真实协议结构的提取块（含 `text`、`PdfNormRect`、`confidence`、`page`）；② `TimeoutError` / HTTP 503 异常；③ 越界置信度/畸形载荷；④ `NullL2VisionAdapter`（模拟未配置 API Key） | 单元测试须 100% 离线确定性可复现，避免依赖外部付费视觉 API 密钥、网络抖动与非确定性推理结果 | `U-CORE-34`, `U-CORE-35`, `U-CORE-36`, `U-CORE-37`, `U-CORE-38`, `U-CORE-39`, `U-CORE-40` |

### 4.2 禁止 Mock 的内部单元

| 单元 | 理由 |
| :--- | :--- |
| `ingestion_gate`（魔数检验、`zipfile` Central Directory 压缩炸弹扫描、`pypdf` 加密/损坏检查、文本层密度探测） | 核心安全门禁被测对象本身，必须直接吃 `fixtures/golden/case_05_corrupt_and_scanned/` 真文件与真实构造的 ZIP 炸弹字节流，Mock 等同于放弃安全防线 |
| `pdfplumber` 真实 PDF 文本/表格抽取与跨页拼接引擎 | 严禁 Mock `pdfplumber.open()` 或伪造抽取表格字典，必须直接解析 `fixtures/golden/case_01` ~ `case_04` 真 PDF（含 35-SKU 跨页 `CI_2026_004_MultiPage.pdf`） |
| `PdfNormRect` 归一化与 `CropBox` / `Rotate`（0°/90°/180°/270°）仿射变换数学逻辑 | 必须结合真实 `pypdf` 写入 `/CropBox` 与 `/Rotate` 属性的真 PDF 验证几何坐标精度，严禁 Mock 旋转矩阵或跳算 |
| `openpyxl` / `xlrd` 真实工作簿解析、合并单元格前向填充与未缓存公式检测 | 严禁 Mock `openpyxl.load_workbook()` 或 `xlrd.open_workbook()`，必须直接读取 `fixtures/golden/case_01` ~ `case_04` 的真实 `PL_*.xlsx` 与真实构造的含公式/合并格 `.xlsx`/`.xls` 文件 |
| `SourceAnchor`（`PdfNormRect` / `ExcelCellRef`）与 `ParsedDocument` Pydantic 校验模型 | 契约模型本身承担防脏数据边界职责，必须运行真实 Pydantic 校验以捕获越界坐标与非法置信度 |
| `packages/doc_core/` AST 导入与独立子进程架构边界检查 | 必须扫描真实源码文件树并在真实独立子进程执行导入与解析，Mock 会彻底掩盖耦合违规 |

> Stub 返回的 L2 视觉响应数据必须完整镜像 `L2VisionProtocol` 的真实响应 schema（含所有必选字段与真实区间坐标），禁止只填当前断言用到的单个字段以免产生假绿灯。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序逐条落地测试与最小实现，每条用例严格执行红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 `pytest` → **确认失败**（失败方式须与上表"预期失败原因"一致）
> 2. 写最小实现 → 跑 `pytest` → **确认通过**
> 3. **回退实现** → 跑 `pytest` → **确认再次失败**（证明非假绿灯）
> 4. 恢复实现 → 跑 `pytest` → **确认通过**

**P0 实现顺序（27 条 · 核心门禁与架构底座，优先逐条勾绿）**：
1. 架构契约先行：`U-CORE-41 → U-CORE-42`（先建 `packages/doc_core/` 包骨架与零外贸依赖/零 ORM 守护测试，后续每步自动防污染）
2. 安全与格式门禁：`U-CORE-01 → U-CORE-02 → U-CORE-03 → U-CORE-09 → U-CORE-04 → U-CORE-05 → U-CORE-06 → U-CORE-07 → U-CORE-08`
3. L1 PDF 解析与坐标矩阵：`U-CORE-14 → U-CORE-16 → U-CORE-17 → U-CORE-18 → U-CORE-19 → U-CORE-15`
4. L1 Excel（`.xlsx`/`.xls`）解析与公式防线：`U-CORE-24 → U-CORE-25 → U-CORE-26 → U-CORE-27 → U-CORE-28`
5. L2 视觉协议与降级：`U-CORE-34 → U-CORE-35 → U-CORE-36 → U-CORE-37`
6. 独立包可复用终验：`U-CORE-43`

**P1 实现顺序（14 条 · 交付必过边界与并发防线）**：
`U-CORE-10 → U-CORE-11 → U-CORE-12 → U-CORE-13 → U-CORE-20 → U-CORE-21 → U-CORE-22 → U-CORE-29 → U-CORE-30 → U-CORE-31 → U-CORE-32 → U-CORE-38 → U-CORE-39 → U-CORE-44`

**P2 实现顺序（3 条 · 极端排版与摘要增强）**：
`U-CORE-23 → U-CORE-33 → U-CORE-40`
