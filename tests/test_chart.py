import swisseph as swe

from app.chart import composite, key_dates, natal, progressions, sky, solar_return, synastry, transits
from app.schemas import BirthData, SvgOptions
from datetime import date, datetime, timezone

MOSCOW_1985 = BirthData(
    label="Тест", year=1985, month=6, day=15, hour=12, minute=30,
    lat=55.7558, lon=37.6173, place_label="Москва",
)
SPB_1990 = BirthData(
    label="Тест2", year=1990, month=1, day=25, hour=8, minute=15,
    lat=59.9343, lon=30.3351, place_label="Санкт-Петербург",
)
# Карта, на которой нашли ошибки «ключевых дат». Момент рождения в UTC —
# 07:30 (Москва летом 1974-го: UTC+3).
KAZAN_1974 = BirthData(
    label="Пример", year=1974, month=6, day=15, hour=10, minute=30,
    lat=55.79, lon=49.12, tz="Europe/Moscow", place_label="Казань",
)
KAZAN_1974_JD = swe.julday(1974, 6, 15, 7.5)
ANGLES = {"Ascendant", "Descendant", "Medium_Coeli", "Imum_Coeli"}


def test_natal_known_chart():
    res = natal(MOSCOW_1985, with_svg=True, svg_opts=SvgOptions())
    chart = res["chart"]
    # 15 июня — Солнце в Близнецах; таймзона резолвится сама (tz не передан)
    assert chart["sun"]["sign"] == "Gem"
    assert chart["tz_str"] == "Europe/Moscow"
    # Лето 1985: местное 12:30 = 08:30 UTC (декретное + летнее = +4)
    assert chart["iso_formatted_utc_datetime"].startswith("1985-06-15T08:30")
    assert chart["time_unknown"] is False
    assert len(res["aspects"]) > 0
    assert res["svg"].lstrip().startswith("<")


def test_solar_return_sun_matches_natal():
    """Соляр: Солнце возвращается к натальной долготе; момент — у дня рождения."""
    n = natal(MOSCOW_1985, with_svg=False, svg_opts=SvgOptions())
    sr = solar_return(MOSCOW_1985, 2026, with_svg=True, svg_opts=SvgOptions())
    assert sr["year"] == 2026
    # долгота Солнца соляра == натальной (с точностью солвера)
    assert abs(sr["chart"]["sun"]["abs_pos"] - n["chart"]["sun"]["abs_pos"]) < 0.001
    # момент соляра — в районе дня рождения (15 июня ± 1 день)
    assert sr["sr_utc"].startswith("2026-06-1")
    assert sr["chart"]["sun"]["sign"] == "Gem"
    assert len(sr["aspects"]) > 0
    assert sr["svg"].lstrip().startswith("<")


def test_sky_snapshot():
    """Небо на дату: ретро Меркурия известно, фаза Луны и знаки заполнены."""
    r = sky(datetime(2026, 7, 13, 12, 0, tzinfo=timezone.utc))
    assert len(r["planets"]) == 10
    assert "Mercury" in r["retrogrades"]  # 13.07.2026 Меркурий ретроградный
    assert r["moon"]["sign"] in {
        "Ari", "Tau", "Gem", "Can", "Leo", "Vir", "Lib", "Sco", "Sag", "Cap", "Aqu", "Pis",
    }
    assert r["moon"]["phase_name"] and r["moon"]["emoji"]


def test_key_dates_scan():
    """Ключевые даты: список точных транзитов в окне, отсортирован, орбис ≤ 1.5°."""
    r = key_dates(MOSCOW_1985, datetime(2026, 7, 13, tzinfo=timezone.utc), 90)
    assert r["days"] == 90 and r["start"] == "2026-07-13"
    assert len(r["events"]) > 0
    dates = [e["date"] for e in r["events"]]
    assert dates == sorted(dates)  # по возрастанию
    for e in r["events"]:
        assert e["orb"] <= 1.5
        assert e["aspect"] in {
            "conjunction", "sextile", "square", "trine", "opposition", "quincunx",
        }
        assert e["transit"] != "Moon"  # Луна исключена (Меркурий/Венера — включены)
        assert r["start"] <= e["date"] <= "2026-10-10"  # 90 суток: последний день окна
        assert isinstance(e["exact"], bool) and e["pass"] >= 1


# --- Ключевые даты: проходы, стоянки, края окна --------------------------------
# Эталон считаем напрямую по swisseph, не через key_dates: почасовой ряд
# отклонения планеты от точки аспекта и бисекция смены знака до минуты.

def _lon(jd: float, planet: int) -> float:
    return swe.calc_ut(jd, planet)[0][0] % 360.0


def _dev(jd: float, planet: int, target: float) -> float:
    return (_lon(jd, planet) - target + 180.0) % 360.0 - 180.0


def _exact_dates(planet: int, natal_planet: int, angle: float, start: tuple, days: int) -> list[date]:
    """Даты (UTC) всех точных аспектов planet → натальная natal_planet в окне."""
    natal_lon = _lon(KAZAN_1974_JD, natal_planet)
    jd_from = swe.julday(*start, 0.0)
    out = []
    for target in {(natal_lon + angle) % 360.0, (natal_lon - angle) % 360.0}:
        prev = _dev(jd_from, planet, target)
        for h in range(1, days * 24 + 1):
            cur = _dev(jd_from + h / 24, planet, target)
            if prev * cur < 0 and abs(prev - cur) < 90:
                lo, hi = jd_from + (h - 1) / 24, jd_from + h / 24
                for _ in range(20):
                    mid = (lo + hi) / 2
                    if _dev(mid, planet, target) * prev > 0:
                        lo = mid
                    else:
                        hi = mid
                y, m, d, _ = swe.revjul(lo)
                out.append(date(y, m, d))
            prev = cur
    return sorted(out)


def _events(r: dict, transit: str, aspect: str, natal_point: str) -> list[dict]:
    return [
        e for e in r["events"]
        if (e["transit"], e["aspect"], e["natal"]) == (transit, aspect, natal_point)
    ]


def test_key_dates_window_edge_is_not_a_date():
    """Регрессия: аспект, точный ДО окна, выдавался точным на первый день окна —
    там у расходящегося аспекта минимум орбиса. Плутон был в оппозиции к Марсу
    13.12.2026 и в 2027 году к ней не возвращается; Уран был в секстиле к Марсу
    22.11.2026 и повторяет его только 23.04.2027."""
    assert _exact_dates(swe.PLUTO, swe.MARS, 180.0, (2026, 12, 1), 31) == [date(2026, 12, 13)]
    assert _exact_dates(swe.PLUTO, swe.MARS, 180.0, (2027, 1, 1), 365) == []
    year = key_dates(KAZAN_1974, datetime(2027, 1, 1, tzinfo=timezone.utc), 365)
    pluto_mars = _events(year, "Pluto", "opposition", "Mars")
    assert all(e["date"] != "2027-01-01" for e in pluto_mars)
    assert not any(e["exact"] for e in pluto_mars)

    assert _exact_dates(swe.URANUS, swe.MARS, 60.0, (2026, 11, 1), 180) == [
        date(2026, 11, 22), date(2027, 4, 23),
    ]
    quarter = key_dates(KAZAN_1974, datetime(2026, 12, 25, tzinfo=timezone.utc), 90)
    assert _events(quarter, "Uranus", "sextile", "Mars") == []  # 23.04 уже за окном
    # И в конце окна то же самое: точный момент после окна — не событие.
    until_april = key_dates(KAZAN_1974, datetime(2027, 1, 1, tzinfo=timezone.utc), 110)  # по 20.04
    assert _events(until_april, "Uranus", "sextile", "Mars") == []


def test_key_dates_each_pass_is_separate_event():
    """Регрессия: на тройку оставалась одна дата, повторные проходы терялись.
    Каждый проход — своё событие, а его дата сходится с прямым расчётом по
    эфемеридам с точностью до суток."""
    cases = [
        # Юпитер — секстиль — Солнце в 2027: ретроградный проход и директный.
        ("Jupiter", swe.JUPITER, "sextile", 60.0, "Sun", swe.SUN, (2027, 1, 1), 365, 2),
        # Сатурн — секстиль — Солнце в 2027: директный и ретроградный.
        ("Saturn", swe.SATURN, "sextile", 60.0, "Sun", swe.SUN, (2027, 1, 1), 365, 2),
        # Уран — секстиль — Марс: полная петля, три прохода за год с июня 2026.
        ("Uranus", swe.URANUS, "sextile", 60.0, "Mars", swe.MARS, (2026, 6, 1), 365, 3),
    ]
    for transit, pid, aspect, angle, natal_point, natal_pid, start, days, n in cases:
        r = key_dates(KAZAN_1974, datetime(*start, tzinfo=timezone.utc), days)
        got = _events(r, transit, aspect, natal_point)
        want = _exact_dates(pid, natal_pid, angle, start, days)
        assert len(want) == n, (transit, want)
        assert len(got) == n, (transit, got)
        assert [e["pass"] for e in got] == list(range(1, n + 1))
        assert all(e["exact"] for e in got)
        assert len({e["date"] for e in got}) == n  # даты разные
        for e, d in zip(got, want):
            assert abs((date.fromisoformat(e["date"]) - d).days) <= 1, (e, d)


def test_key_dates_station_is_not_exact():
    """Стоянка: планета подходит к аспекту, разворачивается и уходит. Плутон в
    октябре 2027 останавливается в 0.91° от оппозиции к натальному Марсу —
    это событие, но не точный аспект."""
    r = key_dates(KAZAN_1974, datetime(2027, 1, 1, tzinfo=timezone.utc), 365)
    (e,) = _events(r, "Pluto", "opposition", "Mars")
    assert e["exact"] is False and e["pass"] == 1
    assert e["date"] == "2027-10-18"
    assert e["orb"] == 0.91

    # Прямой расчёт: в этот день Плутон разворачивается (скорость меняет знак),
    # отклонение от оппозиции весь год одного знака — точной она не становится, —
    # а 18 октября у него минимум между летним и зимним удалением.
    jd = swe.julday(2027, 10, 18, 12.0)
    speed = lambda t: swe.calc_ut(t, swe.PLUTO)[0][3]  # noqa: E731
    assert speed(jd - 1.5) < 0 < speed(jd + 1.5)
    target = (_lon(KAZAN_1974_JD, swe.MARS) + 180.0) % 360.0
    devs = [_dev(swe.julday(2027, 1, 1, 12.0) + i, swe.PLUTO, target) for i in range(365)]
    assert min(devs) > 0
    since_may = devs[120:]
    assert abs(min(since_may) - _dev(jd, swe.PLUTO, target)) < 0.001
    assert round(min(since_may), 2) == 0.91


def test_key_dates_mid_window_event_keeps_date():
    """Регрессия на совместимость: событие, точное в середине окна, отдаётся
    с той же датой и орбисом, что и до перехода на проходы (значения — из
    выдачи прежней версии), теперь с exact=True."""
    r = key_dates(KAZAN_1974, datetime(2027, 1, 1, tzinfo=timezone.utc), 365)
    before = [
        ("2027-03-08", "Pluto", "quincunx", "Saturn", 0.0),
        ("2027-06-11", "Uranus", "conjunction", "Medium_Coeli", 0.02),
        ("2027-06-23", "Jupiter", "sextile", "Sun", 0.01),
        ("2027-11-23", "Jupiter", "square", "Sun", 0.01),
        ("2027-12-03", "Uranus", "opposition", "Neptune", 0.01),
    ]
    for d, transit, aspect, natal_point, orb in before:
        same_day = [e for e in _events(r, transit, aspect, natal_point) if e["date"] == d]
        assert len(same_day) == 1, (d, transit, aspect, natal_point)
        assert same_day[0]["orb"] == orb and same_day[0]["exact"] is True
    # Тройка с единственным проходом — событие целиком, с новыми полями.
    assert _events(r, "Jupiter", "square", "Sun") == [{
        "date": "2027-11-23", "transit": "Jupiter", "aspect": "square", "natal": "Sun",
        "orb": 0.01, "exact": True, "pass": 1,
    }]


def test_progressions_day_for_year():
    """Прогрессии: прогрессивная дата = натал + возраст (в годах) дней."""
    r = progressions(MOSCOW_1985, datetime(2025, 6, 15, tzinfo=timezone.utc), True, SvgOptions())
    # 1985→2025 ≈ 40 лет → натал + ~40 дней (15.06 + 40 ≈ 25.07.1985)
    assert r["progressed_utc"].startswith("1985-07-2")
    assert r["target"] == "2025-06-15"
    assert len(r["aspects"]) > 0
    assert r["svg"].lstrip().startswith("<")


def test_natal_time_unknown_strips_houses():
    data = MOSCOW_1985.model_copy(update={"time_unknown": True, "hour": 23, "minute": 59})
    res = natal(data, with_svg=False, svg_opts=SvgOptions())
    chart = res["chart"]
    assert chart["time_unknown"] is True
    # Дома и угловые точки вырезаны
    assert "first_house" not in chart
    assert "ascendant" not in chart
    # Расчёт от полудня, а не от переданного времени
    assert "T12:00" in chart["iso_formatted_local_datetime"]
    # Аспекты не содержат угловых точек
    for a in res["aspects"]:
        assert a["p1_name"] not in {"Ascendant", "Medium_Coeli"}
        assert a["p2_name"] not in {"Ascendant", "Medium_Coeli"}


def test_natal_svg_off():
    res = natal(MOSCOW_1985, with_svg=False, svg_opts=SvgOptions())
    assert res["svg"] is None


def test_synastry():
    res = synastry(MOSCOW_1985, SPB_1990, with_svg=False, svg_opts=SvgOptions())
    assert len(res["aspects"]) > 0
    assert 0 <= res["score"]["value"] <= 44
    assert res["first"]["sun"]["sign"] == "Gem"
    assert res["second"]["sun"]["sign"] == "Aqu"  # 25 января — Водолей


def test_composite():
    res = composite(MOSCOW_1985, SPB_1990, with_svg=True, svg_opts=SvgOptions())
    assert len(res["aspects"]) > 0
    for pt in ("sun", "moon", "ascendant"):
        assert pt in res["chart"]
    assert res["svg"] and "<svg" in res["svg"]


def test_transits():
    at = datetime(2026, 7, 11, 12, 0, tzinfo=timezone.utc)
    res = transits(MOSCOW_1985, at)
    assert res["at_utc"].startswith("2026-07-11T12:00")
    assert len(res["aspects"]) > 0
    # Транзитные позиции считаются на запрошенный момент
    assert res["transit_positions"]["iso_formatted_utc_datetime"].startswith("2026-07-11T12:00")


def test_transits_have_no_transiting_angles():
    """Регрессия: в транзитах дня были «транзитный MC секстиль Луне» и подобные.
    Углы карты момента обходят круг за сутки — транзитами их не считают.
    В аспекте p1 — натальная точка, p2 — транзитная."""
    res = transits(KAZAN_1974, datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc))
    assert len(res["aspects"]) > 0
    for a in res["aspects"]:
        assert a["p1_owner"] == "Пример" and a["p2_owner"] == "Transit"
        assert a["p2_name"] not in ANGLES
    # Натальные углы как цель аспекта остаются: время рождения известно.
    assert {a["p1_name"] for a in res["aspects"]} & ANGLES
    # Положение углов на момент транзита из ответа не пропало.
    assert "ascendant" in res["transit_positions"]

    unknown = KAZAN_1974.model_copy(update={"time_unknown": True})
    for a in transits(unknown, datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc))["aspects"]:
        assert a["p1_name"] not in ANGLES and a["p2_name"] not in ANGLES


def test_determinism():
    a = natal(MOSCOW_1985, with_svg=False, svg_opts=SvgOptions())
    b = natal(MOSCOW_1985, with_svg=False, svg_opts=SvgOptions())
    assert a["chart"]["sun"] == b["chart"]["sun"]
    assert a["aspects"] == b["aspects"]
