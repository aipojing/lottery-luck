# 执行文档总纲（P0 彩民基线功能）

> **本目录是「执行者合同」。** 拿到任务的模型/工程师只负责按任务卡执行，不负责决定做什么。
> 所有「做什么、做到什么程度、什么算完成」都已经写死在文档里；任务卡里没写的决策，
> 一律停下来向规划者提问，禁止自行发挥。

## 文档体系（阅读顺序）

| 顺序 | 文档 | 作用 | 谁读 |
| --- | --- | --- | --- |
| 1 | 本文件 | 执行协议、全局约束、任务索引 | 每个执行者，每次必读 |
| 2 | [domain-reference.md](./domain-reference.md) | 彩种规则、奖级奖金表（已对官方数据核实）、走势图规范、术语表、数据字典 | 每个执行者，每次必读 |
| 3 | `tasks/P0-x-*.md` | 单个任务卡：范围、契约、步骤、验收 | 领到该任务的执行者 |
| 4 | [tasks/backlog-P1-P2.md](./tasks/backlog-P1-P2.md) | 后续任务池（未展开成任务卡，**不可直接执行**） | 只有规划者 |

## 执行协议（必须遵守）

1. **一次只领一张任务卡**，按卡内 checkbox 顺序执行，完成一项勾一项。
2. **TDD 强制**：每个功能点先写失败测试（RED）→ 跑一次确认失败 → 最小实现（GREEN）→ 跑一次确认通过 → 重构。测试覆盖率目标 80%+。
3. **频繁提交**：每完成一个绿灯循环就 `git commit`，消息用 `feat:` / `fix:` / `test:` / `docs:` 前缀；不要攒大提交。
4. **遇到卡里没写的决策点**（命名、UI 布局、边界行为、数据语义），停止执行并提问；不要猜。
5. 任务卡里标注「先读 X 确认 Y」的步骤属于执行的一部分：读代码、把确认结果记录在提交信息或任务日志里，然后继续。
6. 任务完成的定义见每张卡末尾的「验收清单」，逐项自查后才能宣布完成。
7. **开工前先跑 `git status --short`**：工作区存在不属于本任务的未提交改动时，停下来报告并等待清理后再开工，禁止把他人改动裹进自己的提交。
8. 超出任务卡 Files 清单但确有必要的小改动（如新页面的配套样式块、与既有路由一致的缓存装饰器），允许做，但必须在完成报告里逐条申报，由规划者裁定接受或回滚。

## 全局约束（每张任务卡默认包含本节）

### 技术栈（锁死，不得引入新东西）

- 后端：FastAPI + Pydantic + SQLite（生产 Turso libSQL，通过 `lottery_luck/database.py:connect_database()` 统一访问）。
- 前端：**原生 HTML/CSS/JS**，无框架、无构建工具、无 npm 运行时依赖、无图表库（图用 table/CSS/内联 SVG 画）。
- 测试：pytest（后端）、`tests/test_frontend_behavior.py` 的 Playwright 模式（前端行为）、`node --check`（JS 语法）。
- **禁止新增 pip / npm 依赖**。需要就提问。

### 代码风格

- 不可变数据：函数返回新对象，不原地修改入参。
- 文件 ≤ 800 行（新文件目标 200–400 行），函数 ≤ 50 行，嵌套 ≤ 4 层。
- **存量超 800 行的旧文件不做专项拆分**；当你的任务把某个文件推超 800 行时，把相关函数就地下沉成独立模块并在原处 re-export 保持兼容（先例：P0-4 会话的 `draw_queries.py`，repository 817→661）。
- 系统边界全部用 Pydantic 校验，快速失败，错误信息面向用户友好、面向日志详细。
- 金额一律用 `decimal.Decimal`（快乐8 存在 4.5 元这类小数奖金），输出最多保留 2 位小数；禁止 float 算钱。
- 中文文案照抄任务卡，不要自行改写措辞。

### 前端改动流程（重要）

静态前端唯一源目录是 `web/`。改完后必须执行：

```bash
cd frontend && npm run sync:legacy
```

生成 `frontend/public/` 并把两者一起提交。**禁止手改 `frontend/public/`。**

### 验证命令（每张卡收尾都要跑）

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q          # 全量后端测试
for f in web/*.js; do node --check "$f" || exit 1; done
git diff --check
```

（用 `python -m pytest` 而不是 `.venv/bin/pytest`：本机 venv 搬移过目录，console-script 的 shebang 指向旧路径已失效。）

本地起服务：`python -m uvicorn lottery_luck.api:app --host 127.0.0.1 --port 8017`。

### 合规红线（碰了就是事故）

- 本产品**不销售彩票、不代购、不承诺中奖**。所有涉及奖金的新页面必须带免责文案（任务卡里给了原文）。
- 兑奖类展示必须注明「以官方开奖公告和实体站点兑奖为准」。
- `product_events` 事件白名单只能按任务卡新增枚举，**禁止**采集姓名、生日、原始号码、自由文本（见 `lottery_luck/product_events.py`）。
- 不得启用 `LOTTERY_LUCK_QUOTA_ENABLED`，不得改动 `quota.py`、支付/额度相关代码。
- 隐私边界（README「隐私与第三方 AI 边界」一节）不得后退。

### 数据访问约定

- 读开奖数据一律走 `lottery_luck/repository.py`，新查询加在 repository 层，路由层不写 SQL。
- 本地运行库在 `.runtime/cwl_history.sqlite`（Git 忽略）；种子库 `cwl_history/cwl_history.sqlite` 只读。
- 期号格式：福彩 `2026067`（年+3位序号）、体彩同构；期号排序用整数比较，不用字符串。

## 任务索引与依赖

```
P0-1 经典走势图        （独立，可并行）
P0-2 开奖详情页        ──┐
P0-3 中奖核对器        ←─┘ 依赖 P0-2 的奖级读取层（repository + 奖级归一化）
P0-4 回测盈亏升级      ←── 依赖 P0-3 的奖级判定函数 grade_for()
P0-5 数据回补与上架    （独立，可并行；P1 的「历史同期」依赖它）
```

| 任务卡 | 一句话范围 | 预估规模 |
| --- | --- | --- |
| [P0-1](./tasks/P0-1-classic-trend.md) | 五彩种经典表格式走势图（号码列 + 遗漏值 + 分区 + 底部统计） | 大 |
| [P0-2](./tasks/P0-2-draw-detail.md) | 开奖详情页：奖池、销量、奖级表、一等奖地区分布、翻页 | 中 |
| [P0-3](./tasks/P0-3-prize-checker.md) | 中奖核对器：号码篮/粘贴文本 vs 任意一期 → 奖级+奖金+盈亏 | 中 |
| [P0-4](./tasks/P0-4-backtest-pnl.md) | 策略回测升级为奖级+盈亏口径（成本/回收/净值/回撤） | 中 |
| [P0-5](./tasks/P0-5-data-backfill.md) | 体彩全量回补；上架排列5、七乐彩 | 中 |

## 完成定义（DoD，所有任务卡通用）

- [ ] 任务卡内所有 checkbox 已勾完，无跳过项（跳过需规划者书面同意）。
- [ ] 新增逻辑有单元测试；涉及路由有 API 测试；涉及页面有前端行为测试。
- [ ] `PYTHONPATH=. .venv/bin/python -m pytest -q` 全绿；`node --check` 全过。
- [ ] `cd frontend && npm run sync:legacy` 已执行，`web/` 与 `frontend/public/` 一起提交。
- [ ] 免责文案、隐私边界、事件白名单未被破坏。
- [ ] README「当前能力」小节按任务卡要求补了一行（卡里给了原文）。
