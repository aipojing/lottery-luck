import { readFile } from "node:fs/promises";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

const webPath = (name: string) => path.join(process.cwd(), "..", "web", name);

function memoryStorage() {
  const values = new Map<string, string>();
  return {
    values,
    getItem(key: string) {
      return values.get(key) ?? null;
    },
    setItem(key: string, value: string) {
      values.set(key, value);
    },
    removeItem(key: string) {
      values.delete(key);
    },
  };
}

async function loadPaymentModule() {
  const source = await readFile(webPath("payment.js"), "utf8");
  const session = memoryStorage();
  const local = memoryStorage();
  const context = vm.createContext({
    sessionStorage: session,
    localStorage: local,
    URL,
    URLSearchParams,
    setTimeout,
  });
  vm.runInContext(source, context);
  return { api: context.LotteryPayment, session, local };
}

describe("pay-per-prediction helpers", () => {
  it("reads only a well-formed order number from the return URL", async () => {
    const { api } = await loadPaymentModule();

    expect(api.orderNoFromSearch("?payment_order=LL20261208abcdef&out_trade_no=x")).toBe(
      "LL20261208abcdef",
    );
    expect(api.orderNoFromSearch("?payment_order=bad%20no")).toBe("");
    expect(api.orderNoFromSearch("?out_trade_no=LL20261208abcdef")).toBe("");
    expect(api.orderNoFromSearch("")).toBe("");
  });

  it("drops every Alipay return parameter from the address bar", async () => {
    const { api } = await loadPaymentModule();

    expect(
      api.urlWithoutReturnParams(
        "https://cp.example.com/?payment_order=LL1234567&sign=abc&trade_no=1#result",
      ),
    ).toBe("/#result");
  });

  it("keeps the pending form in session storage and expires stale records", async () => {
    const { api, session } = await loadPaymentModule();
    const payload = { name: "张三", game_key: "ssq" };

    api.savePending("LL20261208abcdef", payload, session, 1000);
    expect(api.readPending(session, 2000)).toEqual({
      orderNo: "LL20261208abcdef",
      payload,
      savedAt: 1000,
    });
    expect(api.readPending(session, 1000 + 3 * 60 * 60 * 1000)).toBeNull();
    api.clearPending(session);
    expect(api.readPending(session, 2000)).toBeNull();
    expect(() => api.savePending("bad no", payload, session)).toThrow();
  });

  it("returns null when session storage rejects the pending record", async () => {
    const { api } = await loadPaymentModule();
    const blocked = {
      setItem() {
        throw new Error("quota");
      },
      getItem() {
        return null;
      },
      removeItem() {},
    };

    expect(api.savePending("LL20261208abcdef", { name: "张三" }, blocked, 1000)).toBeNull();
  });

  it("ignores corrupted pending records", async () => {
    const { api, session } = await loadPaymentModule();

    session.setItem(api.PENDING_STORAGE_KEY, "{not json");
    expect(api.readPending(session)).toBeNull();
    session.setItem(api.PENDING_STORAGE_KEY, JSON.stringify({ orderNo: "x", payload: {} }));
    expect(api.readPending(session)).toBeNull();
  });

  it("derives whether payment is needed from the server status", async () => {
    const { api } = await loadPaymentModule();

    const unpaid = api.normalizeStatus({ enabled: true, price_yuan: "1.00", available_credits: 0 });
    const credited = api.normalizeStatus({ enabled: true, price_yuan: "1.00", available_credits: 2 });
    const free = api.normalizeStatus({ enabled: false, price_yuan: null, available_credits: 0 });

    expect(api.needsPayment(unpaid)).toBe(true);
    expect(api.needsPayment(credited)).toBe(false);
    expect(api.needsPayment(free)).toBe(false);
    expect(api.needsPayment(api.normalizeStatus(null))).toBe(false);
  });

  it("formats the server price without hardcoding it", async () => {
    const { api } = await loadPaymentModule();

    expect(api.priceLabel("1.00")).toBe("¥1");
    expect(api.priceLabel("2.50")).toBe("¥2.50");
    expect(api.priceLabel("")).toBe("");
    expect(api.priceLabel("1")).toBe("");
  });

  it("polls until the order is paid", async () => {
    const { api } = await loadPaymentModule();
    const statuses = ["pending", "pending", "paid"];
    let clock = 0;

    const result = await api.pollOrder({
      fetchOrder: async () => ({ order: { status: statuses.shift() } }),
      intervalMs: 10,
      timeoutMs: 1000,
      sleep: async (ms: number) => {
        clock += ms;
      },
      now: () => clock,
    });

    expect(result.status).toBe("paid");
    expect(clock).toBe(20);
  });

  it("gives up as pending after the timeout and reports errors and missing orders", async () => {
    const { api } = await loadPaymentModule();
    let clock = 0;
    const timing = {
      intervalMs: 10,
      timeoutMs: 35,
      sleep: async (ms: number) => {
        clock += ms;
      },
      now: () => clock,
    };

    const pending = await api.pollOrder({
      ...timing,
      fetchOrder: async () => ({ order: { status: "pending" } }),
    });
    expect(pending.status).toBe("pending");

    clock = 0;
    const failing = await api.pollOrder({
      ...timing,
      fetchOrder: async () => {
        throw Object.assign(new Error("down"), { status: 503 });
      },
    });
    expect(failing.status).toBe("error");

    const missing = await api.pollOrder({
      ...timing,
      fetchOrder: async () => {
        throw Object.assign(new Error("gone"), { status: 404 });
      },
    });
    expect(missing.status).toBe("missing");
  });

  it("labels remaining credits and builds a recover request", async () => {
    const { api } = await loadPaymentModule();

    expect(api.creditLabel(2)).toBe("剩余起盘次数：2");
    expect(api.creditLabel(0)).toBe("剩余起盘次数：0");
    expect(api.creditLabel(-1)).toBe("剩余起盘次数：0");
    expect(api.standingCreditNote({ priceYuan: "1.00", availableCredits: 2 })).toBe(
      "每次起盘 ¥1。剩余起盘次数：2",
    );
    expect(api.paymentConfirmHint("1.00")).toContain("1 次起盘");
    expect(api.paymentConfirmHint("1.00")).toContain("退回次数");
    expect(api.paymentConfirmHint("1.00")).toContain("订单号");
    expect(api.paidRunShouldStay(false, true)).toBe(false);
    expect(api.paidRunShouldStay(true, false)).toBe(false);
    expect(api.paidRunShouldStay(true, true)).toBe(true);
    expect(api.paidRunShouldStay(true, undefined)).toBe(true);
    const firstFailure = api.predictionFailureCopy({
      status: 500,
      paymentEnabled: true,
      hadVisibleResults: false,
    });
    expect(firstFailure.text).toContain("本次未扣次数");
    expect(firstFailure.text).not.toContain("上次结果");
    const limited = api.predictionFailureCopy({ status: 429, hadVisibleResults: false });
    expect(limited.text).toContain("操作太频繁");
    expect(limited.text).not.toContain("上次结果");
    const repeat = api.predictionFailureCopy({ status: 500, hadVisibleResults: true });
    expect(repeat.text).toContain("上次结果");
    expect(api.savedOrderNotice("LL20261208abcdef")).toContain("请保存");
    expect(api.savedOrderNotice("bad")).toBe("");
    expect(api.recoverRequest(" LL20261208abcdef ", "0001")).toEqual({
      order_no: "LL20261208abcdef",
      trade_suffix: "0001",
    });
    expect(api.recoverRequest("LL20261208abcdef", "")).toEqual({ order_no: "LL20261208abcdef" });
    expect(api.recoverRequest("LL20261208abcdef", "12")).toBeNull();
    expect(api.recoverRequest("nope", "")).toBeNull();
  });

  it("offers a new payment only after Alipay says the order is unpaid", async () => {
    const { api } = await loadPaymentModule();

    expect(api.paymentFollowUp({ status: "paid" }).mode).toBe("done");
    expect(api.paymentFollowUp({ status: "used" }).mode).toBe("done");

    const missing = api.paymentFollowUp({ status: "missing" });
    expect(missing.mode).toBe("recover");
    expect(missing.hint).toContain("回到发起付款的浏览器");
    expect(missing.title).not.toContain("重新支付");

    const unpaid = api.paymentFollowUp({
      status: "pending",
      payload: { payment_confirmed: "unpaid" },
    });
    expect(unpaid.mode).toBe("confirm");
    expect(unpaid.hint).toContain("尚未支付");

    const unknown = api.paymentFollowUp({
      status: "pending",
      payload: { payment_confirmed: "unknown" },
    });
    expect(unknown.mode).toBe("recheck");
    expect(unknown.hint).toContain("无需再次付款");

    const refunded = api.paymentFollowUp({ status: "refunded" });
    expect(refunded.mode).toBe("confirm");
    expect(refunded.hint).toContain("已退款");
    const closed = api.paymentFollowUp({ status: "closed" });
    expect(closed.mode).toBe("confirm");
    expect(closed.hint).toContain("已关闭");

    const timedOut = api.paymentFollowUp({ status: "pending" });
    const failed = api.paymentFollowUp({ status: "error" });
    expect(timedOut.mode).toBe("recheck");
    expect(failed.mode).toBe("recheck");
    expect(JSON.stringify([missing, unpaid, unknown, timedOut, failed])).not.toContain("重新支付");
  });

  it("clears the legacy browser-stored DeepSeek key", async () => {
    const { api, local } = await loadPaymentModule();

    local.setItem("lotteryLuck.deepseekApiKey.v1", "sk-old");
    expect(api.clearLegacyAiKey(local)).toBe(true);
    expect(local.getItem("lotteryLuck.deepseekApiKey.v1")).toBeNull();
  });
});

describe("payment wiring on the home page", () => {
  it("loads the payment helper before the page script and reads the price from the server", async () => {
    const html = await readFile(webPath("index.html"), "utf8");
    const appSource = await readFile(webPath("app.js"), "utf8");

    expect(html.indexOf("payment.js")).toBeGreaterThan(-1);
    expect(html.indexOf("payment.js")).toBeLessThan(html.indexOf("app.js"));
    expect(html).toContain('id="paymentDialog"');
    expect(appSource).toContain('fetchJson("/api/payments/status"');
    expect(appSource).toContain('fetchJson("/api/payments/orders"');
    expect(appSource + html).not.toMatch(/¥\s*1(?![\d.])/);
  });
});
