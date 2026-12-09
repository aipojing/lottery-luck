(function exposePaidResult(global) {
  // 起盘结果已经画出来之后的本地保存，以及刷新后按订单号找回。失败不能再当成起盘失败。

  function shouldRecoverResult(records, orderNo) {
    if (!global.LotteryPayment?.isOrderNo(orderNo)) return false;
    if (!Array.isArray(records)) return true;
    return !records.some((record) => record && record.payment_order_no === orderNo);
  }

  function runAfterRender(steps) {
    const errors = [];
    (Array.isArray(steps) ? steps : []).forEach((step) => {
      try {
        step();
      } catch (error) {
        errors.push(error);
      }
    });
    return errors;
  }

  async function recoverIfMissing({ orderNo, records, fetchResult }) {
    if (!shouldRecoverResult(records, orderNo)) return null;
    return fetchResult(orderNo);
  }

  global.PaidResult = Object.freeze({
    shouldRecoverResult,
    runAfterRender,
    recoverIfMissing,
  });
})(globalThis);
