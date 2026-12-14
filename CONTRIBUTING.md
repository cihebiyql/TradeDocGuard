# 贡献指南

感谢参与！无论你是业务、开发还是 AI 助手，改这个项目前请先看这里。

## 一、想改东西？先开 issue

1. 去 **Issues → New issue**
2. 选模板：
   - 想要新功能 / 改东西 → **提需求或改动**
   - 出错了 → **报 Bug**
3. 填完提交。**不要提空白 issue。**

## 二、怎么改代码（开发 / AI Agent）

```bash
# 1. 拉代码 + 开分支（别在 main 上直接改！）
git pull
git checkout -b feat/<简短描述>      # 新功能用 feat/，改文档用 docs/，修 bug 用 fix/

# 2. 改代码（严格按先红后绿 TDD 与 8D 同类缺陷横扫）

# 3. 推上去
git push origin feat/<简短描述>

# 4. 去 GitHub 提 Pull Request，关联 issue（写 Closes #编号）
```

**分支命名约定**：
- `feat/*` 新功能
- `fix/*` 修 bug
- `docs/*` 改文档
- `refactor/*` 重构（不改行为）

## 三、PR 合并条件

1. CI 测试**全绿**（自动跑，不绿不能合）
2. 至少 1 人 review 通过（CODEOWNERS 自动指派 `@cihebiyql`）
3. PR 描述写清改了什么、关联哪个 issue 与真实测试证据

## 四、铁律

- **main 受保护**，重大合并走 PR 与独立审计签字。
- **main 上永远：文档 = 代码 = 测试**，三者一致，严禁 Mock 假绿。
- **改了行为就要同步文档**——别只改代码不改文档。

---

> 本项目遵循「小软件自动化工坊」工程体系与「200 万·AI 落地营」套件：需求用 `prd-master`、设计用 `design-master`、测试用 `tdd-master`、协作由 `git-master` 配置。
