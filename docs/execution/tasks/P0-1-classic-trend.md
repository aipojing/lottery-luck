# P0-1 经典走势图 实施任务卡

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把研究中心「走势图」从圆点矩阵替换为大陆彩民熟悉的经典表格走势图（号码列 + 遗漏值 + 分区底色 + 底部统计行），覆盖 ssq/dlt/3d/pl3（kl8 维持现状）。

**Architecture:** 新增独立后端模块 `trend_tools.py` 提供纯函数遗漏引擎和 `GET /api/trends/{game_key}` 接口；前端新增独立组件 `web/trend-classic.js` + `web/trend-classic.css` 渲染，`analysis.js` 走势卡片改为调用新组件。不动 3D 工具箱现有走势。

**Tech Stack:** FastAPI + 原生 JS/CSS（禁止图表库）。

**Spec:** [../domain-reference.md](../domain-reference.md) 第 4 节「经典走势图规范」——UI 与遗漏口径以该节为准。

## Global Constraints

见 [../README.md](../README.md)「全局约束」，全部适用。本卡不新增 product_events 枚举。

## 范围外（禁止顺手做）

- kl8 号码级走势（维持现有区间走势）。
- 走势连线、折线（P1）。
- 3D 工具箱内的走势图改造。
- 删除 `renderAnalysisShape` 死代码（P2-14 的事）。

---

### Task 1: 遗漏引擎纯函数（`lottery_luck/trend_tools.py`）

**Files:**
- Create: `lottery_luck/trend_tools.py`
- Test: `tests/test_trend_tools.py`

**Interfaces (Produces):**
```python
def omission_cells(flag_history: list[bool], window: int) -> list[dict]:
    """flag_history: 某号码全历史逐期是否开出（升序）。
    返回窗口内每期的 cell：命中 {"hit": True}；未命中 {"hit": False, "omission": n}。
    遗漏跨窗口边界累计（用窗口前的历史回溯），从未开出过则从历史第一期起计。"""

def column_stats(window_flags: list[bool]) -> dict:
    """返回 {"appear": int, "avg_omission": float(1位小数), "max_omission": int, "max_streak": int}。
    定义见 domain-reference.md 4.4。"""
```

- [ ] **Step 1: 写失败测试**

```python
from lottery_luck.trend_tools import column_stats, omission_cells


def test_omission_cells_carries_history_before_window():
    # 9 期历史，窗口取最后 3 期；第 7 期(索引6)开出
    flags = [True, False, False, False, False, False, True, False, False]
    cells = omission_cells(flags, window=3)
    assert cells == [
        {"hit": True},
        {"hit": False, "omission": 1},
        {"hit": False, "omission": 2},
    ]


def test_omission_cells_number_never_drawn():
    flags = [False, False, False, False]
    assert omission_cells(flags, window=2) == [
        {"hit": False, "omission": 3},
        {"hit": False, "omission": 4},
    ]


def test_omission_cells_window_larger_than_history():
    flags = [False, True]
    assert omission_cells(flags, window=10) == [
        {"hit": False, "omission": 1},
        {"hit": True},
    ]


def test_column_stats():
    window_flags = [True, False, False, True, True, False]
    assert column_stats(window_flags) == {
        "appear": 3,
        "avg_omission": 1.5,   # 6 / (3+1)
        "max_omission": 2,
        "max_streak": 2,
    }


def test_column_stats_all_miss():
    assert column_stats([False, False, False]) == {
        "appear": 0,
        "avg_omission": 3.0,
        "max_omission": 3,
        "max_streak": 0,
    }
```

- [ ] **Step 2:** `PYTHONPATH=. .venv/bin/pytest tests/test_trend_tools.py -q` → 失败（模块不存在）。
- [ ] **Step 3:** 实现两个纯函数（不查库、不做 IO；`avg_omission` 用 `round(window_len / (appear + 1), 1)`）。
- [ ] **Step 4:** 同命令 → 全绿。
- [ ] **Step 5:** `git commit -m "feat: 走势图遗漏引擎纯函数"`

### Task 2: 走势 payload 组装

**Files:**
- Modify: `lottery_luck/trend_tools.py`
- Test: `tests/test_trend_tools.py`

**Interfaces (Produces):**
```python
def build_trend(game_key: str, window: int, draws: list[dict]) -> dict
```
`draws` 为该彩种**全部历史**（升序），元素含 `issue / draw_date / red_numbers / blue_number`（`repository.py` 现有行结构；先读 `repository.py` 确认字段名并把结论写进提交信息）。返回契约：

```json
{
  "game_key": "ssq", "window": 30, "sample_size": 30, "latest_issue": "2026067",
  "tables": [
    {
      "key": "main", "title": "红球走势",
      "columns": [{"key": "m01", "label": "01", "zone": "一区 01-11"}, "…33列"],
      "rows": [
        {"issue": "2026067", "draw_date": "2026-06-14",
         "cells": [{"hit": false, "omission": 4}, {"hit": true}, "…与 columns 平行"]}
      ],
      "stats": [{"appear": 5, "avg_omission": 5.0, "max_omission": 12, "max_streak": 2}, "…与 columns 平行"]
    },
    {"key": "special", "title": "蓝球走势", "columns": ["16列，zone 固定 \"蓝球\""], "rows": ["…"], "stats": ["…"]}
  ]
}
```

各彩种表结构（写死，不留给执行者判断）：

| game_key | tables | 列 | 分区 zone 文案 |
| --- | --- | --- | --- |
| ssq | main + special | 33 + 16 | `一区 01-11` / `二区 12-22` / `三区 23-33`；蓝球表 `蓝球` |
| dlt | main + special | 35 + 12 | `一区 01-12` / `二区 13-24` / `三区 25-35`；后区表 `后区` |
| 3d / pl3 | main | 30（3×10） | `百位` / `十位` / `个位`，列 key `p0d0`…`p2d9`，label `0`–`9` |
| kl8 | — | 接口拒绝，见 Task 3 | — |

`sample_size` = 实际取到的期数（历史不足 window 时小于 window）。`rows` 按期号升序。

- [ ] **Step 1: 写失败测试**（用手工构造的 6 期 3d 微型历史，断言列数 30、某格 hit、某格跨窗口遗漏值、stats 平行长度；再用 4 期 ssq 微型历史断言双表和蓝球列数）。测试数据自拟但期望值必须手算写死。
- [ ] **Step 2:** 跑测试 → 失败。
- [ ] **Step 3:** 实现 `build_trend`（内部只调用 Task 1 的纯函数；每列构造 `flag_history` 后切窗口）。
- [ ] **Step 4:** 跑测试 → 通过。
- [ ] **Step 5:** commit `feat: 走势 payload 组装`

### Task 3: 路由 `GET /api/trends/{game_key}`

**Files:**
- Create: `lottery_luck/trend_routes.py`（APIRouter，注册进 `api.py`，仿照 `workbench_routes.py` 的注册方式）
- Modify: `lottery_luck/api.py`（仅 include_router 一行）
- Test: `tests/test_trend_routes.py`

**行为（写死）：**
- Query 参数 `window`：只接受 30/60/120，缺省 30，非法值返回 422。
- `game_key` ∈ {ssq, dlt, 3d, pl3} 之外（含 kl8）→ 404，body `{"detail": "该彩种暂不支持经典走势图"}`。
- 数据为空 → 200，`sample_size: 0`，`tables` 各自 `rows: []`（前端显示空态）。
- 读库走 repository 现有「取全部历史」查询；若无现成函数，在 `repository.py` 新增 `draws_all(conn, game_key)`（按期号升序，只取 `DRAW_COLUMNS`）。

- [ ] **Step 1:** 写失败测试：200 契约字段齐全、window=45 → 422、kl8 → 404、空库 → sample_size 0（fixture 建临时 SQLite，抄 `tests/test_three_d_tools.py` 的建库方式）。
- [ ] **Step 2:** 跑 → 失败。
- [ ] **Step 3:** 实现路由。
- [ ] **Step 4:** 跑 → 通过；再跑全量 pytest 确认无回归。
- [ ] **Step 5:** commit `feat: /api/trends 经典走势接口`

### Task 4: 前端组件 `web/trend-classic.js` + `web/trend-classic.css`

**Files:**
- Create: `web/trend-classic.js`（暴露 `window.TrendClassic = { render(container, payload) }`，无模块系统）
- Create: `web/trend-classic.css`
- Modify: `web/analysis.html`（引入两个新文件）

**渲染规则（写死）：**
- 每个 table 渲染为：`<h4>{title}</h4>` + `<div class="tc-scroll"><table class="tc-table">…</table></div>`。
- 表头两行：第一行 zone 合并单元格（`colspan`），第二行号码 label；期号列头 `期号`。
- 数据行：第一列期号（`<th scope="row">`，sticky）；cell 命中 → `<span class="tc-ball">{label}</span>`；未命中 → `<span class="tc-miss">{omission}</span>`。
- 表尾 4 行：`出现次数 / 平均遗漏 / 最大遗漏 / 最大连出`（行名放第一列）。
- 空态（`sample_size === 0`）→ 容器内输出 `<p class="tc-empty">暂无历史数据</p>`。
- 渲染前清空 container；不使用 innerHTML 拼接用户数据以外的动态字符串时也一律走 `textContent`（防注入，期号/日期也用 textContent）。

**CSS（基调照抄，允许微调数值对齐现有金色主题变量）：**

```css
.tc-scroll { overflow-x: auto; }
.tc-table { border-collapse: collapse; font-size: 12px; white-space: nowrap; }
.tc-table th, .tc-table td { border: 1px solid rgba(255,255,255,0.08); padding: 2px 4px; text-align: center; min-width: 26px; }
.tc-table thead th[scope="row"], .tc-table tbody th { position: sticky; left: 0; background: var(--surface, #14100a); z-index: 1; }
.tc-zone-a { background: rgba(255, 215, 128, 0.04); }
.tc-zone-b { background: rgba(255, 215, 128, 0.09); }
.tc-ball { display: inline-block; width: 20px; height: 20px; line-height: 20px; border-radius: 50%; background: var(--accent, #c9a227); color: #14100a; font-weight: 600; }
.tc-miss { color: rgba(255,255,255,0.28); }
.tc-empty { color: rgba(255,255,255,0.5); }
```

相邻 zone 交替使用 `tc-zone-a` / `tc-zone-b` 作为该 zone 全部列的底色 class。

- [ ] **Step 1:** 写组件与 CSS；`node --check web/trend-classic.js` 通过。
- [ ] **Step 2:** commit `feat: 经典走势图前端组件`

### Task 5: 接入 `analysis.js` 并替换旧渲染

**Files:**
- Modify: `web/analysis.js`（走势卡片：ssq/dlt/3d/pl3 改为 fetch `/api/trends/{game}?window={当前窗口}` 后调 `TrendClassic.render`；kl8 保留原区间走势逻辑不动）
- Test: `tests/test_frontend_behavior.py`

**行为（写死）：**
- 窗口切换按钮（近30/60/120）沿用现有状态，切换时重新请求 `/api/trends`。
- 请求失败 → 卡片内显示 `走势图加载失败，请重试`，并保留一个「重试」按钮（复用页面现有重试样式）。
- 旧的圆点矩阵渲染函数删除；kl8 分支保留。

- [ ] **Step 1:** 在 `tests/test_frontend_behavior.py` 按现有 Playwright 测试模式新增：打开 `analysis.html?game=ssq&view=data`，断言页面出现 `.tc-table`、蓝球表标题 `蓝球走势`、任意 `.tc-miss` 内容为纯数字、表尾含 `平均遗漏`；打开 `game=kl8` 断言不出现 `.tc-table`。先跑 → 失败。
- [ ] **Step 2:** 实现接入。
- [ ] **Step 3:** 跑该测试 + 全量 pytest + `node --check` 全部 JS → 全绿。
- [ ] **Step 4:** `cd frontend && npm run sync:legacy`，提交 `web/` 与 `frontend/public/`。
- [ ] **Step 5:** 修改根 README「当前能力」研究中心条目，在「走势」后追加：`（经典表格走势图：号码列、遗漏值、分区底色与底部统计行，kl8 为区间走势）`。
- [ ] **Step 6:** commit `feat: 研究中心接入经典走势图`

## 验收清单

- [ ] `GET /api/trends/ssq?window=30` 返回契约中的全部字段；`stats`、`cells` 与 `columns` 严格平行。
- [ ] 窗口首行的遗漏值 ≠ 0/1 的场景在测试里被覆盖（跨窗口回溯）。
- [ ] 页面上双色球红球 33 列全量展示、蓝球独立表；3d 30 列按位分区。
- [ ] 移动端（Playwright 视口 390×844）body 无横向滚动，表格容器内可横向滚动。
- [ ] 总纲 DoD 全部通过。
