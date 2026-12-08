# 数运合参

数运合参是一个彩票数据分析与玄学娱乐起盘工具。产品核心不是承诺预测未来开奖结果，而是把历史开奖数据、个人时空信息、命理叙事、号码筛选和开奖后复盘整合成一个可长期使用的参考工作台。

> 本项目仅供娱乐和数据分析参考，不构成投注建议，不销售彩票，不提供代购服务，不承诺中奖或收益。

## 在线体验

- Web 前端：[https://cp.aipojing.cn/](https://cp.aipojing.cn/)
- API 健康检查：[https://api.aipojing.cn/api/health](https://api.aipojing.cn/api/health)

## 当前能力

- 支持彩种：双色球、大乐透、福彩3D、排列3、快乐8。
- 首页起盘：姓名、历法、出生日期、时辰、出生地、当前城市、生成模式。
- 三种生成模式：稳财号、偏财号、守财号。
- 玄学解释链：本命财格、今日财签、避开号、大师起盘、逐号释义。
- 研究中心（唯一的数据观察与策略验证入口）：
  - 数据观察：热号、冷号、遗漏、走势、形态统计、最近开奖、开奖日历与数据新鲜度。
  - 策略验证：策略预设、自定义规则、历史回测、多策略对比、本地保存/载入策略。回测按奖级与真实历史奖金结算，输出总投入、总回收、净盈亏、回报率、最大回撤、最长连挂与累计盈亏曲线，支持每期 1-10 注。
- 福彩3D数据工具：走势图、遗漏统计、出次统计、冷热码、号码查询、号码属性、最近开奖 7 个观察工具，均可深链接。
- 开奖详情页：每期号码、奖池滚存、当期销量、各奖级注数与单注奖金、一等奖地区分布，支持翻页与期号查询（/draw.html）。
- 选号工具（唯一的号码生成与执行入口）：快速选号、锁号排除、复式、胆拖/组选包号、条件选号、预算缩水、号码整理、中奖核对、统一号码篮与 CSV 导出。
- 后台：数据健康、任务队列、爬虫补采、玄学权重。
- 按次起盘付费（`LOTTERY_LUCK_PAYMENT_ENABLED`，默认关闭）：开启后每次 `POST /api/predict` 起盘前需先通过支付宝「AI 网页应用收款」支付一次（默认 ¥1，无免费次数），一笔已付未用订单即一次起盘资格，起盘失败自动退回。
- 历史商业化代码（`quota.py` 的额度、会员、次数包、模拟解锁）仍休眠：前端不展示也不调用额度接口；按次付费是独立的新模块，不复用它。
- 隐私边界：`/privacy.html` 说明第三方 AI 数据最小化、按次支付记录、浏览器本地历史和保存方案处理。

## 产品边界

- 顶级业务入口只有两个：`研究中心`（回答“历史发生了什么、某套规则过去表现如何”）和 `选号工具`（回答“现在怎样生成、筛减、保存和导出号码”）。预测首页与隐私边界保持独立。
- 研究中心稳定地址使用二级视图参数：
  - 数据观察：`/analysis.html?game=ssq&view=data`
  - 策略验证：`/analysis.html?game=ssq&view=strategy`
- 五个彩种共用同一页面框架，但只显示该彩种规则支持的能力（服务端 `GET /api/surfaces/config` 提供能力矩阵，前端不做第二套硬编码）：
  - 双色球/大乐透/快乐8：分区冷热遗漏走势 + 红蓝区/前后区/选十规则 + 胆拖选号。
  - 福彩3D/排列3：百十个位走势、位置遗漏、出次、号码查询与属性 + 直选/组三/组六规则 + 定位复式、组选包号与条件缩水。
- 策略到选号的单向交接：策略验证中点击“使用此策略选号”，归一化的 `game_key`、预设、窗口和条件写入一次性 `sessionStorage` 键 `lottery_research_handoff_v1`（30 分钟过期），跳转到 `/tools.html?game=<game>&tool=conditional&source=strategy`；选号工具校验后预填条件选号表单，消费即删除，不自动生成号码。
- 旧链接兼容：
  - `/strategy.html?game=<game>`（及 `/strategy` rewrite）`replace` 跳转到研究中心策略验证视图。
  - `/analysis.html?game=3d&tool=reduction`（旧缩水选号）`replace` 跳转到 `/tools.html?game=3d&tool=conditional&source=legacy`。
  - 3D 七个观察工具的 `tool=` 深链接继续映射到研究中心数据观察。
- 本地数据兼容：旧 `lotteryLuck:strategyLab:<game>` 策略键沿用（非法记录保留并标记“需要重新保存”）；旧 `lotteryLuck:numberPool:<game>` 号码池首次打开选号工具时幂等迁移进统一号码篮，原键不删除。

## 技术栈

- 后端：FastAPI、Pydantic、SQLite / Turso libSQL。
- 前端：原生 HTML / CSS / JavaScript。
- 数据：本地 SQLite + 福彩 / 体彩历史开奖爬虫。
- AI：DeepSeek 特征提取与文案辅助，由服务端用 `DEEPSEEK_API_KEY` 调用；可关闭或缺省为中性特征。
- 支付：支付宝「AI 网页应用收款」（`alipay.trade.page.pay` + 公钥方式 RSA2），协议层在 `lottery_luck/alipay.py`。
- 测试：pytest、Playwright、node `--check`。

## 快速开始

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python -m uvicorn lottery_luck.api:app --host 127.0.0.1 --port 8017
```

访问：

- 首页：`http://127.0.0.1:8017/`
- 研究中心（数据观察）：`http://127.0.0.1:8017/analysis.html?game=ssq&view=data`
- 研究中心（策略验证）：`http://127.0.0.1:8017/analysis.html?game=ssq&view=strategy`
- 福彩3D数据工具：`http://127.0.0.1:8017/analysis.html?game=3d`
- 选号工具：`http://127.0.0.1:8017/tools.html?game=ssq&tool=quick`
- 数据后台：`http://127.0.0.1:8017/admin.html`

### 福彩3D数据工具 URL

`analysis.html?game=3d` 默认进入工具首页。7 个观察工具用 `tool=` 深链接。除 `recent` 外的 6 个工具
都会带统计窗口请求数据，因此都接受并回写 `window=30|60|120`（默认 30）：链接怎么打开，刷新和分享
后就还是同一个窗口。其中只有 `trend`、`omission`、`frequency`、`heat` 在工具内提供窗口切换按钮，
`number`、`attributes` 沿用链接带来的窗口。`recent` 展示固定的最近 10 期，不带 `window`。

| 工具 | URL |
| --- | --- |
| 工具首页 | `/analysis.html?game=3d` |
| 走势图 | `/analysis.html?game=3d&tool=trend&window=30` |
| 遗漏统计 | `/analysis.html?game=3d&tool=omission&window=30` |
| 出次统计 | `/analysis.html?game=3d&tool=frequency&window=60` |
| 冷热码 | `/analysis.html?game=3d&tool=heat&window=120` |
| 号码查询 | `/analysis.html?game=3d&tool=number&window=30` |
| 号码属性 | `/analysis.html?game=3d&tool=attributes&window=30` |
| 最近开奖 | `/analysis.html?game=3d&tool=recent` |

未知 `tool=` 值回落到工具首页；旧链接 `mode=pro` 会重定向到 `tool=frequency`，`mode=simple`
回到工具首页。旧的缩水选号深链接 `tool=reduction`（含 `tool=filter`）会 `replace` 跳转到选号工具
`/tools.html?game=3d&tool=conditional&source=legacy`。工具深链接会在下方补一条工具首页历史记录，
浏览器返回键回到工具而不是离开页面。

工具依赖的接口：`GET /api/workbench/3d/summary`（冷热、出次、遗漏、最近开奖、数据新鲜度、
本期方案）、`GET /api/3d/trends`（走势图）、`POST /api/3d/number-query`（号码查询和号码属性）。
数据 `stale` 或 `empty` 时，历史统计与查询工具照常可用，只有本期方案保存按 `can_claim_current` 关闭。

## 环境变量

复制 `.env.example` 后按需设置：

```bash
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-v4-flash
LOTTERY_LUCK_AI_ENABLED=true
LOTTERY_LUCK_ADMIN_TOKEN=
LOTTERY_LUCK_AUTO_UPDATE_ENABLED=false
LOTTERY_LUCK_AUTO_UPDATE_INTERVAL_SECONDS=21600
TURSO_DATABASE_URL=
TURSO_AUTH_TOKEN=
```

可选配置：

```bash
LOTTERY_LUCK_SETTINGS_PATH=/absolute/path/settings.json
SPORTS_LOTTERY_API_BASE_URL=https://webapi.sporttery.cn
```

DeepSeek API Key 只配置在 API 服务端环境变量 `DEEPSEEK_API_KEY`，前端不再有“AI 设置”，也不接受浏览器传来的 `X-DeepSeek-Api-Key` 请求头（`/api/ai/validate` 已删除）。服务端未配置密钥时自动降级为中性特征；密钥失效时起盘返回 `AI_SERVICE_UNAVAILABLE`（“AI 服务暂时不可用”），上游错误细节只写服务端日志，已扣的起盘资格会退回。`LOTTERY_LUCK_AI_ENABLED=false` 可作为服务端总开关强制关闭第三方 AI。首页加载时会清除旧版本保存在浏览器里的 `lotteryLuck.deepseekApiKey.v1`。

按次付费相关（只在 API 项目配置；`LOTTERY_LUCK_PAYMENT_ENABLED` 默认 `false`，本地开发与测试不受影响）：

```bash
LOTTERY_LUCK_PAYMENT_ENABLED=false
LOTTERY_LUCK_PREDICT_PRICE_CENTS=100            # 单价，整数分，1–100000
LOTTERY_LUCK_PAYMENT_NOTIFY_BASE_URL=https://api.aipojing.cn   # 异步通知 = 该地址 + /api/payments/alipay/notify，必须 https
LOTTERY_LUCK_PAYMENT_RETURN_URL=https://cp.aipojing.cn/        # 付款后浏览器回跳的首页，服务端追加 ?payment_order=<订单号>
ALIPAY_APP_ID=
ALIPAY_PRIVATE_KEY=        # 应用私钥，PEM 或无头尾 Base64（PKCS#8/PKCS#1），可用字面 \n 表示换行
ALIPAY_PUBLIC_KEY=         # 支付宝公钥（不是应用公钥），PEM 或无头尾 Base64
ALIPAY_GATEWAY_URL=        # 可选，默认 https://openapi.alipay.com/gateway.do，必须 https
ALIPAY_SELLER_ID=          # 可选，16 位卖家 ID；配置后异步通知的 seller_id 必须一致
```

收费开启时启动会校验上述配置，有缺失只记服务端日志（只点出变量名，不输出取值），支付接口返回 503 `PAYMENT_UNAVAILABLE`，起盘因无法付费而返回 402 或 503，其余功能不受影响。接口：`GET /api/payments/status`、`POST /api/payments/orders`、`GET /api/payments/orders/{order_no}`（仅下单浏览器可查，待付时服务端主动 `alipay.trade.query` 查单）、`POST /api/payments/alipay/notify`（验签 + app_id/金额/订单号校验，幂等，应答纯文本 `success`）。回跳地址上的参数不代表已付款；`ACQ.TRADE_NOT_EXIST` 不入账。上线清单见 [docs/OPERATIONS.md](docs/OPERATIONS.md)。

`LOTTERY_LUCK_ADMIN_TOKEN` 是生产必填项，用于 `X-Lottery-Admin-Token` 后台鉴权。未配置或请求未带匹配 token 时，`/api/admin/*` 全部返回 401，后台页面只保留锁定壳，不会预填 token。生产 token 请用密码管理器或部署平台 secret 配置，不要写进 shell history、URL、日志或仓库文件。生成、验证和轮换步骤见 [docs/OPERATIONS.md](docs/OPERATIONS.md)。

自动数据更新默认关闭。生产启用时设置 `LOTTERY_LUCK_AUTO_UPDATE_ENABLED=true`，建议保留 `LOTTERY_LUCK_AUTO_UPDATE_INTERVAL_SECONDS=21600`，由 FastAPI lifespan 周期性调用真实调度链路。停用或临时回退时，关闭该变量后使用 `python -m lottery_luck.scheduler --once ...` 手动补采。

`LOTTERY_LUCK_SETTINGS_PATH` 可覆盖玄学权重、AI 文案风格、预测额度配置。示例见 [docs/OPERATIONS.md](docs/OPERATIONS.md)。

## Vercel 与 Turso 部署

生产部署使用两个 Vercel 项目：

- API 项目：[https://api.aipojing.cn/](https://api.aipojing.cn/)。Root Directory 设为仓库根目录，只在该项目配置 `TURSO_DATABASE_URL`、`TURSO_AUTH_TOKEN`、`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`、`LOTTERY_LUCK_AI_ENABLED=true`、`LOTTERY_LUCK_ADMIN_TOKEN`、`CRON_SECRET`、`ALLOWED_ORIGINS`、`LOTTERY_LUCK_QUOTA_ENABLED=false`，以及开启收费时的 `LOTTERY_LUCK_PAYMENT_*`、`LOTTERY_LUCK_PREDICT_PRICE_CENTS` 与 `ALIPAY_*`。
- Web 项目：[https://cp.aipojing.cn/](https://cp.aipojing.cn/)。Root Directory 设为 `frontend`，只配置 `API_BASE_URL=https://api.aipojing.cn`，不要配置 DeepSeek、支付宝、Turso 或管理口令。

Turso 导入和核对顺序：

```bash
python scripts/check_turso_source.py cwl_history/cwl_history.sqlite --output artifacts/turso-source.json
sqlite3 cwl_history/cwl_history.sqlite "PRAGMA journal_mode=WAL; PRAGMA wal_checkpoint(TRUNCATE);"
turso db create lottery-luck --from-file cwl_history/cwl_history.sqlite
turso db show lottery-luck --url
turso db tokens create lottery-luck
TURSO_DATABASE_URL='libsql://...' TURSO_AUTH_TOKEN='...' \
  python scripts/verify_remote_database.py --source-snapshot artifacts/turso-source.json
```

`check_turso_source.py` 会记录 SQLite 文件大小、`integrity_check`、page size、encoding、auto-vacuum、总开奖数和五个前台彩种的 count/latest issue；pragma 不符合预期会以非零退出。`verify_remote_database.py` 通过 `connect_database()` 读取 Turso，并要求 `ssq`、`dlt`、`3d`、`pl3`、`kl8` 的 count 和 latest issue 与 source snapshot 完全一致。

## 隐私与第三方 AI 边界

首页会收集姓名、历法、出生日期、时辰、出生地、当前城市和生成模式，用于服务器端预测、个人时空分数、开奖日选择、号码解释和历史记录摘要。不要把本项目理解为“全部个人处理都在浏览器”；预测由服务器端完成。

启用 DeepSeek 等第三方 AI 时，provider 上下文只包含 `game_key`、`fortune_mode`、`best_draw_date` 和 `personal_features`。`personal_features` 精确包含：

- `birth_vector`：由 `birth_vector(personal)` 派生的五行归一化向量。birth_vector 是由出生日期和已知出生时辰粗略派生的五行分布，不是原始出生日期或原始出生时辰。
- `birth_hour_known`：只表示出生时辰是否已知。
- `calendar_type`：`solar` 或 `lunar`。
- `location_relation`：`same`、`different` 或 `incomplete`。location_relation 只按去除首尾空白、压缩空白和大小写归一后的文本精确相等判断，不会做行政区划后缀等价。

第三方 AI 不直接接收原始姓名、精确出生日期、出生时辰地支、出生地或当前城市。浏览器本地历史可能保存精简摘要，可在首页清空；“最近填写”会在成功起盘后保存原始表单资料，但不会自动回填，只有用户点击记录时才带入表单，并支持逐条删除。首页财运历史只写入当前浏览器的 Local Storage，不会上传为云端财运记录或云端资料；清理站点数据也会移除这些本机记录。福彩3D工具箱的结构化方案使用独立方案接口，方案详情页提供删除能力。

`product_events` 只接受事件名和属性白名单。允许事件名为 `prediction_completed`、`plan_saved`、`workbench_opened`、`plan_edited`、`review_viewed`、`plan_carried_forward`、`tool_opened`、`tool_result_generated`；允许属性为 `game_key`、`source_type`、`mode`、`window`、`entry_count`、`candidate_count`、`freshness_status`、`review_status`、`tool_key`、`result_count`。`tool_key` 只接受 9 个工具的固定枚举，`result_count` 只接受整数条数。事件不会采集姓名、生日、出生地、当前城市、原始号码（含查询号码）、方案标题、自由文本或 `plan_id`。事件保留 90 天且总量最多 10 万条；事件和方案写入均按客户端与网络来源双重限流，网络来源只保存不可逆摘要。

## 常用命令

运行服务：

```bash
python -m uvicorn lottery_luck.api:app --host 127.0.0.1 --port 8017
```

执行测试：

```bash
PYTHONPATH=. .venv/bin/pytest -q
for file in \
  web/app.js \
  web/payment.js \
  web/product-client.js \
  web/workbench-3d.js \
  web/three-d-toolbox.js \
  web/analysis.js \
  web/research-strategy.js \
  web/strategy-redirect.js \
  web/tools.js \
  web/result.js \
  web/admin.js \
  web/motion.js
do
  node --check "$file" || exit 1
done
git diff --check
```

只验证福彩3D数据工具：

```bash
# 数据工具路由、7 个观察工具、stale 降级、事件与移动端布局的前端行为测试
PYTHONPATH=. .venv/bin/pytest tests/test_frontend_behavior.py -k "3d" -q
# 数据工具后端：走势、号码查询、summary（旧缩水接口仍在兼容期，见 test_three_d_tools.py）
PYTHONPATH=. .venv/bin/pytest tests/test_three_d_tools.py tests/test_workbench_3d.py tests/test_workbench_routes.py -q
# 视觉证据：临时 SQLite、固定 today=2026-07-13、关闭自动更新、禁用外部网络，重复两次并要求截图 SHA-256 一致
PYTHONPATH=. .venv/bin/python tests/capture_retention_qa.py
```

`tests/capture_retention_qa.py` 会重写 `artifacts/fc3d-toolbox-*.png` 四张截图，并输出移动端首屏
测量值；结论和未修复项记录在 [design-qa.md](design-qa.md)。

补采福彩：

```bash
python -m lottery_luck.crawler --games ssq,3d,kl8 --page-size 100
```

补采体彩：

```bash
python -m lottery_luck.sports_crawler --games dlt,pl3 --source auto --page-size 100 --pages 3
```

执行一次调度任务：

```bash
python -m lottery_luck.scheduler --once --provider cwl --games ssq,3d,kl8
python -m lottery_luck.scheduler --once --provider sports --games dlt,pl3 --source auto --pages 3
```

查看服务与数据健康：

```bash
curl -s http://127.0.0.1:8017/api/health
```

`service` 表示 API 和 SQLite 访问是否可用；`data` 按彩种返回 `fresh`、`attention`、`stale` 或 `empty`。`stale`、`empty` 或 `attention` 是数据状态，前端会按 `can_claim_current` 主动只读降级，不等于服务进程故障。发布前需要在部署环境确认福彩3D最新期与官方源一致，本地隔离测试只能证明代码行为。

## 项目结构

```text
lottery_luck/
  api.py             FastAPI 路由与静态站点入口
  predictor.py       号码生成、玄学解释、大师起盘 payload
  analysis.py        分析中心、筛选器、回测、号码池
  strategy.py        策略实验室
  number_tools.py    选号工具领域算法
  conditional_tools.py 条件选号（策略来源与数字缩水）适配
  surface_config.py  五彩种页面能力矩阵
  quota.py           预测额度、模拟解锁、云端记录
  crawler.py         福彩官方数据补采
  sports_crawler.py  体彩官方数据补采
  data_health.py     数据健康报告
  repository.py      SQLite 数据访问
  settings.py        权重、文案、商业化额度配置
web/
  index.html/app.js  首页起盘体验
  analysis.html/js   研究中心外壳、数据观察与福彩3D数据工具路由
  research-strategy.js 策略验证视图（订阅研究中心状态）
  three-d-toolbox.js 3D 数据工具路由、工具目录与工具事件
  workbench-3d.js    3D 工具数据加载、渲染与方案保存
  strategy.html/strategy-redirect.js 旧策略入口兼容跳转
  tools.html/js/css  选号工具（含条件选号、策略交接与号码池迁移）
  result.html/js     历史财运号详情
  admin.html/js      数据后台
frontend/
  app/               Next.js 静态壳
  public/            由 scripts/sync-legacy.mjs 从 web/ 生成，勿手改
  scripts/sync-legacy.mjs `npm run sync:legacy`：同步 git 已跟踪的 web/ 文件
cwl_history/
  cwl_history.sqlite 本地只读种子库
.runtime/
  cwl_history.sqlite 本地运行库（Git 忽略）
tests/
  test_*.py          API、算法、爬虫、前端行为测试
docs/
  ARCHITECTURE.md
  OPERATIONS.md
  COMMERCIALIZATION.md
```

静态前端唯一源文件是 `web/`。修改后执行 `cd frontend && npm run sync:legacy` 生成
`frontend/public/`，再提交两者；不要直接手改 `frontend/public/`。

## 文档索引

- [执行文档（P0 彩民基线功能任务卡）](docs/execution/README.md)
- [架构说明](docs/ARCHITECTURE.md)
- [运行与运维](docs/OPERATIONS.md)
- [商业化与支付边界](docs/COMMERCIALIZATION.md)
- [设计 QA](design-qa.md)

## 已知边界

- 历史付费额度代码仅作归档兼容，生产前端不展示支付、会员、次数包、模拟购买或额度行为，也不调用相关接口。
- 历史额度与云端财运记录接口仅作归档兼容，默认由 `LOTTERY_LUCK_QUOTA_ENABLED=false` 关闭并返回 404；生产环境不得启用。
- 方案保存、查看、复盘、沿用都依赖 `X-Lottery-Client-Id` 做客户端隔离，不是正式账号授权模型。
- DeepSeek 只做特征提取与文案辅助，不直接决定号码。
- 彩票开奖具有随机性，历史数据和玄学解释都不能推断真实未来结果。
