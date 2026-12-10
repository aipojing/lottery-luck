(function exposeLotteryResultLead(global) {
  // 结论卡（以及 3D 的方案按钮）放在号码区与表单之间的 #resultLead 里。
  // 它的显隐只跟随 #predictionResults：结果区隐藏或正在起盘时一起隐藏，未起盘的页面保持原样。
  // 用 MutationObserver 跟随，app.js 里切换结果区的几处代码都不用改。
  function shouldHide(results) {
    return results.hidden || results.classList.contains("is-generating");
  }

  function sync(results, lead) {
    const hidden = shouldHide(results);
    if (lead.hidden !== hidden) lead.hidden = hidden;
  }

  function init(doc = document) {
    const results = doc.getElementById("predictionResults");
    const lead = doc.getElementById("resultLead");
    if (!results || !lead || typeof MutationObserver !== "function") return null;
    sync(results, lead);
    const observer = new MutationObserver(() => sync(results, lead));
    observer.observe(results, { attributes: true, attributeFilter: ["hidden", "class"] });
    return observer;
  }

  global.LotteryResultLead = Object.freeze({ init, shouldHide });
  init();
})(globalThis);
