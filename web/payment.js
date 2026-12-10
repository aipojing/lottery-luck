(function exposeLotteryPayment(global) {
  // 按次起盘付费的纯逻辑：不碰 DOM，便于单测。页面交互在 app.js。
  const PENDING_STORAGE_KEY = "lotteryLuck.pendingPayment.v1";
  const LEGACY_AI_KEY_STORAGE_KEY = "lotteryLuck.deepseekApiKey.v1";
  const RETURN_ORDER_PARAM = "payment_order";
  const ORDER_NO_PATTERN = /^[A-Za-z0-9_-]{6,64}$/;
  const POLL_INTERVAL_MS = 2000;
  const POLL_TIMEOUT_MS = 60000;
  const PENDING_MAX_AGE_MS = 2 * 60 * 60 * 1000;

  function sessionStore(storage) {
    return storage || global.sessionStorage;
  }

  function localStore(storage) {
    return storage || global.localStorage;
  }

  function clearLegacyAiKey(storage) {
    // 旧版本让用户在浏览器里保存 DeepSeek Key；现在由服务端调用，顺手清掉遗留密钥。
    try {
      localStore(storage).removeItem(LEGACY_AI_KEY_STORAGE_KEY);
      return true;
    } catch (error) {
      return false;
    }
  }

  function isOrderNo(value) {
    return typeof value === "string" && ORDER_NO_PATTERN.test(value);
  }

  function orderNoFromSearch(search) {
    try {
      const value = new URLSearchParams(search || "").get(RETURN_ORDER_PARAM) || "";
      return isOrderNo(value) ? value : "";
    } catch (error) {
      return "";
    }
  }

  function urlWithoutReturnParams(href) {
    // 支付宝回跳会附带 out_trade_no、sign 等参数；这些都不能证明已付款，展示前一并去掉。
    const url = new URL(href);
    return `${url.pathname}${url.hash}`;
  }

  function savePending(orderNo, payload, storage, now = Date.now()) {
    if (!isOrderNo(orderNo)) throw new Error("订单号无效");
    const record = { orderNo, payload: { ...payload }, savedAt: now };
    try {
      sessionStore(storage).setItem(PENDING_STORAGE_KEY, JSON.stringify(record));
    } catch (error) {
      // 存不下待恢复表单时仍要继续去支付，避免同一下点击出多笔空订单。
      return null;
    }
    return record;
  }

  function readPending(storage, now = Date.now()) {
    try {
      const record = JSON.parse(sessionStore(storage).getItem(PENDING_STORAGE_KEY) || "null");
      if (!record || !isOrderNo(record.orderNo)) return null;
      if (typeof record.payload !== "object" || record.payload === null) return null;
      if (!(now - Number(record.savedAt) <= PENDING_MAX_AGE_MS)) return null;
      return { orderNo: record.orderNo, payload: { ...record.payload }, savedAt: record.savedAt };
    } catch (error) {
      return null;
    }
  }

  function clearPending(storage) {
    try {
      sessionStore(storage).removeItem(PENDING_STORAGE_KEY);
    } catch (error) {
      // 存储不可用时没有可清理的内容。
    }
  }

  function normalizeStatus(payload) {
    const enabled = payload?.enabled === true;
    const priceYuan = typeof payload?.price_yuan === "string" ? payload.price_yuan : "";
    const credits = Number(payload?.available_credits);
    return Object.freeze({
      enabled,
      priceYuan,
      availableCredits: Number.isInteger(credits) && credits > 0 ? credits : 0,
      recoverableOrderNo: isOrderNo(payload?.recoverable_order_no) ? payload.recoverable_order_no : "",
    });
  }

  function needsPayment(status) {
    return Boolean(status?.enabled) && !(status.availableCredits > 0);
  }

  function paymentFollowUp(result) {
    const status = result?.status;
    const confirmed = result?.payload?.payment_confirmed;
    if (status === "paid" || status === "used") return { mode: "done", status };
    if (status === "missing") {
      return {
        mode: "recover",
        title: "请回到原浏览器",
        hint: "请回到发起付款的浏览器查看结果。如果已经换了浏览器，可凭订单号找回。",
      };
    }
    if (status === "refunded") {
      return {
        mode: "confirm",
        title: "这笔已退款",
        hint: "这笔订单已退款，不能再用于起盘。如需起盘请点去支付。",
      };
    }
    if (status === "closed" || (status === "pending" && confirmed === "unpaid")) {
      return {
        mode: "confirm",
        title: status === "closed" ? "这笔已关闭" : "这笔尚未支付",
        hint: status === "closed"
          ? "这笔订单已关闭，可以重新发起。"
          : "这笔订单已超过支付时限，支付宝确认尚未支付，可以重新发起。",
      };
    }
    return {
      mode: "recheck",
      title: "支付结果确认中",
      hint: "支付结果确认中。如果支付宝页面还开着，请在那里完成付款；已付款请稍后点重新查询，无需再次付款。",
    };
  }

  function creditLabel(credits) {
    const count = Number(credits);
    const shown = Number.isInteger(count) && count > 0 ? count : 0;
    return `剩余起盘次数：${shown}`;
  }

  function savedOrderNotice(orderNo) {
    if (!isOrderNo(orderNo)) return "";
    return `订单号 ${orderNo}，请保存。换浏览器可凭订单号找回。`;
  }

  const RECOVER_INVALID_MESSAGE =
    "请填写付款时的订单号，以及支付宝交易号的后 6 位（或更多）数字。";

  function recoverRequest(orderNo, tradeSuffix) {
    const order = String(orderNo || "").trim();
    const suffix = String(tradeSuffix || "").trim();
    if (!isOrderNo(order)) return null;
    if (!/^\d{6,32}$/.test(suffix)) return null;
    return { order_no: order, trade_suffix: suffix };
  }

  function priceLabel(priceYuan) {
    if (!/^\d+\.\d{2}$/.test(priceYuan || "")) return "";
    return `¥${priceYuan.endsWith(".00") ? priceYuan.slice(0, -3) : priceYuan}`;
  }

  function standingCreditNote(status) {
    const credits = creditLabel(status?.availableCredits);
    const price = priceLabel(status?.priceYuan || "");
    return price ? `每次起盘 ${price}。${credits}` : credits;
  }

  function paymentConfirmHint(priceYuan) {
    const price = priceLabel(priceYuan || "");
    const amount = price ? `${price} = 1 次起盘` : "所示金额 = 1 次起盘";
    return `${amount}。起盘失败会自动退回次数，可再次起盘。付款后如果没有自动返回，请回到这个页面点重新查询，并保存订单号。`;
  }

  function paidRunShouldStay(hasController, enabled) {
    if (!hasController) return false;
    return enabled !== false;
  }

  function predictionFailureCopy(input = {}) {
    if (input.code === "PAYMENT_REQUIRED") {
      return { text: "本次起盘需先完成支付，已保留当前资料。", openPayment: true };
    }
    const kept = input.hadVisibleResults ? "已保留当前资料和上次结果。" : "已保留当前资料。";
    const refund = input.paymentEnabled ? "本次未扣次数，可直接重试。" : "";
    const lead = input.status === 429
      ? "操作太频繁，请稍后再试。"
      : (input.code === "AI_SERVICE_UNAVAILABLE" || input.code === "AI_RESPONSE_INVALID"
        ? String(input.message || "起盘失败，请稍后重试。")
        : "起盘失败，请稍后重试。");
    return {
      text: `${lead} ${refund}${kept}`.replace(/\s+/g, " ").trim(),
      openPayment: false,
    };
  }

  function defaultSleep(ms) {
    return new Promise((resolve) => global.setTimeout(resolve, ms));
  }

  async function pollOrder({
    fetchOrder,
    intervalMs = POLL_INTERVAL_MS,
    timeoutMs = POLL_TIMEOUT_MS,
    sleep = defaultSleep,
    now = () => Date.now(),
  }) {
    // 轮询服务端订单状态；服务端在待付时会主动向支付宝查单并验签。
    const deadline = now() + timeoutMs;
    let lastError = null;
    for (;;) {
      try {
        const payload = await fetchOrder();
        const status = payload?.order?.status;
        if (status === "paid" || status === "used" || status === "refunded" || status === "closed") {
          return { status, payload };
        }
        lastError = null;
      } catch (error) {
        if (error?.status === 404) return { status: "missing", error };
        lastError = error;
      }
      if (now() + intervalMs > deadline) {
        return lastError ? { status: "error", error: lastError } : { status: "pending" };
      }
      await sleep(intervalMs);
    }
  }

  global.LotteryPayment = Object.freeze({
    PENDING_STORAGE_KEY,
    LEGACY_AI_KEY_STORAGE_KEY,
    RETURN_ORDER_PARAM,
    POLL_INTERVAL_MS,
    POLL_TIMEOUT_MS,
    clearLegacyAiKey,
    isOrderNo,
    orderNoFromSearch,
    urlWithoutReturnParams,
    savePending,
    readPending,
    clearPending,
    normalizeStatus,
    needsPayment,
    priceLabel,
    standingCreditNote,
    paymentConfirmHint,
    paidRunShouldStay,
    predictionFailureCopy,
    creditLabel,
    savedOrderNotice,
    recoverRequest,
    RECOVER_INVALID_MESSAGE,
    pollOrder,
    paymentFollowUp,
  });
})(globalThis);
