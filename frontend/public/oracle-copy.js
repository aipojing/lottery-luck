(function exposeLotteryOracleCopy(global) {
  // 首页结果区「推荐开奖日」「财运指数」的文案与格式化：纯逻辑，不碰 DOM，便于单测。
  // 与后端保持一致：候选开奖日窗口见 lottery_luck/rules.py 的 DRAW_DATE_WINDOW_DAYS。
  const DRAW_WINDOW_DAYS = 15;
  const SCORE_MIN = 0;
  const SCORE_MAX = 100;
  const DAY_MS = 24 * 60 * 60 * 1000;
  const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

  // luck_score 是所选号码综合分的平均值，理论 0–100。
  // 选号改为遵守「宜避尾数」后（剔除了生辰主气那几个尾数），分数整体下移约 3–4 分。
  // 重新抽样（双色球/福彩3D × 三种模式 × 开/关 AI，13440 盘）：中位数约 52，
  // 按改动前的档位占比（平约 30%、较旺约 60%、旺约 5%–10%）重新切档。
  const SCORE_TIERS = Object.freeze([
    Object.freeze({ min: 61, label: "旺" }),
    Object.freeze({ min: 49, label: "较旺" }),
    Object.freeze({ min: SCORE_MIN, label: "平" }),
  ]);

  const COPY = Object.freeze({
    titleIdle: "今日财运号",
    titleResult: "你的财运号",
    dateLabel: "推荐开奖日",
    dateHint: `未来 ${DRAW_WINDOW_DAYS} 天的开奖日里，这一天与你的生辰最合`,
    scoreLabel: "财运指数",
    scoreHint: "这组号码与你那天运势的契合度，越高越合，仅供娱乐",
  });

  function roundedScore(score) {
    if (score === null || score === undefined || score === "") return null;
    const value = Number(score);
    if (!Number.isFinite(value) || value < SCORE_MIN || value > SCORE_MAX) return null;
    return Math.round(value);
  }

  function scoreTier(score) {
    const value = roundedScore(score);
    if (value === null) return "";
    return SCORE_TIERS.find((tier) => value >= tier.min).label;
  }

  function formatScore(score) {
    const value = roundedScore(score);
    if (value === null) return null;
    return { value: String(value), max: `/ ${SCORE_MAX}`, tier: scoreTier(value) };
  }

  function scoreSummary(score) {
    const formatted = formatScore(score);
    if (!formatted) return "--";
    return `${formatted.value}/${SCORE_MAX} · ${formatted.tier}`;
  }

  function beijingTodayIso(now = new Date()) {
    // en-CA 输出 YYYY-MM-DD；业务日期统一按北京时间。
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(now);
  }

  function isoDayNumber(isoDate) {
    const text = String(isoDate || "").slice(0, 10);
    if (!ISO_DATE_PATTERN.test(text)) return null;
    const time = Date.parse(`${text}T00:00:00Z`);
    return Number.isNaN(time) ? null : Math.round(time / DAY_MS);
  }

  function daysFromToday(isoDate, todayIso = beijingTodayIso()) {
    const target = isoDayNumber(isoDate);
    const today = isoDayNumber(todayIso);
    if (target === null || today === null) return null;
    return target - today;
  }

  function relativeDayLabel(days) {
    if (!Number.isInteger(days) || days < 0) return "";
    if (days === 0) return "今天";
    if (days === 1) return "明天";
    if (days === 2) return "后天";
    return `${days} 天后`;
  }

  function cleanIssue(issue) {
    const text = String(issue ?? "").trim();
    return text && text !== "--" ? text : "";
  }

  function drawDateMeta({ gameLabel = "", targetIssue = "", bestDrawDate = "", todayIso } = {}) {
    const issue = cleanIssue(targetIssue);
    const parts = [
      String(gameLabel || "").trim(),
      issue ? `第 ${issue} 期` : "",
      relativeDayLabel(daysFromToday(bestDrawDate, todayIso || beijingTodayIso())),
    ];
    return parts.filter(Boolean).join(" · ");
  }

  function latestIssueText(issue) {
    const text = cleanIssue(issue);
    return text ? `已开奖至第 ${text} 期` : "";
  }

  global.LotteryOracleCopy = Object.freeze({
    DRAW_WINDOW_DAYS,
    SCORE_MAX,
    SCORE_TIERS,
    COPY,
    scoreTier,
    formatScore,
    scoreSummary,
    beijingTodayIso,
    daysFromToday,
    relativeDayLabel,
    drawDateMeta,
    latestIssueText,
  });
})(globalThis);
