"""起盘出结果后，结论卡「这组号码怎么看」要在号码区与表单之间，手机上不用滑过整个表单。"""

from __future__ import annotations

from pathlib import Path

import pytest

from test_frontend_behavior import (  # noqa: F401  复用同一个 live server 与浏览器夹具
    _complete_3d_prediction,
    browser_page,
    live_server_url,
)
from test_frontend_result_sections import _rich_payload, _run_prediction

PROJECT_ROOT = Path(__file__).resolve().parents[1]

POSITIONS = """() => {
  const box = (selector) => {
    const node = document.querySelector(selector);
    if (!node || !node.checkVisibility()) return null;
    const rect = node.getBoundingClientRect();
    return { top: rect.top + window.scrollY, bottom: rect.bottom + window.scrollY };
  };
  return {
    board: box('.oracle-board'),
    verdict: box('#resultVerdict'),
    form: box('#predictForm'),
    how: box('#howDetails'),
    reference: box('#referenceDetails'),
  };
}"""


@pytest.mark.parametrize("width", [390, 1440])
def test_verdict_sits_between_numbers_and_form_after_prediction(live_server_url, browser_page, width):
    browser_page.set_viewport_size({"width": width, "height": 900})
    _run_prediction(browser_page, live_server_url, _rich_payload())

    pos = browser_page.evaluate(POSITIONS)

    assert pos["verdict"] is not None
    assert pos["board"]["bottom"] <= pos["verdict"]["top"]
    assert pos["verdict"]["bottom"] <= pos["form"]["top"]
    assert pos["form"]["bottom"] <= pos["how"]["top"] <= pos["reference"]["top"]
    assert "这组号码怎么看" in browser_page.locator("#resultVerdict").inner_text()


def test_idle_page_keeps_numbers_then_form_without_verdict(live_server_url, browser_page):
    browser_page.set_viewport_size({"width": 390, "height": 900})
    browser_page.goto(live_server_url)
    browser_page.wait_for_function("() => !document.querySelector('#submitButton').disabled")

    pos = browser_page.evaluate(POSITIONS)

    assert pos["verdict"] is None
    assert browser_page.locator("#resultLead").is_hidden()
    assert pos["board"]["bottom"] <= pos["form"]["top"]


def test_3d_plan_actions_follow_the_verdict(live_server_url, browser_page):
    browser_page.set_viewport_size({"width": 390, "height": 900})
    _complete_3d_prediction(browser_page, live_server_url)

    tops = browser_page.evaluate(
        """() => ['#resultVerdict', '#predictionActions', '#predictForm']
            .map((s) => document.querySelector(s).getBoundingClientRect().top)"""
    )

    assert tops[0] < tops[1] < tops[2]


def test_verdict_hides_again_when_results_are_cleared(live_server_url, browser_page):
    _run_prediction(browser_page, live_server_url, _rich_payload())
    assert browser_page.locator("#resultVerdict").is_visible()

    browser_page.evaluate("() => { document.querySelector('#predictionResults').hidden = true; }")
    browser_page.wait_for_function("() => document.querySelector('#resultLead').hidden")
    assert browser_page.locator("#resultVerdict").is_hidden()

    browser_page.evaluate(
        """() => {
          const results = document.querySelector('#predictionResults');
          results.classList.add('is-generating');
          results.hidden = false;
        }"""
    )
    browser_page.wait_for_function("() => document.querySelector('#resultLead').hidden")
    assert browser_page.locator("#resultVerdict").is_hidden()


def test_result_lead_markup_sits_between_board_and_form():
    html = (PROJECT_ROOT / "web" / "index.html").read_text(encoding="utf-8")

    board = html.index('<section class="oracle-board')
    lead = html.index('<div class="result-lead" id="resultLead" hidden>')
    verdict = html.index('id="resultVerdict"')
    actions = html.index('id="predictionActions"')
    form = html.index('<form class="control-panel" id="predictForm">')
    results = html.index('id="predictionResults"')
    assert board < lead < verdict < actions < form < results
    assert "./result-lead.js?v=" in html
    assert html.index("./result-lead.js?v=") < html.index("./app.js?v=")
