(function exposeRequestDeadline(global) {
  const DEFAULT_TIMEOUT_MS = 20000;

  function start(callerSignal, timeoutMs = DEFAULT_TIMEOUT_MS) {
    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
    if (callerSignal) {
      const fromCaller = () => controller.abort();
      if (callerSignal.aborted) fromCaller();
      else callerSignal.addEventListener("abort", fromCaller, { once: true });
    }
    return {
      signal: controller.signal,
      finish() {
        clearTimeout(timer);
      },
      timeoutError() {
        if (!timedOut || callerSignal?.aborted) return null;
        const error = new Error("请求超时，请稍后重试。");
        error.code = "TIMEOUT";
        return error;
      },
    };
  }

  global.RequestDeadline = Object.freeze({ DEFAULT_TIMEOUT_MS, start });
})(globalThis);
