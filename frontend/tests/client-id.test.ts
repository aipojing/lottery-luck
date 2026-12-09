import { readFile } from "node:fs/promises";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

const sourcePath = path.join(process.cwd(), "..", "web", "product-client.js");

function memoryStorage(initial: Record<string, string> = {}) {
  const values = new Map(Object.entries(initial));
  return {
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

function blockedStorage() {
  const fail = () => {
    throw new Error("local storage disabled");
  };
  return { getItem: fail, setItem: fail, removeItem: fail };
}

async function loadProductClient(options: {
  storage?: ReturnType<typeof memoryStorage> | ReturnType<typeof blockedStorage>;
  crypto?: Crypto | Record<string, never>;
  dateNow?: () => number;
} = {}) {
  const source = await readFile(sourcePath, "utf8");
  const window: Record<string, unknown> = {
    localStorage: options.storage ?? memoryStorage(),
    addEventListener() {},
    crypto: options.crypto === undefined ? globalThis.crypto : options.crypto,
    location: { origin: "https://cp.example.com" },
  };
  const context = vm.createContext({
    window,
    Uint8Array,
    Array,
    Math,
    Object,
    Error,
    JSON,
    Set,
    Map,
    Promise,
    Date,
    URL,
    Headers,
  });
  if (options.dateNow) {
    vm.runInContext(`Date.now = ${options.dateNow.toString()};`, context);
  }
  vm.runInContext(source, context);
  return window.LotteryProduct as { clientId: () => string };
}

describe("product client id", () => {
  it("drops a stored shared fallback and mints a private id", async () => {
    const api = await loadProductClient({
      storage: memoryStorage({ "lotteryLuck.clientId.v1": "client-session" }),
    });

    const id = api.clientId();
    expect(id).not.toBe("client-session");
    expect(id).toMatch(/^[0-9a-f-]{36}$/i);
  });

  it("gives two storage-blocked page loads different ids without reading the clock", async () => {
    const first = await loadProductClient({
      storage: blockedStorage(),
      crypto: {},
      dateNow: () => {
        throw new Error("clock");
      },
    });
    const second = await loadProductClient({
      storage: blockedStorage(),
      crypto: {},
      dateNow: () => {
        throw new Error("clock");
      },
    });

    expect(first.clientId()).toMatch(/^[0-9a-f-]{36}$/i);
    expect(first.clientId()).toBe(first.clientId());
    expect(second.clientId()).not.toBe(first.clientId());
  });
});
