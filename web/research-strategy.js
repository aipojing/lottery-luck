(() => {
  "use strict";

  const PRESETS = ["balanced", "conservative", "aggressive"];
  const PRESET_LABELS = {
    balanced: "均衡型",
    conservative: "保守型",
    aggressive: "激进型",
  };
  const PRESET_DESCRIPTIONS = {
    balanced: "均衡型：兼顾热号、和值、奇偶和结构离散度。",
    conservative: "保守型：控制连号和近期重复，偏向稳态结构。",
    aggressive: "激进型：放宽近期限制，增加热号权重。",
  };
  // Safe fallbacks mirror the server capability matrix and are only used while (or if)
  // /api/surfaces/config is unavailable; the server payload stays the source of truth.
  const FALLBACK_CONDITION_FIELDS = {
    lotto: [
      "exclude_recent", "min_hot", "odd_even", "sum_min", "sum_max",
      "max_consecutive_run", "ac_min", "ac_max", "prime_composite", "mod3",
      "zone", "tail_exclude", "tail_include", "min_omission",
    ],
    digit: [
      "exclude_recent", "min_hot", "odd_even", "sum_min", "sum_max",
      "max_consecutive_run", "prime_composite", "mod3", "tail_exclude",
      "tail_include", "min_omission",
    ],
  };
  const NUMBER_CONDITION_FIELDS = new Set([
    "exclude_recent", "min_hot", "sum_min", "sum_max", "max_consecutive_run",
    "ac_min", "ac_max", "min_omission",
  ]);
  const TAIL_CONDITION_FIELDS = new Set(["tail_exclude", "tail_include"]);
  const NON_CONDITION_FORM_KEYS = ["candidate_count", "window", "per_issue_count"];
  const HANDOFF_KEY = "lottery_research_handoff_v1";
  const IDLE_STATUS = "历史统计不代表未来概率。";
  const MAX_SAVED_STRATEGIES = 20;

  const els = {
    strategySummary: document.querySelector("#strategySummary"),
    presetDescription: document.querySelector("#presetDescription"),
    strategyForm: document.querySelector("#strategyForm"),
    generateButton: document.querySelector("#generateButton"),
    useStrategyButton: document.querySelector("#useStrategyButton"),
    backtestButton: document.querySelector("#backtestButton"),
    compareButton: document.querySelector("#compareButton"),
    saveStrategyButton: document.querySelector("#saveStrategyButton"),
    candidateResult: document.querySelector("#candidateResult"),
    backtestResult: document.querySelector("#backtestResult"),
    savedStrategies: document.querySelector("#savedStrategies"),
    strategyStatus: document.querySelector("#strategyStatus"),
  };

  const state = {
    game: "ssq",
    preset: "balanced",
    requestToken: 0,
    capabilities: null,
    games: [],
  };

  function padNumber(value) {
    const number = Number(value);
    if (Number.isNaN(number)) return String(value);
    return String(number).padStart(2, "0");
  }

  function presetLabel(preset) {
    return PRESET_LABELS[preset] || preset;
  }

  function isDigitGame(gameKey) {
    return gameKey === "3d" || gameKey === "pl3";
  }

  async function fetchJson(url, options) {
    if (window.LotteryProduct?.request) {
      return window.LotteryProduct.request(url, options);
    }
    const response = await fetch(url, options);
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(detail || `HTTP ${response.status}`);
    }
    return response.json();
  }

  function conditionFieldsFor(gameKey) {
    const fields = state.capabilities?.games?.[gameKey]?.research?.strategy?.condition_fields;
    if (Array.isArray(fields) && fields.length) return fields;
    return isDigitGame(gameKey) ? FALLBACK_CONDITION_FIELDS.digit : FALLBACK_CONDITION_FIELDS.lotto;
  }

  function setStrategyStatus(message) {
    if (!els.strategyStatus) return;
    els.strategyStatus.classList.remove("error");
    els.strategyStatus.textContent = message;
  }

  function showRetryStatus(message, retryCallback) {
    if (!els.strategyStatus) return;
    els.strategyStatus.classList.add("error");
    els.strategyStatus.replaceChildren();
    const text = document.createElement("span");
    text.textContent = message;
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "mini-action subtle";
    retry.textContent = "重试";
    retry.addEventListener("click", retryCallback);
    els.strategyStatus.append(text, " ", retry);
  }

  function currentGameMeta() {
    return state.games.find((game) => game.game_key === state.game) || null;
  }

  function hasHistory() {
    const meta = currentGameMeta();
    return !meta || Number(meta.draw_count || 0) > 0;
  }

  function updateHistoryAvailability() {
    const available = hasHistory();
    if (els.backtestButton) els.backtestButton.disabled = !available;
    if (els.compareButton) els.compareButton.disabled = !available;
    if (!available) setStrategyStatus("暂无历史数据，不能回测");
  }

  function renderGameSummary() {
    if (!els.strategySummary) return;
    const meta = currentGameMeta();
    const gameName = meta?.game_name || state.game;
    const latest = meta && meta.latest_date && meta.latest_date !== "--"
      ? ` · 最新 ${meta.latest_issue || "--"} · ${meta.latest_date}`
      : "";
    els.strategySummary.textContent = `${gameName} · 策略 ${presetLabel(state.preset)}${latest} · ${IDLE_STATUS}`;
  }

  function renderPresetButtons() {
    document.querySelectorAll("#researchStrategyView [data-preset]").forEach((button) => {
      button.classList.toggle("active", button.dataset.preset === state.preset);
      button.setAttribute("aria-pressed", String(button.dataset.preset === state.preset));
    });
    if (els.presetDescription) {
      els.presetDescription.textContent = PRESET_DESCRIPTIONS[state.preset] || "选择预设或自定义条件";
    }
  }

  function renderCapabilityFields(gameKey) {
    if (!els.strategyForm) return;
    const fields = new Set(conditionFieldsFor(gameKey));
    els.strategyForm.querySelectorAll("[data-strategy-field]").forEach((label) => {
      label.hidden = !fields.has(label.dataset.strategyField);
    });
  }

  function resetConditionInputs() {
    if (!els.strategyForm) return;
    els.strategyForm.querySelectorAll("[data-strategy-field] input").forEach((input) => {
      input.value = "";
    });
  }

  function formJson(form) {
    const data = new FormData(form);
    const result = {};
    for (const [key, value] of data.entries()) {
      const text = String(value).trim();
      result[key] = text === "" ? null : Number.isNaN(Number(text)) ? text : Number(text);
    }
    return result;
  }

  // Saved rows and requests only carry the fields the current game supports, so a later
  // capability check can never see a key this game never offered.
  function currentFormJson() {
    const raw = formJson(els.strategyForm);
    const allowed = new Set([...conditionFieldsFor(state.game), ...NON_CONDITION_FORM_KEYS]);
    const result = {};
    Object.entries(raw).forEach(([key, value]) => {
      if (allowed.has(key)) result[key] = value;
    });
    return result;
  }

  function parseNumberInput(value) {
    return String(value ?? "")
      .split(/[,\s/，、]+/)
      .map((part) => part.trim())
      .filter(Boolean)
      .map((part) => Number(part))
      .filter((number) => Number.isInteger(number));
  }

  function normalizedConditions(gameKey) {
    const raw = currentFormJson();
    const conditions = {};
    conditionFieldsFor(gameKey).forEach((key) => {
      const value = raw[key];
      if (value === null || value === undefined || value === "") return;
      if (NUMBER_CONDITION_FIELDS.has(key)) {
        const number = Number(value);
        if (Number.isFinite(number)) conditions[key] = number;
      } else if (TAIL_CONDITION_FIELDS.has(key)) {
        const tails = parseNumberInput(value);
        if (tails.length) conditions[key] = tails;
      } else {
        conditions[key] = String(value);
      }
    });
    return conditions;
  }

  function requestBody() {
    const raw = currentFormJson();
    return {
      preset: state.preset,
      candidate_count: Number(raw.candidate_count) || 8,
      window: Number(raw.window) || 100,
      per_issue_count: Number(raw.per_issue_count) || 1,
      conditions: normalizedConditions(state.game),
    };
  }

  function postBody() {
    return {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody()),
    };
  }

  // Every response is only allowed to touch the DOM while its token, game and view all
  // still match; a superseded request can never write late content into the shell.
  function responseStillCurrent(token, game) {
    return token === state.requestToken && game === state.game && window.LotteryResearch.getState().view === "strategy";
  }

  function appendMetricSummary(container, rows) {
    const summary = document.createElement("div");
    summary.className = "result-summary strategy-summary-grid";
    rows.forEach(([value, label]) => {
      const number = document.createElement("b");
      number.textContent = String(value);
      const text = document.createElement("span");
      text.textContent = label;
      summary.append(number, text);
    });
    container.append(summary);
  }

  function baselineBlock(rows) {
    const block = document.createElement("div");
    block.className = "metric-strip";
    const text = rows
      .slice(0, 5)
      .map((candidate) => {
        const special = candidate.special?.length ? ` + ${candidate.special.map(padNumber).join(" ")}` : "";
        return `${candidate.main.map(padNumber).join(" ")}${special}`;
      })
      .join("　");
    block.textContent = `随机基准：${text || "--"}`;
    return block;
  }

  // Candidate rows are explanatory only: no copy, basket or CSV controls.
  function renderCandidateList(container, payload) {
    container.replaceChildren();
    appendMetricSummary(container, [
      [payload.candidates.length, "策略候选"],
      [payload.baseline?.candidates?.length ?? 0, "随机基准"],
      [payload.diagnostics?.condition_count ?? 0, "有效条件"],
    ]);
    const list = document.createElement("ol");
    list.className = "candidate-list";
    (payload.candidates || []).slice(0, 10).forEach((candidate) => {
      const item = document.createElement("li");
      const nums = document.createElement("b");
      const special = candidate.special?.length ? ` + ${candidate.special.map(padNumber).join(" ")}` : "";
      nums.textContent = `${candidate.main.map(padNumber).join(" ")}${special}`;
      const meta = document.createElement("span");
      meta.textContent = [
        ...(candidate.tags || []),
        `012 ${candidate.mod3 || "--"}`,
        `尾 ${candidate.tail_pattern || "--"}`,
      ].join(" / ");
      item.append(nums, meta);
      list.append(item);
    });
    if (!list.children.length) {
      const empty = document.createElement("li");
      empty.className = "analysis-empty";
      empty.textContent = "没有符合条件的候选号。";
      list.append(empty);
    }
    container.append(list, baselineBlock(payload.baseline?.candidates || []));
  }

  const SVG_NS = "http://www.w3.org/2000/svg";
  const EQUITY_WIDTH = 600;
  const EQUITY_TOP = 8;
  const EQUITY_BOTTOM = 112;
  // 行序照任务卡：总投入 / 总回收 / 净盈亏 / 回报率 / 最大回撤 / 最长连挂
  const PROFIT_ROWS = [
    ["total_cost", "总投入", "money"],
    ["total_return", "总回收", "money"],
    ["net", "净盈亏", "money"],
    ["roi", "回报率", "percent"],
    ["max_drawdown", "最大回撤", "money"],
    ["longest_losing_streak", "最长连挂", "issues"],
  ];

  function moneyText(value) {
    const amount = Number(value);
    return Number.isFinite(amount) ? `${amount.toLocaleString("zh-CN")} 元` : "--";
  }

  function percentText(value) {
    const ratio = Number(value);
    if (!Number.isFinite(ratio)) return "--";
    const percent = ratio * 100;
    return `${percent >= 0 ? "+" : "-"}${Math.abs(percent).toFixed(1)}%`;
  }

  function profitCellText(kind, value) {
    if (kind === "money") return moneyText(value);
    if (kind === "percent") return percentText(value);
    return `${Number(value) || 0} 期`;
  }

  function isNegative(value) {
    return Number(value) < 0;
  }

  function profitCell(kind, value) {
    const cell = document.createElement("td");
    const number = document.createElement("b");
    number.textContent = profitCellText(kind, value);
    if (isNegative(value)) number.className = "pnl-negative";
    cell.append(number);
    return cell;
  }

  function renderProfitCard(payload) {
    const card = document.createElement("section");
    card.className = "strategy-profit";
    if (payload.settle_note) {
      const note = document.createElement("p");
      note.className = "strategy-settle-note";
      note.textContent = payload.settle_note;
      card.append(note);
    }
    const table = document.createElement("table");
    const head = document.createElement("thead");
    head.innerHTML = "<tr><th></th><th>本策略</th><th>随机基准</th></tr>";
    const body = document.createElement("tbody");
    const profit = payload.profit || {};
    const baseline = payload.baseline_profit || {};
    PROFIT_ROWS.forEach(([key, label, kind]) => {
      const row = document.createElement("tr");
      row.dataset.profitRow = key;
      const name = document.createElement("th");
      name.textContent = label;
      row.append(name, profitCell(kind, profit[key]), profitCell(kind, baseline[key]));
      body.append(row);
    });
    table.append(head, body);
    card.append(table);
    const pending = Number(profit.pending_total) || 0;
    if (pending > 0) {
      const note = document.createElement("p");
      note.className = "strategy-pending";
      note.textContent = `含 ${pending} 注浮动奖金未公布，按 0 计入`;
      card.append(note);
    }
    return card;
  }

  // 净值曲线只画策略线；基准已经在摘要卡里逐行对照过了。
  function renderEquityCurve(points) {
    const values = points.map((point) => Number(point.net));
    const lowest = Math.min(...values);
    const highest = Math.max(...values);
    const span = highest - lowest || 1;
    const toY = (value) => EQUITY_BOTTOM - ((value - lowest) / span) * (EQUITY_BOTTOM - EQUITY_TOP);
    const toX = (index) => (points.length === 1 ? 0 : (index / (points.length - 1)) * EQUITY_WIDTH);

    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${EQUITY_WIDTH} 120`);
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "equity-svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "累计盈亏曲线");

    if (lowest <= 0 && highest >= 0) {
      const zero = document.createElementNS(SVG_NS, "line");
      zero.setAttribute("class", "equity-zero");
      zero.setAttribute("x1", "0");
      zero.setAttribute("x2", String(EQUITY_WIDTH));
      zero.setAttribute("y1", toY(0).toFixed(1));
      zero.setAttribute("y2", toY(0).toFixed(1));
      zero.setAttribute("stroke-dasharray", "4 4");
      svg.append(zero);
    }

    const line = document.createElementNS(SVG_NS, "polyline");
    line.setAttribute("class", "equity-line");
    line.setAttribute("fill", "none");
    line.setAttribute("stroke-width", "2");
    line.setAttribute(
      "points",
      points.map((point, index) => `${toX(index).toFixed(1)},${toY(Number(point.net)).toFixed(1)}`).join(" "),
    );
    svg.append(line);
    return svg;
  }

  function renderGradeHistogram(histogram) {
    const list = document.createElement("div");
    list.className = "strategy-distribution strategy-grade-histogram";
    const entries = Object.entries(histogram || {});
    if (!entries.length) {
      const empty = document.createElement("span");
      empty.textContent = "本次回测未命中任何奖级";
      list.append(empty);
      return list;
    }
    entries.forEach(([name, count]) => {
      const chip = document.createElement("span");
      chip.textContent = `${name} ×${count}`;
      list.append(chip);
    });
    return list;
  }

  function renderBacktestDetail(rows) {
    const scroll = document.createElement("div");
    scroll.className = "strategy-detail-scroll";
    const table = document.createElement("table");
    table.className = "strategy-detail";
    const head = document.createElement("thead");
    head.innerHTML =
      "<tr><th>期号</th><th>策略号码</th><th>随机号码</th><th>命中</th><th>奖级</th><th>回收</th></tr>";
    const body = document.createElement("tbody");
    rows.slice(0, 8).forEach((row) => {
      const line = document.createElement("tr");
      [
        row.issue,
        row.candidate.main.map(padNumber).join(" "),
        row.baseline_candidate.main.map(padNumber).join(" "),
        String(row.main_hits),
        row.grade_name || "未中",
        moneyText(row.returned),
      ].forEach((value) => {
        const cell = document.createElement("td");
        cell.textContent = value;
        line.append(cell);
      });
      body.append(line);
    });
    table.append(head, body);
    scroll.append(table);
    return scroll;
  }

  function renderBacktest(container, payload) {
    container.replaceChildren();
    container.append(renderProfitCard(payload));
    const curve = payload.profit?.equity_curve || [];
    if (curve.length) container.append(renderEquityCurve(curve));
    container.append(renderGradeHistogram(payload.profit?.grade_histogram));
    appendMetricSummary(container, [
      [payload.tested_draws, "期回测"],
      [payload.average_main_hits, "策略均值"],
      [payload.baseline_average_main_hits, "随机均值"],
    ]);
    const distribution = document.createElement("div");
    distribution.className = "strategy-distribution";
    (payload.hit_distribution || []).forEach((row) => {
      const chip = document.createElement("span");
      chip.textContent = `${row.hits}命中 ${row.count}期`;
      distribution.append(chip);
    });
    container.append(distribution, renderBacktestDetail(payload.rows || []));
  }

  function renderCompare(container, payload) {
    container.replaceChildren();
    const list = document.createElement("ol");
    list.className = "candidate-list strategy-list";
    (payload.strategies || []).forEach((row, index) => {
      const item = document.createElement("li");
      const title = document.createElement("b");
      title.textContent = `${index + 1}. ${row.strategy_name}`;
      const meta = document.createElement("span");
      meta.textContent = `${row.tested_draws}期 / 策略均值 ${row.average_main_hits} / 随机均值 ${row.baseline_average_main_hits} / 最高 ${row.max_main_hits}`;
      item.append(title, meta);
      list.append(item);
    });
    container.append(list);
  }

  function storageKey(gameKey) {
    return `lotteryLuck:strategyLab:${gameKey}`;
  }

  function readSavedStrategies(gameKey) {
    try {
      const value = JSON.parse(localStorage.getItem(storageKey(gameKey)) || "[]");
      return Array.isArray(value) ? value : [];
    } catch (error) {
      return [];
    }
  }

  function writeSavedStrategies(gameKey, rows) {
    localStorage.setItem(storageKey(gameKey), JSON.stringify(rows.slice(0, MAX_SAVED_STRATEGIES)));
  }

  // The game is inferred from the storage key; a row is valid only when its preset and
  // every stored form key still exist in the current game's capability schema.
  function validateSavedRow(row, gameKey) {
    if (!row || typeof row !== "object" || Array.isArray(row)) return false;
    if (!PRESETS.includes(row.preset)) return false;
    const form = row.form;
    if (!form || typeof form !== "object" || Array.isArray(form)) return false;
    const allowed = new Set([...conditionFieldsFor(gameKey), ...NON_CONDITION_FORM_KEYS]);
    return Object.keys(form).every((key) => allowed.has(key));
  }

  function renderSavedStrategies(gameKey) {
    if (!els.savedStrategies) return;
    const rows = readSavedStrategies(gameKey);
    els.savedStrategies.replaceChildren();
    if (!rows.length) {
      els.savedStrategies.textContent = "暂无保存策略。";
      return;
    }
    const list = document.createElement("ol");
    list.className = "candidate-list saved-list";
    rows.forEach((row, index) => {
      const valid = validateSavedRow(row, gameKey);
      const item = document.createElement("li");
      item.dataset.savedStrategyState = valid ? "valid" : "needs-resave";
      const title = document.createElement("b");
      title.textContent = row?.name || "未命名策略";
      const actions = document.createElement("span");
      actions.className = "saved-actions";
      const load = document.createElement("button");
      load.type = "button";
      load.className = "mini-action subtle";
      load.textContent = "加载";
      load.disabled = !valid;
      if (valid) load.addEventListener("click", () => loadSavedStrategy(row));
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "mini-action subtle";
      remove.textContent = "删除";
      remove.addEventListener("click", () => {
        const next = readSavedStrategies(gameKey).filter((_, savedIndex) => savedIndex !== index);
        writeSavedStrategies(gameKey, next);
        renderSavedStrategies(gameKey);
      });
      actions.append(load, remove);
      item.append(title, actions);
      if (!valid) {
        const notice = document.createElement("span");
        notice.className = "saved-resave-notice";
        notice.textContent = "需要重新保存";
        item.append(notice);
      }
      list.append(item);
    });
    els.savedStrategies.append(list);
  }

  function loadSavedStrategy(row) {
    state.preset = PRESETS.includes(row.preset) ? row.preset : "balanced";
    renderPresetButtons();
    resetConditionInputs();
    Object.entries(row.form || {}).forEach(([key, value]) => {
      const input = els.strategyForm.querySelector(`[name="${key}"]`);
      if (input) input.value = value ?? "";
    });
    renderGameSummary();
    setStrategyStatus("已加载保存的策略，可继续调整。");
  }

  function saveCurrentStrategy() {
    const rows = readSavedStrategies(state.game);
    const name = `${presetLabel(state.preset)} ${new Date().toLocaleString("zh-CN", { hour12: false })}`;
    rows.unshift({ name, preset: state.preset, form: currentFormJson() });
    writeSavedStrategies(state.game, rows);
    renderSavedStrategies(state.game);
    setStrategyStatus("策略已保存到本机浏览器。");
  }

  async function generateCandidates() {
    const token = ++state.requestToken;
    const game = state.game;
    setStrategyStatus("正在生成策略候选…");
    try {
      const payload = await fetchJson(`/api/strategy/${game}/generate`, postBody());
      if (!responseStillCurrent(token, game)) return;
      renderCandidateList(els.candidateResult, payload);
      setStrategyStatus(IDLE_STATUS);
    } catch (error) {
      if (token !== state.requestToken || game !== state.game) return;
      showRetryStatus("策略生成暂不可用。", () => generateCandidates());
    }
  }

  async function runBacktest() {
    if (!hasHistory()) return;
    const token = ++state.requestToken;
    const game = state.game;
    setStrategyStatus("正在回测策略…");
    try {
      const payload = await fetchJson(`/api/strategy/${game}/backtest`, postBody());
      if (!responseStillCurrent(token, game)) return;
      renderBacktest(els.backtestResult, payload);
      setStrategyStatus(IDLE_STATUS);
    } catch (error) {
      if (token !== state.requestToken || game !== state.game) return;
      showRetryStatus("策略回测暂不可用。", () => runBacktest());
    }
  }

  async function comparePresets() {
    if (!hasHistory()) return;
    const token = ++state.requestToken;
    const game = state.game;
    setStrategyStatus("正在对比预设…");
    try {
      const body = requestBody();
      const payload = await fetchJson(`/api/strategy/${game}/compare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          window: body.window,
          candidate_count: 1,
          conditions: body.conditions,
        }),
      });
      if (!responseStillCurrent(token, game)) return;
      renderCompare(els.backtestResult, payload);
      setStrategyStatus(IDLE_STATUS);
    } catch (error) {
      if (token !== state.requestToken || game !== state.game) return;
      showRetryStatus("预设对比暂不可用。", () => comparePresets());
    }
  }

  // One-way handoff: write the normalized strategy context once, then hand execution over
  // to the number tools. Never generate, save or copy numbers here.
  function useCurrentStrategy() {
    const research = window.LotteryResearch.getState();
    const handoff = {
      version: 1,
      created_at: Date.now(),
      game_key: research.game,
      source: "strategy",
      preset: state.preset,
      name: presetLabel(state.preset),
      window: Number(els.strategyForm?.elements?.window?.value || 120),
      conditions: normalizedConditions(research.game),
    };
    sessionStorage.setItem(HANDOFF_KEY, JSON.stringify(handoff));
    window.location.assign(`./tools.html?game=${encodeURIComponent(research.game)}&tool=conditional&source=strategy`);
  }

  async function loadCapabilities() {
    try {
      const payload = await fetchJson("/api/surfaces/config");
      if (payload && typeof payload === "object" && payload.games) state.capabilities = payload;
    } catch (error) {
      state.capabilities = null;
    }
    renderCapabilityFields(state.game);
    renderSavedStrategies(state.game);
  }

  async function loadGamesMeta() {
    try {
      const data = await fetchJson("/api/games");
      state.games = Array.isArray(data.games) ? data.games : [];
    } catch (error) {
      state.games = [];
    }
    updateHistoryAvailability();
    renderGameSummary();
  }

  const unsubscribe = window.LotteryResearch.subscribe((next) => {
    const gameChanged = next.game !== state.game;
    state.game = next.game;
    state.requestToken += 1;
    if (gameChanged) {
      resetConditionInputs();
      setStrategyStatus("已按新彩种规则重置。");
    }
    renderCapabilityFields(next.game);
    renderSavedStrategies(next.game);
    updateHistoryAvailability();
    renderGameSummary();
    if (next.view === "strategy" && !gameChanged) generateCandidates();
  });

  els.generateButton?.addEventListener("click", generateCandidates);
  els.backtestButton?.addEventListener("click", runBacktest);
  els.compareButton?.addEventListener("click", comparePresets);
  els.saveStrategyButton?.addEventListener("click", saveCurrentStrategy);
  els.useStrategyButton?.addEventListener("click", useCurrentStrategy);
  document.querySelectorAll("#researchStrategyView [data-preset]").forEach((button) => {
    button.addEventListener("click", () => {
      state.preset = button.dataset.preset;
      renderPresetButtons();
      renderGameSummary();
    });
  });

  const initial = window.LotteryResearch.getState();
  state.game = initial.game;
  renderPresetButtons();
  renderCapabilityFields(initial.game);
  renderSavedStrategies(initial.game);
  updateHistoryAvailability();
  renderGameSummary();
  loadCapabilities();
  loadGamesMeta();
  if (initial.view === "strategy") generateCandidates();

  window.addEventListener("pagehide", unsubscribe, { once: true });
})();
