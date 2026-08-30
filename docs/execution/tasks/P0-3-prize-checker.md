# P0-3 中奖核对器 实施任务卡

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 「我的号码 vs 任意一期开奖」逐注判奖级、算奖金、汇总盈亏。号码来源：号码篮或粘贴文本。这是把选号工具闭环成「彩票工具」的关键一步。

**Architecture:** 新模块 `prize_check.py` 承载奖级判定纯函数（P0-4 回测复用）；金额解析复用 P0-2 的 `draw_detail.normalized_grades`；新路由 `POST /api/prize-check/{game_key}`；前端在选号工具新增第 8 个工具 `check 中奖核对`。

**Tech Stack:** FastAPI + 原生 JS；金额一律 `Decimal`。

**Spec:** [../domain-reference.md](../domain-reference.md) 第 2、3 节（奖级判定表、金额取值规则）。**依赖 P0-2 已合并**（用到 `draw_detail.normalized_grades`、`repository.draw_detail_row`、`prize_grade_rows`、`GET /api/draws`）。

## Global Constraints

见 [../README.md](../README.md)。本卡新增 product_events 枚举，见 Task 5。

## 范围外

- 倍数、复式/胆拖整票核对（篮子里存的已是展开后的单式注；倍数不做，UI 不出现倍数输入）。
- 云端保存核对记录。
- qlc/pl5 的 UI 入口（判定函数要实现，UI 随 P0-5 上架自然可用）。

---

### Task 1: 奖级判定纯函数

**Files:**
- Create: `lottery_luck/prize_check.py`
- Test: `tests/test_prize_check.py`

**Interfaces (Produces，P0-4 复用):**
```python
def grade_for(game_key: str, entry: dict, draw: dict) -> dict | None:
    """entry: {"main": [str], "special": [str], "play_type": str | None}
    draw:  {"main_numbers": [str], "special_numbers": [str]}
    返回 {"grade_key": str, "grade_name": str, "hit_main": [str], "hit_special": [str]}，未中返回 None。
    grade_key 必须与 draw_detail.normalized_grades 产出的 grade_key 完全一致（这样才能对上金额）。"""

FIXED_AMOUNTS: dict[str, dict[str, Decimal]]   # 固定奖金表，值照抄 domain-reference 第 2 节
```

**判定逻辑（写死，全部 7 个彩种都实现）：**
- ssq/qlc：r=主区交集数、b=特别号命中数，按 domain-reference 2.1 / 2.5 查表；grade_key 用 `"1"`…`"7"`。
- dlt：按 2.2 查表；grade_key 用中文名 `一等奖`…`九等奖`（与体彩 `prizeLevel` 对齐）。追加不在本函数处理（金额层处理）。
- 3d/pl3：`play_type` 归一化后分派——直选：三位按位相等；组选3：开奖号是组三形态且 `sorted(entry.main) == sorted(draw)`；组选6：开奖号是组六形态且集合相等。**直选票只按直选兑，不落组选**。3d 的 grade_key 用 `"1"/"2"/"3"`，pl3 用 `直选/组选3/组选6`。
- pl5：五位按位全中 → grade_key `一等奖`。
- kl8：N = len(entry.main)（1–10），z = 交集数，grade_key = `f"x{N}z{z}"`；`grade_name = f"选{N}中{z}"`。**当期奖级表里查不到该 key 即未中**（本函数只产 key，存在性由金额层判断——因此 kl8 在本函数总是返回 key，金额层查无此奖级时整注按未中处理并在 Task 2 覆盖测试）。
- 入参校验：号码个数/范围不合规抛 `ValueError`（信息含第几注、原因），路由层转 422。

- [ ] **Step 0（执行的一部分）：** 读 `lottery_luck/number_tools.py` 的 `compose_digit_group` 与 `web/tools.js` 加入号码篮的代码，确认篮子条目 `play_type` 的实际取值集合（预期形如 `group3`/`group6`/空/`x{N}`），把结论写进本任务提交信息，并据此写 `_normalize_play_type()`。
- [ ] **Step 1: 写失败测试**（期望值全部手算写死；ssq 用真实开奖 2026067：红 `04,19,27,29,30,32` 蓝 `13`）：

```python
SSQ_DRAW = {"main_numbers": ["04","19","27","29","30","32"], "special_numbers": ["13"]}

def test_ssq_first_prize():
    r = grade_for("ssq", {"main": ["04","19","27","29","30","32"], "special": ["13"], "play_type": None}, SSQ_DRAW)
    assert r["grade_key"] == "1" and len(r["hit_main"]) == 6 and r["hit_special"] == ["13"]

def test_ssq_third_prize_5_plus_1():
    r = grade_for("ssq", {"main": ["04","19","27","29","30","33"], "special": ["13"], "play_type": None}, SSQ_DRAW)
    assert r["grade_key"] == "3"

def test_ssq_sixth_prize_blue_only():
    r = grade_for("ssq", {"main": ["01","02","03","05","06","07"], "special": ["13"], "play_type": None}, SSQ_DRAW)
    assert r["grade_key"] == "6"

def test_ssq_miss():
    assert grade_for("ssq", {"main": ["01","02","03","05","06","07"], "special": ["01"], "play_type": None}, SSQ_DRAW) is None

D3_DRAW = {"main_numbers": ["1","4","2"], "special_numbers": []}

def test_3d_direct_hit_and_order_matters():
    assert grade_for("3d", {"main": ["1","4","2"], "special": [], "play_type": "direct"}, D3_DRAW)["grade_key"] == "1"
    assert grade_for("3d", {"main": ["2","4","1"], "special": [], "play_type": "direct"}, D3_DRAW) is None

def test_3d_group6():
    assert grade_for("3d", {"main": ["2","4","1"], "special": [], "play_type": "group6"}, D3_DRAW)["grade_key"] == "3"

def test_3d_group3():
    draw = {"main_numbers": ["1","1","2"], "special_numbers": []}
    assert grade_for("3d", {"main": ["1","2","1"], "special": [], "play_type": "group3"}, draw)["grade_key"] == "2"
    # 开奖组六时组三票不中
    assert grade_for("3d", {"main": ["1","2","1"], "special": [], "play_type": "group3"}, D3_DRAW) is None

def test_kl8_pick3():
    draw = {"main_numbers": [f"{i:02d}" for i in range(1, 21)], "special_numbers": []}
    assert grade_for("kl8", {"main": ["01","02","03"], "special": [], "play_type": "x3"}, draw)["grade_key"] == "x3z3"
    assert grade_for("kl8", {"main": ["01","02","79"], "special": [], "play_type": "x3"}, draw)["grade_key"] == "x3z2"

def test_dlt_ninth_prize_0_plus_2():
    draw = {"main_numbers": ["01","02","03","04","05"], "special_numbers": ["06","07"]}
    r = grade_for("dlt", {"main": ["11","12","13","14","15"], "special": ["06","07"], "play_type": None}, draw)
    assert r["grade_key"] == "九等奖"
```
（qlc/pl5 各补 2 条同风格用例：qlc 6+1 → `"2"`、pl5 全中/不中。）
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 跑 → 通过。
- [ ] **Step 5:** commit `feat: 七彩种奖级判定纯函数`

### Task 2: 金额结算与整单核对

**Files:**
- Modify: `lottery_luck/prize_check.py`
- Test: `tests/test_prize_check.py`

**Interfaces (Produces):**
```python
def settle_entry(game_key: str, grade: dict | None, entry: dict, issue_grades: list[dict]) -> dict
    # issue_grades = draw_detail.normalized_grades(...) 的产出
    # 返回 {"grade_key","grade_name","amount": Decimal|None,"amount_pending": bool,"cost": Decimal}
def check_entries(game_key: str, issue: str, entries: list[dict], conn) -> dict   # 组装完整报告
```

**结算规则（写死）：**
- 金额优先当期 `issue_grades` 匹配 `grade_key`；取不到 → `FIXED_AMOUNTS` 回退；再取不到（浮动奖缺数据）→ `amount=None, amount_pending=True`。
- kl8：当期查不到 grade_key → 整注按未中（grade 置 None），不用固定表。
- dlt 追加（`entry["add_on"] is True`）：cost=3；中一/二等奖时 `amount = 基本行 + 对应"{奖级}(追加)"行`，追加行缺失则 `amount_pending=True`；三至九等奖金额不变。非 dlt 忽略 add_on。
- cost：默认 `Decimal("2")`；dlt 追加 3。
- totals：`cost / amount / net = amount - cost / winning_count / pending_count`；pending 注不计入 amount。

- [ ] **Step 1: 写失败测试**（fixture 直接构造 issue_grades 列表）：ssq 一等奖 amount=`Decimal("10000000")`；ssq 三等奖当期缺行 → 回退 3000；ssq 二等奖当期缺行 → pending；dlt 一等奖追加票 `10000000+8000000`、cost 3；kl8 `x3z3` 当期 52 → 52，当期无 `x3z1` → 未中；3d 直选恒 1040。totals 手算断言。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 跑 → 通过。
- [ ] **Step 5:** commit `feat: 奖金结算与整单核对`

### Task 3: 路由 `POST /api/prize-check/{game_key}`

**Files:**
- Modify: `lottery_luck/draw_routes.py`（同 router 追加）
- Test: `tests/test_prize_check_routes.py`

**契约（写死）：**
请求：`{"issue": "2026067" | null, "entries": [{"main": [...], "special": [...], "play_type": "direct"|null, "add_on": false}]}`；issue 为 null 取最新一期；entries 1–500 条，越界 422；期号不存在 404。
响应：
```json
{"game_key":"ssq","issue":"2026067",
 "draw":{"main_numbers":["04","19","27","29","30","32"],"special_numbers":["13"],"draw_date":"2026-06-14"},
 "results":[{"index":0,"grade_key":"3","grade_name":"三等奖","hit_main":["04","19","27","29","30"],
             "hit_special":["13"],"amount":"3000","amount_pending":false,"cost":"2"}],
 "totals":{"cost":"2","amount":"3000","net":"2998","winning_count":1,"pending_count":0}}
```
Decimal 序列化为字符串；未中注 `grade_key/grade_name/amount` 为 null。

- [ ] **Step 1:** 写失败测试（200 契约、issue null 取最新、404、422 三种：空 entries / 501 条 / 号码非法）。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 全量 pytest → 绿。
- [ ] **Step 5:** commit `feat: /api/prize-check 中奖核对接口`

### Task 4: 前端「中奖核对」工具

**Files:**
- Modify: `web/tools.html`（工具卡列表加 `check 中奖核对`，文案：`把号码篮或粘贴的号码对上任意一期开奖，逐注看奖级和奖金`）
- Modify: `web/tools.js`（`TOOLS` 清单加 `check`；表单 + 结果渲染）
- Test: `tests/test_frontend_behavior.py`

**表单（写死）：**
1. 期号下拉：请求 `GET /api/draws/{game}?limit=20` 填充，格式 `第2026067期 · 2026-06-14`，默认第一条；下方小字 `更早期号可直接输入`+期号输入框（二选一，输入框有值优先）。
2. 号码来源单选：`用号码篮（N 组）` / `粘贴号码`。粘贴框解析规则与「号码整理」工具一致（先读 `tools.js` 里 organize 的解析函数并复用，不要重写）。dlt 来源为篮子时读条目的 `add_on` 字段；粘贴来源提供 `按追加计算` 复选框（作用于全部粘贴注）。
3. 提交按钮 `开始核对`；条目为空时禁用。

**结果区（写死）：**
- 汇总卡：`总投入 X 元 · 总奖金 Y 元 · 盈亏 ±Z 元 · 中奖 N 注`；`pending_count>0` 时追加一行 `含 N 注奖金待官方公布，未计入合计`。
- 明细表：列 `号码 | 玩法 | 奖级 | 命中 | 奖金`；未中行奖级显示 `未中`、奖金 `—`；中奖行整行高亮（复用现有强调色 class）。
- 区域底部免责文案：domain-reference 第 6 节兑奖追加句原文。

**号码篮 add_on 前置检查（执行的一部分）：** 读 `tools.js` 篮子条目结构，确认 dlt 条目是否已带 `add_on`；没有则在「大乐透快速选号/复式勾选追加」写入篮子的链路上补该字段，并同步 CSV 表头追加 `add_on` 列（`web/tools.js` 的 CSV 生成函数）。这是本卡范围内的必做项。

- [ ] **Step 1:** 前端行为失败测试：打开 `tools.html?game=ssq&tool=check`，断言期号下拉有值、选「粘贴号码」贴入 fixture 注后点核对，结果区出现 `总投入`、明细表行数正确、免责文案存在。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 跑该测试 + `node --check` → 绿。
- [ ] **Step 5:** commit `feat: 选号工具新增中奖核对`

### Task 5: 埋点与文档

**Files:**
- Modify: `lottery_luck/product_events.py`（`tool_key` 枚举加 `check`）
- Modify: 根 `README.md`（隐私一节 `tool_key 只接受 8 个工具的固定枚举` 改为 9 个；「当前能力」选号工具一行追加 `、中奖核对`）
- Test: `tests/test_product_events.py`（追加 `check` 合法、未知 key 仍拒绝）

事件仍只发 `tool_opened` / `tool_result_generated`，属性只带 `game_key/tool_key/result_count`。**禁止**把号码、期号、金额写进事件。

- [ ] **Step 1:** 失败测试 → **Step 2:** 实现 → **Step 3:** 全量 pytest 绿 → **Step 4:** `cd frontend && npm run sync:legacy` 提交两目录 → **Step 5:** commit `feat: 中奖核对埋点与文档`

## 执行后修订（2026-08-30 规划者裁定，随 P0-4 会话一并执行）

本卡已由执行者完成（提交 77bf6de…4e94802）。裁定如下：

**超范围申报八项全部接受，成为正式约定：**
- `draw_routes.py` 内第二个 `APIRouter`（prize-check 前缀不同，同模块合理）。
- `LotteryRepository.check_entries()` 薄封装 + 延迟 import 防循环依赖（备注：延迟 import 是权宜，若后续再出现环，优先考虑把被依赖的查询函数下沉成独立模块，而不是继续加延迟 import）。
- `number_tools.parse_ticket_lines()` 公开复用；粘贴解析在服务端完成，接口契约正式包含 `text` / `add_on` / `invalid_lines` 字段。
- `surface_config.COMMON_TOOLS` 加 `check`；`tools.css` 的 `.check-*` 样式块；`submitTool` 兼容字符串 `detail`；两条既有测试工具卡数 7→8。

**埋点裁定（未决问题 1）：不接线。** 读码结论正确——`web/tools.js` 从不发事件，给选号工具接埋点是新增采集链路，不属于本卡。`product_events` 里的 `check` 枚举与 README「9 个工具」描述**保留**（白名单是上限，不是发送承诺）。接线做成 backlog 可选卡 P2-16，默认不做。

**prize_check.py 463 行（未决问题 3）：不拆。** 判定+结算同属一个领域，内聚优先；800 行是硬上限，P0-4 改造若把它推近 800，届时把结算层拆出 `prize_settlement.py`。

**P0-3.1 修正（必做）：粘贴来源回带玩法。**
- 修法：`check_entries` 把每注归一化后的 `play_type` 写进 `results[i].play_type`（号码篮来源原样回传，粘贴来源回传服务端解析结果）；前端明细表「玩法」列改用响应里的该字段。
- 测试：路由测试断言 `text` 来源的 `results[0].play_type` 为归一值；前端行为测试断言粘贴来源玩法列不是 `—`。

**P0-3.2 修正（必做）：两条既有前端测试竞态。**
- 对象：`test_stale_prediction_response_does_not_overwrite_switched_game_or_history`、`test_research_data_url_is_canonical_and_invalid_route_notice_survives_game_load`。
- 修法：把「点击后立刻断言」改为 Playwright 显式等待（`expect(...)` 自带轮询或 `page.wait_for_function`），只改测试不改产品代码；若显式等待后仍失败，说明是产品级竞态，停下来报告。
- 验收：两条测试各用 shell 循环连跑 5 次全绿，随后全量一次绿。

## 验收清单

- [ ] 用库内真实一期 ssq 手工构造 5 注（一等/三等/六等/未中/粘贴格式错误各一），页面结果与手算一致，错误注有行级提示。
- [ ] dlt 追加票中一等奖时金额 = 基本 + 追加两行之和；cost 显示 3 元。
- [ ] kl8 选七中 0 显示中奖 2 元（用当期有 `x7z0` 行的期号验证）。
- [ ] 事件白名单测试覆盖 `check`；README 两处已更新。
- [ ] 总纲 DoD 全部通过。
