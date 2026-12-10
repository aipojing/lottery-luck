(function exposeLotteryResultCopy(global) {
  // 首页起盘结果「结论卡」的文案、术语白话解释与日期措辞：纯逻辑，不碰 DOM，便于单测。
  // 后端字段含义见 lottery_luck/predictor.py：daily_fortune_sign、metaphysics_profile、
  // fortune_hook、interpretation_layers、personal_basis 都是按「推荐开奖日」那天算的。

  const FALLBACK_DAY_HEADLINE = "这一天是未来 15 天的开奖日里与你生辰最合的一天。";
  const DIGIT_GAMES = Object.freeze(["3d", "pl3", "pl5"]);
  const SENTENCE_END = /^[^。！？!?]*[。！？!?]?/;

  // 每个术语只在第一次出现时补括号解释；notBefore/notAfter 排除「引财位」「财眼位」这类同形词。
  const GLOSSARY = Object.freeze([
    { term: "本命财格", explain: "按生辰五行归纳的求财类型" },
    { term: "五行", explain: "木、火、土、金、水五类属性" },
    { term: "财位", explain: "当天对你有利的方位", notBefore: "引生守聚断流衡眼" },
    { term: "旺时", explain: "当天对你有利的时段" },
    { term: "财局", explain: "当天整体的财运格局" },
    { term: "气口", explain: "开奖日运势与你生辰的契合点" },
    { term: "冲煞", explain: "与你五行相冲、建议避开的号" },
    { term: "冲气", explain: "与你相冲的五行之气" },
    { term: "财眼", explain: "整组号码里收尾定调的关键号", notAfter: "位" },
    { term: "合参", explain: "几种依据合起来参考" },
    { term: "喜用", explain: "对你有利的五行" },
    { term: "财星", explain: "五行里代表财的那一类" },
    { term: "主气", explain: "生辰五行里最旺的那一类" },
  ].map((entry) => Object.freeze(entry)));

  const MODE_BRIEFS = Object.freeze({
    steady: "几种依据均衡取数",
    windfall: "更看重开奖日运势，变化更大",
    guard: "更看重生辰和历史数据，偏保守",
  });

  const HOUR_RANGES = Object.freeze({
    子: "夜里 11 点到凌晨 1 点",
    丑: "凌晨 1–3 点",
    寅: "凌晨 3–5 点",
    卯: "早上 5–7 点",
    辰: "上午 7–9 点",
    巳: "上午 9–11 点",
    午: "中午 11 点到下午 1 点",
    未: "下午 1–3 点",
    申: "下午 3–5 点",
    酉: "傍晚 5–7 点",
    戌: "晚上 7–9 点",
    亥: "晚上 9–11 点",
  });

  const DAY_MODE_TIPS = Object.freeze({
    守: "那天适合「守」：号码定下后少改动。",
    进: "那天适合「进」：可以按这组号码顺势来，收尾那个关键号尽量保留。",
    收: "那天适合「收」：先筛选、再定号，不追临时冒出来的热号。",
  });

  function text(value) {
    return typeof value === "string" ? value.trim() : "";
  }

  function fixDayWording(value) {
    // 结果都是按推荐开奖日算的，后端旧文案里的「今日」实际指那一天。
    return text(value).split("今日").join("当天");
  }

  function findTerm(source, entry) {
    let from = 0;
    while (from <= source.length) {
      const index = source.indexOf(entry.term, from);
      if (index < 0) return -1;
      const before = index > 0 ? source[index - 1] : "";
      const after = source[index + entry.term.length] || "";
      const badBefore = before && (entry.notBefore || "").includes(before);
      const badAfter = after && (entry.notAfter || "").includes(after);
      if (!badBefore && !badAfter) return index;
      from = index + 1;
    }
    return -1;
  }

  function annotateText(source, seen) {
    // 位置都在原文上找，避免把刚插入的解释（如「五行」）再解释一遍。
    const original = String(source ?? "");
    const already = new Set(seen || []);
    const hits = GLOSSARY
      .filter((entry) => !already.has(entry.term))
      .map((entry) => ({ entry, end: findTerm(original, entry) }))
      .filter((hit) => hit.end >= 0)
      .map((hit) => ({ ...hit, end: hit.end + hit.entry.term.length }))
      .sort((a, b) => b.end - a.end);
    const annotated = hits.reduce(
      (acc, hit) => `${acc.slice(0, hit.end)}（${hit.entry.explain}）${acc.slice(hit.end)}`,
      original,
    );
    return { text: annotated, seen: new Set([...already, ...hits.map((hit) => hit.entry.term)]) };
  }

  function annotateTexts(texts) {
    const list = Array.isArray(texts) ? texts : [];
    return list.reduce(
      (acc, item) => {
        const next = annotateText(fixDayWording(item), acc.seen);
        return { out: [...acc.out, next.text], seen: next.seen };
      },
      { out: [], seen: new Set() },
    ).out;
  }

  function isDigitGame(gameKey) {
    return DIGIT_GAMES.includes(String(gameKey || "").toLowerCase());
  }

  function formatNumber(gameKey, value) {
    const number = Number(value);
    if (!Number.isInteger(number)) return "";
    return isDigitGame(gameKey) ? String(number) : String(number).padStart(2, "0");
  }

  function chineseDate(isoDate) {
    const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text(isoDate));
    if (!match) return "";
    return `${Number(match[2])} 月 ${Number(match[3])} 日`;
  }

  function modeKey(payload) {
    return text(payload?.fortune_mode) || text(payload?.mode_profile?.key);
  }

  function modePhrase(payload) {
    const label = text(payload?.mode_profile?.label);
    if (!label) return "";
    const brief = MODE_BRIEFS[modeKey(payload)];
    return brief ? `（${label}：${brief}）` : `（${label}）`;
  }

  function verdictWhat(payload, gameLabel) {
    const date = chineseDate(payload?.best_draw_date);
    const issue = text(payload?.target_issue);
    const when = date ? ` ${date}${issue ? `（第 ${issue} 期）` : ""}` : "推荐开奖日";
    return `按你的生辰，为${when}这期${text(gameLabel)}挑的一组号码${modePhrase(payload)}。`;
  }

  function firstSentence(value) {
    const match = SENTENCE_END.exec(text(value));
    return match ? match[0].trim() : "";
  }

  function verdictHeadline(payload) {
    const basis = payload?.personal_basis || {};
    const aiLine = basis.ai_enabled === true ? firstSentence(basis.ai_explanation) : "";
    if (aiLine) return { headline: fixDayWording(aiLine), source: "ai" };
    const hook = text(payload?.fortune_hook?.headline);
    if (hook) return { headline: fixDayWording(hook), source: "headline" };
    const short = text(payload?.interpretation_layers?.short_hook);
    if (short) return { headline: fixDayWording(short), source: "short_hook" };
    return { headline: FALLBACK_DAY_HEADLINE, source: "fallback" };
  }

  function verdictDay(payload) {
    const profile = payload?.metaphysics_profile || {};
    const pattern = text(profile.wealth_pattern);
    const reading = fixDayWording(profile.reading);
    const patternLine = pattern ? `你的本命财格是「${pattern}」${reading ? `：${reading}` : "。"}` : "";
    return { ...verdictHeadline(payload), pattern: patternLine };
  }

  function hourTip(sign) {
    const hour = text(sign?.lucky_hour);
    const range = HOUR_RANGES[hour.charAt(0)];
    if (!range) return "";
    const label = hour.endsWith("时") ? hour : `${hour}时`;
    return `当天${range}（${label}）更合，可参考这个时段。`;
  }

  function directionTip(sign) {
    const direction = text(sign?.direction);
    if (!direction || direction === "--") return "";
    return `当天朝${direction}方向更合，可参考这个方位。`;
  }

  function cleanTails(values) {
    const list = Array.isArray(values) ? values : [];
    return [...new Set(list.filter((value) => Number.isInteger(value) && value >= 0 && value <= 9))];
  }

  function tailTip(payload) {
    const sign = payload?.daily_fortune_sign || {};
    const lucky = cleanTails(sign.lucky_tails);
    const avoid = cleanTails(sign.avoid_tails);
    if (!lucky.length && !avoid.length) return "";
    const digit = isDigitGame(payload?.game_key);
    const parts = [
      lucky.length ? `${digit ? "数字" : "尾数"}可参考 ${lucky.join("、")}` : "",
      avoid.length ? `少选 ${avoid.join("、")}` : "",
    ].filter(Boolean);
    return `${digit ? "想自己换号时" : "想自己加选或换号时"}，${parts.join("，")}。`;
  }

  function avoidTip(payload) {
    const list = Array.isArray(payload?.avoid_numbers) ? payload.avoid_numbers : [];
    const numbers = list.map((item) => formatNumber(payload?.game_key, item?.number)).filter(Boolean);
    if (!numbers.length) return "";
    const unit = isDigitGame(payload?.game_key) ? "数字 " : " ";
    return `换号时可先避开${unit}${numbers.join("、")}。`;
  }

  function dayModeTip(profile) {
    const tip = DAY_MODE_TIPS[text(profile?.day_mode)];
    if (tip) return tip;
    const advice = fixDayWording(profile?.day_advice);
    return advice ? `那天的宜忌：${advice}` : "";
  }

  function usageTips(payload) {
    const sign = payload?.daily_fortune_sign || {};
    return [
      hourTip(sign),
      directionTip(sign),
      tailTip(payload),
      avoidTip(payload),
      dayModeTip(payload?.metaphysics_profile),
    ].filter(Boolean);
  }

  global.LotteryResultCopy = Object.freeze({
    GLOSSARY,
    MODE_BRIEFS,
    DAY_MODE_TIPS,
    fixDayWording,
    annotateText,
    annotateTexts,
    isDigitGame,
    formatNumber,
    chineseDate,
    verdictWhat,
    verdictDay,
    usageTips,
  });
})(globalThis);
