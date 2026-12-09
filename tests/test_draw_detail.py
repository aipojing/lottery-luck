import json
from decimal import Decimal

import pytest

from lottery_luck.draw_detail import (
    first_prize_distribution,
    grade_display_name,
    normalized_grades,
)


# Real rows of 双色球 2026067, copied from cwl_history.sqlite.
SSQ_PRIZE_ROWS = [
    {"grade_index": "1", "grade_type": "1", "type_num": "3", "type_money": "10000000"},
    {"grade_index": "2", "grade_type": "2", "type_num": "89", "type_money": "747481"},
    {"grade_index": "3", "grade_type": "3", "type_num": "973", "type_money": "3000"},
    {"grade_index": "4", "grade_type": "4", "type_num": "56937", "type_money": "200"},
    {"grade_index": "5", "grade_type": "5", "type_num": "1193755", "type_money": "10"},
    {"grade_index": "6", "grade_type": "6", "type_num": "9646709", "type_money": "5"},
    {"grade_index": "7", "grade_type": "7", "type_num": "", "type_money": ""},
]

# Real rows of 大乐透 26066, trimmed to the interesting cases.
DLT_PRIZEGRADES_JSON = json.dumps(
    [
        {
            "prizeLevel": "一等奖",
            "stakeCount": "2",
            "stakeAmount": "10,000,000",
            "stakeAmountFormat": "10000000",
        },
        {
            "prizeLevel": "一等奖(追加)",
            "stakeCount": "0",
            "stakeAmount": "---",
            "stakeAmountFormat": "-1",
        },
        {
            "prizeLevel": "三等奖",
            "stakeCount": "1,205",
            "stakeAmount": "6,666",
            "stakeAmountFormat": "6666",
        },
        {
            "prizeLevel": "三等奖派奖",
            "stakeCount": "846",
            "stakeAmount": "3,333",
            "stakeAmountFormat": "3333",
        },
    ],
    ensure_ascii=False,
)

# Real rows of 福彩3D 2026155: the provider stopped filling these in.
THREE_D_PRIZE_ROWS = [
    {"grade_index": str(index), "grade_type": str(index), "type_num": "", "type_money": ""}
    for index in range(1, 8)
]

KL8_PRIZE_ROWS = [
    {"grade_index": "1", "grade_type": "x10z10", "type_num": "1", "type_money": "5000000"},
    {"grade_index": "25", "grade_type": "x7z0", "type_num": "319890", "type_money": "2"},
    {"grade_index": "39", "grade_type": "x1z1", "type_num": "55317", "type_money": "4.5"},
]


def _by_key(grades):
    return {grade["grade_key"]: grade for grade in grades}


def test_ssq_grades_read_winners_and_amounts_from_the_issue():
    grades = normalized_grades("ssq", SSQ_PRIZE_ROWS, None)

    by_key = _by_key(grades)
    assert by_key["1"] == {
        "grade_key": "1",
        "grade_name": "一等奖",
        "winners": 3,
        "single_amount": Decimal("10000000"),
    }
    assert by_key["3"]["single_amount"] == Decimal("3000")
    assert by_key["3"]["grade_name"] == "三等奖"
    assert by_key["3"]["winners"] == 973


def test_ssq_blank_grade_row_reports_missing_winners_and_amount():
    by_key = _by_key(normalized_grades("ssq", SSQ_PRIZE_ROWS, None))

    assert by_key["7"]["winners"] is None
    assert by_key["7"]["single_amount"] is None
    assert by_key["7"]["grade_name"] == "七等奖"


def test_ssq_grades_keep_the_repository_order():
    grades = normalized_grades("ssq", SSQ_PRIZE_ROWS, None)

    assert [grade["grade_key"] for grade in grades] == ["1", "2", "3", "4", "5", "6", "7"]


def test_qlc_grades_use_the_chinese_grade_names():
    rows = [{"grade_index": "4", "grade_type": "4", "type_num": "317", "type_money": "200"}]

    assert normalized_grades("qlc", rows, None) == [
        {
            "grade_key": "4",
            "grade_name": "四等奖",
            "winners": 317,
            "single_amount": Decimal("200"),
        }
    ]


def test_dlt_grades_drop_bonus_rounds_and_keep_add_on_rows():
    grades = normalized_grades("dlt", [], DLT_PRIZEGRADES_JSON)

    assert [grade["grade_key"] for grade in grades] == ["一等奖", "一等奖(追加)", "三等奖"]
    assert all("派奖" not in grade["grade_name"] for grade in grades)


def test_dlt_missing_amount_marker_becomes_none():
    by_key = _by_key(normalized_grades("dlt", [], DLT_PRIZEGRADES_JSON))

    assert by_key["一等奖(追加)"]["single_amount"] is None
    assert by_key["一等奖(追加)"]["winners"] == 0
    assert by_key["一等奖"]["single_amount"] == Decimal("10000000")


def test_dlt_winner_counts_drop_thousands_separators():
    by_key = _by_key(normalized_grades("dlt", [], DLT_PRIZEGRADES_JSON))

    assert by_key["三等奖"]["winners"] == 1205
    assert by_key["三等奖"]["single_amount"] == Decimal("6666")


def test_dlt_broken_prizegrades_json_yields_no_grades():
    assert normalized_grades("dlt", [], "not json at all") == []
    assert normalized_grades("dlt", [], None) == []


def test_three_d_amounts_always_come_from_the_fixed_table():
    grades = normalized_grades("3d", THREE_D_PRIZE_ROWS, None)

    assert grades == [
        {"grade_key": "1", "grade_name": "直选", "winners": None, "single_amount": Decimal("1040")},
        {"grade_key": "2", "grade_name": "组选3", "winners": None, "single_amount": Decimal("346")},
        {"grade_key": "3", "grade_name": "组选6", "winners": None, "single_amount": Decimal("173")},
    ]


def test_three_d_ignores_the_stored_total_prize_money():
    rows = [
        {"grade_index": "1", "grade_type": "1", "type_num": "13837", "type_money": "13823200"},
        {"grade_index": "2", "grade_type": "2", "type_num": "0", "type_money": "0"},
        {"grade_index": "3", "grade_type": "3", "type_num": "35043", "type_money": "5611110"},
    ]

    grades = normalized_grades("3d", rows, None)

    assert [grade["single_amount"] for grade in grades] == [
        Decimal("1040"),
        Decimal("346"),
        Decimal("173"),
    ]
    assert [grade["winners"] for grade in grades] == [13837, 0, 35043]


def test_kl8_grade_keys_and_names_follow_the_play_type_encoding():
    by_key = _by_key(normalized_grades("kl8", KL8_PRIZE_ROWS, None))

    assert by_key["x7z0"] == {
        "grade_key": "x7z0",
        "grade_name": "选7中0",
        "winners": 319890,
        "single_amount": Decimal("2"),
    }
    assert by_key["x10z10"]["grade_name"] == "选10中10"


def test_kl8_keeps_fractional_amounts_exact():
    by_key = _by_key(normalized_grades("kl8", KL8_PRIZE_ROWS, None))

    assert by_key["x1z1"]["single_amount"] == Decimal("4.5")
    assert isinstance(by_key["x1z1"]["single_amount"], Decimal)


def test_normalized_grades_rejects_unknown_games():
    with pytest.raises(ValueError):
        normalized_grades("lotto", [], None)


@pytest.mark.parametrize(
    ("game_key", "grade_key", "expected"),
    [
        ("ssq", "1", "一等奖"),
        ("ssq", "6", "六等奖"),
        ("qlc", "7", "七等奖"),
        ("3d", "2", "组选3"),
        ("kl8", "x9z4", "选9中4"),
        ("dlt", "二等奖(追加)", "二等奖(追加)"),
        ("pl3", "组选6", "组选6"),
        ("pl5", "一等奖", "一等奖"),
    ],
)
def test_grade_display_name_covers_every_game(game_key, grade_key, expected):
    assert grade_display_name(game_key, grade_key) == expected


def test_grade_display_name_falls_back_to_the_raw_key():
    assert grade_display_name("ssq", "99") == "99"
    assert grade_display_name("kl8", "weird") == "weird"


def test_normalized_grades_does_not_mutate_the_input_rows():
    rows = [dict(row) for row in SSQ_PRIZE_ROWS]
    snapshot = [dict(row) for row in rows]

    normalized_grades("ssq", rows, None)

    assert rows == snapshot


def test_welfare_grades_fall_back_to_prizegrades_json_when_the_table_is_empty():
    ssq_json = json.dumps(
        [
            {"type": 1, "typenum": "3", "typemoney": "10000000"},
            {"type": 2, "typenum": "89", "typemoney": "747481"},
        ]
    )
    kl8_json = json.dumps(
        [
            {"type": "x10z10", "typenum": "1", "typemoney": "5000000"},
            {"type": "x1z1", "typenum": "55317", "typemoney": "4.5"},
        ]
    )

    ssq = _by_key(normalized_grades("ssq", [], ssq_json))
    kl8 = _by_key(normalized_grades("kl8", [], kl8_json))

    assert ssq["1"]["grade_name"] == "一等奖"
    assert ssq["1"]["winners"] == 3
    assert ssq["1"]["single_amount"] == Decimal("10000000")
    assert ssq["2"]["single_amount"] == Decimal("747481")
    assert kl8["x10z10"]["grade_name"] == "选10中10"
    assert kl8["x10z10"]["winners"] == 1
    assert kl8["x10z10"]["single_amount"] == Decimal("5000000")
    assert kl8["x1z1"]["single_amount"] == Decimal("4.5")


def test_welfare_table_rows_win_over_a_different_prizegrades_json():
    conflicting = json.dumps([{"type": 1, "typenum": "99", "typemoney": "1"}])

    by_key = _by_key(normalized_grades("ssq", SSQ_PRIZE_ROWS, conflicting))

    assert by_key["1"]["winners"] == 3
    assert by_key["1"]["single_amount"] == Decimal("10000000")


def test_welfare_broken_prizegrades_json_yields_no_grades():
    assert normalized_grades("ssq", [], "not json at all") == []
    assert normalized_grades("qlc", [], None) == []


def test_welfare_lottery_content_is_the_first_prize_distribution():
    content = "辽宁1注，四川1注，贵州1注，共3注。"

    for game_key in ("ssq", "qlc", "kl8", "3d"):
        assert first_prize_distribution(game_key, content) == content


def test_sports_lottery_content_is_never_a_first_prize_distribution():
    # 体彩 draws.content holds the draw timestamp, not where the top prize fell.
    for game_key in ("dlt", "pl3", "pl5"):
        assert first_prize_distribution(game_key, "2026-06-15 21:00:00 / 20") is None


def test_blank_first_prize_distribution_becomes_none():
    assert first_prize_distribution("ssq", "") is None
    assert first_prize_distribution("ssq", "   ") is None
    assert first_prize_distribution("ssq", None) is None
