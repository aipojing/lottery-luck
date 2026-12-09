import json
from decimal import Decimal

import pytest

import sqlite3

from lottery_luck.prize_check import (
    FIXED_AMOUNTS,
    DrawNotFoundError,
    check_entries,
    grade_for,
    settle_entry,
)


@pytest.fixture()
def prize_check_conn(tmp_path):
    """One ssq issue with the prize rows 2026067 actually published."""
    connection = sqlite3.connect(tmp_path / "prize-check.sqlite")
    connection.row_factory = sqlite3.Row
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
    connection.execute(
        """
        INSERT INTO draws (game_key, game_name, issue, draw_date, week,
                           red_numbers, blue_number, sales, pool_money, content,
                           details_url, video_url, prizegrades_json)
        VALUES ('ssq', '双色球', '2026067', '2026-06-14', '日',
                '04,19,27,29,30,32', '13', '414869642', '658469423', '', '', '', '[]')
        """
    )
    # 二等奖当期金额缺失（浮动奖）、三等奖整行缺失（回退固定表）。
    for grade_index, type_num, type_money in [
        ("1", "3", "10000000"),
        ("2", "89", ""),
        ("4", "56937", "200"),
    ]:
        connection.execute(
            """
            INSERT INTO prizegrades (game_key, game_name, issue, draw_date,
                                     grade_index, grade_type, type_num, type_money)
            VALUES ('ssq', '双色球', '2026067', '2026-06-14', ?, ?, ?, ?)
            """,
            (grade_index, grade_index, type_num, type_money),
        )
    connection.commit()
    yield connection
    connection.close()


SSQ_DRAW = {"main_numbers": ["04", "19", "27", "29", "30", "32"], "special_numbers": ["13"]}
D3_DRAW = {"main_numbers": ["1", "4", "2"], "special_numbers": []}
DLT_DRAW = {"main_numbers": ["01", "02", "03", "04", "05"], "special_numbers": ["06", "07"]}
QLC_DRAW = {
    "main_numbers": ["10", "11", "12", "13", "14", "15", "17"],
    "special_numbers": ["06"],
}
PL5_DRAW = {"main_numbers": ["8", "3", "0", "3", "4"], "special_numbers": []}
KL8_DRAW = {"main_numbers": [f"{i:02d}" for i in range(1, 21)], "special_numbers": []}


def _entry(main, special=(), play_type=None):
    return {"main": list(main), "special": list(special), "play_type": play_type}


# --- 双色球 ---------------------------------------------------------------


def test_ssq_first_prize():
    r = grade_for("ssq", _entry(["04", "19", "27", "29", "30", "32"], ["13"]), SSQ_DRAW)
    assert r["grade_key"] == "1" and len(r["hit_main"]) == 6 and r["hit_special"] == ["13"]


def test_ssq_third_prize_5_plus_1():
    r = grade_for("ssq", _entry(["04", "19", "27", "29", "30", "33"], ["13"]), SSQ_DRAW)
    assert r["grade_key"] == "3"


def test_ssq_sixth_prize_blue_only():
    r = grade_for("ssq", _entry(["01", "02", "03", "05", "06", "07"], ["13"]), SSQ_DRAW)
    assert r["grade_key"] == "6"


def test_ssq_miss():
    assert grade_for("ssq", _entry(["01", "02", "03", "05", "06", "07"], ["01"]), SSQ_DRAW) is None


def test_ssq_grade_name_and_hits_come_back_with_the_key():
    r = grade_for("ssq", _entry(["04", "19", "27", "29", "30", "33"], ["13"]), SSQ_DRAW)

    assert r["grade_name"] == "三等奖"
    assert r["hit_main"] == ["04", "19", "27", "29", "30"]
    assert r["hit_special"] == ["13"]


def test_ssq_fourth_prize_has_two_shapes():
    assert grade_for("ssq", _entry(["04", "19", "27", "29", "30", "33"], ["01"]), SSQ_DRAW)["grade_key"] == "4"
    assert grade_for("ssq", _entry(["04", "19", "27", "29", "01", "33"], ["13"]), SSQ_DRAW)["grade_key"] == "4"


def test_ssq_fifth_prize_has_two_shapes():
    assert grade_for("ssq", _entry(["04", "19", "27", "29", "01", "33"], ["01"]), SSQ_DRAW)["grade_key"] == "5"
    assert grade_for("ssq", _entry(["04", "19", "27", "01", "02", "33"], ["13"]), SSQ_DRAW)["grade_key"] == "5"


def test_ssq_second_prize_is_six_reds_without_the_blue():
    r = grade_for("ssq", _entry(["04", "19", "27", "29", "30", "32"], ["01"]), SSQ_DRAW)
    assert r["grade_key"] == "2"


# --- 福彩3D / 排列3 -------------------------------------------------------


def test_3d_direct_hit_and_order_matters():
    assert grade_for("3d", _entry(["1", "4", "2"], play_type="direct"), D3_DRAW)["grade_key"] == "1"
    assert grade_for("3d", _entry(["2", "4", "1"], play_type="direct"), D3_DRAW) is None


def test_3d_group6():
    assert grade_for("3d", _entry(["2", "4", "1"], play_type="group6"), D3_DRAW)["grade_key"] == "3"


def test_3d_group3():
    draw = {"main_numbers": ["1", "1", "2"], "special_numbers": []}
    assert grade_for("3d", _entry(["1", "2", "1"], play_type="group3"), draw)["grade_key"] == "2"
    # 开奖组六时组三票不中
    assert grade_for("3d", _entry(["1", "2", "1"], play_type="group3"), D3_DRAW) is None


def test_3d_group6_misses_when_the_draw_is_a_group3():
    draw = {"main_numbers": ["1", "1", "2"], "special_numbers": []}
    assert grade_for("3d", _entry(["1", "2", "3"], play_type="group6"), draw) is None


def test_3d_triple_draw_only_pays_the_direct_play():
    draw = {"main_numbers": ["7", "7", "7"], "special_numbers": []}
    assert grade_for("3d", _entry(["7", "7", "7"], play_type="direct"), draw)["grade_key"] == "1"
    assert grade_for("3d", _entry(["7", "7", "7"], play_type="group3"), draw) is None


def test_3d_missing_play_type_is_treated_as_the_direct_play():
    assert grade_for("3d", _entry(["1", "4", "2"]), D3_DRAW)["grade_key"] == "1"
    # 号码篮里数字彩直选条目存的是 straight
    assert grade_for("3d", _entry(["1", "4", "2"], play_type="straight"), D3_DRAW)["grade_key"] == "1"


def test_pl3_uses_the_sports_lottery_grade_names():
    draw = {"main_numbers": ["8", "3", "0"], "special_numbers": []}

    assert grade_for("pl3", _entry(["8", "3", "0"], play_type="direct"), draw)["grade_key"] == "直选"
    assert grade_for("pl3", _entry(["0", "3", "8"], play_type="group6"), draw)["grade_key"] == "组选6"


def test_unknown_digit_play_type_is_rejected():
    with pytest.raises(ValueError):
        grade_for("3d", _entry(["1", "4", "2"], play_type="group9"), D3_DRAW)


# --- 快乐8 ----------------------------------------------------------------


def test_kl8_pick3():
    assert grade_for("kl8", _entry(["01", "02", "03"], play_type="x3"), KL8_DRAW)["grade_key"] == "x3z3"
    assert grade_for("kl8", _entry(["01", "02", "79"], play_type="x3"), KL8_DRAW)["grade_key"] == "x3z2"


def test_kl8_always_reports_a_grade_key_even_at_zero_hits():
    r = grade_for("kl8", _entry([f"{i:02d}" for i in range(71, 78)], play_type="x7"), KL8_DRAW)

    assert r["grade_key"] == "x7z0"
    assert r["grade_name"] == "选7中0"
    assert r["hit_main"] == []


# --- 大乐透 ---------------------------------------------------------------


def test_dlt_ninth_prize_0_plus_2():
    r = grade_for("dlt", _entry(["11", "12", "13", "14", "15"], ["06", "07"]), DLT_DRAW)
    assert r["grade_key"] == "九等奖"


def test_dlt_first_prize_is_five_plus_two():
    r = grade_for("dlt", _entry(["01", "02", "03", "04", "05"], ["06", "07"]), DLT_DRAW)

    assert r["grade_key"] == "一等奖"
    assert r["grade_name"] == "一等奖"


def test_dlt_eighth_prize_has_two_shapes():
    assert grade_for("dlt", _entry(["01", "02", "03", "11", "12"], ["06", "11"]), DLT_DRAW)["grade_key"] == "八等奖"
    assert grade_for("dlt", _entry(["01", "02", "11", "12", "13"], ["06", "07"]), DLT_DRAW)["grade_key"] == "八等奖"


def test_dlt_seventh_prize_is_four_plus_zero():
    r = grade_for("dlt", _entry(["01", "02", "03", "04", "11"], ["11", "12"]), DLT_DRAW)
    assert r["grade_key"] == "七等奖"


def test_dlt_miss():
    assert grade_for("dlt", _entry(["11", "12", "13", "14", "15"], ["11", "12"]), DLT_DRAW) is None


# --- 七乐彩 ---------------------------------------------------------------


def test_qlc_second_prize_is_six_basic_plus_the_special():
    r = grade_for("qlc", _entry(["10", "11", "12", "13", "14", "15", "06"]), QLC_DRAW)

    assert r["grade_key"] == "2"
    assert r["grade_name"] == "二等奖"
    assert r["hit_special"] == ["06"]


def test_qlc_first_prize_is_all_seven_basic_numbers():
    r = grade_for("qlc", _entry(["10", "11", "12", "13", "14", "15", "17"]), QLC_DRAW)

    assert r["grade_key"] == "1"
    assert len(r["hit_main"]) == 7


def test_qlc_seventh_prize_is_four_basic_numbers():
    r = grade_for("qlc", _entry(["10", "11", "12", "13", "01", "02", "03"]), QLC_DRAW)
    assert r["grade_key"] == "7"


def test_qlc_miss():
    assert grade_for("qlc", _entry(["01", "02", "03", "04", "05", "07", "08"]), QLC_DRAW) is None


# --- 排列5 ----------------------------------------------------------------


def test_pl5_first_prize_needs_every_position():
    r = grade_for("pl5", _entry(["8", "3", "0", "3", "4"]), PL5_DRAW)

    assert r["grade_key"] == "一等奖"
    assert r["grade_name"] == "一等奖"


def test_pl5_miss_when_one_position_is_wrong():
    assert grade_for("pl5", _entry(["8", "3", "0", "3", "5"]), PL5_DRAW) is None


# --- 入参校验 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("game_key", "entry"),
    [
        ("ssq", _entry(["04", "19", "27", "29", "30"], ["13"])),
        ("ssq", _entry(["04", "19", "27", "29", "30", "34"], ["13"])),
        ("ssq", _entry(["04", "19", "27", "29", "30", "30"], ["13"])),
        ("ssq", _entry(["04", "19", "27", "29", "30", "32"], [])),
        ("ssq", _entry(["04", "19", "27", "29", "30", "32"], ["17"])),
        ("dlt", _entry(["01", "02", "03", "04", "05"], ["06"])),
        ("qlc", _entry(["10", "11", "12", "13", "14", "15"])),
        ("kl8", _entry([])),
        ("kl8", _entry([f"{i:02d}" for i in range(1, 12)])),
        ("3d", _entry(["1", "4"], play_type="direct")),
        ("3d", _entry(["1", "4", "a"], play_type="direct")),
        ("pl5", _entry(["8", "3", "0", "3"])),
    ],
)
def test_malformed_entries_raise_value_error(game_key, entry):
    with pytest.raises(ValueError):
        grade_for(game_key, entry, SSQ_DRAW if game_key == "ssq" else D3_DRAW)


def test_unknown_game_raises_value_error():
    with pytest.raises(ValueError):
        grade_for("lotto", _entry(["01"]), SSQ_DRAW)


def test_numbers_match_regardless_of_zero_padding():
    r = grade_for("ssq", _entry(["4", "19", "27", "29", "30", "32"], ["13"]), SSQ_DRAW)
    assert r["grade_key"] == "1"


def test_grade_for_does_not_mutate_its_inputs():
    entry = _entry(["04", "19", "27", "29", "30", "32"], ["13"])
    snapshot = {"main": list(entry["main"]), "special": list(entry["special"])}

    grade_for("ssq", entry, SSQ_DRAW)

    assert entry["main"] == snapshot["main"]
    assert entry["special"] == snapshot["special"]


# --- 固定奖金表 -----------------------------------------------------------


def test_fixed_amounts_match_the_domain_reference():
    assert FIXED_AMOUNTS["ssq"] == {
        "3": Decimal("3000"),
        "4": Decimal("200"),
        "5": Decimal("10"),
        "6": Decimal("5"),
    }
    assert FIXED_AMOUNTS["qlc"] == {
        "4": Decimal("200"),
        "5": Decimal("50"),
        "6": Decimal("10"),
        "7": Decimal("5"),
    }
    assert FIXED_AMOUNTS["dlt"] == {
        "三等奖": Decimal("10000"),
        "四等奖": Decimal("3000"),
        "五等奖": Decimal("300"),
        "六等奖": Decimal("200"),
        "七等奖": Decimal("100"),
        "八等奖": Decimal("15"),
        "九等奖": Decimal("5"),
    }
    assert FIXED_AMOUNTS["3d"] == {
        "1": Decimal("1040"),
        "2": Decimal("346"),
        "3": Decimal("173"),
    }
    assert FIXED_AMOUNTS["pl3"] == {
        "直选": Decimal("1040"),
        "组选3": Decimal("346"),
        "组选6": Decimal("173"),
    }
    assert FIXED_AMOUNTS["pl5"] == {"一等奖": Decimal("100000")}
    # 快乐8 单注奖金逐期变化，禁止固定表。
    assert FIXED_AMOUNTS["kl8"] == {}


# =========================== Task 2: 金额结算 ==============================

SSQ_ISSUE_GRADES = [
    {"grade_key": "1", "grade_name": "一等奖", "winners": 3, "single_amount": Decimal("10000000")},
    {"grade_key": "2", "grade_name": "二等奖", "winners": 89, "single_amount": None},
    {"grade_key": "4", "grade_name": "四等奖", "winners": 56937, "single_amount": Decimal("200")},
]
DLT_ISSUE_GRADES = [
    {"grade_key": "一等奖", "grade_name": "一等奖", "winners": 2, "single_amount": Decimal("10000000")},
    {"grade_key": "一等奖(追加)", "grade_name": "一等奖(追加)", "winners": 1, "single_amount": Decimal("8000000")},
    {"grade_key": "九等奖", "grade_name": "九等奖", "winners": 9634073, "single_amount": Decimal("5")},
]
KL8_ISSUE_GRADES = [
    {"grade_key": "x3z3", "grade_name": "选3中3", "winners": 63371, "single_amount": Decimal("52")},
]
THREE_D_ISSUE_GRADES = [
    {"grade_key": "1", "grade_name": "直选", "winners": None, "single_amount": Decimal("1040")},
]


def _graded(game_key, entry, draw):
    from lottery_luck.prize_check import grade_for as _grade_for

    return _grade_for(game_key, entry, draw)


def test_settle_uses_the_amount_published_for_this_issue():
    entry = _entry(["04", "19", "27", "29", "30", "32"], ["13"])
    grade = _graded("ssq", entry, SSQ_DRAW)

    settled = settle_entry("ssq", grade, entry, SSQ_ISSUE_GRADES)

    assert settled == {
        "grade_key": "1",
        "grade_name": "一等奖",
        "amount": Decimal("10000000"),
        "amount_pending": False,
        "cost": Decimal("2"),
    }


def test_settle_falls_back_to_the_fixed_table_when_the_issue_has_no_row():
    entry = _entry(["04", "19", "27", "29", "30", "33"], ["13"])
    grade = _graded("ssq", entry, SSQ_DRAW)

    settled = settle_entry("ssq", grade, entry, SSQ_ISSUE_GRADES)

    assert grade["grade_key"] == "3"
    assert settled["amount"] == Decimal("3000")
    assert settled["amount_pending"] is False


def test_settle_marks_a_floating_grade_without_issue_data_as_pending():
    entry = _entry(["04", "19", "27", "29", "30", "32"], ["01"])
    grade = _graded("ssq", entry, SSQ_DRAW)

    settled = settle_entry("ssq", grade, entry, SSQ_ISSUE_GRADES)

    assert grade["grade_key"] == "2"
    assert settled["amount"] is None
    assert settled["amount_pending"] is True


def test_settle_reports_a_losing_entry_with_its_cost_only():
    entry = _entry(["01", "02", "03", "05", "06", "07"], ["01"])

    settled = settle_entry("ssq", None, entry, SSQ_ISSUE_GRADES)

    assert settled == {
        "grade_key": None,
        "grade_name": None,
        "amount": None,
        "amount_pending": False,
        "cost": Decimal("2"),
    }


def test_dlt_add_on_ticket_costs_three_and_sums_both_rows():
    entry = {**_entry(["01", "02", "03", "04", "05"], ["06", "07"]), "add_on": True}
    grade = _graded("dlt", entry, DLT_DRAW)

    settled = settle_entry("dlt", grade, entry, DLT_ISSUE_GRADES)

    assert settled["cost"] == Decimal("3")
    assert settled["amount"] == Decimal("18000000")
    assert settled["amount_pending"] is False


def test_dlt_add_on_pends_when_the_add_on_row_is_missing():
    entry = {**_entry(["01", "02", "03", "04", "05"], ["06", "07"]), "add_on": True}
    grade = _graded("dlt", entry, DLT_DRAW)
    without_add_on = [row for row in DLT_ISSUE_GRADES if "(追加)" not in row["grade_key"]]

    settled = settle_entry("dlt", grade, entry, without_add_on)

    assert settled["amount"] is None
    assert settled["amount_pending"] is True
    assert settled["cost"] == Decimal("3")


def test_dlt_add_on_does_not_change_the_lower_grades():
    entry = {**_entry(["11", "12", "13", "14", "15"], ["06", "07"]), "add_on": True}
    grade = _graded("dlt", entry, DLT_DRAW)

    settled = settle_entry("dlt", grade, entry, DLT_ISSUE_GRADES)

    assert grade["grade_key"] == "九等奖"
    assert settled["amount"] == Decimal("5")
    assert settled["cost"] == Decimal("3")


def test_add_on_is_ignored_outside_the_sports_lottery():
    entry = {**_entry(["04", "19", "27", "29", "30", "32"], ["13"]), "add_on": True}
    grade = _graded("ssq", entry, SSQ_DRAW)

    settled = settle_entry("ssq", grade, entry, SSQ_ISSUE_GRADES)

    assert settled["cost"] == Decimal("2")
    assert settled["amount"] == Decimal("10000000")


def test_kl8_pays_the_amount_published_for_this_issue():
    entry = _entry(["01", "02", "03"])
    grade = _graded("kl8", entry, KL8_DRAW)

    settled = settle_entry("kl8", grade, entry, KL8_ISSUE_GRADES)

    assert settled["grade_key"] == "x3z3"
    assert settled["amount"] == Decimal("52")


def test_kl8_grade_missing_from_the_issue_table_is_not_a_win():
    entry = _entry(["01", "77", "78"])
    grade = _graded("kl8", entry, KL8_DRAW)

    settled = settle_entry("kl8", grade, entry, KL8_ISSUE_GRADES)

    assert grade["grade_key"] == "x3z1"
    assert settled["grade_key"] is None
    assert settled["grade_name"] is None
    assert settled["amount"] is None
    assert settled["amount_pending"] is False


def test_three_d_direct_play_always_settles_at_the_fixed_amount():
    entry = _entry(["1", "4", "2"], play_type="direct")
    grade = _graded("3d", entry, D3_DRAW)

    assert settle_entry("3d", grade, entry, THREE_D_ISSUE_GRADES)["amount"] == Decimal("1040")
    # 当期表整个缺失时也走固定表
    assert settle_entry("3d", grade, entry, [])["amount"] == Decimal("1040")


# --- check_entries 整单 ---------------------------------------------------


def test_check_entries_reports_draw_results_and_hand_checked_totals(prize_check_conn):
    entries = [
        _entry(["04", "19", "27", "29", "30", "32"], ["13"]),   # 一等奖 10000000
        _entry(["01", "02", "03", "05", "06", "07"], ["01"]),   # 未中
        _entry(["04", "19", "27", "29", "30", "33"], ["13"]),   # 三等奖，回退 3000
    ]

    report = check_entries("ssq", "2026067", entries, prize_check_conn)

    assert report["game_key"] == "ssq"
    assert report["issue"] == "2026067"
    assert report["draw"] == {
        "main_numbers": ["04", "19", "27", "29", "30", "32"],
        "special_numbers": ["13"],
        "draw_date": "2026-06-14",
    }
    assert [result["index"] for result in report["results"]] == [0, 1, 2]
    assert report["results"][0]["grade_key"] == "1"
    assert report["results"][1]["grade_key"] is None
    assert report["results"][2]["amount"] == Decimal("3000")
    assert report["totals"] == {
        "cost": Decimal("6"),
        "amount": Decimal("10003000"),
        "net": Decimal("10002994"),
        "winning_count": 2,
        "pending_count": 0,
    }


def test_check_entries_keeps_pending_prizes_out_of_the_total(prize_check_conn):
    entries = [
        _entry(["04", "19", "27", "29", "30", "32"], ["01"]),   # 二等奖，当期无金额
        _entry(["04", "19", "27", "29", "30", "33"], ["13"]),   # 三等奖 3000
    ]

    report = check_entries("ssq", "2026067", entries, prize_check_conn)

    assert report["results"][0]["amount_pending"] is True
    assert report["totals"] == {
        "cost": Decimal("4"),
        "amount": Decimal("3000"),
        "net": Decimal("2996"),
        "winning_count": 2,
        "pending_count": 1,
    }


def test_check_entries_without_an_issue_uses_the_latest_draw(prize_check_conn):
    report = check_entries("ssq", None, [_entry(["01", "02", "03", "05", "06", "07"], ["01"])], prize_check_conn)

    assert report["issue"] == "2026067"


def test_check_entries_reads_welfare_prizegrades_json_when_the_table_is_empty(prize_check_conn):
    _insert_json_only_draw(
        prize_check_conn,
        "ssq",
        "2026991",
        "04,19,27,29,30,32",
        "13",
        [{"type": 1, "typenum": "3", "typemoney": "10000000"}],
    )
    _insert_json_only_draw(
        prize_check_conn,
        "kl8",
        "2026991",
        ",".join(f"{number:02d}" for number in range(1, 21)),
        "",
        [{"type": "x3z3", "typenum": "63371", "typemoney": "52"}],
    )

    ssq = check_entries(
        "ssq",
        "2026991",
        [_entry(["04", "19", "27", "29", "30", "32"], ["13"])],
        prize_check_conn,
    )
    kl8 = check_entries(
        "kl8",
        "2026991",
        [_entry(["01", "02", "03"])],
        prize_check_conn,
    )

    assert ssq["results"][0]["grade_key"] == "1"
    assert ssq["results"][0]["grade_name"] == "一等奖"
    assert ssq["results"][0]["amount"] == Decimal("10000000")
    assert kl8["results"][0]["grade_key"] == "x3z3"
    assert kl8["results"][0]["grade_name"] == "选3中3"
    assert kl8["results"][0]["amount"] == Decimal("52")


def _insert_json_only_draw(connection, game_key, issue, red_numbers, blue_number, grades):
    connection.execute(
        """
        INSERT INTO draws (game_key, game_name, issue, draw_date, week,
                           red_numbers, blue_number, sales, pool_money, content,
                           details_url, video_url, prizegrades_json)
        VALUES (?, ?, ?, '2026-12-09', '三', ?, ?, '', '', '', '', '', ?)
        """,
        (game_key, game_key, issue, red_numbers, blue_number, json.dumps(grades)),
    )


def test_check_entries_rejects_an_unknown_issue(prize_check_conn):
    with pytest.raises(DrawNotFoundError):
        check_entries("ssq", "2026999", [], prize_check_conn)


def test_check_entries_names_the_offending_line_in_the_error(prize_check_conn):
    entries = [
        _entry(["04", "19", "27", "29", "30", "32"], ["13"]),
        _entry(["04", "19", "27", "29", "30"], ["13"]),
    ]

    with pytest.raises(ValueError) as error:
        check_entries("ssq", "2026067", entries, prize_check_conn)

    assert "第2注" in str(error.value)


def test_check_entries_totals_are_zero_for_an_empty_basket(prize_check_conn):
    report = check_entries("ssq", "2026067", [], prize_check_conn)

    assert report["results"] == []
    assert report["totals"] == {
        "cost": Decimal("0"),
        "amount": Decimal("0"),
        "net": Decimal("0"),
        "winning_count": 0,
        "pending_count": 0,
    }
