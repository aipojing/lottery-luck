(function exposeFortuneHistory(global) {
  function mergeFortuneHistory(latest, updates) {
    const byId = new Map();
    for (const record of Array.isArray(latest) ? latest : []) {
      if (record && record.id) byId.set(record.id, record);
    }
    for (const record of Array.isArray(updates) ? updates : []) {
      if (record && record.id) byId.set(record.id, record);
    }
    return [...byId.values()]
      .sort((left, right) => String(right.created_at || "").localeCompare(String(left.created_at || "")))
      .slice(0, 12);
  }

  global.FortuneHistory = Object.freeze({ mergeFortuneHistory });
})(globalThis);
