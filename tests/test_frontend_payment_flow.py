"""首页按次付费流程：无资格 → 确认支付 → 跳转支付宝 → 回跳 → 轮询确认 → 恢复表单并自动起盘。

支付宝页面用同源地址模拟（下单接口返回的 pay_url 直接是回跳地址），所有 /api/payments/*
与 /api/predict 都由 Playwright 拦截，不会触达真实支付宝或 DeepSeek。
"""

from __future__ import annotations

import json

from test_frontend_behavior import (  # noqa: F401  复用同一个 live server 与浏览器夹具
    RITUAL_SETTLE_TIMEOUT_MS,
    _fill_required_form,
    _prediction_payload,
    _speed_up_motion,
    browser_page,
    live_server_url,
)

ORDER_NO = "LL20261208123000abcdef012345"
STATUS_UNPAID = {"enabled": True, "price_cents": 100, "price_yuan": "1.00", "available_credits": 0}


def _json(route, payload, status=200):
    route.fulfill(
        status=status,
        content_type="application/json",
        body=json.dumps(payload, ensure_ascii=False),
    )


class PaymentApi:
    """拦截支付与起盘接口，记录调用，允许测试中途切换订单状态。"""

    def __init__(
        self,
        page,
        base_url,
        *,
        order_status="pending",
        status_payload=None,
        payment_confirmed=None,
        order_missing=False,
    ):
        self.base_url = base_url
        self.order_status = order_status
        self.status_payload = status_payload or STATUS_UNPAID
        self.payment_confirmed = payment_confirmed
        self.order_missing = order_missing
        self.order_polls = 0
        self.created_orders = 0
        self.result_reads = 0
        self.result_payload = None
        self.predict_bodies: list[dict] = []
        self.predict_status = 200
        self.recover_bodies: list[dict] = []
        self.recover_status = 200
        self.recover_payload = None
        page.route(f"{base_url}/api/payments/status", self._status)
        page.route(f"{base_url}/api/payments/orders", self._create)
        page.route(f"{base_url}/api/payments/recover", self._recover)
        page.route(f"{base_url}/api/payments/orders/*", self._order)
        page.route(f"{base_url}/api/payments/orders/*/result", self._result)
        page.route(f"{base_url}/api/predict", self._predict)

    def _status(self, route):
        _json(route, self.status_payload)

    def _create(self, route):
        assert route.request.method == "POST"
        self.created_orders += 1
        # 模拟支付宝付款后带着自己的参数回跳；这些参数不能被当成付款凭证。
        pay_url = (
            f"{self.base_url}/?payment_order={ORDER_NO}"
            "&out_trade_no=" + ORDER_NO + "&trade_no=fake&sign=forged"
        )
        order = {"order_no": ORDER_NO, "status": "pending", "amount_cents": 100, "amount_yuan": "1.00"}
        _json(route, {"order": order, "pay_url": pay_url}, status=201)

    def _result(self, route):
        self.result_reads += 1
        if self.result_payload is None:
            _json(route, {"detail": "order not found"}, status=404)
            return
        _json(route, {"order_no": ORDER_NO, "prediction": self.result_payload})

    def _order(self, route):
        self.order_polls += 1
        if self.order_missing:
            _json(route, {"detail": "order not found"}, status=404)
            return
        order = {"order_no": ORDER_NO, "status": self.order_status, "amount_cents": 100, "amount_yuan": "1.00"}
        credits = 1 if self.order_status == "paid" else 0
        body = {"order": order, "available_credits": credits}
        if self.payment_confirmed is not None:
            body["payment_confirmed"] = self.payment_confirmed
        _json(route, body)

    def _recover(self, route):
        self.recover_bodies.append(json.loads(route.request.post_data or "{}"))
        if self.recover_status != 200:
            _json(route, {"detail": "order not found"}, status=self.recover_status)
            return
        payload = self.recover_payload or {
            "order": {
                "order_no": ORDER_NO,
                "status": "paid",
                "amount_cents": 100,
                "amount_yuan": "1.00",
            },
            "available_credits": 1,
            "has_result": False,
        }
        credits = payload.get("available_credits")
        if isinstance(credits, int):
            self.status_payload = {**self.status_payload, "available_credits": credits}
        _json(route, payload)

    def _predict(self, route):
        self.predict_bodies.append(json.loads(route.request.post_data or "{}"))
        if self.predict_status == 402:
            detail = {
                "code": "PAYMENT_REQUIRED",
                "message": "本次起盘需支付 ¥1.00，支付完成后即可起盘。",
                "price_cents": 100,
                "price_yuan": "1.00",
            }
            _json(route, {"detail": detail}, status=402)
            return
        _json(route, _prediction_payload("ssq", [3, 8, 13, 18, 23, 28], [6]))


def _wait_for_payment_status(page):
    # 首页在加载时预取收费状态；点击前等它就绪，避免测试依赖网络先后顺序。
    page.wait_for_function("() => state.payment.status !== null")


def _open_home(page, base_url):
    page.goto(base_url)
    page.wait_for_function("() => !document.querySelector('#submitButton').disabled")
    _wait_for_payment_status(page)
    _speed_up_motion(page)


def _submit_and_go_to_alipay(page, api):
    _fill_required_form(page)
    page.locator('input[name="name"]').fill("付费用户")
    page.locator("#submitButton").click()
    page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    assert "¥1" in page.locator("#paymentDialogTitle").inner_text()
    assert api.predict_bodies == []
    with page.expect_navigation():
        page.locator("#confirmPaymentButton").click()


def _wait_for_landed_prediction(page):
    # 结果区在起盘开始时就会显示占位，必须等“已落盘”反馈才说明 /api/predict 已返回。
    page.wait_for_function(
        "() => document.querySelector('#generateFeedback').textContent.includes('已落盘')",
        timeout=RITUAL_SETTLE_TIMEOUT_MS,
    )


def test_home_has_no_ai_settings_and_clears_legacy_key(live_server_url, browser_page):
    browser_page.goto(live_server_url)
    browser_page.evaluate("() => localStorage.setItem('lotteryLuck.deepseekApiKey.v1', 'sk-old')")
    browser_page.reload()
    browser_page.wait_for_function("() => Boolean(window.LotteryPayment)")

    assert browser_page.locator("#aiSettingsButton").count() == 0
    assert browser_page.locator("#aiSettingsDialog").count() == 0
    browser_page.wait_for_function(
        "() => localStorage.getItem('lotteryLuck.deepseekApiKey.v1') === null"
    )


def test_prediction_without_credit_pays_then_resumes_automatically(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, order_status="pending")
    _open_home(browser_page, live_server_url)

    _submit_and_go_to_alipay(browser_page, api)
    assert api.created_orders == 1

    # 回跳后先显示确认中；第二次轮询时“支付宝”确认已付款。
    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    assert "确认" in browser_page.locator("#paymentDialogHint").inner_text()
    api.order_status = "paid"
    _wait_for_landed_prediction(browser_page)

    assert len(api.predict_bodies) == 1
    body = api.predict_bodies[0]
    assert body["name"] == "付费用户"
    assert body["birth_place"] == "杭州"
    assert body["birth_hour"] == "辰"
    assert body["game_key"] == "ssq"
    assert "?" not in browser_page.url
    assert ORDER_NO in browser_page.locator("#paymentOrderNotice").inner_text()
    assert "请保存" in browser_page.locator("#paymentOrderNotice").inner_text()
    assert browser_page.evaluate(
        "() => sessionStorage.getItem('lotteryLuck.pendingPayment.v1')"
    ) is None
    assert not browser_page.evaluate("() => document.querySelector('#paymentDialog').open")
    assert browser_page.locator('input[name="name"]').input_value() == "付费用户"


def test_unconfirmed_payment_offers_recheck_and_repay(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, order_status="pending")
    browser_page.clock.install()
    _open_home(browser_page, live_server_url)
    _submit_and_go_to_alipay(browser_page, api)

    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    for _ in range(40):
        if browser_page.locator("#recheckPaymentButton").is_visible():
            break
        browser_page.clock.fast_forward(3000)
        browser_page.wait_for_timeout(50)

    assert browser_page.locator("#recheckPaymentButton").is_visible()
    assert browser_page.locator("#confirmPaymentButton").is_hidden()
    assert "无需再次付款" in browser_page.locator("#paymentDialogHint").inner_text()
    assert "支付宝页面还开着" in browser_page.locator("#paymentDialogHint").inner_text()
    assert "重新支付" not in browser_page.locator("#paymentDialog").inner_text()
    assert api.predict_bodies == []
    assert api.created_orders == 1

    browser_page.locator("#closePaymentDialogButton").click()
    browser_page.locator("#submitButton").click()
    browser_page.wait_for_function(
        "() => document.querySelector('#paymentDialog').open"
        + " && !document.querySelector('#recheckPaymentButton').hidden"
    )
    assert api.created_orders == 1
    assert "重新支付" not in browser_page.locator("#paymentDialog").inner_text()

    api.order_status = "paid"
    browser_page.locator("#recheckPaymentButton").click()
    browser_page.wait_for_function(
        "() => !document.querySelector('#paymentDialog').open",
        timeout=RITUAL_SETTLE_TIMEOUT_MS,
    )
    for _ in range(40):
        if api.predict_bodies:
            break
        browser_page.clock.fast_forward(1000)
        browser_page.wait_for_timeout(50)
    assert len(api.predict_bodies) == 1
    assert api.predict_bodies[0]["name"] == "付费用户"


def test_return_in_another_browser_offers_recovery(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, order_missing=True)
    _open_home(browser_page, live_server_url)
    _submit_and_go_to_alipay(browser_page, api)

    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    browser_page.wait_for_function("() => !document.querySelector('#recoverPaymentButton').hidden")

    assert "回到发起付款的浏览器" in browser_page.locator("#paymentDialogHint").inner_text()
    assert browser_page.locator("#confirmPaymentButton").is_hidden()
    assert browser_page.locator("#recoverPaymentButton").is_visible()
    assert "重新支付" not in browser_page.locator("#paymentDialog").inner_text()
    browser_page.locator("#recoverPaymentButton").click()
    browser_page.wait_for_function("() => document.querySelector('#recoverPaymentDialog').open")
    assert api.created_orders == 1
    assert api.predict_bodies == []


def test_confirmed_unpaid_order_offers_a_new_payment(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, payment_confirmed="unpaid")
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)
    browser_page.evaluate(
        """(orderNo) => {
          sessionStorage.setItem("lotteryLuck.pendingPayment.v1", JSON.stringify({
            orderNo,
            payload: { name: "未支付", game_key: "ssq" },
            savedAt: Date.now(),
          }));
        }""",
        ORDER_NO,
    )

    browser_page.locator("#submitButton").click()
    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    browser_page.wait_for_function("() => !document.querySelector('#confirmPaymentButton').hidden")

    assert api.created_orders == 0
    assert api.order_polls == 1
    assert "尚未支付" in browser_page.locator("#paymentDialogHint").inner_text()
    assert "已超过支付时限" in browser_page.locator("#paymentDialogHint").inner_text()
    assert browser_page.locator("#confirmPaymentButton").inner_text() == "去支付"
    assert "重新支付" not in browser_page.locator("#paymentDialog").inner_text()


def test_browser_back_queries_paid_order_before_a_new_payment(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, order_status="paid")
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)
    browser_page.locator('input[name="name"]').fill("返回用户")
    browser_page.evaluate(
        """(orderNo) => {
          const data = new FormData(document.querySelector("#predictForm"));
          const payload = {
            game_key: state.activeGame,
            name: String(data.get("name") || "").trim(),
            birth_date: data.get("birth_date"),
            calendar_type: data.get("calendar_type") || "solar",
            fortune_mode: data.get("fortune_mode") || "steady",
            birth_hour: String(data.get("birth_hour") || "").trim(),
            birth_place: String(data.get("birth_place") || "").trim(),
            current_city: String(data.get("current_city") || "").trim(),
          };
          sessionStorage.setItem("lotteryLuck.pendingPayment.v1", JSON.stringify({
            orderNo,
            payload,
            savedAt: Date.now(),
          }));
          state.payment.busy = true;
          state.payment.orderNo = orderNo;
          document.querySelector("#paymentDialog").showModal();
          window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
        }""",
        ORDER_NO,
    )

    _wait_for_landed_prediction(browser_page)
    assert api.created_orders == 0
    assert len(api.predict_bodies) == 1
    assert api.predict_bodies[0]["name"] == "返回用户"
    assert "重新支付" not in browser_page.locator("#paymentDialog").inner_text()


def test_home_shows_credits_and_recovers_an_order_in_a_new_browser(live_server_url, browser_page):
    status = {**STATUS_UNPAID, "available_credits": 2}
    api = PaymentApi(browser_page, live_server_url, status_payload=status)
    _open_home(browser_page, live_server_url)

    assert "每次起盘 ¥1" in browser_page.locator("#paymentCreditNote").inner_text()
    assert "剩余起盘次数：2" in browser_page.locator("#paymentCreditNote").inner_text()
    browser_page.locator("#openRecoverPaymentButton").click()
    browser_page.wait_for_function("() => document.querySelector('#recoverPaymentDialog').open")
    browser_page.locator('#recoverPaymentForm input[name="order_no"]').fill(ORDER_NO)
    browser_page.locator('#recoverPaymentForm input[name="trade_suffix"]').fill("000001")
    browser_page.locator('#recoverPaymentForm button[type="submit"]').click()
    browser_page.wait_for_function(
        "() => document.querySelector('#paymentOrderNotice').textContent.includes('请保存')"
    )

    assert api.recover_bodies == [{"order_no": ORDER_NO, "trade_suffix": "000001"}]
    assert ORDER_NO in browser_page.locator("#paymentOrderNotice").inner_text()
    assert "剩余起盘次数：1" in browser_page.locator("#paymentCreditNote").inner_text()
    assert "已找回未使用的起盘次数" in browser_page.locator("#generateFeedback").inner_text()

    _fill_required_form(browser_page)
    browser_page.locator("#submitButton").click()
    _wait_for_landed_prediction(browser_page)
    assert api.created_orders == 0
    assert len(api.predict_bodies) == 1


def test_recover_shows_a_stored_result(live_server_url, browser_page):
    result = _prediction_payload("ssq", [3, 8, 13, 18, 23, 28], [6])
    api = PaymentApi(browser_page, live_server_url)
    api.result_payload = result
    api.recover_payload = {
        "order": {"order_no": ORDER_NO, "status": "used", "amount_cents": 100, "amount_yuan": "1.00"},
        "available_credits": 0,
        "has_result": True,
    }
    _open_home(browser_page, live_server_url)
    browser_page.locator("#openRecoverPaymentButton").click()
    browser_page.locator('#recoverPaymentForm input[name="order_no"]').fill(ORDER_NO)
    browser_page.locator('#recoverPaymentForm input[name="trade_suffix"]').fill("000001")
    browser_page.locator('#recoverPaymentForm button[type="submit"]').click()
    browser_page.wait_for_function(
        "() => document.querySelector('#generateFeedback').textContent.includes('已找回')"
    )

    assert "03" in browser_page.locator("#fortuneNumber").inner_text()
    assert browser_page.locator("#predictionResults").is_visible()
    assert api.predict_bodies == []
    assert api.result_reads == 1


def test_recover_requires_six_trade_digits_and_explains_where_to_find_them(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url)
    _open_home(browser_page, live_server_url)
    browser_page.locator("#openRecoverPaymentButton").click()
    browser_page.wait_for_function("() => document.querySelector('#recoverPaymentDialog').open")

    dialog_text = browser_page.locator("#recoverPaymentDialog").inner_text()
    assert "选填" not in dialog_text
    assert "订单号/交易号" in dialog_text
    assert "支付宝账单" in dialog_text
    suffix = browser_page.locator('#recoverPaymentForm input[name="trade_suffix"]')
    assert suffix.get_attribute("required") is not None

    browser_page.locator('#recoverPaymentForm input[name="order_no"]').fill(ORDER_NO)
    suffix.fill("0001")
    browser_page.evaluate(
        "() => document.querySelector('#recoverPaymentForm').dispatchEvent("
        "new Event('submit', { cancelable: true }))"
    )
    browser_page.wait_for_function(
        "() => document.querySelector('#recoverPaymentFeedback').textContent.includes('6 位')"
    )
    assert api.recover_bodies == []
    assert browser_page.evaluate(
        "() => window.LotteryPayment.recoverRequest('%s', '0001')" % ORDER_NO
    ) is None
    assert browser_page.evaluate(
        "() => window.LotteryPayment.recoverRequest('%s', '')" % ORDER_NO
    ) is None


def test_wrong_recover_order_does_not_reveal_whether_it_exists(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, status_payload={**STATUS_UNPAID, "available_credits": 0})
    api.recover_status = 404
    _open_home(browser_page, live_server_url)
    browser_page.locator("#openRecoverPaymentButton").click()
    browser_page.locator('#recoverPaymentForm input[name="order_no"]').fill("LL20260101000000abcdefabcd")
    browser_page.locator('#recoverPaymentForm input[name="trade_suffix"]').fill("123456")
    browser_page.locator('#recoverPaymentForm button[type="submit"]').click()
    browser_page.wait_for_function(
        "() => document.querySelector('#recoverPaymentFeedback').textContent.includes('没有找到')"
    )

    assert api.recover_bodies == [{"order_no": "LL20260101000000abcdefabcd", "trade_suffix": "123456"}]
    assert "剩余起盘次数：0" in browser_page.locator("#paymentCreditNote").inner_text()
    api.recover_status = 429
    browser_page.locator('#recoverPaymentForm button[type="submit"]').click()
    browser_page.wait_for_function(
        "() => document.querySelector('#recoverPaymentFeedback').textContent.includes('尝试次数过多')"
    )


def test_blocked_session_storage_still_redirects_once(live_server_url, browser_page):
    browser_page.add_init_script(
        """
        (() => {
          const storage = window.sessionStorage;
          const original = storage.setItem.bind(storage);
          storage.setItem = (key, value) => {
            if (key === "lotteryLuck.pendingPayment.v1") {
              throw new Error("quota");
            }
            return original(key, value);
          };
        })();
        """
    )
    api = PaymentApi(browser_page, live_server_url, order_status="pending")
    _open_home(browser_page, live_server_url)

    _submit_and_go_to_alipay(browser_page, api)

    assert api.created_orders == 1
    assert "支付订单创建失败" not in browser_page.locator("#paymentDialogHint").inner_text()


def test_blocked_storage_gives_each_page_load_its_own_client_id(live_server_url, browser_page):
    browser_page.add_init_script(
        """
        (() => {
          const storage = window.localStorage;
          const fail = () => { throw new Error("local storage disabled"); };
          Object.defineProperty(storage, "getItem", { value: fail, configurable: true });
          Object.defineProperty(storage, "setItem", { value: fail, configurable: true });
          Object.defineProperty(storage, "removeItem", { value: fail, configurable: true });
        })();
        """
    )

    def read_ids():
        browser_page.goto(live_server_url)
        browser_page.wait_for_function(
            "() => Boolean(window.LotteryProduct) && typeof clientId === 'function'"
        )
        return browser_page.evaluate(
            """() => ({
              page: clientId(),
              product: window.LotteryProduct.clientId(),
            })"""
        )

    first = read_ids()
    second = read_ids()

    assert first["page"] != "client-session"
    assert first["page"] == first["product"]
    assert second["page"] == second["product"]
    assert first["page"] != second["page"]


def test_history_storage_failure_keeps_the_rendered_result(live_server_url, browser_page):
    browser_page.add_init_script(
        """
        (() => {
          const storage = window.localStorage;
          const original = storage.setItem.bind(storage);
          storage.setItem = (key, value) => {
            if (key === "lotteryLuck.fortuneHistory.v1") throw new Error("quota");
            return original(key, value);
          };
        })();
        """
    )
    credited = {**STATUS_UNPAID, "available_credits": 1}
    PaymentApi(browser_page, live_server_url, status_payload=credited)
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)

    browser_page.locator("#submitButton").click()
    _wait_for_landed_prediction(browser_page)

    assert browser_page.locator("#predictionResults").is_visible()
    assert "起盘失败" not in browser_page.locator("#generateFeedback").inner_text()


def test_reload_shows_stored_result_without_a_new_prediction(live_server_url, browser_page):
    result = _prediction_payload("ssq", [3, 8, 13, 18, 23, 28], [6])
    result["payment_order_no"] = ORDER_NO
    status = {**STATUS_UNPAID, "available_credits": 0, "recoverable_order_no": ORDER_NO}
    api = PaymentApi(browser_page, live_server_url, status_payload=status)
    api.result_payload = result
    _open_home(browser_page, live_server_url)

    browser_page.wait_for_function(
        "() => document.querySelector('#generateFeedback').textContent.includes('已找回')"
    )

    assert "03" in browser_page.locator("#fortuneNumber").inner_text()
    assert browser_page.locator("#predictionResults").is_visible()
    assert api.predict_bodies == []
    assert api.created_orders == 0
    assert api.result_reads == 1


def test_cancel_keeps_form_and_does_not_create_order(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url)
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)

    browser_page.locator("#submitButton").click()
    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    hint = browser_page.locator("#paymentDialogHint").inner_text()
    assert "1 次起盘" in hint
    assert "退回" in hint
    assert "订单号" in hint
    assert browser_page.locator("#cancelPaymentButton").count() == 0
    browser_page.locator("#closePaymentDialogButton").click()

    assert not browser_page.evaluate("() => document.querySelector('#paymentDialog').open")
    assert api.created_orders == 0
    assert api.predict_bodies == []
    assert browser_page.locator('input[name="name"]').input_value() == "测试用户"


def test_prediction_with_credit_skips_payment(live_server_url, browser_page):
    credited = {**STATUS_UNPAID, "available_credits": 1}
    api = PaymentApi(browser_page, live_server_url, status_payload=credited)
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)

    browser_page.locator("#submitButton").click()
    _wait_for_landed_prediction(browser_page)

    assert api.created_orders == 0
    assert len(api.predict_bodies) == 1


def test_server_payment_required_opens_payment_dialog(live_server_url, browser_page):
    credited = {**STATUS_UNPAID, "available_credits": 1}
    api = PaymentApi(browser_page, live_server_url, status_payload=credited)
    api.predict_status = 402
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)

    browser_page.locator("#submitButton").click()

    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    assert "¥1" in browser_page.locator("#paymentDialogTitle").inner_text()
    assert api.created_orders == 0


def test_paid_prediction_in_flight_is_not_abandoned_by_tab_switch(live_server_url, browser_page):
    credited = {**STATUS_UNPAID, "available_credits": 1}
    api = PaymentApi(browser_page, live_server_url, status_payload=credited)
    browser_page.goto(live_server_url)
    browser_page.wait_for_function("() => !document.querySelector('#submitButton').disabled")
    _wait_for_payment_status(browser_page)
    _speed_up_motion(browser_page, gated=True)
    _fill_required_form(browser_page)

    browser_page.locator("#submitButton").click()
    browser_page.wait_for_function("() => window.__motionResolveStarted === true")
    # 起盘动效遮罩会挡住指针，直接派发点击事件模拟用户切换彩种。
    browser_page.evaluate("() => document.querySelector('button[data-game=\"dlt\"]').click()")

    assert "完成后再切换彩种" in browser_page.locator("#generateFeedback").inner_text()
    assert browser_page.locator('button[data-game="ssq"]').get_attribute("aria-pressed") == "true"
    assert len(api.predict_bodies) == 1


def test_auto_resumed_prediction_does_not_leave_page_entering_state(live_server_url, browser_page):
    """回跳后自动起盘发生在入场动画期间；入场类若残留，表单面板会一直自成层叠上下文，
    展开的下拉菜单就被后面的结果卡片盖住。"""
    api = PaymentApi(browser_page, live_server_url, order_status="paid")
    _open_home(browser_page, live_server_url)

    _submit_and_go_to_alipay(browser_page, api)
    _wait_for_landed_prediction(browser_page)

    browser_page.wait_for_function(
        "() => !document.body.classList.contains('is-page-entering')",
        timeout=3000,
    )


def test_stale_cached_credit_asks_for_payment_before_any_ritual(live_server_url, browser_page):
    """页面加载时还有次数，之后在别处用掉了：点击时必须先向服务端确认，
    直接弹支付框，而不是先播起盘动画、等 402 回来再补弹。"""
    credited = {**STATUS_UNPAID, "available_credits": 1}
    api = PaymentApi(browser_page, live_server_url, status_payload=credited)
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)
    api.status_payload = STATUS_UNPAID
    api.predict_status = 402

    browser_page.locator("#submitButton").click()

    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    assert api.predict_bodies == []
    assert browser_page.evaluate("() => state.predictionAbortController") is None


def test_unknown_payment_status_is_resolved_before_any_ritual(live_server_url, browser_page):
    """收费状态还没取到（或上次请求失败）时同样先确认，不能当作无需付费。"""
    api = PaymentApi(browser_page, live_server_url)
    _open_home(browser_page, live_server_url)
    _fill_required_form(browser_page)
    browser_page.evaluate("() => { state.payment.status = null; }")
    api.predict_status = 402

    browser_page.locator("#submitButton").click()

    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    assert api.predict_bodies == []


def test_missing_birth_hour_shows_a_field_error(live_server_url, browser_page):
    PaymentApi(browser_page, live_server_url)
    _open_home(browser_page, live_server_url)
    browser_page.locator('input[name="name"]').fill("测试用户")
    browser_page.locator('input[name="birth_date"]').fill("1990-01-01")
    browser_page.locator('input[name="birth_place"]').fill("杭州")
    browser_page.locator('input[name="current_city"]').fill("上海")

    browser_page.locator("#submitButton").click()

    assert "请选择出生时辰" in browser_page.locator("#birthHourError").inner_text()
    assert browser_page.locator("#birthHourError").is_visible()
    trigger = browser_page.locator('[data-select-name="birth_hour"] .custom-select-trigger')
    trigger.focus()
    browser_page.keyboard.press("ArrowDown")
    browser_page.keyboard.press("Enter")
    assert browser_page.locator('input[name="birth_hour"]').input_value() == "unknown"
    assert browser_page.locator('input[name="birth_place"]').get_attribute("placeholder") == "例如：杭州"
    assert browser_page.locator('input[name="name"]').get_attribute("maxlength") == "32"


def test_checking_dialog_can_close_and_keeps_recheck(live_server_url, browser_page):
    api = PaymentApi(browser_page, live_server_url, order_status="pending")
    _open_home(browser_page, live_server_url)
    _submit_and_go_to_alipay(browser_page, api)

    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    browser_page.locator("#closePaymentDialogButton").click()
    assert not browser_page.evaluate("() => document.querySelector('#paymentDialog').open")
    assert browser_page.locator("#pageRecheckPaymentButton").is_visible()

    api.order_status = "paid"
    browser_page.locator("#pageRecheckPaymentButton").click()
    _wait_for_landed_prediction(browser_page)
    assert len(api.predict_bodies) == 1


def test_paid_prediction_warns_before_leaving(live_server_url, browser_page):
    PaymentApi(browser_page, live_server_url)
    _open_home(browser_page, live_server_url)
    blocked = browser_page.evaluate(
        """() => {
          state.predictionAbortController = new AbortController();
          state.payment.status = { enabled: true, priceYuan: "1.00", availableCredits: 1 };
          const leaving = new Event("beforeunload", { cancelable: true });
          window.dispatchEvent(leaving);
          const paidBlocked = leaving.defaultPrevented;
          state.payment.status = { enabled: false, priceYuan: "1.00", availableCredits: 0 };
          const freeLeave = new Event("beforeunload", { cancelable: true });
          window.dispatchEvent(freeLeave);
          state.predictionAbortController = null;
          state.payment.status = null;
          const unknownLeave = new Event("beforeunload", { cancelable: true });
          window.dispatchEvent(unknownLeave);
          state.predictionAbortController = new AbortController();
          const unknownBlocked = new Event("beforeunload", { cancelable: true });
          window.dispatchEvent(unknownBlocked);
          state.predictionAbortController = null;
          return {
            paidBlocked,
            freeLeave: freeLeave.defaultPrevented,
            idle: unknownLeave.defaultPrevented,
            unknownBlocked: unknownBlocked.defaultPrevented,
          };
        }"""
    )
    assert blocked["paidBlocked"] is True
    assert blocked["freeLeave"] is False
    assert blocked["idle"] is False
    assert blocked["unknownBlocked"] is True


def test_favicon_is_served(live_server_url, browser_page):
    response = browser_page.request.get(f"{live_server_url}/favicon.ico")
    assert response.status == 200
    assert len(response.body()) > 0


NO_CRYPTO_SCRIPT = """
(() => {
  Object.defineProperty(window, "crypto", { value: undefined, configurable: true });
})();
"""


def test_without_crypto_no_client_id_is_made_and_payment_is_refused(live_server_url, browser_page):
    browser_page.add_init_script(NO_CRYPTO_SCRIPT)
    api = PaymentApi(browser_page, live_server_url, order_status="pending")
    _open_home(browser_page, live_server_url)

    ids = browser_page.evaluate(
        """() => ({
          page: clientId(),
          product: window.LotteryProduct.clientId(),
          stored: localStorage.getItem('lotteryLuck.clientId.v1'),
        })"""
    )
    assert ids == {"page": "", "product": "", "stored": None}

    _fill_required_form(browser_page)
    browser_page.locator("#submitButton").click()
    browser_page.wait_for_function("() => document.querySelector('#paymentDialog').open")
    browser_page.locator("#confirmPaymentButton").click()
    browser_page.wait_for_function(
        "() => document.querySelector('#paymentDialogHint').textContent.includes('浏览器')"
    )

    assert api.created_orders == 0
    assert "无法下单" in browser_page.locator("#paymentDialogHint").inner_text()
