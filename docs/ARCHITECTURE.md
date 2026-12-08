# 架构说明

## 总览

项目由一个 FastAPI 应用提供 API 和静态前端。后端负责历史开奖数据读取、爬虫补采、号码生成、数据分析、策略回测、额度控制和云端记录；前端是多页面原生应用。

```mermaid
flowchart LR
  Browser["浏览器页面"] --> API["FastAPI api.py"]
  API --> Repo["LotteryRepository"]
  Repo --> DB["SQLite 本地 / Turso libSQL 生产"]
  API --> Predictor["PredictionEngine"]
  API --> Analysis["analysis.py / strategy.py"]
  API -. 历史兼容 .-> Quota["quota.py 休眠"]
  API --> Pay["payment_routes / payments / alipay.py 按次付费"]
  API --> Crawlers["crawler.py / sports_crawler.py"]
  Predictor --> AI["DeepSeek / NullAiProvider"]
```

## 页面

- `/`：首页起盘。负责表单、彩种切换、额度状态、解锁面板、本地历史记录、起盘解释链。
- `/analysis.html`：分析中心。负责热冷遗漏、走势、筛选器、回测、号码池、开奖日历。
- `/strategy.html`：策略实验室。负责策略候选、策略回测和策略对比。
- `/result.html`：历史财运号详情。读取本地历史记录，展示起盘报告和分享海报。
- `/admin.html`：后台。负责数据健康、补采任务、玄学权重和商业化配置展示。

## 核心后端模块

### `api.py`

统一注册 API 路由，并通过 `StaticFiles` 托管 `web/`。

主要路由：

- `GET /api/health`
- `GET /api/games`
- `POST /api/predict`
- `POST /api/review/{game_key}`
- `GET /api/analysis/{game_key}`
- `POST /api/filter/{game_key}`
- `POST /api/backtest/{game_key}`
- `POST /api/strategy/{game_key}/generate`
- `POST /api/strategy/{game_key}/backtest`
- `POST /api/number-pool/{game_key}/analyze`
- `GET /api/calendar`
- `GET /api/payments/status`、`POST /api/payments/orders`、`GET /api/payments/orders/{order_no}`、`POST /api/payments/alipay/notify`（`LOTTERY_LUCK_PAYMENT_ENABLED` 关闭时除状态外均 404）
- `GET /api/quota/status`
- `POST /api/quota/mock-unlock`
- `GET /api/cloud/fortune-records`
- `POST /api/cloud/fortune-records`
- `GET /api/admin/data-health`
- `GET /api/admin/settings`
- `GET /api/admin/tasks`
- `POST /api/admin/tasks/run`

### `predictor.py`

`PredictionEngine` 负责生成号码和解释 payload。它将历史数据、个人时空、开奖日、AI 特征、模式权重组合起来，返回：

- `numbers`
- `luck_score`
- `best_draw_date`
- `metaphysics_profile`
- `daily_fortune_sign`
- `ritual_steps`
- `master_ritual`
- `credibility_chain`
- `number_reasons`
- `fortune_report`

号码仍由本地算法生成；AI 只提供受限特征和文案辅助。

### `analysis.py`

负责基础分析工具：

- 热号、冷号、遗漏
- 走势格
- 奇偶比、大小比、区间分布、和值
- 号码筛选
- 回测
- 号码池点评
- 开奖日历 payload

### `alipay.py` / `payment_store.py` / `payments.py` / `payment_routes.py`

按次起盘付费，`LOTTERY_LUCK_PAYMENT_ENABLED` 默认关闭。`alipay.py` 是支付宝「AI 网页应用收款」协议层（`alipay.trade.page.pay` 签名跳转链接、`alipay.trade.query` 查单并对响应原始子串验签、异步通知验签），照搬 aipojing 的 Rust 实现；`payment_store.py` 管理 `payment_orders` 表（`pending → paid → used`，用带旧状态条件的 UPDATE 判断是否抢到，保证幂等入账与不重复使用）；`payments.py` 负责配置、入账核对与起盘资格扣除/退回；`payment_routes.py` 是 HTTP 接口。与 `quota.py` 互不依赖。

### `quota.py`

历史商业化 V1 模块暂时保留，生产默认休眠。当前前端不展示会员、次数包、额度状态或模拟购买入口，也不调用额度接口；生产 API 应配置 `LOTTERY_LUCK_QUOTA_ENABLED=false`。

该模块曾负责：

- `quota_accounts`：本地 client 的额度账户。
- `quota_usage`：赠送、免费、会员每日额度的消耗记录。
- `cloud_fortune_records`：付费态云端记录。

额度扣减优先级：

1. 新用户赠送次数。
2. 当日免费次数。
3. 会员每日次数。
4. 已购买次数包。

### `settings.py`

集中配置：

- `metaphysics_weights`
- `ai_copy_styles`
- `prediction_quota`

可通过 `LOTTERY_LUCK_SETTINGS_PATH` 指向 JSON 文件覆盖。

## 数据层

本地种子库与运行库：

```text
cwl_history/cwl_history.sqlite   # 仓库内只读种子
.runtime/cwl_history.sqlite      # 首次启动复制，后续本地写入
```

本地和测试默认使用标准 SQLite，可通过 `LOTTERY_LUCK_LOCAL_DB_PATH` 覆盖运行库位置。生产环境由 `lottery_luck.database.connect_database()` 根据 `TURSO_DATABASE_URL` 和 `TURSO_AUTH_TOKEN` 切换到 Turso/libSQL；领域模块通过 repository 访问数据，不直接感知本地或远端连接。

主要数据：

- `draws`：开奖历史。
- `crawl_logs`：爬虫日志。
- `admin_tasks`：后台任务队列。
- `quota_accounts`：额度账户。
- `quota_usage`：额度消耗。
- `cloud_fortune_records`：云端记录 V1。

生产迁移时，五个前台彩种 `ssq`、`dlt`、`3d`、`pl3`、`kl8` 必须在 Turso 导入后用 source snapshot 对比 count 和 latest issue。历史额度、会员和云端付费记录不是上线依赖。

## 部署拓扑

Vercel 使用两个项目：

- API 项目：Root Directory 为仓库根目录，运行 FastAPI/Python Functions，持有 `TURSO_DATABASE_URL`、`TURSO_AUTH_TOKEN`、`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`、支付宝 `ALIPAY_*`、`LOTTERY_LUCK_AI_ENABLED=true`、`LOTTERY_LUCK_ADMIN_TOKEN`、`CRON_SECRET`、`ALLOWED_ORIGINS` 和 `LOTTERY_LUCK_QUOTA_ENABLED=false`。
- Web 项目：Root Directory 为 `frontend`，只持有 `API_BASE_URL=https://<api-project>.vercel.app`，通过 API 项目读取预测、分析、抓取和后台数据。

DeepSeek 调用只发生在 API 项目，密钥只来自服务端环境变量 `DEEPSEEK_API_KEY`；浏览器不填写、不保存、不发送任何 AI 密钥。支付宝签名与验签同样只在 API 项目进行。Turso token、管理员 token 和 cron secret 仍只能存在于 API 项目。

## 前端状态

首页使用 `localStorage` 保存：

- `lotteryLuck.clientId.v1`：本地 client id，用于 V1 额度和云端记录。
- `lotteryLuck.deepseekApiKey.v1`：旧版本保存的用户 DeepSeek Key；新版本首页加载时主动删除。

首页使用 `sessionStorage` 保存 `lotteryLuck.pendingPayment.v1`：跳转支付宝前的订单号与表单内容，回跳确认支付后恢复表单并清除（2 小时过期）。
- `lotteryLuck.fortuneHistory.v1`：本机历史财运号。

免费用户只依赖本地记录；付费态会调用云端记录 API。

## 彩种边界

前台展示彩种固定为：

```text
ssq, dlt, 3d, pl3, kl8
```

`qlc`、`pl5` 在规则层仍保留，但当前前台隐藏，避免产品范围发散。
