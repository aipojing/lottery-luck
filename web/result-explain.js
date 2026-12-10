(function exposeLotteryResultExplain(global) {
  // 把 /api/predict 的结果整理成首页三层说明的数据模型：结论卡 / 这组号码是怎么来的 / 参考资料。
  // 纯函数，不碰 DOM、不改入参；术语解释在 buildResultModel 最后统一按出现顺序补一次。
  const Copy = global.LotteryResultCopy;

  const SOURCE_PLAN = Object.freeze([
    { key: "personal_space", label: "个人生辰", note: "出生日期、时辰、出生地和现居城市折算出的底盘。" },
    { key: "ai_fortune", label: "AI 解读", note: "" },
    { key: "draw_day_luck", label: "开奖日运势", note: "推荐开奖日当天与你生辰的相合程度。" },
    { key: "history_guardrail", label: "历史数据", note: "近期开奖的冷热和遗漏，只做校正、不主导结果。" },
  ]);

  const STEP_PLAN = Object.freeze([
    { key: "wealth_pattern", title: "算你的生辰底盘", legacy: "定本命财盘", master: ["birth_chart", "wealth_pattern"] },
    { key: "fortune_direction", title: "看开奖日运势", legacy: "定财局", master: ["daily_luck"] },
    { key: "fortune_eye", title: "选合适的尾数", legacy: "取财眼尾数", master: ["tail_digits"] },
    { key: "avoid_clash", title: "排除相冲的号", legacy: "避冲煞号", master: ["avoid_clash"] },
    { key: "final_numbers", title: "定下这组号", legacy: "落财运号", master: ["final_numbers"] },
  ]);

  const DAY_MODE_SHORT = Object.freeze({ 守: "宜守 · 定了少改", 进: "宜进 · 可顺势跟进", 收: "宜收 · 先筛后定" });
  const BEST_LABELS = Object.freeze(["推荐开奖日", "最佳开奖日"]);
  const WEEKDAYS = Object.freeze(["周日", "周一", "周二", "周三", "周四", "周五", "周六"]);
  const NO_ANNOTATE_KEYS = Object.freeze(["key", "number", "iso", "tag", "title", "legacy", "label", "meta"]);
  const RECENT_DRAW_LIMIT = 4;

  function text(value) {
    // 结果都是按推荐开奖日算的：后端旧文案里的「今日」统一改成「当天」。
    return Copy.fixDayWording(value);
  }

  function list(value) {
    return Array.isArray(value) ? value : [];
  }

  function weightsOf(payload) {
    const candidates = [payload?.mode_profile?.weights, payload?.recommendation_basis?.weights];
    const found = candidates.find((weights) => weights && typeof weights === "object"
      && SOURCE_PLAN.every((item) => Number.isFinite(Number(weights[item.key]))));
    return found || null;
  }

  function aiNote(basis) {
    if (basis?.ai_enabled !== true) return "本次未启用 AI 解读，这一份按中性值计入，不偏向任何号码。";
    const explanation = text(basis.ai_explanation);
    const themes = list(basis.ai_lucky_themes).map(text).filter(Boolean);
    const themeText = themes.length ? `（关键词：${themes.join("、")}）` : "";
    return explanation ? `${explanation}${themeText}` : `AI 已参与这次起盘，但没有给出文字说明${themeText}。`;
  }

  function sourceShares(payload) {
    const weights = weightsOf(payload);
    if (!weights) return [];
    const values = SOURCE_PLAN.map((item) => Math.max(0, Number(weights[item.key])));
    const total = values.reduce((sum, value) => sum + value, 0);
    if (total <= 0) return [];
    return SOURCE_PLAN.map((item, index) => ({
      key: item.key,
      label: item.label,
      percent: Math.round((values[index] / total) * 100),
      note: item.key === "ai_fortune" ? aiNote(payload?.personal_basis) : item.note,
    }));
  }

  function masterDetails(payload, keys) {
    const steps = list(payload?.master_ritual?.steps);
    return keys
      .map((key) => steps.find((step) => step?.key === key))
      .filter(Boolean)
      .map((step) => ({ value: text(step.value), detail: text(step.detail) }))
      .filter((item) => item.value || item.detail);
  }

  function tailMapLine(payload) {
    const map = payload?.master_ritual?.tail_map || {};
    const format = (entries) => list(entries)
      .filter((entry) => Number.isInteger(entry?.tail))
      .map((entry) => `${entry.tail}${text(entry.element_label)}`)
      .join("、");
    const favorable = format(map.favorable);
    const avoid = format(map.avoid);
    if (!favorable && !avoid) return "";
    return [favorable ? `喜用尾数 ${favorable}` : "", avoid ? `少用尾数 ${avoid}` : ""].filter(Boolean).join("；");
  }

  function stepExtras(payload, key) {
    if (key === "fortune_eye") {
      const tails = list(payload?.credibility_chain).find((item) => item?.title === "数字尾数");
      return [tailMapLine(payload), text(tails?.text)].filter(Boolean);
    }
    if (key === "avoid_clash") {
      return list(payload?.avoid_numbers)
        .map((item) => {
          const number = Copy.formatNumber(payload?.game_key, item?.number);
          return number && text(item?.reason) ? `${number}：${text(item.reason)}` : "";
        })
        .filter(Boolean);
    }
    return [];
  }

  function planStep(payload, plan) {
    const ritual = list(payload?.ritual_steps).find((step) => step?.key === plan.key);
    const extras = stepExtras(payload, plan.key);
    const details = masterDetails(payload, plan.master)
      .map((item) => (plan.key === "avoid_clash" && extras.length ? { ...item, detail: "" } : item));
    return {
      key: plan.key,
      title: plan.title,
      legacy: plan.legacy,
      summary: text(ritual?.summary),
      details,
      extras,
    };
  }

  function planSteps(payload) {
    return STEP_PLAN.map((plan) => planStep(payload, plan))
      .filter((step) => step.summary || step.details.length || step.extras.length);
  }

  function numberReasonRows(payload) {
    const reasons = payload?.number_reasons || {};
    const main = list(reasons.main).map((item) => ({ item, special: false }));
    const special = list(reasons.special).map((item) => ({ item, special: true }));
    return [...main, ...special]
      .map(({ item, special: isSpecial }) => {
        const number = Copy.formatNumber(payload?.game_key, item?.number);
        const element = text(item?.element_label);
        const lines = list(item?.lines).map(text).filter(Boolean);
        return {
          number,
          special: isSpecial,
          meta: `${text(item?.position_label) || text(item?.role) || "号码"}${element ? ` · ${element}数` : ""}`,
          lines: lines.length ? lines : [text(item?.text)].filter(Boolean),
        };
      })
      .filter((row) => row.number && row.lines.length);
  }

  function calendarDate(isoDate) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text(isoDate).slice(0, 10));
    if (!match) return "";
    const weekday = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]))).getUTCDay();
    return `${Number(match[2])}月${Number(match[3])}日 ${WEEKDAYS[weekday]}`;
  }

  function calendarRows(payload) {
    return list(payload?.fortune_report?.daily_calendar)
      .map((row) => {
        const isBest = BEST_LABELS.includes(text(row?.label));
        return {
          iso: text(row?.draw_date).slice(0, 10),
          date: calendarDate(row?.draw_date),
          isBest,
          tag: isBest ? "推荐" : "备选",
          mode: DAY_MODE_SHORT[text(row?.day_mode)] || "",
        };
      })
      .filter((row) => row.date);
  }

  function numberLine(payload, values) {
    return list(values).map((value) => Copy.formatNumber(payload?.game_key, value)).filter(Boolean).join(" / ");
  }

  function drawLines(payload) {
    return list(payload?.recent_draws).slice(0, RECENT_DRAW_LIMIT).map((draw) => {
      const main = text(draw?.red_numbers) || list(draw?.numbers?.main).join(",");
      const blue = text(String(draw?.blue_number ?? "")) ? ` + ${draw.blue_number}` : "";
      return `${text(draw?.draw_date) || "--"} 第${text(String(draw?.issue ?? "")) || "--"}期：${main}${blue}`;
    });
  }

  function referenceModel(payload) {
    const hot = numberLine(payload, payload?.history_basis?.hot_main);
    const cold = numberLine(payload, payload?.history_basis?.cold_main);
    const draws = drawLines(payload);
    const calendar = calendarRows(payload);
    const meta = [
      hot || cold ? "热号冷号" : "",
      draws.length ? `最近 ${draws.length} 期开奖` : "",
      calendar.length ? `未来 ${calendar.length} 个开奖日` : "",
      "我的记录",
    ].filter(Boolean).join(" · ");
    return { meta, hot, cold, draws, calendar };
  }

  function howModel(payload) {
    const sources = sourceShares(payload);
    const steps = planSteps(payload);
    const reasons = numberReasonRows(payload);
    const label = text(payload?.mode_profile?.label);
    const description = text(payload?.mode_profile?.description);
    const meta = [
      sources.length ? `${sources.length} 个来源` : "",
      steps.length ? `${steps.length} 步` : "",
      reasons.length ? `${reasons.length} 个号码的理由` : "",
    ].filter(Boolean).join(" · ");
    return {
      meta,
      intro: text(payload?.interpretation_layers?.long_reading) || text(payload?.fortune_report?.summary),
      sources,
      modeNote: sources.length && label && description ? `${label}的配比思路：${description}` : "",
      steps,
      reasons,
    };
  }

  function annotateValue(value, seen, key) {
    if (typeof value === "string") {
      if (NO_ANNOTATE_KEYS.includes(key)) return { value, seen };
      const next = Copy.annotateText(Copy.fixDayWording(value), seen);
      return { value: next.text, seen: next.seen };
    }
    if (Array.isArray(value)) {
      return value.reduce((acc, item) => {
        const next = annotateValue(item, acc.seen, key);
        return { value: [...acc.value, next.value], seen: next.seen };
      }, { value: [], seen });
    }
    if (value && typeof value === "object") {
      return Object.entries(value).reduce((acc, [childKey, child]) => {
        const next = annotateValue(child, acc.seen, childKey);
        return { value: { ...acc.value, [childKey]: next.value }, seen: next.seen };
      }, { value: {}, seen });
    }
    return { value, seen };
  }

  function buildResultModel(payload, context = {}) {
    const day = Copy.verdictDay(payload);
    const raw = {
      verdict: {
        what: Copy.verdictWhat(payload, context.gameLabel),
        headline: day.headline,
        pattern: day.pattern,
        tips: Copy.usageTips(payload),
      },
      how: howModel(payload),
      reference: referenceModel(payload),
    };
    return annotateValue(raw, new Set(), "").value;
  }

  global.LotteryResultExplain = Object.freeze({
    SOURCE_PLAN,
    STEP_PLAN,
    sourceShares,
    planSteps,
    numberReasonRows,
    calendarRows,
    buildResultModel,
  });
})(globalThis);
