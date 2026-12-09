import { readFile } from "node:fs/promises";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

const webPath = (name: string) => path.join(process.cwd(), "..", "web", name);

async function loadPaidResult() {
  const payment = await readFile(webPath("payment.js"), "utf8");
  const source = await readFile(webPath("paid-result.js"), "utf8");
  const context = vm.createContext({
    URL,
    URLSearchParams,
    setTimeout,
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  });
  vm.runInContext(payment, context);
  vm.runInContext(source, context);
  return context.PaidResult as {
    shouldRecoverResult: (records: unknown, orderNo: string) => boolean;
    runAfterRender: (steps: Array<() => void>) => unknown[];
    recoverIfMissing: (input: {
      orderNo: string;
      records: unknown;
      fetchResult: (orderNo: string) => Promise<unknown>;
    }) => Promise<unknown>;
  };
}

describe("paid result recovery", () => {
  it("recovers only an order number that is missing from local history", async () => {
    const api = await loadPaidResult();
    const orderNo = "LL20261208abcdef";

    expect(api.shouldRecoverResult([], orderNo)).toBe(true);
    expect(api.shouldRecoverResult([{ payment_order_no: orderNo }], orderNo)).toBe(false);
    expect(api.shouldRecoverResult([], "bad")).toBe(false);
  });

  it("keeps going when a step after render throws", async () => {
    const api = await loadPaidResult();
    const errors = api.runAfterRender([
      () => {
        throw new Error("quota");
      },
      () => "saved",
    ]);

    expect(errors).toHaveLength(1);
  });

  it("does not fetch a result the browser already saved", async () => {
    const api = await loadPaidResult();
    let calls = 0;

    const recovered = await api.recoverIfMissing({
      orderNo: "LL20261208abcdef",
      records: [{ payment_order_no: "LL20261208abcdef" }],
      fetchResult: async () => {
        calls += 1;
        return { numbers: { main: [1], special: [] } };
      },
    });

    expect(recovered).toBeNull();
    expect(calls).toBe(0);
  });
});
