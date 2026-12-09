from datetime import date

from lottery_luck.closures import is_closed, next_open_day, open_days_between


def test_spring_2026_closure_skips_ten_days_and_reopens_on_february_24():
    assert is_closed(date(2026, 2, 14))
    assert is_closed(date(2026, 2, 23))
    assert not is_closed(date(2026, 2, 13))
    assert not is_closed(date(2026, 2, 24))
    assert next_open_day(date(2026, 2, 13)) == date(2026, 2, 24)
    assert open_days_between(date(2026, 2, 13), date(2026, 2, 24)) == 1
    assert open_days_between(date(2026, 2, 13), date(2026, 2, 25)) == 2
