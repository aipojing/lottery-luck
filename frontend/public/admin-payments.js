(function exposeAdminPayments(global) {
  // 管理端支付订单。只用 textContent 写入接口返回的字段。

  const COLUMNS = [
    ["order_no", "订单号"],
    ["status", "状态"],
    ["amount_yuan", "金额"],
    ["created_at", "创建时间"],
    ["alipay_trade_no", "交易号"],
  ];

  function cell(text) {
    const item = document.createElement("td");
    item.textContent = text || "";
    return item;
  }

  function render(container, orders, onSettle) {
    if (!container) return;
    container.replaceChildren();
    if (!Array.isArray(orders) || !orders.length) {
      const empty = document.createElement("p");
      empty.textContent = "暂无支付订单。";
      container.append(empty);
      return;
    }
    const table = document.createElement("table");
    const head = document.createElement("tr");
    COLUMNS.forEach(([, label]) => {
      const item = document.createElement("th");
      item.textContent = label;
      head.append(item);
    });
    head.append(document.createElement("th"));
    table.append(head);
    orders.forEach((order) => table.append(orderRow(order, onSettle)));
    container.append(table);
  }

  function orderRow(order, onSettle) {
    const row = document.createElement("tr");
    COLUMNS.forEach(([key]) => row.append(cell(order?.[key])));
    const action = document.createElement("td");
    if (order?.status === "pending" && typeof onSettle === "function") {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "补单";
      button.addEventListener("click", () => onSettle(order.order_no));
      action.append(button);
    }
    row.append(action);
    return row;
  }

  global.AdminPayments = Object.freeze({ render });
})(globalThis);
