import { readFile } from "node:fs/promises";
import path from "node:path";
import { describe, expect, it } from "vitest";

const webPath = (name: string) => path.join(process.cwd(), "..", "web", name);

// AI 已改由服务端用环境变量里的 DeepSeek Key 调用：页面不再有 AI 设置入口，也不再发送密钥。
describe("server-side AI key", () => {
  it("ships no browser-side AI key entry, storage or header", async () => {
    const html = await readFile(webPath("index.html"), "utf8");
    const appSource = await readFile(webPath("app.js"), "utf8");

    for (const marker of ["aiSettingsButton", "aiSettingsDialog", "deepseekApiKey", "ai-key.js"]) {
      expect(html).not.toContain(marker);
    }
    for (const marker of [
      "LotteryAiKey",
      "X-DeepSeek-Api-Key",
      "/api/ai/validate",
      "openAiSettings",
      "requireAiConfiguration",
    ]) {
      expect(appSource).not.toContain(marker);
    }
  });

  it("describes the server-side AI call truthfully in the privacy notice", async () => {
    const privacy = await readFile(webPath("privacy.html"), "utf8");

    expect(privacy).not.toContain("用户填写的 DeepSeek API Key");
    expect(privacy).toContain("服务端");
  });

  it("clears the legacy key that older versions stored in the browser", async () => {
    const appSource = await readFile(webPath("app.js"), "utf8");

    expect(appSource).toContain("LotteryPayment?.clearLegacyAiKey()");
  });
});
