# P0-4 回测盈亏升级 实施任务卡

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 策略回测从「平均命中个数」升级为票友口径的盈亏账：总投入 / 总回收 / 净盈亏 / 回报率 / 最大回撤 / 最长连挂 / 奖级分布 + 累计盈亏曲线；支持每期回测 1–10 注；随机基准用同一口径对照。

**Architecture:** 复用 P0-3 的 `prize_check.grade_for` + `settle_entry` 逐期结算（浮动奖金额用**当期真实** prizegrades，这是历史回测的天然优势）；`strategy.py` 新增纯聚合函数 `profit_summary`；前端 `research-strategy.js` 加盈亏摘要卡与内联 SVG 净值曲线。

**Tech Stack:** FastAPI + 原生 JS + 内联 SVG（禁止图表库）。

**Spec:** [../domain-reference.md](../domain-reference.md) 第 2、3 节。**依赖 P0-3 已合并。**

## Global Constraints

见 [../README.md](../README.md)。本卡不新增 product_events 枚举。

## 范围外

- 多策略并行资金曲线叠加（P1）。
- 追加/倍数回测（每注统一按 2 元基本票）。
- 旧的 `/api/backtest/*` 僵尸路由（P2-14 处理，本卡不碰）。

---

### Task 1: 盈亏聚合纯函数 `profit_summary`

**Files:**
- Modify: `lottery_luck/strategy.py`
- Test: `tests/test_strategy.py`（追加）

**Interfaces (Produces):**
```python
def profit_summary(issue_results: list[dict]) -> dict:
    """issue_results（按期号升序）: [{"issue": str, "cost": Decimal, "returned": Decimal, "pending_count": int}]
    返回 {
      "total_cost": Decimal, "total_return": Decimal, "net": Decimal,
      "roi": float,                      # net / total_cost，4 位小数；total_cost 为 0 时 0.0
      "equity_curve": [{"issue": str, "net": Decimal}],   # 逐期累计净值
      "max_drawdown": Decimal,           # 累计净值曲线上 max(历史峰值 - 当前值)；峰值基线从 0 起算（下注前账户为 0，开局连亏计入回撤）
      "longest_losing_streak": int,      # returned == 0 的最长连续期数
      "pending_total": int,
    }"""
```

- [ ] **Step 1: 写失败测试**（期望值手算写死）：

```python
from decimal import Decimal as D
from lottery_luck.strategy import profit_summary


def _row(issue, cost, returned, pending=0):
    return {"issue": issue, "cost": D(cost), "returned": D(returned), "pending_count": pending}


def test_profit_summary_basic():
    rows = [_row("1", "2", "0"), _row("2", "2", "0"), _row("3", "2", "10"),
            _row("4", "2", "0"), _row("5", "2", "0")]
    s = profit_summary(rows)
    assert s["total_cost"] == D("10")
    assert s["total_return"] == D("10")
    assert s["net"] == D("0")
    assert s["roi"] == 0.0
    # 累计净值: -2, -4, 4, 2, 0；峰值（0 基线）: 0,0,4,4,4 → 回撤 2,4,0,2,4
    assert [p["net"] for p in s["equity_curve"]] == [D("-2"), D("-4"), D("4"), D("2"), D("0")]
    assert s["max_drawdown"] == D("4")
    assert s["longest_losing_streak"] == 2


def test_profit_summary_all_losing():
    s = profit_summary([_row("1", "2", "0"), _row("2", "2", "0"), _row("3", "2", "0")])
    assert s["net"] == D("-6") and s["max_drawdown"] == D("6") and s["longest_losing_streak"] == 3


def test_profit_summary_empty():
    s = profit_summary([])
    assert s["total_cost"] == D("0") and s["roi"] == 0.0 and s["equity_curve"] == []


def test_profit_summary_pending_counted():
    s = profit_summary([_row("1", "2", "0", pending=1)])
    assert s["pending_total"] == 1
```

- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现（不可变：不修改入参）。 **Step 4:** 跑 → 通过。
- [ ] **Step 5:** commit `feat: 回测盈亏聚合函数`

### Task 2: 回测主流程接入奖级结算

**Files:**
- Modify: `lottery_luck/strategy.py`（`run_backtest` 及 compare 链路）
- Test: `tests/test_strategy.py`

**行为（写死）：**
- 新参数 `per_issue_count: int = 1`（1–10），每期生成 N 注候选参与结算（沿用现有确定性生成，取前 N 注；随机基准同样 N 注）。
- 逐期结算：对每期每注调 `prize_check.grade_for` + `settle_entry`；`issue_grades` 用该期 `draw_detail.normalized_grades(...)`（repository 已有当期行）。**3d 组选口径不进回测**：乐透型 play_type 传 None；3d/pl3 策略票按直选结算（play_type="direct"），在响应里带 `settle_note: "3d/pl3 按直选口径回测"` 字段（仅这两个彩种）。
- 响应在现有字段基础上**新增**（不删旧字段，前端旧渲染不崩）：
```json
{"profit": { "total_cost": "200", "total_return": "158", "net": "-42", "roi": -0.21,
             "max_drawdown": "96", "longest_losing_streak": 17, "pending_total": 0,
             "equity_curve": [{"issue": "2026001", "net": "-2"}],
             "grade_histogram": {"六等奖": 11, "五等奖": 2} },
 "baseline_profit": { "同结构": "…" },
 "per_issue_count": 5}
```
- `grade_histogram` 键用 `grade_name`；Decimal 序列化为字符串。
- 明细行（现有逐期明细）每注追加 `grade_name`（null=未中）与 `returned`。
- `compare` 接口排序字段从平均命中改为 `profit.net` 降序，响应加同名字段。

- [ ] **Step 1:** 写失败测试：微型 fixture（5 期 ssq，其中 1 期让策略票命中六等奖——蓝球对上即可构造），断言 `profit.total_cost == "10"`、histogram 含 `六等奖`、baseline_profit 存在、`per_issue_count=11` → 422、明细行含 `grade_name`。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 全量 pytest → 绿（重点确认现有 strategy 测试不回归）。
- [ ] **Step 5:** commit `feat: 回测接入奖级与盈亏口径`

### Task 3: 前端盈亏展示

**Files:**
- Modify: `web/research-strategy.js`
- Modify: `web/analysis.html`（回测表单加「每期注数」数字输入，min 1 max 10 默认 1，label `每期注数`）
- Test: `tests/test_frontend_behavior.py`

**渲染（写死）：**
1. 盈亏摘要卡（回测结果最上方，两列对照 `本策略 / 随机基准`）：行序 `总投入 / 总回收 / 净盈亏 / 回报率 / 最大回撤 / 最长连挂`。金额格式 `X 元`（千分位）；净盈亏为负加 class `pnl-negative`（色值用现有警示色变量）；回报率 `±X.X%`。`pending_total>0` 时卡底加小字 `含 N 注浮动奖金未公布，按 0 计入`。
2. 净值曲线：摘要卡下方内联 SVG——
```html
<svg viewBox="0 0 600 120" preserveAspectRatio="none" class="equity-svg" role="img" aria-label="累计盈亏曲线">
  <line class="equity-zero" x1="0" x2="600" stroke-dasharray="4 4"/>   <!-- 零轴，0 在值域内才画 -->
  <polyline class="equity-line" fill="none" stroke-width="2"/>
</svg>
```
   x 均分 [0,600]，y 线性映射到 [8,112]（上下留 8px），只画策略线不画基准线；CSS：`.equity-line{stroke:var(--accent,#c9a227)}`、`.equity-zero{stroke:rgba(255,255,255,.25)}`。SVG 用 `createElementNS` 构建。
3. 奖级分布：`grade_histogram` 渲染为 chip 列表 `六等奖 ×11`；空对象显示 `本次回测未命中任何奖级`。
4. 逐期明细表追加两列 `奖级 | 回收`。
5. 3d/pl3 有 `settle_note` 时在摘要卡顶部显示该原文小字。

- [ ] **Step 1:** 前端行为失败测试：`analysis.html?game=ssq&view=strategy` 跑一次回测（fixture 数据），断言出现 `总投入`、`.equity-svg` 的 polyline `points` 非空、明细表含 `奖级` 列头；`每期注数` 输入 5 后重跑，断言请求体带 `per_issue_count: 5`（Playwright 拦截请求断言）。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 跑该测试 + `node --check` → 绿。
- [ ] **Step 5:** `cd frontend && npm run sync:legacy`，提交两目录。
- [ ] **Step 6:** 根 README「当前能力」策略验证条目追加：`回测按奖级与真实历史奖金结算，输出总投入、总回收、净盈亏、回报率、最大回撤、最长连挂与累计盈亏曲线，支持每期 1-10 注`。
- [ ] **Step 7:** commit `feat: 策略回测盈亏展示`

## 执行后修订（2026-08-30 规划者裁定）

本卡与 P0-3.1/P0-3.2 已由执行者完成（提交 17fb17b…ceff446）。裁定如下：

**最大回撤口径（未决问题 1）：确认「0 基线」为正式口径。** 原卡注释「峰值 -2,-2,4,4,4」有误（该口径与同卡 `test_profit_summary_all_losing` 的期望值 6 矛盾）；执行者选择的「下注前账户为 0，开局连亏计入回撤」是唯一同时满足两条断言的口径，也更符合票友直觉。卡内注释已订正，实现不动。

**超范围申报十项全部接受，两项升格为先例：**
- `draw_queries.py` 下沉（repository 817→661，re-export 兼容，循环依赖消除、延迟 import 改回模块级）——正是 P0-3 裁定备注要求的做法，作为「文件触顶就地下沉」的标准先例。
- 卡内函数名 `run_backtest` 与实际 `backtest_strategy_lab` 不符时按实际代码执行并申报——处理正确；规划者写卡时未核实函数名，是卡的缺陷。
- 其余八项（批量查询 `recent_draws_with_grades`、compare 旧断言更新、明细 ol→table、`NON_CONDITION_FORM_KEYS`、样式块、「最长连挂」单位取期、先行 docs 提交）均接受。

**存量超限文件（未决问题 2）：不开专项拆分卡。** 十个既有超 800 行文件维持现状；政策见总纲「代码风格」新增条目——只在任务把某文件推超上限时，按 `draw_queries.py` 先例就地下沉，不做为拆而拆的专项重构。

## 验收清单

- [ ] 同一策略同一窗口跑两次结果完全一致（确定性不被破坏——现有伪随机基准种子逻辑不动）。
- [ ] 浮动奖（ssq 一二等）在回测里用的是**当期真实开奖的单注奖金**，测试有断言。
- [ ] 旧响应字段一个不少（拿改造前后的 JSON key 集合 diff 验证并写进提交信息）。
- [ ] `per_issue_count` 边界 1/10/11 都有测试。
- [ ] 总纲 DoD 全部通过。
