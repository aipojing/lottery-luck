import sqlite3

import pytest
from fastapi.testclient import TestClient

from lottery_luck.api import app, get_repository
from lottery_luck.repository import LotteryRepository


client = TestClient(app)

SSQ_PRIZE_ROWS = [
    ("1", "3", "10000000"),
    ("2", "89", ""),
    ("4", "56937", "200"),
]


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
    for issue, draw_date, red in [
        ("2026066", "2026-06-11", "02,03,04,05,06,07"),
        ("2026067", "2026-06-14", "04,19,27,29,30,32"),
    ]:
        connection.execute(
            """
            INSERT INTO draws (game_key, game_name, issue, draw_date, week,
                               red_numbers, blue_number, sales, pool_money,
                               content, details_url, video_url, prizegrades_json)
            VALUES ('ssq', '双色球', ?, ?, '日', ?, '13', '', '', '', '', '', '[]')
            """,
            (issue, draw_date, red),
        )
    for grade_index, type_num, type_money in SSQ_PRIZE_ROWS:
        connection.execute(
            """
            INSERT INTO prizegrades (game_key, game_name, issue, draw_date,
                                     grade_index, grade_type, type_num, type_money)
            VALUES ('ssq', '双色球', '2026067', '2026-06-14', ?, ?, ?, ?)
            """,
            (grade_index, grade_index, type_num, type_money),
        )
    connection.execute(
        """
        INSERT INTO draws (game_key, game_name, issue, draw_date, week,
                           red_numbers, blue_number, sales, pool_money,
                           content, details_url, video_url, prizegrades_json)
        VALUES ('dlt', '大乐透', '26066', '2026-06-15', '', '01,02,03,04,05', '06,07',
                '', '', '', '', '',
                '[{"prizeLevel": "一等奖", "stakeCount": "2", "stakeAmountFormat": "10000000"},
                  {"prizeLevel": "一等奖(追加)", "stakeCount": "1", "stakeAmountFormat": "8000000"}]')
        """
    )
    connection.execute(
        """
        INSERT INTO draws (game_key, game_name, issue, draw_date, week,
                           red_numbers, blue_number, sales, pool_money,
                           content, details_url, video_url, prizegrades_json)
        VALUES ('kl8', '快乐8', '2026155', '2026-06-14', '日', ?, '', '', '', '', '', '', '[]')
        """,
        (",".join(f"{i:02d}" for i in range(1, 21)),),
    )
    for grade_index, grade_type, type_num, type_money in [
        ("21", "x7z7", "249", "8500"),
        ("25", "x7z0", "319890", "2"),
    ]:
        connection.execute(
            """
            INSERT INTO prizegrades (game_key, game_name, issue, draw_date,
                                     grade_index, grade_type, type_num, type_money)
            VALUES ('kl8', '快乐8', '2026155', '2026-06-14', ?, ?, ?, ?)
            """,
            (grade_index, grade_type, type_num, type_money),
        )
    # 福彩3D 2026154 真实开奖 377（组三形态）。
    connection.execute(
        """
        INSERT INTO draws (game_key, game_name, issue, draw_date, week,
                           red_numbers, blue_number, sales, pool_money,
                           content, details_url, video_url, prizegrades_json)
        VALUES ('3d', '福彩3D', '2026154', '2026-06-13', '六', '3,7,7', '',
                '', '', '', '', '', '[]')
        """
    )
    connection.commit()
    connection.close()


@pytest.fixture()
def prize_client(tmp_path):
    db_path = tmp_path / "prize-check-routes.sqlite"
    _seed_database(db_path)
    app.dependency_overrides[get_repository] = lambda: LotteryRepository(db_path)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def _entry(main, special=(), **extra):
    return {"main": list(main), "special": list(special), **extra}


def test_prize_check_matches_the_contract(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={
            "issue": "2026067",
            "entries": [_entry(["04", "19", "27", "29", "30", "33"], ["13"])],
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "game_key": "ssq",
        "issue": "2026067",
        "draw": {
            "main_numbers": ["04", "19", "27", "29", "30", "32"],
            "special_numbers": ["13"],
            "draw_date": "2026-06-14",
        },
        "results": [
            {
                "index": 0,
                "grade_key": "3",
                "grade_name": "三等奖",
                "hit_main": ["04", "19", "27", "29", "30"],
                "hit_special": ["13"],
                "amount": "3000",
                "amount_pending": False,
                "cost": "2",
                "play_type": None,
            }
        ],
        "totals": {
            "cost": "2",
            "amount": "3000",
            "net": "2998",
            "winning_count": 1,
            "pending_count": 0,
        },
        "invalid_lines": [],
    }


def test_prize_check_reports_a_losing_entry_with_nulls(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "entries": [_entry(["01", "02", "03", "05", "06", "07"], ["01"])]},
    )

    result = response.json()["results"][0]
    assert result["grade_key"] is None
    assert result["grade_name"] is None
    assert result["amount"] is None
    assert result["hit_main"] == []
    assert result["cost"] == "2"


def test_prize_check_without_an_issue_uses_the_latest_draw(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"entries": [_entry(["04", "19", "27", "29", "30", "32"], ["13"])]},
    )

    body = response.json()
    assert body["issue"] == "2026067"
    assert body["results"][0]["amount"] == "10000000"


def test_prize_check_accepts_a_null_issue(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": None, "entries": [_entry(["04", "19", "27", "29", "30", "32"], ["13"])]},
    )

    assert response.status_code == 200
    assert response.json()["issue"] == "2026067"


def test_prize_check_marks_a_floating_grade_as_pending(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "entries": [_entry(["04", "19", "27", "29", "30", "32"], ["01"])]},
    )

    body = response.json()
    assert body["results"][0]["amount_pending"] is True
    assert body["results"][0]["amount"] is None
    assert body["totals"]["pending_count"] == 1
    assert body["totals"]["amount"] == "0"


def test_prize_check_sums_the_dlt_add_on_rows(prize_client):
    response = prize_client.post(
        "/api/prize-check/dlt",
        json={
            "entries": [_entry(["01", "02", "03", "04", "05"], ["06", "07"], add_on=True)],
        },
    )

    body = response.json()
    assert body["results"][0]["amount"] == "18000000"
    assert body["results"][0]["cost"] == "3"
    assert body["totals"]["net"] == "17999997"


def test_prize_check_accepts_integer_numbers(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "entries": [{"main": [4, 19, 27, 29, 30, 32], "special": [13]}]},
    )

    assert response.status_code == 200
    assert response.json()["results"][0]["grade_key"] == "1"


def test_prize_check_rejects_an_unknown_issue(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026999", "entries": [_entry(["04", "19", "27", "29", "30", "32"], ["13"])]},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "该期开奖数据不存在"}


def test_prize_check_rejects_an_unknown_game(prize_client):
    response = prize_client.post(
        "/api/prize-check/lotto",
        json={"entries": [_entry(["04", "19", "27", "29", "30", "32"], ["13"])]},
    )

    assert response.status_code == 404
    assert "lotto" in response.json()["detail"]


def test_prize_check_rejects_an_empty_basket(prize_client):
    response = prize_client.post("/api/prize-check/ssq", json={"entries": []})

    assert response.status_code == 422


def test_prize_check_rejects_more_than_five_hundred_entries(prize_client):
    entry = _entry(["04", "19", "27", "29", "30", "32"], ["13"])
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"entries": [entry] * 501},
    )

    assert response.status_code == 422


def test_prize_check_names_the_offending_line_for_malformed_numbers(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={
            "issue": "2026067",
            "entries": [
                _entry(["04", "19", "27", "29", "30", "32"], ["13"]),
                _entry(["04", "19", "27", "29", "30"], ["13"]),
            ],
        },
    )

    assert response.status_code == 422
    assert "第2注" in response.json()["detail"]


def test_prize_check_accepts_five_hundred_entries(prize_client):
    entry = _entry(["04", "19", "27", "29", "30", "32"], ["13"])
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "entries": [entry] * 500},
    )

    assert response.status_code == 200
    assert response.json()["totals"]["winning_count"] == 500


# ===================== 粘贴文本（复用号码整理的解析器）=====================


def test_pasted_text_is_parsed_in_order_and_reports_unreadable_lines(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={
            "issue": "2026067",
            "text": "01 02 03 05 06 07 | 01\n04 19 27 29 30 32 | 13\nxx 乱码\n",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert [result["grade_key"] for result in body["results"]] == [None, "1"]
    assert body["invalid_lines"] == [{"line": 3, "text": "xx 乱码"}]
    assert body["totals"]["cost"] == "4"


def test_pasted_duplicate_tickets_are_both_checked(prize_client):
    line = "04 19 27 29 30 32 | 13"
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "text": f"{line}\n{line}"},
    )

    body = response.json()
    assert len(body["results"]) == 2
    assert body["totals"]["cost"] == "4"
    assert body["totals"]["amount"] == "20000000"


def test_blank_pasted_text_is_rejected(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "text": "   \n\n"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "没有可核对的号码"


def test_pasted_kl8_line_keeps_its_own_pick_count(prize_client):
    response = prize_client.post(
        "/api/prize-check/kl8",
        json={"issue": "2026155", "text": "71 72 73 74 75 76 77"},
    )

    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["grade_key"] == "x7z0"
    assert result["grade_name"] == "选7中0"
    assert result["amount"] == "2"


def test_pasted_text_over_the_entry_cap_is_rejected(prize_client):
    line = "04 19 27 29 30 32 | 13"
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "text": "\n".join([line] * 501)},
    )

    assert response.status_code == 422


def test_entries_path_still_reports_no_invalid_lines(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "entries": [_entry(["04", "19", "27", "29", "30", "32"], ["13"])]},
    )

    assert response.json()["invalid_lines"] == []


def test_pasted_text_wins_over_entries_when_both_are_sent(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={
            "issue": "2026067",
            "text": "04 19 27 29 30 32 | 13",
            "entries": [_entry(["01", "02", "03", "05", "06", "07"], ["01"])],
        },
    )

    body = response.json()
    assert len(body["results"]) == 1
    assert body["results"][0]["grade_key"] == "1"


def test_pasted_text_is_rejected_for_games_without_a_text_parser(prize_client):
    response = prize_client.post(
        "/api/prize-check/qlc",
        json={"issue": "2026066", "text": "10 11 12 13 14 15 17"},
    )

    assert response.status_code == 422


def test_pasted_dlt_tickets_can_all_be_marked_as_add_on(prize_client):
    response = prize_client.post(
        "/api/prize-check/dlt",
        json={"text": "01 02 03 04 05 | 06 07", "add_on": True},
    )

    body = response.json()
    assert body["results"][0]["cost"] == "3"
    assert body["results"][0]["amount"] == "18000000"


def test_pasted_dlt_tickets_are_plain_by_default(prize_client):
    response = prize_client.post("/api/prize-check/dlt", json={"text": "01 02 03 04 05 | 06 07"})

    body = response.json()
    assert body["results"][0]["cost"] == "2"
    assert body["results"][0]["amount"] == "10000000"


def test_expanded_group3_pair_wins_exactly_one_of_its_two_tickets(prize_client):
    """组选包号存的两位数字展开成 AAB / ABB 后，开奖组三只中其中一注。"""
    response = prize_client.post(
        "/api/prize-check/3d",
        json={
            "issue": "2026154",
            "entries": [
                {"main": [3, 3, 7], "special": [], "play_type": "group3"},
                {"main": [3, 7, 7], "special": [], "play_type": "group3"},
            ],
        },
    )

    body = response.json()
    assert [result["grade_name"] for result in body["results"]] == [None, "组选3"]
    assert body["totals"] == {
        "cost": "4",
        "amount": "346",
        "net": "342",
        "winning_count": 1,
        "pending_count": 0,
    }


# ===================== P0-3.1：结果回带玩法 =============================


def test_pasted_digit_lines_report_the_play_the_server_parsed(prize_client):
    response = prize_client.post(
        "/api/prize-check/3d",
        json={"issue": "2026154", "text": "377\n123"},
    )

    assert [result["play_type"] for result in response.json()["results"]] == [
        "direct",
        "direct",
    ]


def test_pasted_kl8_line_reports_its_own_pick_count_as_the_play(prize_client):
    response = prize_client.post(
        "/api/prize-check/kl8",
        json={"issue": "2026155", "text": "01 02 03 04 05 06 08"},
    )

    assert response.json()["results"][0]["play_type"] == "x7"


def test_basket_entries_report_their_own_play_unchanged(prize_client):
    response = prize_client.post(
        "/api/prize-check/3d",
        json={
            "issue": "2026154",
            "entries": [
                {"main": [3, 3, 7], "special": [], "play_type": "group3"},
                {"main": [3, 7, 7], "special": [], "play_type": "group6"},
                {"main": [3, 7, 7], "special": [], "play_type": "straight"},
            ],
        },
    )

    assert [result["play_type"] for result in response.json()["results"]] == [
        "group3",
        "group6",
        "direct",
    ]


def test_lottery_games_have_no_play_type(prize_client):
    response = prize_client.post(
        "/api/prize-check/ssq",
        json={"issue": "2026067", "text": "04 19 27 29 30 32 | 13"},
    )

    assert response.json()["results"][0]["play_type"] is None
