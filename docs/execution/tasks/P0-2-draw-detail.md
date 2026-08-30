# P0-2 开奖详情页 实施任务卡

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增开奖详情页：每期展示号码、奖池、销量、各奖级中奖注数与单注奖金、一等奖地区分布，支持上一期/下一期翻页与期号查询。库里数据已齐（`draws.sales/pool_money/content/prizegrades_json` 与 `prizegrades` 表），本卡只做读取与展示。

**Architecture:** repository 层新增三个读函数；新模块 `draw_detail.py` 做奖级归一化（这层被 P0-3 中奖核对复用，是本卡最重要的交付物）；新路由 `GET /api/draws/*`；新静态页 `web/draw.html + draw.js`。

**Tech Stack:** FastAPI + 原生 JS。

**Spec:** [../domain-reference.md](../domain-reference.md) 第 2、3 节（奖级表、金额取值规则、数据坑）。

## Global Constraints

见 [../README.md](../README.md)。本卡不新增 product_events 枚举。

## 范围外

- 中奖核对 / 奖金计算（P0-3）。
- 开奖视频播放（只放外链）。
- qlc / pl5 的页面导航入口（P0-5 上架后自然获得；本卡接口层就支持全部 7 个 game_key）。

---

### Task 1: repository 读函数

**Files:**
- Modify: `lottery_luck/repository.py`
- Test: `tests/test_repository.py`（追加）

**Interfaces (Produces):**
```python
def draws_page(conn, game_key: str, before_issue: str | None = None, limit: int = 20) -> list[dict]
    # 按期号降序；before_issue 给出时只取期号小于它的；每行含 DRAW_COLUMNS 全部列
def draw_detail_row(conn, game_key: str, issue: str) -> dict | None
    # 单期，含 sales/pool_money/content/details_url/video_url/prizegrades_json
def prize_grade_rows(conn, game_key: str, issue: str) -> list[dict]
    # 读 prizegrades 表：grade_index/grade_type/type_num/type_money，按 grade_index 整数升序
def adjacent_issues(conn, game_key: str, issue: str) -> dict
    # {"prev_issue": str|None, "next_issue": str|None}，按期号整数比较
```
注意：`DRAW_COLUMNS`（`repository.py:29`）目前不含 `prizegrades_json/details_url/video_url`，`draw_detail_row` 需要单独的列清单，不要改动 `DRAW_COLUMNS` 本身（其他调用方在用）。

- [ ] **Step 1:** 写失败测试：临时库插入 3 期 ssq（含 prizegrades_json 与 prizegrades 行）→ 断言分页排序、before_issue 截断、detail 字段齐全、prev/next 正确、首末期的 prev/next 为 None。
- [ ] **Step 2:** 跑 → 失败。
- [ ] **Step 3:** 实现（参数化 SQL，禁止字符串拼接）。
- [ ] **Step 4:** 跑 → 通过。
- [ ] **Step 5:** commit `feat: repository 开奖分页与详情查询`

### Task 2: 奖级归一化模块 `lottery_luck/draw_detail.py`

**Files:**
- Create: `lottery_luck/draw_detail.py`
- Test: `tests/test_draw_detail.py`

**Interfaces (Produces，P0-3 会复用):**
```python
def normalized_grades(game_key: str, prize_rows: list[dict], prizegrades_json: str | None) -> list[dict]
    # 返回 [{"grade_key": str, "grade_name": str, "winners": int | None, "single_amount": Decimal | None}]
def grade_display_name(game_key: str, grade_key: str) -> str
```

**归一化规则（写死，依据 domain-reference 第 2/3 节）：**
- 福彩（ssq/qlc/kl8/3d）：来源 `prize_rows`。`grade_key` = ssq/qlc 用 `grade_index`（"1".."7"），kl8 用 `grade_type` 原文（`x10z10`）。
- 体彩（dlt/pl3/pl5）：来源 `prizegrades_json`，字段 `prizeLevel`/`stakeCount`/`stakeAmountFormat`；**过滤掉 `prizeLevel` 含「派奖」的行**；`grade_key` = `prizeLevel` 原文（含 `一等奖(追加)`）。
- `stakeAmountFormat` 为 `-1`/空串、`type_money` 为空串 → `single_amount = None`。
- **3d 特例**：`single_amount` 一律用固定表（直选 1040 / 组选3 346 / 组选6 173，按 `grade_index` 1/2/3 映射）；`winners` 取当期 `type_num`，为空则 None。
- 金额 `Decimal(str)`，禁止 float。
- 中文名映射：ssq/qlc `grade_index` → `一等奖`…`七等奖`；kl8 `x{N}z{z}` → `选{N}中{z}`（N、z 转中文数字不需要，直接用阿拉伯数字：`选10中10`）；体彩用 `prizeLevel` 原文。

- [ ] **Step 1:** 写失败测试，用 domain-reference 里核实过的真实值做期望：
  - ssq 2026067 的 prize_rows 片段 → grade 1 `winners=3, single_amount=Decimal("10000000")`，grade 3 `Decimal("3000")`。
  - dlt json 片段（含 `一等奖`、`一等奖(追加)`、`三等奖派奖`）→ 派奖行被剔除、追加行保留、`stakeAmountFormat:"-1"` → None。
  - 3d：`type_money` 为空 → 仍返回 `Decimal("1040")`（grade 1）。
  - kl8：`grade_type:"x7z0", type_money:"2"` → name `选7中0`，`Decimal("2")`。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 跑 → 通过。
- [ ] **Step 5:** commit `feat: 奖级归一化（含派奖过滤与3d特例）`

### Task 3: 路由 `lottery_luck/draw_routes.py`

**Files:**
- Create: `lottery_luck/draw_routes.py`（APIRouter，注册进 `api.py`）
- Test: `tests/test_draw_routes.py`

**契约（写死）：**

`GET /api/draws/{game_key}?limit=20&before_issue=` → 200：
```json
{"game_key": "ssq",
 "items": [{"issue": "2026067", "draw_date": "2026-06-14", "week": "日",
            "main_numbers": ["04","19","27","29","30","32"], "special_numbers": ["13"]}],
 "has_more": true}
```
- `limit` 1–50，缺省 20，越界 422；`game_key` ∈ 7 键全集（domain-reference 第 1 节），非法 404。
- `has_more`：多查一行判断。

`GET /api/draws/{game_key}/{issue}` → 200：
```json
{"game_key": "ssq", "issue": "2026067", "draw_date": "2026-06-14", "week": "日",
 "main_numbers": ["04","19","27","29","30","32"], "special_numbers": ["13"],
 "sales": "414869642", "pool_money": "658469423",
 "first_prize_distribution": "辽宁1注，四川1注，贵州1注，共3注。",
 "grades": [{"grade_key": "1", "grade_name": "一等奖", "winners": 3, "single_amount": "10000000"}],
 "prev_issue": "2026066", "next_issue": null,
 "details_url": "https://…", "video_url": "https://…"}
```
- 期号不存在 → 404 `{"detail": "该期开奖数据不存在"}`。
- `single_amount` 序列化为字符串（Decimal→str），None 保持 null。
- `sales`/`pool_money` 原样透传字符串，格式化放前端。

- [ ] **Step 1:** 写失败测试（200 契约、404 两种、limit 越界 422、has_more 翻页链条）。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现。 **Step 4:** 全量 pytest → 绿。
- [ ] **Step 5:** commit `feat: /api/draws 开奖列表与详情接口`

### Task 4: 页面 `web/draw.html` + `web/draw.js`

**Files:**
- Create: `web/draw.html`、`web/draw.js`（复用 `styles.css`；页面骨架、头部导航、免责页脚照抄 `result.html` 的结构与 class）
- Modify: `web/analysis.js`（「近期开奖」每行加链接）、`web/workbench-3d.js`（「最近10期」每行加链接）

**URL：** `/draw.html?game=ssq&issue=2026067`；缺 `issue` 时取该彩种最新一期（先请求列表接口第一条再跳转补全 URL，用 `history.replaceState`）。

**页面布局（自上而下，写死）：**
1. 标题行：`{彩种名} 第{issue}期` + 开奖日期（`2026-06-14 · 周日`）。
2. 号码区：主区号码球 + 特别号球（复用现有球样式 class；先读 `styles.css` 确认球的 class 名并记录）。
3. 关键数字三卡：`奖池滚存`、`本期销量`、`一等奖`（内容 = `first_prize_distribution` 原文；无内容显示 `—`）。
   金额格式化规则（前端函数 `formatMoney(yuanStr)`，写进 `draw.js` 并导出到 window 供测试）：≥1 亿 → `X.XX亿`；≥1 万 → `X.XX万`；否则 `X元`；非法/空 → `—`。
4. 奖级表：列头 `奖级 | 中奖注数 | 单注奖金`；`winners`/`single_amount` 为 null 显示 `—`；金额带千分位 + ` 元`。
5. 翻页条：`← 上一期`、期号输入框 + `跳转` 按钮、`下一期 →`；prev/next 为 null 时按钮禁用；跳转输入非法期号 → 页面内提示 `未找到该期，请检查期号`。
6. 外链：`官网公告`（details_url）、`开奖视频`（video_url），为空不渲染；`rel="noopener noreferrer" target="_blank"`。
7. 页脚免责：domain-reference 第 6 节通用页脚原文。

**入口改造：** 研究中心「近期开奖」与 3D 工具箱「最近10期」的每一行整行变为 `<a href="/draw.html?game={game}&issue={issue}">`（保持现有视觉，加 hover 下划线）。

- [ ] **Step 1:** 在 `tests/test_frontend_behavior.py` 新增失败测试：打开 `/draw.html?game=ssq&issue={fixture期号}`，断言标题、奖池卡出现 `亿` 或 `万`、奖级表行数、prev 链接可点、免责文案存在；断言 `formatMoney("658469423") === "6.58亿"`、`formatMoney("41486") === "4.15万"`、`formatMoney("") === "—"`（Playwright evaluate 调用 window 上的函数）。
- [ ] **Step 2:** 跑 → 失败。 **Step 3:** 实现页面与入口链接。 **Step 4:** 跑该测试 + 全量 pytest + `node --check web/draw.js` → 绿。
- [ ] **Step 5:** `cd frontend && npm run sync:legacy`，提交两目录。
- [ ] **Step 6:** 根 README「当前能力」追加一行：`- 开奖详情页：每期号码、奖池滚存、当期销量、各奖级注数与单注奖金、一等奖地区分布，支持翻页与期号查询（/draw.html）。`
- [ ] **Step 7:** commit `feat: 开奖详情页`

## 执行后修订（2026-08-30 规划者裁定，随 P0-3 会话一并执行）

本卡已由执行者完成（提交 81bed0d…ac5f0ba），以下裁定为正式口径：

**已接受、成为正式约定（无需改动）：**
- `web/styles.css` 追加 `.draw-*` 样式块、`workbench-3d.css` 追加链接样式（新页面配套样式属合理超范围，总纲协议第 8 条已据此新增）。
- 新路由挂 `public_cache` 依赖（与 `/api/games` 等一致）。
- `LotteryRepository` 增加 `draws_page` / `draw_detail` 薄封装方法。
- 3d 详情只渲染 `grade_index` 1/2/3 三行，4–7 行丢弃。
- 翻页禁用态用 `<a aria-disabled="true">` + `pointer-events:none`。
- `formatMoney` 解析前剥千分位；「中奖注数」也加千分位显示。

**P0-2.1 修正（必做，TDD 流程同全卡）：**
- 问题：体彩 `draws.content` 存的是开奖时间等杂项，不是一等奖地区分布；现实现把它透传给了 `first_prize_distribution`，dlt 详情页「一等奖」卡显示成了时间。
- 修法：`draw_detail` 归一化层——`first_prize_distribution` 仅当 `game_key ∈ {ssq, qlc, kl8, 3d}` 时透传 `content`（空串归 null）；dlt/pl3/pl5 一律 null。前端 null → `—`（现有行为，不改）。
- 测试：`tests/test_draw_detail.py` 追加两条——ssq 2026067 fixture 断言原文透传；dlt fixture（content 为 `2026-06-15 21:00:00`）断言 null。前端行为测试追加：dlt 详情页「一等奖」卡显示 `—`。
- 依据：domain-reference 3.3「体彩 content 语义」行。

## 验收清单

- [ ] 库内任一 ssq 期号打开详情页，奖池/销量/奖级表与 `sqlite3` 手查结果一致（抽 1 期人工核对并把期号写进提交信息）。
- [ ] dlt 详情页看不到任何「派奖」行；`一等奖(追加)` 正常显示。
- [ ] 3d 详情页三行奖级金额恒为 1040/346/173。
- [ ] 期号不存在、game 非法、翻页到最早一期，三种边界都有测试覆盖。
- [ ] 总纲 DoD 全部通过。
