from decimal import Decimal

import pytest

from lottery_luck.prize_check import FIXED_AMOUNTS, grade_for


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
