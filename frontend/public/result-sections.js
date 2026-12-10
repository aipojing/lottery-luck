(function exposeLotteryResultSections(global) {
  // 首页起盘结果三层说明的 DOM 渲染：只接受 LotteryResultExplain.buildResultModel 的模型，
  // 所有动态文本都走 textContent；没有内容的块直接隐藏，不留空卡片。
  const IDS = Object.freeze([
    "resultVerdict", "verdictWhat", "verdictDayBlock", "verdictDayHeadline", "verdictDayPattern",
    "verdictUseBlock", "verdictUse", "howDetails", "howSummaryMeta", "howIntro", "howSourcesBlock",
    "sourceBar", "sourceList", "sourceModeNote", "howStepsBlock", "howSteps", "howReasonsBlock",
    "numberReasons", "referenceDetails", "referenceSummaryMeta", "refHotColdBlock", "historyHotText",
    "coldNumbers", "refDrawsBlock", "recentDraws", "refCalendarBlock", "dailyFortuneCalendar",
  ]);

  function lookup(doc) {
    return Object.fromEntries(IDS.map((id) => [id, doc.getElementById(id)]));
  }

  function node(tag, className, content) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (content !== undefined) element.textContent = content;
    return element;
  }

  function setText(element, value) {
    if (!element) return;
    element.textContent = value || "";
    element.hidden = !value;
  }

  function fill(container, children) {
    if (container) container.replaceChildren(...children);
  }

  function show(element, visible) {
    if (element) element.hidden = !visible;
  }

  function renderVerdict(els, verdict) {
    if (els.verdictWhat) els.verdictWhat.textContent = verdict.what || "";
    setText(els.verdictDayHeadline, verdict.headline);
    setText(els.verdictDayPattern, verdict.pattern);
    show(els.verdictDayBlock, Boolean(verdict.headline || verdict.pattern));
    fill(els.verdictUse, verdict.tips.map((tip) => node("li", "", tip)));
    show(els.verdictUseBlock, verdict.tips.length > 0);
  }

  function sourceSegment(item) {
    const segment = node("span", `source-segment source-${item.key}`);
    segment.style.setProperty("--share", String(item.percent));
    segment.title = `${item.label} ${item.percent}%`;
    return segment;
  }

  function sourceRow(item) {
    const row = node("li", `source-item source-${item.key}`);
    const head = node("p", "source-head");
    head.append(node("i", "source-swatch"), node("strong", "", item.label), node("b", "", `${item.percent}%`));
    row.append(head, node("p", "source-note", item.note));
    return row;
  }

  function renderSources(els, how) {
    fill(els.sourceBar, how.sources.map(sourceSegment));
    fill(els.sourceList, how.sources.map(sourceRow));
    setText(els.sourceModeNote, how.modeNote);
    show(els.howSourcesBlock, how.sources.length > 0);
  }

  function stepItem(step, index) {
    const item = node("li", "how-step");
    const head = node("div", "how-step-head");
    head.append(node("span", "how-step-index", String(index + 1)), node("strong", "", step.title));
    head.append(node("small", "how-step-legacy", `术语：${step.legacy}`));
    item.append(head);
    if (step.summary) item.append(node("p", "how-step-summary", step.summary));
    const lines = [
      ...step.details.map((detail) => [detail.value, detail.detail].filter(Boolean).join("：")),
      ...step.extras,
    ].filter(Boolean);
    if (lines.length) item.append(listOf("how-step-details", lines));
    return item;
  }

  function listOf(className, lines) {
    const list = node("ul", className);
    list.append(...lines.map((line) => node("li", "", line)));
    return list;
  }

  function reasonItem(row) {
    const item = node("li", row.special ? "is-special" : "");
    const body = node("div", "reason-body");
    body.append(node("p", "reason-meta", row.meta), listOf("reason-lines", row.lines));
    item.append(node("b", "", row.number), body);
    return item;
  }

  function renderHow(els, how) {
    setText(els.howIntro, how.intro);
    renderSources(els, how);
    fill(els.howSteps, how.steps.map(stepItem));
    show(els.howStepsBlock, how.steps.length > 0);
    fill(els.numberReasons, how.reasons.map(reasonItem));
    show(els.howReasonsBlock, how.reasons.length > 0);
    if (els.howSummaryMeta) els.howSummaryMeta.textContent = how.meta;
    show(els.howDetails, Boolean(how.intro || how.sources.length || how.steps.length || how.reasons.length));
  }

  function calendarItem(row) {
    const item = node("div", `daily-fortune-item${row.isBest ? " best" : ""}`);
    const tag = node("span", "calendar-tag", row.tag);
    item.append(node("strong", "", row.date), tag);
    if (row.mode) item.append(node("small", "", row.mode));
    return item;
  }

  function renderReference(els, reference) {
    if (els.historyHotText) els.historyHotText.textContent = reference.hot;
    if (els.coldNumbers) els.coldNumbers.textContent = reference.cold;
    show(els.refHotColdBlock, Boolean(reference.hot || reference.cold));
    fill(els.recentDraws, reference.draws.map((line) => node("li", "", line)));
    show(els.refDrawsBlock, reference.draws.length > 0);
    fill(els.dailyFortuneCalendar, reference.calendar.map(calendarItem));
    show(els.refCalendarBlock, reference.calendar.length > 0);
    if (els.referenceSummaryMeta) els.referenceSummaryMeta.textContent = reference.meta;
  }

  function render(model, doc = document) {
    const els = lookup(doc);
    renderVerdict(els, model.verdict);
    renderHow(els, model.how);
    renderReference(els, model.reference);
  }

  const EMPTY_MODEL = Object.freeze({
    verdict: { what: "", headline: "", pattern: "", tips: [] },
    how: { meta: "", intro: "", sources: [], modeNote: "", steps: [], reasons: [] },
    reference: { meta: "", hot: "", cold: "", draws: [], calendar: [] },
  });

  function clear(doc = document) {
    render(EMPTY_MODEL, doc);
    doc.querySelectorAll("#predictionResults details").forEach((details) => {
      details.open = false;
    });
  }

  global.LotteryResultSections = Object.freeze({ render, clear });
})(globalThis);
