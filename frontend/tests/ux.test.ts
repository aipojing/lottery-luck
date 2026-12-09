import { readFile } from "node:fs/promises";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

const webPath = (name: string) => path.join(process.cwd(), "..", "web", name);

async function loadScript(name: string, extras: Record<string, unknown> = {}) {
  const source = await readFile(webPath(name), "utf8");
  const context = vm.createContext({
    setTimeout,
    clearTimeout,
    AbortController,
    ...extras,
  });
  vm.runInContext(source, context);
  return context;
}

describe("request deadline", () => {
  it("turns a stalled request into a timeout and leaves a caller abort alone", async () => {
    const context = await loadScript("request-deadline.js");
    const deadline = context.RequestDeadline.start(undefined, 20);
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(deadline.signal.aborted).toBe(true);
    expect(deadline.timeoutError()?.code).toBe("TIMEOUT");
    deadline.finish();

    const caller = new AbortController();
    const raced = context.RequestDeadline.start(caller.signal, 1000);
    caller.abort();
    expect(raced.timeoutError()).toBeNull();
    raced.finish();
    expect(context.RequestDeadline.DEFAULT_TIMEOUT_MS).toBe(20000);
  });
});

describe("fortune history merge", () => {
  it("keeps a record saved while an older snapshot is being reviewed", async () => {
    const context = await loadScript("fortune-history.js");
    const reviewed = [
      { id: "old", created_at: "2026-12-09T00:00:00.000Z", review: { status: "reviewed" } },
    ];
    const latest = [
      { id: "new", created_at: "2026-12-09T01:00:00.000Z" },
      { id: "old", created_at: "2026-12-09T00:00:00.000Z", review: { status: "pending" } },
    ];

    const merged = context.FortuneHistory.mergeFortuneHistory(latest, reviewed);

    expect(merged.map((record: { id: string }) => record.id)).toEqual(["new", "old"]);
    expect(merged[1].review.status).toBe("reviewed");
  });
});
