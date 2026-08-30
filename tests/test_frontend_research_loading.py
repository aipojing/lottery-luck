"""Research centre boot sequence: the data view must not serialise its fetches."""

import socket
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from lottery_luck.api import app


ANALYSIS_PATH = "/api/analysis/"
CALENDAR_PATH = "/api/calendar"


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def live_server_url():
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("uvicorn test server did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture()
def browser_page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        yield page
        browser.close()


class RequestTimeline:
    """Records when each API call starts and finishes, in wall-clock order."""

    def __init__(self):
        self.started: list[tuple[str, float]] = []
        self.finished: list[tuple[str, float]] = []

    def attach(self, page) -> None:
        page.on("request", lambda request: self._note(self.started, request.url))
        page.on("requestfinished", lambda request: self._note(self.finished, request.url))
        page.on("requestfailed", lambda request: self._note(self.finished, request.url))

    def first_start(self, needle: str) -> float:
        return self._first(self.started, needle)

    def first_finish(self, needle: str) -> float:
        return self._first(self.finished, needle)

    def _note(self, bucket: list[tuple[str, float]], url: str) -> None:
        bucket.append((url, time.monotonic()))

    @staticmethod
    def _first(bucket: list[tuple[str, float]], needle: str) -> float:
        for url, moment in bucket:
            if needle in url:
                return moment
        raise AssertionError(f"no request matching {needle!r} in {[u for u, _ in bucket]}")


def test_data_view_requests_analysis_and_calendar_concurrently(
    live_server_url, browser_page
):
    timeline = RequestTimeline()
    timeline.attach(browser_page)

    browser_page.goto(f"{live_server_url}/analysis.html?game=ssq&view=data")
    browser_page.wait_for_selector(".calendar-list", timeout=15000)

    assert timeline.first_start(CALENDAR_PATH) < timeline.first_finish(ANALYSIS_PATH), (
        "calendar must be requested while the analysis request is still in flight"
    )


def test_data_view_still_renders_both_panels(live_server_url, browser_page):
    browser_page.goto(f"{live_server_url}/analysis.html?game=ssq&view=data")
    browser_page.wait_for_selector(".calendar-list", timeout=15000)

    summary = browser_page.inner_text("#analysisSummary")
    assert "加载中" not in summary
    assert "暂不可用" not in summary
    assert browser_page.locator(".calendar-list li").count() > 0
