# TDD 测试设计文档：无障碍（全站横切层）

> 工程视角的测试设计，回答"怎么验证这个单元行为正确"。**给 Coding Agent 消费**：它按优先级从 P0 起逐条翻译成可执行测试、逐条勾绿。
>
> **本文档只含交付内容。** Gate 线索提取、ISTQB 推导、覆盖率自检等内控步骤由测试单元设计师在生成时执行，不在本文档体现。

---

## 1. 单元元信息

| 字段 | 内容 |
| :--- | :--- |
| 测试层 | 无障碍 |
| 单元短码 | `A11Y` |
| 对应上游产物 | `output/DESIGN.md`（§2 色彩美学 / §6 组件设计 / §7 动效与交互物理 / §9 设计禁忌）、`output/tokens.css`、`output/测试决策蓝图.md`（§1.7 / §3）、`output/页面清单.md`、`output/pages/阶段1_审单工作流_双栏审单与红框溯源台.md`（§4–§8, §11.2）及全部 7 个 MVP 页面文档无障碍与键盘体验条款 |
| 所属产品 / 模块 | TradeDocGuard / 全站无障碍横切层 |
| 覆盖范围（横切层填） | 全部 7 个 MVP 路由（`/`、`/login`、`/audits`、`/audits/new`、`/audits/[id]` 含游客演示 `/audits/demo`、`/masters`、`/settings`）及全站模态弹窗、右侧滑出抽屉、表单控件与语义色板令牌 |
| 技术栈（可选） | Next.js 16.5.1 + React 19.3.1 + TypeScript 7.0.2 + Tailwind CSS 4.3.5 + Vitest 5.1.2 + Playwright 1.66.0 + `@axe-core/playwright` |
| 复杂度（内控判定结果，可省） | M |

---

## 2. 测试策略

### 2.1 测试优先级

> 从 PRD 验收标准重要度 + 测试决策蓝图门禁（全部 P0 + P1 用例 100% 转绿 = 交付）推导。

| 优先级 | 测试维度 | 依据来源 | 理由 |
| :--- | :--- | :--- | :--- |
| P0 | WCAG 2.2 AA 全量色板与运行时对比度校验、全站红绿灯非纯色三元编码、审单台 `J/K` 与 `Space` 键盘流及输入防冲突、核心模态弹窗（勘误单 / 二次确认擦除 / 401 重登）焦点陷阱与 `Esc` 策略、全站表单 `label`/`aria-invalid`/`aria-describedby` 关联 | `测试决策蓝图.md §1(7), §3`、`DESIGN.md §2, §6, §9`、`tokens.css`、`双栏审单与红框溯源台.md §5.1, §6.3, §7.2, §11.2 U-02/U-04/U-05` | 外贸单证员高频连续核单 6–8 小时，若色觉障碍不可辨、对比度失真、快捷键与行内纠偏输入冲突、401/擦除弹窗焦点泄露或误关，将直接引发漏看 P0 致命错或草稿/原件事故 |
| P1 | 全站 7 路由 `Tab` 顺序可达与可见焦点环（含 56px 自动收起窄轨图标无障碍命名）、`prefers-reduced-motion: reduce` 动效降级归零与色彩响应（Color-Response）零位移约束 | `DESIGN.md §6, §7, §9 禁忌4`、`双栏审单与红框溯源台.md §4.2, §11.2 U-05`、`登录与注册.md U-02`、`新建审单与上传瞬检.md U-07`、`客户抬头与HS编码库.md U-04` | 保障纯键盘用户完整走通全站闭环，且避免动效敏感用户在密集核对数字时产生眩晕或视线跳动干扰 |
| P2 | 全站语义地标（`<nav>`/`<main>`/`<h1>` 层级）、中英切换 `<html lang>` 同步与核销进度 / Toast / 加载阶段 `aria-live` 动态播报 | `双栏审单与红框溯源台.md §5.1, §7.1`、`DESIGN.md §8` | 增强屏幕阅读器导航效率与非阻塞反馈可感知性，作为体验完善闸口 |

### 2.2 不测什么

- **不测**：30 条确定性规则 `R01–R30` 的 `Decimal` 算术正确性、PDF `CropBox`/`Rotate` 坐标归一化精度与 Excel 合并单元格解析逻辑 —— 由单元层（`unit/`）与集成契约层（`integration/`）负责。
- **不测**：跨工作区水平/垂直越权、401 Token 伪造验签、XSS 脚本执行拦截与 `WeasyPrint` 白名单 SSRF 防护 —— 由安全鉴权横切层（`crosscut/安全鉴权_TDD.md`）负责（本层仅验证 401 重登弹窗焦点陷阱与表单错误信息安全关联）。
- **不测**：L1 解析 P95 ≤ 2.5s 耗时、大单据首屏内存与并发压测 —— 由性能基线横切层（`crosscut/性能基线_TDD.md`）负责。
- **不测**：阶段 2/3 未上线页面（邮箱收单预审配置、成员邀请与权限管理、原产地证扩展审单）—— 严格限定于 MVP 阶段 7 个页面路由。
- **不测**：用户上传的原始第三方 PDF/扫描件图片内容本身的文字对比度及浏览器内置下载管理器 UI —— 仅测 TradeDocGuard 应用自身渲染外壳、叠加朱砂红框、虚拟 Excel 表格、控件与弹窗。

---

## 3. 测试用例清单

> 每条用例三件套齐全：**ID**（`A-A11Y-01` 起顺序递增）+ **预期失败原因**（红阶段可验证的具体失败方式）+ **来源**（追溯上游规范与验收项）。

### 3.1 [色彩对比度与视觉语义]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| A-A11Y-01 | WCAG 2.2 AA 全量色板令牌与 7 路由运行时对比度 ≥ 4.5:1 自动化校验 | P0 | 系统已加载 `output/tokens.css`（浅色暖纸模式 `--bg: #F8F7F4`、`--surface: #FFFFFF`、`--surface-warm: #F2F0EA`），且 7 个 MVP 路由（`/`、`/login`、`/audits`、`/audits/new`、`/audits/demo` 与实单 `/audits/[id]`、`/masters`、`/settings`）含完整数据态与红/琥珀/绿/灰四类徽章、字符 Diff 胶囊与按钮 | ① 静态解析 `output/tokens.css` 对全部前景/背景组合（`--fg`/`--fg-2`/`--muted`/`--meta`/`--accent` 分别置于 `--bg`/`--surface`/`--surface-warm`，`--accent-on` 置于 `--accent`，`--danger`/`--warn`/`--success` 置于 `--surface`/`--bg`）按 WCAG 2.2 相对亮度公式计算对比度；② 使用 Playwright + `@axe-core/playwright` 在 1280×720 视口逐页运行 `color-contrast` 自动化审计（覆盖按钮常态/悬停、`.tdg-badge-danger/warn/success`、`.tdg-diff-del/ins`、表头与免责声明小字） | ① 静态色板全量合法文字组合对比度均 `>= 4.5:1`（`--fg/#F8F7F4 = 16.43:1`、`--fg-2/#F8F7F4 = 9.67:1`、`--muted/#F8F7F4 = 6.03:1`、`--accent-on/#0B4F6C = 8.94:1`、`--danger/#FFFFFF = 6.47:1`、`--warn/#FFFFFF = 7.31:1`、`--success/#FFFFFF = 5.02:1`、`--success/#F8F7F4 = 4.68:1`）；② 7 个路由运行时 `axe-core` `color-contrast` 违规数为 `0`，且不存在将 `--success`（`#15803D`）直接置于 `--surface-warm`（`#F2F0EA`，实测仅 `4.40:1`）或过深淡色叠底导致渲染像素对比度跌破 `4.5:1` 的违规元素 | 未引入 `tokens.css`、组件硬编码浅灰占位/次级色（如 `#94A3B8`）、或将 `--success` 文字直接放在 `--surface-warm` / 不合规混色徽章底上时，静态对比度计算断言 `< 4.5` 失败或 `axe-core` 返回非空 `color-contrast` violations 列表（含违规节点 CSS 选择器与实测低于 4.5 的比值） | `DESIGN.md §2`、`tokens.css`、`测试决策蓝图.md §1(7)`、`双栏审单与红框溯源台.md §11.2 U-05`、`配额计费与隐私设置.md §11.2 U-02` |
| A-A11Y-02 | 全站红绿灯与审计状态三元编码（非纯色表达与灰度可辨） | P0 | 分别访问含 `P0`、`P1`、`PASS`、`SKIPPED`、`L2 扫描` 及字符级 Diff（如 `R24` `Pvt Ltd` vs `Private Limited`）的 `/audits/[id]`，以及含状态列的 `/audits`、含瞬检拦截/L2 警告的 `/audits/new`、含来源标签的 `/masters`、含 80% 预警条/10% 弹性缓冲条/配额耗尽提示/存证触发徽章的 `/settings` | 在 `EN` 与 `中文` 双语下分别检查全部状态徽章、统计芯片、进度预警条与 Diff 词元的 DOM 结构与无障碍名称，并模拟灰度视图及 `forced-colors: active` 强制高对比度模式验证区分度 | ① 每个红/琥珀/绿/灰语义状态均严格具备「语义色 + 明确非空文字标签（如 `P0 致命`/`P1 预警`/`已通过`/`缺单跳过`）+ 独立形状图标（如实心警示圆/三角警示/对勾圆/短横线圆，装饰 SVG 设 `aria-hidden="true"`）」，不存在仅靠圆点颜色或纯色边框表达状态的元素；② 实体字符级 Diff 中删除词元除朱砂红底外必带语义 `<del>` 或 `text-decoration-line: line-through`（非纯红绿背景区分），新增/基线词元带明确单据标签与视觉强调；③ `forced-colors: active` 与去色后不同严重级仍可通过文字与图形 100% 区分 | 状态组件仅渲染彩色圆点（`innerText.trim() === ""` 且无 `aria-label`）、不同严重级复用同一图标或漏渲染图标、或字符 Diff 仅用红/绿背景色而缺少 `<del>`/`line-through` 时，断言每个 `[data-severity]`/`[data-status]` 节点的非空文本、图标差异及删除线样式失败 | `DESIGN.md §6, §9 禁忌5`、`双栏审单与红框溯源台.md §5.1, §11.2 U-05`、`新建审单与上传瞬检.md §11.2 U-07`、`客户抬头与HS编码库.md §11.2 U-04`、`配额计费与隐私设置.md §11.2 U-02` |

### 3.2 [审单台键盘流与快捷键防冲突]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| A-A11Y-03 | 双栏审单台 `J/K`（`↓/↑`）切错与 `Space` 核销键盘可达及右栏联动 | P0 | 用户打开 `/audits/[id]`（或 `/audits/demo`），左栏加载 ≥ 3 条含不同 `SourceAnchor`（PDF 与 Excel）的不符点卡片，默认选中第 1 条未核销 P0 卡片，且当前焦点不在任何输入控件或模态弹窗内 | 全程不使用鼠标：① 连续按 `J`（及 `ArrowDown`）移至第 2、第 3 条，再在末尾继续按 `J` 测下边界，随后按 `K`（及 `ArrowUp`）回退至第 1 条并在首条继续按 `K` 测上边界；② 在当前聚焦卡片按 `Space` 两次（首次标已核销、二次取消核销）；③ 快速连按 `J → Space → J → Space` | ① 每次合法 `J`/`K` 切换均移动当前激活态与可见焦点环（`:focus-visible` / `aria-current="true"`），卡片平滑滚入左栏可视区不被吸顶栏遮挡，且右栏在 `<= 200ms` 内同步切至该卡首个 `SourceAnchor` 文档并高亮 PDF 红框或 Excel 单元格；首尾越界按键安全停留在当前边界，零报错且不丢焦点；② 按 `Space` 阻止页面误滚动，准确切换卡片核销控件 `aria-checked="true"` / `"false"`，顶栏 `已核销 X/Y` 计数实时增减并与服务端状态一致；③ 快速连按后焦点索引与各卡核销态无错位或双触发 | 未绑定全局键盘监听、未调用 `preventDefault()` 导致按 `Space` 触发容器滚动、未将激活卡片设为可聚焦元素（缺 `tabIndex` 管理）、或右栏锚点未响应键盘选中变化时，断言当前聚焦卡片 ID、右栏激活文档/红框锚点、`aria-checked` 或顶栏 `已核销` 文本更新失败 | `双栏审单与红框溯源台.md §6.2 流程1, §6.3, §11.1 F-02, §11.2 U-02`、`DESIGN.md §6` |
| A-A11Y-04 | 聚焦 `<input>`/`<textarea>`/`<select>` 及弹窗态时屏蔽 `J/K`/`Space`/`1-4` 快捷键冲突 | P0 | 用户在 `/audits/[id]` 中处于第 1 条不符点卡片（右栏显示第 1 份文档 `CI`），依次将键盘焦点置入以下 5 类编辑/阻塞场景：① 展开行内轨道 A 解析纠偏的「原文真实值」`<input>`；② 展开行内轨道 B「勘误补充说明」`<textarea>`；③ 展开列映射校准中的字段下拉 `<select>`；④ 右栏 PDF 工具栏页码跳页 `<input>`；⑤ 打开三态《勘误清单》弹窗内的控件 | 在上述每个聚焦状态下，依次键入 `j`、`k`、` `（Space）、`2`（切文档快捷键）以及完整文本串 `"JK 123 space test"` | ① 所有字符（含 `j`/`k`/`Space`/`1-4`）均按原生输入完整写入目标输入框或由 `<select>` 正常响应，输入框 `value` 与输入完全一致；② 背景左栏当前选中卡片 ID 不变、卡片 `aria-checked` 核销状态不变、右栏当前激活文档 Tab 不从第 1 份切至第 2 份；③ 退出输入控件并将焦点归还审单列表后，`J`/`K`/`Space` 快捷键立即恢复正常 | 键盘事件处理器未检查 `event.target` / `document.activeElement` 是否为 `INPUT`/`TEXTAREA`/`SELECT`/`[contenteditable="true"]` 或未判断弹窗栈非空直接拦截按键时，断言输入框 `value` 缺失 `j`/`k`/空格、或左栏选中项/核销态/右栏文档 Tab 发生意外跳转 | `双栏审单与红框溯源台.md §6.3, §7.2 键盘快捷键与表单输入冲突, §11.2 U-02` |

### 3.3 [模态弹窗焦点陷阱与 Esc 行为]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| A-A11Y-05 | 业务与危险确认弹窗（勘误单 / 二次确认擦除原件 / 抽屉）焦点陷阱、`Esc` 关闭与焦点归还 | P0 | 已登录用户在 `/audits/[id]`（原件未擦除），及 `/masters`（含列表）与 `/settings`（Admin 角色） | ① 在 `/audits/[id]` 用键盘触发「生成《勘误清单》」打开三态勘误单弹窗，连按 `Tab` 绕过末项、再按 `Shift+Tab` 绕过首项，随后按 `Esc`；② 触发顶栏「立即删除本票原件」打开二次确认弹窗，检验未勾选不可逆复选框时对确认按钮按 `Enter` 并巡检 `Tab` 环，随后按 `Esc` 取消；③ 在 `/settings` 打开「全量历史原件立即擦除」弹窗点击遮罩区，再按 `Esc`；④ 在 `/masters` 打开右侧滑出抽屉并输入未保存字符后按 `Esc` | ① 勘误单弹窗具 `role="dialog"`、`aria-modal="true"` 与有效 `aria-labelledby`，打开后初始焦点落入弹窗内，正向/反向 `Tab` 严格在弹窗可聚焦控件内循环（绝不泄漏至底层双栏或 56px 侧栏），按 `Esc` 关闭弹窗且焦点精确归还至「生成《勘误清单》」按钮；② 擦除确认弹窗具 `role="alertdialog"`、`aria-modal="true"`、`aria-labelledby` 与指向不可逆影响说明的 `aria-describedby`，未勾选确认框前危险确认按钮保持 `disabled`、按 `Enter` 不触发擦除请求，按 `Esc` 安全关闭且焦点归还「立即删除本票原件」按钮；③ `/settings` 全量擦除弹窗点击遮罩区不关闭，防止误操作；④ `/masters` 脏表单抽屉按 `Esc` 触发「放弃未保存修改」二次确认而非静默丢弃 | 弹窗未实现 Focus Trap 导致 `Tab` 焦点逃逸至 `document.body` 或底层按钮、缺 `role="dialog"`/`role="alertdialog"`/`aria-modal="true"`、关闭后焦点跌回 `body` 未归还触发按钮、未勾选确认框即可提交擦除、或全量擦除弹窗点遮罩即关闭时，断言 `document.activeElement` 归属、ARIA 属性或网络请求次数失败 | `双栏审单与红框溯源台.md §4.1, §5.1, §6.2 流程5, §6.3, §8.2, §11.2 U-02`、`客户抬头与HS编码库.md §6.3, §11.2 U-02/U-04`、`配额计费与隐私设置.md §11.2 U-03` |
| A-A11Y-06 | 401 会话过期页内重登保活弹窗强焦点陷阱、自动聚焦与禁止 `Esc`/遮罩误关拦截 | P0 | 已登录用户在 `/audits/[id]` 展开行内纠偏面板并录入未保存草稿值（如 `"150.00"`），此时后端会话已失效，下一次保存/重跑请求返回 `401 Unauthorized` | 点击保存触发 401 弹出「页内重登保活弹窗」后：① 检查初始焦点落点与 ARIA 角色；② 连按 `Tab` 与 `Shift+Tab` 验证焦点环；③ 连续按 `Esc` 并点击弹窗外部遮罩层；④ 输入错误密码按 `Enter` 提交；⑤ 输入正确密码按 `Enter` 提交 | ① 页面绝不跳转 `/login`，底层行内草稿 `"150.00"` 完整保留，弹窗渲染 `role="alertdialog"`（或 `role="dialog"`）+ `aria-modal="true"`，初始焦点自动落入密码 `<input>`；② `Tab`/`Shift+Tab` 严格锁定在弹窗内部（密码框 / 显示密码按钮 /「重新登录并继续」/「放弃草稿并切换账号」），底层审单台控件完全不可达（`inert` 或焦点拦截）；③ 按 `Esc` 与点击遮罩层均被**严格拦截**，弹窗保持开启不误关；④ 错密提交后弹窗内联报错（`aria-invalid="true"` + `aria-describedby`），不清空底层草稿且焦点保持在密码框可重试；⑤ 正确重登后弹窗关闭、自动重放原保存请求并恢复可操作的键盘焦点上下文 | 401 拦截器粗暴 `router.push('/login')` 清空草稿、弹窗未自动聚焦密码框、按 `Esc` 或点遮罩错误关闭重登窗导致页面陷入未登录死锁态、或 `Tab` 穿透至底层审单卡片时，断言 URL 未变更、弹窗可见性仍为 `true`、`document.activeElement` 为密码框及重登后草稿续传成功均失败 | `双栏审单与红框溯源台.md §5.1, §6.2 流程6, §6.3, §7.2, §11.2 U-04`、`配额计费与隐私设置.md §11.2 U-05`、`客户抬头与HS编码库.md §11.2 U-06` |

### 3.4 [表单语义关联与错误播报]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| A-A11Y-07 | 全站表单显式 `label`、`aria-invalid`、`aria-describedby` 关联与错误聚焦 | P0 | 分别打开全站 4 处核心表单：① `/login`（登录与免费注册两 Tab，含密码显隐切换按钮）；② `/audits/[id]` 行内双轨纠偏（轨道 A 原文真实值 / 轨道 B 建议正确值 / P1 豁免理由）与 401 重登密码框；③ `/masters` 右侧抽屉（标准抬头与 HS 编码表单）；④ `/settings`（国内对公开票/升级预约表单与全量擦除确认口令框） | ① 静态与 DOM 扫描全部 `<input>`、`<textarea>`、`<select>` 及复选框的程序化标签关联；② 分别输入典型无效/空值并触发失焦与提交（`/login` 空邮箱与弱密码、轨道 A 负数重量 `"-5"`、`/masters` 5 位非法 HS 编码 `"85044"` 与空公司名、`/settings` 错口令 `"wipe"`）；③ 将上述字段修正为合法值并重新失焦 | ① 所有表单控件均通过 `<label htmlFor>`、包裹式 `<label>` 或 `aria-labelledby` 绑定非空可见标签（严禁仅依赖 `placeholder`），密码显隐切换按钮具动态 `aria-label`（`显示密码`/`隐藏密码` 或英文对应）及 `aria-pressed` 状态；② 校验失败字段立即设置 `aria-invalid="true"`（视觉同步 `.tdg-input[aria-invalid="true"]` 红框），其 `aria-describedby` 指向页面中真实存在且可见的对应行内错误节点 `id`（节点带 `role="alert"` 或位于 `aria-live="polite"` 容器中），点击提交失败时焦点自动移至首个错误控件；③ 输入合法值后 `aria-invalid` 清除为 `"false"`（或移除属性），旧错误节点消失且 `aria-describedby` 不残留失效 ID 引用 | 输入框仅写 `placeholder` 无 `<label>`、校验失败仅加红色边框类名而未写 `aria-invalid="true"`、错误文案未通过 `id` + `aria-describedby` 关联到输入框、提交失败焦点滞留在提交按钮、或修正合法值后 `aria-invalid="true"` 未重置时，断言 `getByLabel`、属性 `aria-invalid`、`aria-describedby` 目标元素非空文本及 `document.activeElement` 失败 | `DESIGN.md §6 (.tdg-input[aria-invalid="true"])`、`登录与注册.md §5.1, §11.2 U-02`、`双栏审单与红框溯源台.md §8.2`、`客户抬头与HS编码库.md §8.2, §11.2 U-05`、`配额计费与隐私设置.md §11.2 U-06`、`落地页与免费试跑.md §11.2 U-04` |

### 3.5 [全站键盘可达、动效降级与语义地标]

| ID | 用例名称 | 优先级 | Given | When | Then | 预期失败原因 | 来源 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| A-A11Y-08 | 全站 7 路由 `Tab` 键盘可达、可见 `--focus-ring` 焦点环与 56px 窄轨图标命名 | P1 | 在 1280×720 视口下依次访问全部 7 个 MVP 路由（`/`、`/login`、`/audits`、`/audits/new`、`/audits/[id]`、`/masters`、`/settings`），其中 `/audits/[id]` 左侧导航已自动折叠为 56px 图标轨 | 仅使用 `Tab`、`Shift+Tab` 与 `Enter`/`Space` 顺序遍历每页顶部导航、左侧栏图标、主操作按钮、筛选药丸、文档 Tab、文件上传触发器（`/audits/new`）与中英语言切换器，并核查每个获得焦点元素的计算样式与无障碍名称 | ① 全站所有核心交互元素均可通过自然 DOM 顺序 `Tab` 到达并由 `Enter`/`Space` 激活，不存在正数 `tabindex > 0` 破坏顺序、不存在非语义可点击 `<div>`/`<span>` 键盘不可达，且页面无键盘死循环陷阱；② 聚焦态元素均渲染清晰可见焦点环（`box-shadow` 匹配 `--focus-ring` 或 `outline-style !== 'none'` 且与背景对比度 `>= 3:1`），严禁 `outline: none` 且无替代环；③ `/audits/[id]` 56px 折叠图标轨上每个图标入口（审单任务台 / 客户抬头主数据 / 配额与隐私设置 / 语言切换 / 账户菜单）均具备非空程序化 `aria-label`（与当前 `EN`/`中文` 语态一致），且键盘聚焦时同步呈现提示标签而非仅靠鼠标悬停 | 筛选药丸/卡片/上传区用 `<div onClick>` 实现未加键盘交互、全局 CSS 重置写死 `:focus { outline: none }` 漏加 `--focus-ring`、或 56px 折叠侧栏隐藏文字后忘记给图标按钮补 `aria-label` 时，断言 Tab 可达集合、计算焦点环样式非 `none` 或 `accessibleName` 非空失败 | `DESIGN.md §6`、`tokens.css (--focus-ring)`、`双栏审单与红框溯源台.md §4.2, §5.1`、`登录与注册.md §11.2 U-02`、`新建审单与上传瞬检.md §11.2 U-07`、`客户抬头与HS编码库.md §11.2 U-04` |
| A-A11Y-09 | `prefers-reduced-motion: reduce` 动效降级归零与色彩响应零位移物理约束 | P1 | 在 Playwright 中加载 `/audits/[id]`（含 `.tdg-stagger-item` 卡片流、激活态 `.tdg-evidence-box[data-active="true"]` 朱砂红框、`.tdg-btn`、`.tdg-finding-card`、模态弹窗与 `/masters` `.tdg-drawer-panel` 滑出抽屉） | ① 在 `reducedMotion: 'no-preference'` 下对 `.tdg-finding-card` 与列表卡执行悬停与点击激活，读取 `getComputedStyle(el).transform`；② 切换 Playwright `page.emulateMedia({ reducedMotion: 'reduce' })`，重新触发卡片进场、按 `J/K` 切错激活红框脉动、点击按钮与展开抽屉/弹窗，检查上述全部选择器的 `animationName`/`animationDuration` 与 `transitionDuration` | ① 在默认与降级两种模式下，悬停/激活 `.tdg-finding-card` 及全站卡片均保持 `transform === 'none'`（严格遵守色彩响应型物理，零 `translateY` 弹跳或缩放）；② 在 `prefers-reduced-motion: reduce` 下，`.tdg-stagger-item`、`.tdg-evidence-box[data-active="true"]`、`.tdg-btn`、`.tdg-finding-card`、`.tdg-drawer-panel` 及弹窗容器的计算样式均为 `animationName === 'none'`（或 `animationDuration === '0s'`）且 `transitionDuration === '0s'`，红框切换与抽屉开关瞬间完成且交互功能不受影响 | 样式表漏写 `@media (prefers-reduced-motion: reduce)` 规则、Tailwind `transition-*`/`animate-*` 类未叠加 `motion-reduce:transition-none motion-reduce:animate-none`、或卡片悬停误加 `hover:-translate-y-0.5` 位移时，断言计算 `transitionDuration === '0s'`、`animationName === 'none'` 或 `transform === 'none'` 失败 | `DESIGN.md §6, §7 (@media (prefers-reduced-motion: reduce)), §9 禁忌4`、`tokens.css`、`双栏审单与红框溯源台.md §11.2 U-05` |
| A-A11Y-10 | 全站语义地标、双语 `<html lang>` 同步与核销/Toast/加载进度 `aria-live` 播报 | P2 | 用户依次访问 `/`、`/audits`、`/audits/[id]`、`/masters`、`/settings`，初始界面语言为 `EN` | ① 使用 `@axe-core/playwright` 检查页面地标（`<nav>`、`<main>`、单一主 `<h1>` 且无跳级标题）；② 点击顶栏 `EN / 中` 切换为中文再切回英文，检查 `document.documentElement.lang`；③ 在 `/audits/[id]` 按 `Space` 切换核销、点击「一键复制全文」触发 2.5s 非阻塞 Toast、以及进入加载态观察阶段提示文本 | ① 每页均包含唯一主 `<main>` 与具区分 `aria-label` 的 `<nav>` 地标，标题层级连续无跳级（`h1 → h2 → h3`）；② 切换界面语言时 `<html lang>` 同步在 `"en"` 与 `"zh-CN"` 间更新（便于屏幕阅读器切换发音引擎）；③ 核销进度更新、复制成功 Toast（`role="status"` / `aria-live="polite"`）与确定性加载进度（`L1 坐标抽取 → 30 项硬规则比对 → 组装溯源报告`）均挂载可读的礼貌动态播报区域且不抢夺当前键盘焦点 | 页面全部用无语义 `<div>` 堆叠缺少 `<main>`/`<nav>`、切换 `next-intl` 语言未更新 `<html lang>`、或 Toast 与核销进度条缺少 `role="status"`/`aria-live="polite"`（或错误抢焦点）时，断言 `axe` 地标规则、`document.documentElement.lang` 与 `aria-live` 区域文本更新失败 | `DESIGN.md §8`、`双栏审单与红框溯源台.md §5.1, §7.1`、`配额计费与隐私设置.md §11.2 U-04`、`落地页与免费试跑.md §11.2 U-02` |

---

## 4. Mock 策略

> 只 mock 外部环境边界与瞬态故障触发器，绝不 mock 样式、焦点管理、键盘分发或表单校验本体。**测真实行为，不测 mock 行为。**

### 4.1 必须 Mock 的外部依赖

| 依赖 | Mock 方式 | 理由 | 关联用例 |
| :--- | :--- | :--- | :--- |
| 浏览器操作系统无障碍媒体偏好 | 通过 Playwright `page.emulateMedia({ reducedMotion: 'reduce' })` 与 `forcedColors: 'active'` 注入浏览器级媒体特性 | 无头 CI 环境无法切换真实操作系统设置，需确定性触发 `@media (prefers-reduced-motion: reduce)` 与高对比度模式 | `A-A11Y-02`、`A-A11Y-09` |
| 401 会话过期瞬态响应 | 在 Playwright 网络层对当前票次纠偏保存接口单次拦截返回完整镜像真实契约的 `401 Unauthorized` JSON（含错误码与消息），随后放行真实重登接口与重放请求 | 避免在测试中等待真实 JWT 过期 TTL，同时保持重登认证与请求重放走真实链路 | `A-A11Y-06` |
| 海外 MoR 收款通道能力状态（未配密钥态） | 使用测试环境后端真实下发的 `checkout_mode: "reservation"` 完整能力响应对象 | 真实第三方 MoR 结账页不可在 CI 实付，用于稳定触达 `/settings` 降级预约表单做表单标签与校验关联测试 | `A-A11Y-07`、`A-A11Y-08` |
| 多状态审单票次测试数据 | 使用 `/audits/demo` 内置脱敏陷阱票及测试数据库中基于 `fixtures/golden/` 真解析落库的票次记录（完整包含 `P0`/`P1`/`PASS`/`SKIPPED`、`L2`、`diff_tokens` 与 PDF/Excel 双锚点） | 满足禁 Mock 解析结果红线，同时保证红/琥珀/绿/灰四态、Diff 词元与多单锚点在一屏内全部就绪 | `A-A11Y-01`–`A-A11Y-05`、`A-A11Y-07`–`A-A11Y-10` |

### 4.2 禁止 Mock 的内部单元

| 单元 | 理由 |
| :--- | :--- |
| `output/tokens.css` 与真实浏览器计算样式（`getComputedStyle`） | 对比度与 `prefers-reduced-motion` 校验必须落在真实编译后 CSS 与像素级渲染属性上，mock 样式或跳过 `color-mix` 计算等于假绿灯 |
| `@axe-core/playwright` 规则集（`color-contrast`、`label`、`aria-*`） | 严禁禁用或白名单豁免核心 WCAG 2.2 AA 规则来凑通过 |
| 审单台键盘快捷键调度器（`J`/`K`/`Space`/`1-4`/`Esc`）与输入焦点守卫 | 被测对象本身，必须经真实 `page.keyboard.press` 驱动并核验真实 `document.activeElement` 与状态变更 |
| 模态弹窗 Focus Trap / Focus Restore 与 `inert` 隔离机制 | 被测对象本身，必须通过真实 `Tab`/`Shift+Tab`/`Esc` 键盘遍历验证焦点绝不泄露且关闭后准确归还 |
| 全站表单校验逻辑与 `aria-invalid`/`aria-describedby` 状态绑定 | 被测对象本身，必须由真实输入/失焦/提交交互驱动 DOM 属性更新，禁止直接写死静态错误 DOM 敷衍测试 |
| 红绿灯三元状态徽章组件与 `next-intl` 双语切换 | 必须验证真实组件在 `EN`/`中文` 双语下均输出「颜色 + 文字 + 图标」，避免仅在单语或假节点上通过 |

> Mock 数据必须完整镜像真实响应结构（含完整错误码、字段类型与嵌套锚点结构），严禁只填当前用例需要的局部字段造成静默通过。

---

## 5. 实现顺序建议（Coding Agent 回归证明协议）

> Coding Agent 按以下顺序实现，每条用例严格执行红-绿-重构 + 回归证明四步：
> 1. 写测试 → 跑 → **确认失败**（失败方式与"预期失败原因"一致）
> 2. 写最小实现 → 跑 → **确认通过**
> 3. **回退实现** → 跑 → **确认再次失败**（证明不是假绿灯）
> 4. 恢复实现 → 跑 → **确认通过**

**P0 实现顺序**：`A-A11Y-01 → A-A11Y-02 → A-A11Y-07 → A-A11Y-03 → A-A11Y-04 → A-A11Y-05 → A-A11Y-06`
（先夯实全局 `tokens.css` 对比度与状态组件三元编码基座 → 统一基础表单组件 `label`/`aria-invalid`/`aria-describedby` 契约 → 再落审单台键盘流与输入防冲突守卫 → 最后落常规/危险/401 阻塞三类模态弹窗焦点陷阱与 `Esc` 策略。）

**P1 实现顺序**：`A-A11Y-08 → A-A11Y-09`
（全站 7 路由 `Tab` 序、焦点环与 56px 窄轨命名收口 → 全局 `prefers-reduced-motion: reduce` 动效降级与零位移色彩响应约束收口。）

**P2 实现顺序**：`A-A11Y-10`
（语义地标、`<html lang>` 双语同步与 `aria-live` 动态播报收口。）
