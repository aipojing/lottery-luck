# P0-5 数据回补与新彩种上架 实施任务卡

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ①把体彩三种（dlt/pl3/pl5）历史回补到官方接口能提供的最早期；②上架七乐彩（qlc）、排列5（pl5）两个已入库彩种；③刷新种子库与生产 Turso。

**Architecture:** 回补复用现有 `sports_crawler.py`（不写新爬虫）；上架 = 能力矩阵 + 规则 + 选号配置 + 前端彩种页签，全部沿现有五彩种的结构扩展。

**Tech Stack:** 现有爬虫与配置体系。

**Spec:** [../domain-reference.md](../domain-reference.md) 第 1、2 节。

## Global Constraints

见 [../README.md](../README.md)。爬虫只打官方接口、保持现有限速与重试参数，禁止调大并发。

## 范围外（重要）

- **双色球 2003–2012 回补**：福彩官网接口最早只到 2013，需要新数据源，属 P1 调研项（见 backlog），**本卡禁止尝试从非官方源抓数据**。
- 3D 试机号（同上，P1 调研项）。
- qlc/pl5 的策略验证、条件选号、中奖核对 UI 入口之外的新功能。
- 首页玄学起盘的彩种扩展（首页保持现有 5 彩种）。

---

## 规划者补充（2026-12-06）：镜像期奖级空洞与生产中转

- **生产曾经走 huiniao 镜像（2026-08-09 起），镜像只给号码不给奖级。** 生产库中 dlt `26090–26130`（41 期）、pl3 `26211–26326`（116 期）入库时 `prizegrades_json='[]'`，详情页无奖级表；dlt 一/二等奖结算会显示「奖金待官方公布」（其余奖级与 pl3 走固定奖金表，金额不受影响）。
- **`upsert_new_draws` 默认跳过已存在的期号**，所以 Task 2 原写法回补不了这些行。现已加 `refill_missing_grades=True`（体彩爬虫默认开启）：已存在但奖级为空的期次，用带奖级的官方数据整行覆盖；已有奖级的期次不动。执行 Task 2 时无需再处理这一点，但核对步骤要加一句：`SELECT game_key, COUNT(*) FROM draws WHERE game_key IN ('dlt','pl3','pl5') AND COALESCE(prizegrades_json,'') IN ('','[]') GROUP BY game_key;` 期望为 0（如非 0，如实记录期号）。
- **`--source auto` 在 Vercel 上不可用**（官方接口屏蔽其出口 IP）；本地跑不受影响。生产走国内中转，见 `docs/OPERATIONS.md`「体彩官方接口中转」。

### Task 1: 摸清爬虫分页边界（只读，产出记录）

- [ ] **Step 1:** 读 `lottery_luck/sports_crawler.py`，回答并记录：翻页参数与终止条件是什么；到达历史尽头时行为（空页?报错?）；`--source auto` 的含义。结论写进本任务提交信息（`docs:` 提交，只改本卡末尾的「执行记录」小节，把结论填进去）。
- [ ] **Step 2:** 用 1 页小流量试跑验证结论：`python -m lottery_luck.sports_crawler --games dlt --source auto --page-size 100 --pages 1`，确认入库正常、无异常日志。
- [ ] **Step 3:** commit `docs: 记录体彩爬虫分页边界`

### Task 2: 体彩全量回补

- [ ] **Step 1:** 依次执行（一个游戏一个游戏跑，中途失败可重跑，爬虫按 `(game_key, issue)` 主键幂等）：
```bash
python -m lottery_luck.sports_crawler --games dlt --source auto --page-size 100 --pages 300
python -m lottery_luck.sports_crawler --games pl3 --source auto --page-size 100 --pages 300
python -m lottery_luck.sports_crawler --games pl5 --source auto --page-size 100 --pages 300
```
   接口提前到底属正常结束。**若接口拒绝老页码或数据到某年为止，如实记录实际最早期号，不要换源、不要绕过。**
- [ ] **Step 2:** 核对入库结果并记录（期望：三种彩各自「接口可达的最早期 → 最新期」连续；dlt 目标量级数千期，若接口只给近 N 期则记录 N）：
```bash
sqlite3 .runtime/cwl_history.sqlite "SELECT game_key, COUNT(*), MIN(issue), MAX(issue), MIN(draw_date), MAX(draw_date) FROM draws WHERE game_key IN ('dlt','pl3','pl5') GROUP BY game_key;"
```
- [ ] **Step 3:** 连续性抽查：按期号整数排序检查是否有空洞（写一个 10 行以内的临时脚本放 scratch 目录跑，不入库不提交），空洞期号列表写进执行记录；有空洞时用 `--pages` 定向补抓一次，仍缺的如实记录。
- [ ] **Step 4:** 把三种彩的最终覆盖（count/最早/最新）更新进 `cwl_history/metadata.json`（新增键 `coverage`，结构 `{"dlt": {"count": N, "earliest_issue": "...", "latest_issue": "..."}}`），并同步更新 [../domain-reference.md](../domain-reference.md) 3.3 节「数据覆盖」行。
- [ ] **Step 5:** commit `feat: 体彩历史全量回补`

### Task 3: 上架七乐彩（qlc）

**Files（先读再改，逐个确认现状）：**
- Modify: `lottery_luck/rules.py`（若无 qlc 规则则新增：基本号 7/30 + 特别号 1，从开奖行 `blue_number` 取特别号——先用 `sqlite3` 抽 3 行 qlc 确认特别号存在哪一列，结论写提交信息）
- Modify: `lottery_luck/surface_config.py`（新增 qlc 行）
- Modify: `lottery_luck/number_tools.py`（`GAME_CONFIG` 新增 qlc：单价 2 元、main 7/30、无用户选特别号）
- Modify: `lottery_luck/data_health.py`、`lottery_luck/api.py` 的 `/api/games`（qlc 进前台彩种清单）
- Modify: `web/analysis.html`、`web/tools.html` 彩种页签；`web/analysis.js`、`web/tools.js` 的 game 白名单
- Test: 各对应测试文件追加 qlc 用例

**能力矩阵（写死，v1 从窄）：**

| 能力 | qlc v1 |
| --- | --- |
| 数据观察（冷热/遗漏/形态/专业指标） | ✅ |
| 经典走势图（P0-1 的 `/api/trends`，7/30 单表 + 特别号说明行） | ✅（columns 30 列，zones `一区 01-10/二区 11-20/三区 21-30`；特别号不单独成表，页面加一行说明 `特别号从未中出的基本号中产生`） |
| 开奖详情 + 中奖核对（P0-2/P0-3 接口已支持） | ✅（页签开放即可用） |
| 快速选号 / 锁号 / 复式 / 胆拖 / 号码整理 / 号码篮 | ✅ |
| 策略验证、条件选号、预算缩水 | ❌（能力矩阵置 false，UI 自然隐藏——surface 机制已保证前端不硬编码） |

- [ ] **Step 1:** 按 TDD 逐文件推进：每改一处配置先在对应测试文件加 qlc 断言（如 `/api/games` 含 qlc、`/api/tools/qlc/quick-pick` 出 7 个号、surface config qlc 的 strategy 为 false）→ 红 → 改 → 绿 → commit（可多次小提交）。
- [ ] **Step 2:** 前端行为测试：`analysis.html?game=qlc&view=data` 正常出数据、页签含 `七乐彩`、`tools.html?game=qlc` 不出现条件选号卡。
- [ ] **Step 3:** commit `feat: 上架七乐彩`

### Task 4: 上架排列5（pl5）

**能力矩阵（写死，比 qlc 更窄）：**

| 能力 | pl5 v1 |
| --- | --- |
| 数据观察 + 经典走势图（5×10 列，zones `万位/千位/百位/十位/个位`） | ✅ |
| 开奖详情 + 中奖核对 | ✅ |
| 快速选号、定位复式、号码整理、号码篮 | ✅ |
| 组选、胆拖、条件选号、缩水、策略验证 | ❌（pl5 只有直选玩法） |

- [ ] **Step 0（先读）：** 确认 `number_tools.py` 数字彩逻辑的位数是否写死为 3（`position` 相关函数），记录结论；若写死，把位数参数化为 `GAME_CONFIG` 的 `position_count`（3d/pl3 = 3，pl5 = 5），改动最小化、现有 3d/pl3 测试必须全绿。
- [ ] **Step 1:** P0-1 的 `trend_tools.py` 表结构里为 pl5 增加 5×10 定义（若 P0-1 尚未合并，本步顺延，卡内其余照做并在执行记录注明）。
- [ ] **Step 2:** 同 Task 3 的 TDD 节奏逐文件推进（`/api/games`、surface、tools、前端页签、data_health）。
- [ ] **Step 3:** 前端行为测试：`tools.html?game=pl5&tool=full` 出现五个位的输入、实时预估注数 = 各位长度乘积。
- [ ] **Step 4:** commit `feat: 上架排列5`

### Task 5: 种子库与生产数据刷新

- [ ] **Step 1:** 把 `.runtime/cwl_history.sqlite` 的新数据合并回种子库 `cwl_history/cwl_history.sqlite`（用 `python -m lottery_luck.crawler` / `sports_crawler` 直接对种子库路径重跑一遍补齐，或按 `docs/OPERATIONS.md` 已有流程；先读该文档确认标准做法，照做）。
- [ ] **Step 2:** 更新 `scripts/check_turso_source.py` 与 `scripts/verify_remote_database.py` 的彩种清单：前台彩种从 5 个扩到 7 个（加 qlc、pl5 的 count/latest 校验）。对应测试同步。
- [ ] **Step 3:** 按根 README「Vercel 与 Turso 部署」一节的既有命令序列重建并核对 Turso（需要用户提供 turso CLI 登录态时，明确列出要用户做什么后暂停等待）。
- [ ] **Step 4:** 根 README：「当前能力-支持彩种」改为 `双色球、大乐透、福彩3D、排列3、排列5、七乐彩、快乐8`；数据覆盖说明同步。
- [ ] **Step 5:** commit `feat: 七彩种种子库与生产数据刷新`

## 执行记录（执行者填写）

- 体彩接口分页边界：
- dlt/pl3/pl5 最终覆盖：
- 期号空洞：
- number_tools 位数参数化结论：

## 验收清单

- [ ] `GET /api/health` 七个彩种都有新鲜度状态。
- [ ] dlt/pl3/pl5 覆盖达到接口上限并记录在案；期号无未注明的空洞。
- [ ] qlc/pl5 页签、数据观察、走势、选号、核对可用；被禁能力在 UI 完全不可见。
- [ ] `verify_remote_database.py` 七彩种校验通过（或明确记录等待用户提供 Turso 凭据）。
- [ ] 总纲 DoD 全部通过。
