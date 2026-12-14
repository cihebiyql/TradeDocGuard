# Design System Inspired by TradeDocGuard

> Category: Professional & Corporate
> Maritime archival paper clarity meets vernier-caliper precision: a high-trust, light-mode compliance workbench where every trade figure aligns like a ledger and every discrepancy snaps to a vermilion evidence frame.

---

## 1. 视觉主题与氛围

### 核心隐喻
想象你坐在一间清晨阳光通透的海事公证与贸易核单案头：桌面铺着一张克制的暖米白档案纸（`#F8F7F4`），手边摊开着三份来源迥异的单据——财务出具的商业发票、工厂发来的 Excel 装箱单、船代回传的提单草稿。没有刺眼的霓虹渐变，也没有浮夸的运营图表，只有一把冰冷而精准的铜制游标卡尺与一支朱砂红校验笔：当你把目光落在任意一处单价、箱数、毛净重或 `Pvt Ltd` 与 `Private Limited` 的字母差异上，右侧单据原文瞬间卷动到准确页码，一道锐利的朱砂红坐标框把铁证锁死在眼前。

### 用户情绪
单证员与货代操作员在装船截单前承受着极高的金钱压力——漏看一个小数点或一个公司后缀，就是 $300 改单费或 $2,000 滞港费。因此整个界面传递的不是娱乐感或轻佻的“AI 魔法感”，而是 **“冷静掌控、零幻觉权威与可溯源的确定性”**。用户在 3 秒内就能感到：这不是玩具，这是一台能替我兜住致命低级错误的精密校验仪器。

### 设计决策理由
- **为什么坚定采用浅色暖纸模式（Light Mode）**：单证员白天 6–8 小时面对大量白底黑字的 PDF 发票、提单与 Excel 表格。若采用深色背景，纯白 PDF 预览区会形成刺眼的“探照灯效应”，造成严重视觉疲劳。以 `#F8F7F4` 暖宣纸作全局画布、纯白 `#FFFFFF` 作文件与规则载体，既让单证自然融于界面，又用微弱暖灰边界塑造出安静的层次感。
- **为什么采用 Dieter Rams / 瑞士精密出版物克制风**：外贸合规软件最忌讳“传统老旧 ERP 的密麻蓝灰表单”或“AI 概念站的紫光玻璃拟态”。克制的中性灰白骨架把全部视觉注意力让渡给两件事：**等宽对齐的贸易数字** 与 **红/琥珀/绿语义审计信号**。
- **签名级视觉决策（Design Signature）**：截图给任何项目外的人看，一眼能认出这是 TradeDocGuard 的独特视觉签名——**左栏「等宽规则编号胶囊（如 `R24`）+ 红删绿增字符级 Diff 条」与右栏「原文纸面上带角标坐标尺的朱砂红定位框（Vermilion Evidence Frame）」形成双向视觉锚定**。

### 风格定位与色彩速览
在行业坐标系中，TradeDocGuard 彻底告别传统海运/报关软件（如老旧重桌面 Shipping Solutions）的灰暗压抑，致敬 **Stripe Dashboard** 的精密账本排版秩序、**Linear** 的键盘流效率克制与 **Braun / Dieter Rams** 工业仪器的去装饰功能主义，并在“原文坐标溯源”上形成独特视觉辨识度。

| 角色 | Token | Hex | 情感与功能使命 |
| :--- | :--- | :--- | :--- |
| 档案画布 | `--bg` | `#F8F7F4` | 温润纸感底色，消解纯白刺眼与长时间审单疲劳 |
| 证据载体 | `--surface` | `#FFFFFF` | 承载单证原件、审单卡片与规则真值表的纯净平面 |
| 暖灰次层 | `--surface-warm` | `#F2F0EA` | 承载窄侧栏、表头、只读外部单据区与次级信息带 |
| 墨炭正文 | `--fg` | `#141923` | 极高对比度的深墨炭字色，呈现印刷级锐度（16.43:1） |
| 港湾钴蓝 | `--accent` | `#0B4F6C` | 品牌主动作与焦点波长，冷静、稳重、海运贸易基因（8.94:1） |
| 朱砂红灯 | `--danger` | `#B91C1C` | 仅用于 P0 致命不符点与原文红框定位，一秒锁定真错（6.47:1） |
| 琥珀预警 | `--warn` | `#9A3412` | 用于 P1 实务预警（如 R27、L2 扫描待复核），区分致命红灯（7.31:1） |
| 海事绿灯 | `--success` | `#15803D` | 校验通过与已核销放行的安心确认（5.02:1） |

### 参考先例（Prior Art）
- **Stripe Billing / Radar**：汲取其 `tabular-nums` 等宽账本数字排版、极简边界线与高密但不拥挤的卡片信息分层。
- **Linear**：汲取其极简窄侧栏、`J/K` 键盘流焦点高亮与克制的 150ms 瞬时状态反馈。
- **GitHub Split Diff**：汲取其字符级红删绿增 Diff 语义，让 `Pvt Ltd` vs `Private Limited` 一眼暴露。

---

## 2. 色彩美学

### 色彩哲学与强调色纪律
色彩在这里是**计量仪表，而非装饰颜料**。全站严格遵守 **80 / 10 / 5 色彩纪律**：
- **中性色（纸底、纯白、墨炭、暖灰边框）占 80%–90%**，构成安静的阅读与核对底盘；
- **品牌强调色 `--accent`（深海港湾钴蓝 `#0B4F6C`）每屏严格 ≤ 2 处可见使用**（典型组合：1 个主按钮 CTA + 1 个当前激活导航/焦点指示），占画面 5%–10%；
- **语义色（`--danger` / `--warn` / `--success`）占 0%–5%**，绝不用于装饰标签或非审计状态的按钮，确保用户一看到朱砂红就本能知道“这里要亏钱”。

### Surface 色板
| Token | Hex / 值 | 作用与设计理由 |
| :--- | :--- | :--- |
| `--bg` | `#F8F7F4` | 全局画布，带极轻微暖色调，与纯白单证卡片产生自然“纸叠纸”层级 |
| `--surface` | `#FFFFFF` | 主工作卡片、表格、原文预览容器与弹窗底色 |
| `--surface-warm` | `#F2F0EA` | 侧边栏、表格冻结表头、只读外部单据底衬与次级信息条 |
| `--surface-raised` | `var(--surface)` | 浅色模式下悬浮卡片/下拉面板载体，配合 `--elev-raised` 轻浮起 |
| `--surface-overlay` | `var(--surface)` | 模态弹窗（勘误清单、二次确认擦除）最高层载体，配合 `--elev-float` |

### Foreground / Text 色板（已通过 WCAG 2.2 AA 公式实测 ≥ 4.5:1）
| Token | Hex / 值 | 实测对比度 | 用途与可读性说明 |
| :--- | :--- | :--- | :--- |
| `--fg` | `#141923` | **16.43:1**（on `#F8F7F4`） | 页面主标题、核心单据金额/重量/箱数、规则主结论 |
| `--fg-2` | `#334155` | **9.67:1**（on `#F8F7F4`） | 辅助正文、单证描述、表格次要列与表单标签 |
| `--muted` | `#525F75` | **6.03:1**（on `#F8F7F4`）/ **6.46:1**（on `#FFFFFF`） | 时间戳、规则辅助依据、占位提示与次要元信息 |
| `--meta` | `var(--muted)` | **6.03:1+** | 微小脚注、页码索引与快捷键提示 |

### Border、Accent 与 Semantic 色板
| Token | Hex / 值 | 实测对比度 / 规则 | 情感与使用边界 |
| :--- | :--- | :--- | :--- |
| `--border` | `#D9D6CE` | 清晰暖灰发丝线 | 主容器边框、输入控件常态边框、表格分割线 |
| `--border-soft` | `#E8E5DE` | 极柔和次级线 | 列表行内分隔、卡片内部分区，避免“铁笼网格感” |
| `--accent` | `#0B4F6C` | **8.34:1**（on `#F8F7F4`）；配 `--accent-on` `#FFFFFF` 达 **8.94:1** | 主行动按钮（新建审单/开始预检/复制勘误）、激活态与焦点环 |
| `--accent-hover` | `color-mix(in oklab, var(--accent), black 10%)` | >9.5:1 | 主按钮悬停微暗，沉稳不跳脱 |
| `--accent-active` | `color-mix(in oklab, var(--accent), black 18%)` | >10.5:1 | 主按钮按压即时反馈 |
| `--danger` | `#B91C1C` | **6.47:1**（on `#FFFFFF`） | P0 致命不符点、原文朱砂红坐标框、危险擦除确认按钮 |
| `--warn` | `#9A3412` | **7.31:1**（on `#FFFFFF`） | P1 实务预警（R27）、L2 扫描件待人工复核提醒、80% 额度预警 |
| `--success` | `#15803D` | **5.02:1**（on `#FFFFFF`） | 规则校验全绿放行、已核销状态、上传瞬检通过 |

### 色彩 Token 声明
```css
:root {
  --bg: #f8f7f4;
  --surface: #ffffff;
  --surface-warm: #f2f0ea;
  --surface-raised: var(--surface);
  --surface-overlay: var(--surface);
  --fg: #141923;
  --fg-2: #334155;
  --muted: #525f75;
  --meta: var(--muted);
  --border: #d9d6ce;
  --border-soft: #e8e5de;
  --accent: #0b4f6c;
  --accent-on: #ffffff;
  --accent-hover: color-mix(in oklab, var(--accent), black 10%);
  --accent-active: color-mix(in oklab, var(--accent), black 18%);
  --success: #15803d;
  --warn: #9a3412;
  --danger: #b91c1c;
}
```

---

## 3. 排版与字体

### 字体哲学
外贸单证界面每天同时承载**英文大写条款、中文业务说明与高精度财务/重量数字**。正文与标题采用几何清晰度极高的 `Inter` 搭配简体中文黑体 `Noto Sans SC`，保证双语切换时字重、行高与基线平稳不跳动；所有金额、数量、箱数、毛净重、CBM、HS 编码、日期与规则编号（`R01–R30`）一律强制使用等宽字体 `JetBrains Mono` 并开启 `font-variant-numeric: tabular-nums`，让每一位小数点垂直对齐，误差一眼无处遁形。

Font labels for catalog extraction:

Display: "Inter", "Noto Sans SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif
Body: "Inter", "Noto Sans SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif
Mono: "JetBrains Mono", "SFMono-Regular", Consolas, "Liberation Mono", monospace

### 字号梯度（紧凑高效与展示层级兼顾）
| Token | 字号 | 用途与理由 |
| :--- | :--- | :--- |
| `--text-xs` | `12px` | 规则编号胶囊（`R24`）、页码坐标标尺、表格表头、快捷键徽标 |
| `--text-sm` | `13px` | 数据密集型列表单元格、表单辅助说明、状态徽章与双语副标 |
| `--text-base` | `14px` | 桌面工作台默认正文、不符点描述与表单输入（1280px 信息密度最优） |
| `--text-lg` | `16px` | 卡片区块标题、审单台单据名称与关键指标小标题 |
| `--text-xl` | `20px` | 工作台二级页眉、弹窗标题与关键数字摘要 |
| `--text-2xl` | `24px` | 仪表盘主标题、定价数字与核销总进度大数 |
| `--text-3xl` | `32px` | 落地页章节主标题 |
| `--text-4xl` | `44px` | 落地页首屏 Hero 主宣言（移动端自适应缩至 32px） |

### Letter-spacing 硬规则
| 文本层级 | Letter-spacing 规范 | 应用示例 |
| :--- | :--- | :--- |
| ALL CAPS 标签 / 表头 | `0.06em`（无例外） | `COMMERCIAL INVOICE`、`P0 CRITICAL`、`DRAFT REFERENCE` |
| Display 大字（44px+） | `-0.025em` | 落地页 Hero 英文主标题 |
| 标题（24px–32px） | `-0.015em` | 页面主标题与章节大标题 |
| UI 标签 / 按钮 | `0.02em` | 主按钮、状态胶囊、导航项 |
| 小文本（12px–13px） | `0.01em` | 元信息、表格说明与时间戳 |
| 正文（14px–16px） | `0` | 审单描述、勘误清单正文 |

### Line-height 规范
- `--leading-tight: 1.2`：用于标题、KPI 大数与规则编号徽章，保持仪器仪表般的紧凑锐利；
- `--leading-body: 1.6`：用于单证条款、不符点解释与勘误说明，保证中英混排时行间呼吸充分不粘连。

---

## 4. 间距体系

### 间距哲学
以 **4px 基准原子网格** 驱动全站留白：紧凑型信息单元（规则胶囊与文字、表单标签与输入框）用 `4px–8px` 形成强视觉归属；卡片内边距固定 `16px–20px` 避免 1280px 屏幕浪费水平像素；板块间用 `24px–48px` 建立明确呼吸节奏，靠空间而非多余边框切割层级。

```css
:root {
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 24px;
  --space-8: 32px;
  --space-12: 48px;
  --section-y-desktop: 64px;
  --section-y-tablet: 48px;
  --section-y-phone: 32px;
}
```

### Section Rhythm
- **Desktop (`64px`)**：公开落地页各论证板块之间拉开宽裕留白，塑造高客单专业品牌气场；
- **Tablet (`48px`)**：中屏维持清晰分段但缩短滚动距离；
- **Phone (`32px`)**：移动端紧凑收束，首屏即见核心价值与试跑入口。

---

## 5. 布局与空间构成

### 布局哲学与 Bento Grid
在公开落地页、审单总览与配额设置页采用 **模块化 Bento Grid（12 列桌面栅格，间距 `16px`–`20px`）**，将 30 条校验能力、回本测算与用量配额切分为彼此独立的认知单元，单卡最多承载 3 层信息、最多 1 个状态标，绝不卡片套卡片。

在核心王牌页 **「双栏审单与红框溯源台 (`/audits/[id]`)」** 上，严格遵守 1280px 屏幕物理红线：
- 左侧应用主导航 **自动折叠为 `56px` 图标轨**（其余工作台页面为 `220px` 展开栏，且针对英文长文案实测不折行）；
- 主体采用 **45% 左栏审单清单 + 55% 右栏单证原文预览**（≥1440px 支持右栏双单并排对照，768px 以下平滑折为上下分栏）；
- 全局容器最大宽度 `--container-max: 1280px`（审单双栏工作台允许满宽 `100%` 最大至 `1680px` 以最大化原文 PDF 清晰度），左右留白 `--container-gutter-desktop: 32px` / `tablet: 24px` / `phone: 16px`。

### 深度与层级
抛弃粗重线框与多色阴影：常规容器使用 `--elev-ring`（1px 暖灰发丝线），需要突出可交互面板或摘要卡使用 `--elev-raised` 极轻弥散投影，模态抽屉与勘误单弹窗使用 `--elev-float`，在浅色暖纸底上自然浮起。

---

## 6. 组件设计

### 统一交互哲学：色彩响应型（Color-Response）
全站**严格统一为色彩响应型交互**：悬停、选中与聚焦仅通过**边框色彩加深、极浅语义底色浸润与清晰焦点环**反馈，**严禁混搭 `translateY` 弹跳位移或炫技缩放**，保证审单员快速扫读密集数字时视线绝不被跳动卡片打断。

### 核心组件 CSS（可直接复制复用，零硬编码 Hex）

```css
/* 1. 主/次/危险按钮（含 hover / active / focus-visible / disabled） */
.tdg-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  height: 36px;
  padding: 0 var(--space-4);
  border-radius: var(--radius-md);
  font-family: var(--font-body);
  font-size: var(--text-base);
  font-weight: 500;
  letter-spacing: 0.02em;
  border: 1px solid transparent;
  cursor: pointer;
  transition: background-color var(--motion-fast) var(--ease-standard),
              border-color var(--motion-fast) var(--ease-standard),
              color var(--motion-fast) var(--ease-standard);
}
.tdg-btn:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.tdg-btn:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}
.tdg-btn-primary {
  background: var(--accent);
  color: var(--accent-on);
}
.tdg-btn-primary:hover:not(:disabled) {
  background: var(--accent-hover);
}
.tdg-btn-primary:active:not(:disabled) {
  background: var(--accent-active);
}
.tdg-btn-secondary {
  background: var(--surface);
  color: var(--fg);
  border-color: var(--border);
}
.tdg-btn-secondary:hover:not(:disabled) {
  background: var(--surface-warm);
  border-color: var(--fg-2);
}
.tdg-btn-secondary:active:not(:disabled) {
  background: var(--border-soft);
}
.tdg-btn-danger {
  background: var(--surface);
  color: var(--danger);
  border-color: color-mix(in oklab, var(--danger), transparent 65%);
}
.tdg-btn-danger:hover:not(:disabled) {
  background: color-mix(in oklab, var(--danger), transparent 92%);
  border-color: var(--danger);
}
.tdg-btn-danger:active:not(:disabled) {
  background: color-mix(in oklab, var(--danger), transparent 85%);
}

/* 2. 不符点审计卡片（色彩响应型 + 左侧语义色标） */
.tdg-finding-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 3px solid var(--danger);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  transition: border-color var(--motion-fast) var(--ease-standard),
              background-color var(--motion-fast) var(--ease-standard);
}
.tdg-finding-card:hover {
  border-color: var(--accent);
  background: color-mix(in oklab, var(--accent), var(--surface) 97%);
}
.tdg-finding-card:active {
  background: color-mix(in oklab, var(--accent), var(--surface) 94%);
}
.tdg-finding-card:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
.tdg-finding-card[data-severity="warn"] {
  border-left-color: var(--warn);
}
.tdg-finding-card[data-severity="pass"] {
  border-left-color: var(--success);
}

/* 3. 表单输入框（default / hover / focus-visible / error / disabled） */
.tdg-input {
  width: 100%;
  height: 38px;
  padding: 0 var(--space-3);
  background: var(--surface);
  color: var(--fg);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  font-family: var(--font-body);
  font-size: var(--text-base);
  transition: border-color var(--motion-fast) var(--ease-standard),
              box-shadow var(--motion-fast) var(--ease-standard);
}
.tdg-input:hover:not(:disabled) {
  border-color: var(--fg-2);
}
.tdg-input:focus-visible {
  outline: none;
  border-color: var(--accent);
  box-shadow: var(--focus-ring);
}
.tdg-input:active:not(:disabled) {
  border-color: var(--accent-active);
}
.tdg-input[aria-invalid="true"] {
  border-color: var(--danger);
}
.tdg-input:disabled {
  background: var(--surface-warm);
  color: var(--muted);
  cursor: not-allowed;
}

/* 4. 语义状态与规则等宽徽章 */
.tdg-badge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  font-variant-numeric: tabular-nums;
}
.tdg-badge-danger {
  color: var(--danger);
  background: color-mix(in oklab, var(--danger), transparent 90%);
  border: 1px solid color-mix(in oklab, var(--danger), transparent 72%);
}
.tdg-badge-warn {
  color: var(--warn);
  background: color-mix(in oklab, var(--warn), transparent 90%);
  border: 1px solid color-mix(in oklab, var(--warn), transparent 72%);
}
.tdg-badge-success {
  color: var(--success);
  background: color-mix(in oklab, var(--success), transparent 90%);
  border: 1px solid color-mix(in oklab, var(--success), transparent 72%);
}

/* 5. 设计签名组件：字符级 Diff 胶囊 & 原文朱砂红定位框 */
.tdg-diff-del {
  font-family: var(--font-mono);
  color: var(--danger);
  background: color-mix(in oklab, var(--danger), transparent 88%);
  text-decoration: line-through;
  padding: 1px var(--space-1);
  border-radius: var(--radius-sm);
}
.tdg-diff-ins {
  font-family: var(--font-mono);
  color: var(--success);
  background: color-mix(in oklab, var(--success), transparent 88%);
  padding: 1px var(--space-1);
  border-radius: var(--radius-sm);
}
.tdg-evidence-box {
  border: 2px solid var(--danger);
  background: color-mix(in oklab, var(--danger), transparent 90%);
  border-radius: var(--radius-sm);
  transition: box-shadow var(--motion-fast) var(--ease-standard);
}
.tdg-evidence-box:hover {
  box-shadow: 0 0 0 3px color-mix(in oklab, var(--danger), transparent 80%);
}
```

---

## 7. 动效与交互物理

### 动效哲学
动效服务于**空间因果与定位指引**，绝不做炫技装饰。常规状态切换严控 `--motion-fast: 150ms`；抽屉、模态弹窗与红框锁定高亮使用 `--motion-base: 200ms` 配合 `--ease-standard: cubic-bezier(0.2, 0, 0, 1)`，干脆利落，零弹性过冲。

```css
/* 列表卡片与红框锚点进场及状态过渡 */
@keyframes tdgFadeIn {
  from { opacity: 0; }
  to { opacity: 1; }
}
@keyframes tdgEvidencePulse {
  0% { box-shadow: 0 0 0 0 color-mix(in oklab, var(--danger), transparent 55%); }
  100% { box-shadow: 0 0 0 6px color-mix(in oklab, var(--danger), transparent 100%); }
}
.tdg-stagger-item {
  animation: tdgFadeIn var(--motion-base) var(--ease-standard) both;
}
.tdg-stagger-item:nth-child(2) { animation-delay: 40ms; }
.tdg-stagger-item:nth-child(3) { animation-delay: 80ms; }
.tdg-evidence-box[data-active="true"] {
  animation: tdgEvidencePulse var(--motion-base) var(--ease-standard) 1;
}
.tdg-drawer-panel {
  transition: opacity var(--motion-base) var(--ease-standard),
              border-color var(--motion-fast) var(--ease-standard);
}
@media (prefers-reduced-motion: reduce) {
  .tdg-stagger-item,
  .tdg-evidence-box[data-active="true"],
  .tdg-btn,
  .tdg-finding-card,
  .tdg-drawer-panel {
    animation: none;
    transition: none;
  }
}
```

---

## 8. 品牌情感与声音

### 品牌性格关键词
**精密（Exact） · 坦诚（Candid） · 克制（Restrained） · 可证（Verifiable）**

如果 TradeDocGuard 是一位同事，ta 是拥有 15 年海运与信用证审单经验的首席单证复核官：从不说大话（绝不宣称“保证银行 100% 放款”），每一条指正都直接翻到原件那一页、用红笔圈出来，再把给货代的中英勘误文字帮你写好。

### 情感化细节与边缘态定义
- **空状态**：不放搞笑卡通插画；使用暖灰极简单证线稿图标 + 一句清晰人话 + 双操作（「上传首票单证」+「先跑内置陷阱演示票」）。
- **加载态**：不用无意义旋转圈；展示真实确定性进度阶段（`L1 坐标抽取 → 30 项硬规则比对 → 组装溯源报告`）。
- **已擦除存证态**：原件删除后右侧预览区展示沉稳的印章式回执卡片（擦除时间 + 原件 SHA-256 哈希 + 180 天存证声明），把安全感具象化。
- **Agent HTML 生成准则**：
  1. 原封不动粘贴 `output/tokens.css` 的 `:root {}` 块，正文零硬编码 Hex；
  2. 所有金额/箱数/重量/HS 编码/规则号必须套 `font-family: var(--font-mono)` 与 `tabular-nums`；
  3. 列表卡严禁套娃、单行最多 1 个状态徽章、按钮严控 2–6 字动词（中文）或 1–3 词（英文）；
  4. 审单工作台严格展示 56px 自动收起窄侧栏与真实朱砂红框溯源签名，零 Lorem Ipsum、零设计自述废话。

---

## 9. 设计禁忌

1. **禁止在界面中出现任何硬编码 Hex 或紫/青渐变科技风**：所有色彩必须引用 `tokens.css` 变量；渐变荧光会破坏外贸合规工具的权威账本感。
2. **禁止使用超过 `10px` 的大圆角（胶囊徽章 `--radius-pill` 除外）**：过圆的卡片显得幼稚松散，削弱精密核单仪器的严谨气质。
3. **禁止每屏超过 2 处可见 `--accent` 强调色或使用语义红/绿做非审计装饰**：过度染色会稀释用户对真正致命红灯不符点的警觉。
4. **禁止混搭卡片位移（`translateY`）悬停动画**：密集数字比对场景下卡片跳动会打断视线定位，全站只能用色彩响应型边框/底色微变。
5. **禁止单靠颜色表达红绿灯状态**：所有红/琥珀/绿状态必须同时配文字标签或图标（如 `P0 致命` / `P1 预警` / `已通过`），保障色觉障碍用户与黑白打印可读性。
6. **禁止在界面中暴露内部技术黑话、空壳占位或“零错/保证免拒付”夸大文案**：每条报错与提示必须说人话并给出明确下一步动作。
