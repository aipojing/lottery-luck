const GAME_LABELS = {
  ssq: "双色球",
  "3d": "福彩3D",
  qlc: "七乐彩",
  kl8: "快乐8",
  dlt: "大乐透",
  pl3: "排列3",
  pl5: "排列5",
};

const DEFAULT_GAME = "ssq";
// 3d/pl3/pl5 draw single digits per position, so they use the squared ball.
const DIGIT_GAMES = new Set(["3d", "pl3", "pl5"]);
// 七乐彩's special number is warm, every other special number is the blue ball.
const SPECIAL_BALL_MODIFIERS = { qlc: "qlc-special" };
const EMPTY_VALUE = "—";
const HUNDRED_MILLION = 100000000;
const TEN_THOUSAND = 10000;
const ISSUE_PATTERN = /^\d{1,12}$/;

const NOTICE_ISSUE_NOT_FOUND = "未找到该期，请检查期号";
const NOTICE_LOAD_FAILED = "开奖数据读取失败，请稍后重试";
const STATUS_READY = "开奖数据";
const STATUS_FAILED = "读取失败";

const els = {
  status: document.querySelector("#drawStatus"),
  title: document.querySelector("#drawTitle"),
  meta: document.querySelector("#drawMeta"),
  numbers: document.querySelector("#drawNumbers"),
  poolMoney: document.querySelector("#drawPoolMoney"),
  sales: document.querySelector("#drawSales"),
  firstPrize: document.querySelector("#drawFirstPrize"),
  gradeBody: document.querySelector("#drawGradeBody"),
  prevLink: document.querySelector("#drawPrevLink"),
  nextLink: document.querySelector("#drawNextLink"),
  issueInput: document.querySelector("#drawIssueInput"),
  jumpButton: document.querySelector("#drawJumpButton"),
  pagerNotice: document.querySelector("#drawPagerNotice"),
  links: document.querySelector("#drawLinks"),
};

const state = { game: DEFAULT_GAME, issue: "" };

function normalizeGame(raw) {
  const key = String(raw || "").trim().toLowerCase();
  return Object.prototype.hasOwnProperty.call(GAME_LABELS, key) ? key : DEFAULT_GAME;
}

function normalizeIssue(raw) {
  const issue = String(raw || "").trim();
  return ISSUE_PATTERN.test(issue) ? issue : "";
}

/** Money in 元 as 票友 read it: 6.58亿 / 4.15万 / 9999元, and — when there is none. */
function formatMoney(yuanStr) {
  const cleaned = String(yuanStr ?? "").trim().replace(/,/g, "");
  if (!cleaned) return EMPTY_VALUE;
  const value = Number(cleaned);
  if (!Number.isFinite(value)) return EMPTY_VALUE;
  if (value >= HUNDRED_MILLION) return `${(value / HUNDRED_MILLION).toFixed(2)}亿`;
  if (value >= TEN_THOUSAND) return `${(value / TEN_THOUSAND).toFixed(2)}万`;
  return `${value}元`;
}

function formatCount(value) {
  if (value === null || value === undefined) return EMPTY_VALUE;
  const count = Number(value);
  return Number.isFinite(count) ? count.toLocaleString("zh-CN") : EMPTY_VALUE;
}

function formatPrizeAmount(amountStr) {
  if (amountStr === null || amountStr === undefined || amountStr === "") return EMPTY_VALUE;
  const amount = Number(amountStr);
  if (!Number.isFinite(amount)) return EMPTY_VALUE;
  return `${amount.toLocaleString("zh-CN")} 元`;
}

function drawUrl(game, issue) {
  return `/draw.html?game=${encodeURIComponent(game)}&issue=${encodeURIComponent(issue)}`;
}

function createBall(text, modifier) {
  const ball = document.createElement("span");
  ball.className = modifier ? `ball ${modifier}` : "ball";
  ball.textContent = text;
  return ball;
}

function ballModifier(isSpecial) {
  const parts = [];
  if (DIGIT_GAMES.has(state.game)) parts.push("digit");
  if (isSpecial) parts.push(SPECIAL_BALL_MODIFIERS[state.game] || "special");
  return parts.join(" ");
}

function showNotice(message) {
  els.pagerNotice.textContent = message;
  els.pagerNotice.hidden = false;
}

function clearNotice() {
  els.pagerNotice.textContent = "";
  els.pagerNotice.hidden = true;
}

function renderNumbers(payload) {
  els.numbers.replaceChildren();
  (payload.main_numbers || []).forEach((number) => {
    els.numbers.append(createBall(number, ballModifier(false)));
  });
  (payload.special_numbers || []).forEach((number) => {
    els.numbers.append(createBall(number, ballModifier(true)));
  });
}

function renderGrades(payload) {
  els.gradeBody.replaceChildren();
  (payload.grades || []).forEach((grade) => {
    const row = document.createElement("tr");
    const name = document.createElement("td");
    name.textContent = grade.grade_name || grade.grade_key || EMPTY_VALUE;
    const winners = document.createElement("td");
    winners.textContent = formatCount(grade.winners);
    const amount = document.createElement("td");
    amount.textContent = formatPrizeAmount(grade.single_amount);
    row.append(name, winners, amount);
    els.gradeBody.append(row);
  });
}

function renderPager(payload) {
  [
    [els.prevLink, payload.prev_issue],
    [els.nextLink, payload.next_issue],
  ].forEach(([link, issue]) => {
    if (issue) {
      link.href = drawUrl(payload.game_key, issue);
      link.removeAttribute("aria-disabled");
    } else {
      link.removeAttribute("href");
      link.setAttribute("aria-disabled", "true");
    }
  });
}

function renderExternalLinks(payload) {
  els.links.replaceChildren();
  [
    ["官网公告", payload.details_url],
    ["开奖视频", payload.video_url],
  ].forEach(([label, url]) => {
    if (!url) return;
    const link = document.createElement("a");
    link.className = "text-action";
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = label;
    els.links.append(link);
  });
}

function renderDetail(payload) {
  const gameName = GAME_LABELS[payload.game_key] || payload.game_key;
  els.title.textContent = `${gameName} 第${payload.issue}期`;
  els.meta.textContent = payload.week
    ? `${payload.draw_date} · 周${payload.week}`
    : payload.draw_date || EMPTY_VALUE;
  els.poolMoney.textContent = formatMoney(payload.pool_money);
  els.sales.textContent = formatMoney(payload.sales);
  els.firstPrize.textContent = payload.first_prize_distribution || EMPTY_VALUE;
  renderNumbers(payload);
  renderGrades(payload);
  renderPager(payload);
  renderExternalLinks(payload);
  els.status.textContent = STATUS_READY;
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    const error = new Error(`HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

async function loadDetail(issue) {
  const payload = await fetchJson(`/api/draws/${encodeURIComponent(state.game)}/${encodeURIComponent(issue)}`);
  state.issue = payload.issue;
  renderDetail(payload);
  return payload;
}

async function latestIssue() {
  const payload = await fetchJson(`/api/draws/${encodeURIComponent(state.game)}?limit=1`);
  const items = Array.isArray(payload.items) ? payload.items : [];
  return items.length ? items[0].issue : "";
}

function reportFailure(error) {
  els.status.textContent = STATUS_FAILED;
  showNotice(error && error.status === 404 ? NOTICE_ISSUE_NOT_FOUND : NOTICE_LOAD_FAILED);
}

async function jumpToIssue() {
  const issue = normalizeIssue(els.issueInput.value);
  if (!issue) {
    showNotice(NOTICE_ISSUE_NOT_FOUND);
    return;
  }
  clearNotice();
  try {
    await loadDetail(issue);
    window.history.pushState({}, "", drawUrl(state.game, state.issue));
    els.issueInput.value = "";
  } catch (error) {
    // A wrong issue must not blank the draw the reader is already looking at.
    if (error && error.status === 404) {
      showNotice(NOTICE_ISSUE_NOT_FOUND);
      return;
    }
    reportFailure(error);
  }
}

async function bootstrap() {
  const params = new URLSearchParams(window.location.search);
  state.game = normalizeGame(params.get("game"));
  const requested = normalizeIssue(params.get("issue"));
  try {
    const issue = requested || (await latestIssue());
    if (!issue) {
      showNotice(NOTICE_ISSUE_NOT_FOUND);
      els.status.textContent = STATUS_FAILED;
      return;
    }
    await loadDetail(issue);
    if (!requested) {
      window.history.replaceState({}, "", drawUrl(state.game, state.issue));
    }
  } catch (error) {
    reportFailure(error);
  }
}

els.jumpButton.addEventListener("click", jumpToIssue);
els.issueInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    jumpToIssue();
  }
});

// Exported for the frontend behaviour tests, which call it through the page.
window.formatMoney = formatMoney;

bootstrap();
