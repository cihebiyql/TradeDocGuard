# TradeDocGuard

> 外贸出口全套单证 30 条确定性审单、跨文档钩稽与勘误重出台（Export Trade Document Cross-Check & Amendment Workbench）

## 定位与免责边界

面向中小外贸出口商、货代操作员与报关行，上传同票货物的 **商业发票（CI）+ 装箱单（PL）+ 提单草稿（Draft B/L）+ 可选 PO/L/C**（支持电子 PDF 与原生 Excel），通过 **L1 极速确定性解析 + L2 扫描兜底 + 30 条纯代码确定性硬校验规则**，在 3 分钟内揪出全部算术、物理重量、跨单钩稽、抬头字符漂移与装运日期违约风险，输出带原文页码与红框定位的审计报告、中英勘误清单与标准 CI/PL PDF。

> **合规红线**：本系统定位为“出运前防错辅助审单与双人复核加速工具”，不替代银行 UCP 600 法律审核，亦不承担银行拒付连带赔付责任。

## 目录结构

```text
TradeDocGuard/
├── output/              # 五步法规范产物（解题方案书 / PRD / DESIGN / pages/*.html / 技术方案 / tests）
├── doc/                 # 项目纪要与多模型实测台账
├── fixtures/golden/     # 真实结构化“黄金脏样本”回归测试集（真实 PDF + XLSX + manifest）
├── packages/doc_core/   # 零外贸域依赖共享 L1/L2 文档解析内核（供 Wave 1B ChaseLedger 直接复用）
├── backend/             # Python FastAPI 多租户后端 + trade_domain 30 条确定性审单规则引擎
├── frontend/            # Next.js 16 + Tailwind 4 前端 7 页工作台
└── .github/             # git-master 标准化协作模板与 CI 门禁
```
