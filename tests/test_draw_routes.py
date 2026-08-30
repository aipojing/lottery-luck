import sqlite3

import pytest
from fastapi.testclient import TestClient

from lottery_luck.api import app, get_repository
from lottery_luck.repository import LotteryRepository


client = TestClient(app)

DRAW_INSERT_COLUMNS = (
    "game_key, game_name, issue, draw_date, week, red_numbers, blue_number, "
    "sales, pool_money, content, details_url, video_url, prizegrades_json"
)

SSQ_DRAWS = [
    (
        "2026065",
        "2026-06-09",
        "二",
        "01,02,03,04,05,06",
        "07",
        "386314046",
        "706837950",
        "内蒙古1注，上海1注，共2注。",
    ),
    (
        "2026066",
        "2026-06-11",
        "四",
        "02,03,04,05,06,07",
        "08",
        "392786646",
        "671837950",
        "浙江2注，共2注。",
    ),
    (
        "2026067",
        "2026-06-14",
        "日",
        "04,19,27,29,30,32",
        "13",
        "414869642",
        "658469423",
        "辽宁1注，四川1注，贵州1注，共3注。",
    ),
]

SSQ_PRIZE_ROWS = [
    ("1", "1", "3", "10000000"),
    ("2", "2", "89", "747481"),
    ("3", "3", "973", "3000"),
    ("4", "4", "56937", "200"),
    ("5", "5", "1193755", "10"),
    ("6", "6", "9646709", "5"),
    ("7", "7", "", ""),
]

DLT_PRIZEGRADES_JSON = (
    '[{"prizeLevel": "一等奖", "stakeCount": "2", "stakeAmountFormat": "10000000"},'
    ' {"prizeLevel": "一等奖(追加)", "stakeCount": "0", "stakeAmountFormat": "-1"},'
    ' {"prizeLevel": "三等奖", "stakeCount": "1,205", "stakeAmountFormat": "6666"},'
    ' {"prizeLevel": "三等奖派奖", "stakeCount": "846", "stakeAmountFormat": "3333"}]'
)


def _seed_database(db_path):
    connection = sqlite3.connect(db_path)
    connection.execute(
        """
        CREATE TABLE draws (
            game_key TEXT, game_name TEXT, issue TEXT, draw_date TEXT, week TEXT,
            red_numbers TEXT, blue_number TEXT, sales TEXT, pool_money TEXT,
            content TEXT, details_url TEXT, video_url TEXT, prizegrades_json TEXT,
            PRIMARY KEY (game_key, issue)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE prizegrades (
            game_key TEXT, game_name TEXT, issue TEXT, draw_date TEXT,
            grade_index TEXT, grade_type TEXT, type_num TEXT, type_money TEXT,
            PRIMARY KEY (game_key, issue, grade_index)
        )
        """
    )
    for issue, draw_date, week, red, blue, sales, pool, content in SSQ_DRAWS:
        connection.execute(
            f"""
            INSERT INTO draws ({DRAW_INSERT_COLUMNS})
            VALUES ('ssq', '双色球', ?, ?, ?, ?, ?, ?, ?, ?,
                    'https://example.invalid/notice',
                    'https://example.invalid/video', '[]')
            """,
            (issue, draw_date, week, red, blue, sales, pool, content),
        )
    for grade_index, grade_type, type_num, type_money in SSQ_PRIZE_ROWS:
        connection.execute(
            """
            INSERT INTO prizegrades (
                game_key, game_name, issue, draw_date,
                grade_index, grade_type, type_num, type_money
            )
            VALUES ('ssq', '双色球', '2026067', '2026-06-14', ?, ?, ?, ?)
            """,
            (grade_index, grade_type, type_num, type_money),
        )
    connection.execute(
        f"""
        INSERT INTO draws ({DRAW_INSERT_COLUMNS})
        VALUES ('dlt', '大乐透', '26066', '2026-06-15', '', '10,13,19,21,30', '04,05',
                '352,461,614', '817,519,004.86', '2026-06-15 21:00:00 / 20',
                '', '', ?)
        """,
        (DLT_PRIZEGRADES_JSON,),
    )
    connection.execute(
        f"""
        INSERT INTO draws ({DRAW_INSERT_COLUMNS})
        VALUES ('3d', '福彩3D', '2026155', '2026-06-14', '日', '4,0,9', '',
                '106919648', '', '', 'https://example.invalid/3d', '', '[]')
        """
    )
    for grade_index in ("1", "2", "3", "4", "5", "6", "7"):
        connection.execute(
            """
            INSERT INTO prizegrades (
                game_key, game_name, issue, draw_date,
                grade_index, grade_type, type_num, type_money
            )
            VALUES ('3d', '福彩3D', '2026155', '2026-06-14', ?, ?, '', '')
            """,
            (grade_index, grade_index),
        )
    connection.commit()
    connection.close()


@pytest.fixture()
def draw_client(tmp_path):
    db_path = tmp_path / "draws.sqlite"
    _seed_database(db_path)
    app.dependency_overrides[get_repository] = lambda: LotteryRepository(db_path)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def test_draw_list_returns_newest_first_with_more_pages(draw_client):
    response = draw_client.get("/api/draws/ssq?limit=2")

    assert response.status_code == 200
    assert response.json() == {
        "game_key": "ssq",
        "items": [
            {
                "issue": "2026067",
                "draw_date": "2026-06-14",
                "week": "日",
                "main_numbers": ["04", "19", "27", "29", "30", "32"],
                "special_numbers": ["13"],
            },
            {
                "issue": "2026066",
                "draw_date": "2026-06-11",
                "week": "四",
                "main_numbers": ["02", "03", "04", "05", "06", "07"],
                "special_numbers": ["08"],
            },
        ],
        "has_more": True,
    }


def test_draw_list_paging_chain_ends_with_has_more_false(draw_client):
    first = draw_client.get("/api/draws/ssq?limit=2").json()
    second = draw_client.get(
        f"/api/draws/ssq?limit=2&before_issue={first['items'][-1]['issue']}"
    ).json()

    assert [item["issue"] for item in second["items"]] == ["2026065"]
    assert second["has_more"] is False


def test_draw_list_defaults_to_twenty_items(draw_client):
    payload = draw_client.get("/api/draws/ssq").json()

    assert len(payload["items"]) == 3
    assert payload["has_more"] is False


def test_digit_game_list_keeps_single_digit_numbers_and_no_special(draw_client):
    payload = draw_client.get("/api/draws/3d").json()

    assert payload["items"][0]["main_numbers"] == ["4", "0", "9"]
    assert payload["items"][0]["special_numbers"] == []


@pytest.mark.parametrize("limit", [0, 51, -1])
def test_draw_list_rejects_out_of_range_limit(draw_client, limit):
    assert draw_client.get(f"/api/draws/ssq?limit={limit}").status_code == 422


def test_draw_list_rejects_unknown_game(draw_client):
    response = draw_client.get("/api/draws/lotto")

    assert response.status_code == 404
    assert "lotto" in response.json()["detail"]


def test_draw_list_supports_every_game_key(draw_client):
    for game_key in ("ssq", "dlt", "3d", "pl3", "pl5", "qlc", "kl8"):
        assert draw_client.get(f"/api/draws/{game_key}?limit=1").status_code == 200


def test_draw_detail_matches_the_contract(draw_client):
    response = draw_client.get("/api/draws/ssq/2026067")

    assert response.status_code == 200
    payload = response.json()
    assert payload["game_key"] == "ssq"
    assert payload["issue"] == "2026067"
    assert payload["draw_date"] == "2026-06-14"
    assert payload["week"] == "日"
    assert payload["main_numbers"] == ["04", "19", "27", "29", "30", "32"]
    assert payload["special_numbers"] == ["13"]
    assert payload["sales"] == "414869642"
    assert payload["pool_money"] == "658469423"
    assert payload["first_prize_distribution"] == "辽宁1注，四川1注，贵州1注，共3注。"
    assert payload["prev_issue"] == "2026066"
    assert payload["next_issue"] is None
    assert payload["details_url"] == "https://example.invalid/notice"
    assert payload["video_url"] == "https://example.invalid/video"
    assert payload["grades"][0] == {
        "grade_key": "1",
        "grade_name": "一等奖",
        "winners": 3,
        "single_amount": "10000000",
    }
    assert payload["grades"][6] == {
        "grade_key": "7",
        "grade_name": "七等奖",
        "winners": None,
        "single_amount": None,
    }


def test_draw_detail_at_the_earliest_issue_has_no_previous(draw_client):
    payload = draw_client.get("/api/draws/ssq/2026065").json()

    assert payload["prev_issue"] is None
    assert payload["next_issue"] == "2026066"


def test_draw_detail_reports_missing_issue_in_chinese(draw_client):
    response = draw_client.get("/api/draws/ssq/2026999")

    assert response.status_code == 404
    assert response.json() == {"detail": "该期开奖数据不存在"}


def test_draw_detail_rejects_unknown_game(draw_client):
    response = draw_client.get("/api/draws/lotto/2026067")

    assert response.status_code == 404
    assert "lotto" in response.json()["detail"]


def test_dlt_detail_hides_bonus_rounds_and_keeps_add_on_rows(draw_client):
    payload = draw_client.get("/api/draws/dlt/26066").json()

    grade_keys = [grade["grade_key"] for grade in payload["grades"]]
    assert grade_keys == ["一等奖", "一等奖(追加)", "三等奖"]
    assert payload["grades"][1]["single_amount"] is None
    assert payload["grades"][2]["winners"] == 1205
    assert payload["details_url"] == ""
    assert payload["video_url"] == ""
    # 体彩 content is the draw timestamp, so the field stays empty.
    assert payload["first_prize_distribution"] is None


def test_three_d_detail_always_shows_the_three_fixed_amounts(draw_client):
    payload = draw_client.get("/api/draws/3d/2026155").json()

    assert payload["grades"] == [
        {"grade_key": "1", "grade_name": "直选", "winners": None, "single_amount": "1040"},
        {"grade_key": "2", "grade_name": "组选3", "winners": None, "single_amount": "346"},
        {"grade_key": "3", "grade_name": "组选6", "winners": None, "single_amount": "173"},
    ]


def test_draw_routes_are_shared_cache_friendly(draw_client):
    for path in ("/api/draws/ssq", "/api/draws/ssq/2026067"):
        assert "s-maxage" in draw_client.get(path).headers["Cache-Control"]
