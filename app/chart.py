"""Расчёты поверх kerykeion. Детерминированно: вход → JSON/SVG, без внешних вызовов."""

import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

import swisseph as swe
from kerykeion import (
    AstrologicalSubjectFactory,
    ChartDataFactory,
    ChartDrawer,
    CompositeSubjectFactory,
    RelationshipScoreFactory,
)
from timezonefinder import TimezoneFinder

from .schemas import BirthData, SvgOptions

# Поля модели kerykeion, зависящие от времени рождения: при time_unknown
# они недостоверны и вырезаются из ответа.
TIME_DEPENDENT_FIELDS = (
    "first_house", "second_house", "third_house", "fourth_house",
    "fifth_house", "sixth_house", "seventh_house", "eighth_house",
    "ninth_house", "tenth_house", "eleventh_house", "twelfth_house",
    "ascendant", "descendant", "medium_coeli", "imum_coeli",
    "houses_names_list",
)
TIME_DEPENDENT_POINTS = {"Ascendant", "Descendant", "Medium_Coeli", "Imum_Coeli"}


@lru_cache(maxsize=1)
def _tz_finder() -> TimezoneFinder:
    return TimezoneFinder(in_memory=True)


def resolve_tz(lat: float, lon: float) -> str:
    tz = _tz_finder().timezone_at(lat=lat, lng=lon)
    if tz is None:
        raise ValueError(f"Не удалось определить таймзону для координат ({lat}, {lon})")
    return tz


def _fix_nation(subject, nation: str):
    """Пустой nation kerykeion заменяет на «GB» — в подписи карты появлялась
    Великобритания. Своего кода нет — лучше пусто, чем чужая страна."""
    if not nation:
        subject.nation = ""
    return subject


def build_subject(b: BirthData):
    tz = b.tz or resolve_tz(b.lat, b.lon)
    hour, minute = (12, 0) if b.time_unknown else (b.hour, b.minute)
    return _fix_nation(
        AstrologicalSubjectFactory.from_birth_data(
            name=b.label,
            year=b.year, month=b.month, day=b.day, hour=hour, minute=minute,
            lat=b.lat, lng=b.lon, tz_str=tz,
            city=b.place_label or "-", nation=b.nation,
            houses_system_identifier=b.house_system,  # type: ignore[arg-type]
            zodiac_type=b.zodiac_type,
            online=False,
            suppress_geonames_warning=True,
        ),
        b.nation,
    )


def _chart_dict(subject, time_unknown: bool) -> dict[str, Any]:
    data = subject.model_dump()
    if time_unknown:
        for field in TIME_DEPENDENT_FIELDS:
            data.pop(field, None)
        data["active_points"] = [
            p for p in data.get("active_points", []) if p not in TIME_DEPENDENT_POINTS
        ]
    data["time_unknown"] = time_unknown
    return data


def _aspects(chart_data, drop_points: set[str] | None = None) -> list[dict[str, Any]]:
    aspects = [a.model_dump() for a in chart_data.aspects]
    if drop_points:
        aspects = [
            a for a in aspects
            if a["p1_name"] not in drop_points and a["p2_name"] not in drop_points
        ]
    return aspects


# Русские подписи kerykeion в панели данных — машинный перевод: «Перспектива:
# Видимый Геоцентрический» человеку не говорит ничего. Меняем на человеческие,
# термины астрологии («Плацидус», «тропический») при этом сохраняем.
_SVG_LABELS = {
    "Зодиак: Тропический": "Зодиак: тропический",
    "Домификация: Плацидус": "Дома Плацидуса",
    "Перспектива: Видимый Геоцентрический": "Точка отсчёта: с Земли",
    # В композите тот же ярлык остаётся вовсе непереведённым.
    "Перспектива: Apparent Geocentric": "Точка отсчёта: с Земли",
    "Synastry": "Синастрия",
    "Composite": "Композит",
    "Transit": "Транзиты",
}

# «Соня Point» — заголовок колонки координат в двойном колесе: kerykeion
# подставляет имя и слово Point, перевода для него нет.
_POINT_COLUMN = re.compile(r"^(.{1,40}?) Point$")

# Секунды kerykeion печатает одним штрихом: 23°46'45' вместо 23°46'45".
_SECONDS = re.compile(r"(\d+°\d+')(\d+)'")

# Только содержимое текстовых узлов. Раньше замена шла по всему документу —
# а «Point» и «Transit» kerykeion использует ещё и в служебных атрибутах
# (kr:node='ChartPoint'), так что глобальный replace рано или поздно сломал бы
# разметку, а не подпись.
_TEXT_NODE = re.compile(r">([^<>]+)<")


def _humanize(text: str) -> str:
    # Подстрокой, а не целиком: «Synastry: Я и Соня» — один текстовый узел.
    # Внутри узла это безопасно, разметку такая замена не задевает.
    for src, dst in _SVG_LABELS.items():
        if src in text:
            text = text.replace(src, dst)
    text = _POINT_COLUMN.sub(lambda m: f"{m.group(1)}: точки", text)
    return _SECONDS.sub(r'\1\2"', text)


def _svg(chart_data, opts: SvgOptions) -> str:
    drawer = ChartDrawer(chart_data, theme=opts.theme, chart_language=opts.language)
    svg = (
        drawer.generate_wheel_only_svg_string()
        if opts.wheel_only
        else drawer.generate_svg_string()
    )
    return _TEXT_NODE.sub(lambda m: f">{_humanize(m.group(1))}<", svg)


def composite(first: BirthData, second: BirthData, with_svg: bool, svg_opts: SvgOptions) -> dict[str, Any]:
    """Композит — карта-мидпойнт отношений (метод средних точек)."""
    s1, s2 = build_subject(first), build_subject(second)
    comp = CompositeSubjectFactory(s1, s2, "Композит").get_midpoint_composite_subject_model()
    chart_data = ChartDataFactory.create_composite_chart_data(comp)
    return {
        "chart": comp.model_dump(),
        "aspects": _aspects(chart_data),
        "svg": _svg(chart_data, svg_opts) if with_svg else None,
    }


def natal(b: BirthData, with_svg: bool, svg_opts: SvgOptions) -> dict[str, Any]:
    subject = build_subject(b)
    chart_data = ChartDataFactory.create_natal_chart_data(subject)
    drop = TIME_DEPENDENT_POINTS if b.time_unknown else None
    return {
        "chart": _chart_dict(subject, b.time_unknown),
        "aspects": _aspects(chart_data, drop),
        "element_distribution": chart_data.element_distribution.model_dump(),
        "quality_distribution": chart_data.quality_distribution.model_dump(),
        "svg": _svg(chart_data, svg_opts) if with_svg else None,
    }


def synastry(first: BirthData, second: BirthData, with_svg: bool, svg_opts: SvgOptions) -> dict[str, Any]:
    s1, s2 = build_subject(first), build_subject(second)
    chart_data = ChartDataFactory.create_synastry_chart_data(s1, s2)
    score = RelationshipScoreFactory(s1, s2).get_relationship_score()
    time_unknown = first.time_unknown or second.time_unknown
    drop = TIME_DEPENDENT_POINTS if time_unknown else None
    return {
        "first": _chart_dict(s1, first.time_unknown),
        "second": _chart_dict(s2, second.time_unknown),
        "aspects": _aspects(chart_data, drop),
        "score": {
            "value": score.score_value,
            "description": score.score_description,
        },
        "svg": _svg(chart_data, svg_opts) if with_svg else None,
    }


def progressions(b: BirthData, target_utc: datetime, with_svg: bool, svg_opts: SvgOptions) -> dict[str, Any]:
    """Вторичные прогрессии («день за год»): прогрессивная карта = натал + возраст
    (в годах) дней. Аспекты — прогрессивные точки к натальным."""
    natal = build_subject(b)
    nd = natal.model_dump()
    natal_utc = datetime.fromisoformat(nd["iso_formatted_utc_datetime"])
    natal_jd = swe.julday(
        natal_utc.year, natal_utc.month, natal_utc.day,
        natal_utc.hour + natal_utc.minute / 60 + natal_utc.second / 3600,
    )
    t = target_utc.astimezone(timezone.utc) if target_utc.tzinfo else target_utc.replace(tzinfo=timezone.utc)
    target_jd = swe.julday(t.year, t.month, t.day, t.hour + t.minute / 60)
    prog_jd = natal_jd + (target_jd - natal_jd) / 365.2422  # день за год

    yy, mm, dd, hf = swe.revjul(prog_jd)
    hh = int(hf)
    mi = int((hf - hh) * 60)
    prog_utc = datetime(yy, mm, dd, hh, mi, tzinfo=timezone.utc)

    tz = b.tz or resolve_tz(b.lat, b.lon)
    prog_subject = AstrologicalSubjectFactory.from_iso_utc_time(
        name="Прогрессия",
        iso_utc_time=prog_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lat=b.lat, lng=b.lon, tz_str=tz,
        city=b.place_label or "-", nation=b.nation, online=False,
    )
    _fix_nation(prog_subject, b.nation)
    wheel = ChartDataFactory.create_natal_chart_data(prog_subject)
    cross = ChartDataFactory.create_transit_chart_data(natal, prog_subject)  # прогресс→натал
    return {
        "target": t.strftime("%Y-%m-%d"),
        "progressed_utc": prog_utc.isoformat(),
        "chart": _chart_dict(prog_subject, time_unknown=False),
        "aspects": _aspects(cross),
        "svg": _svg(wheel, svg_opts) if with_svg else None,
    }


def _sun_longitude(jd_ut: float) -> float:
    """Эклиптическая долгота Солнца (0..360) на юлианскую дату UT."""
    values, _ = swe.calc_ut(jd_ut, swe.SUN)
    return values[0] % 360.0


def _find_solar_return_jd(natal_sun_lon: float, year: int, month: int, day: int) -> float:
    """JD (UT) момента, когда Солнце возвращается к натальной долготе в году `year`.
    Ньютон: Солнце движется ~0.9856°/сутки, старт — день рождения, ~6 итераций."""
    jd = swe.julday(year, month, day, 12.0)
    for _ in range(12):
        cur = _sun_longitude(jd)
        diff = ((natal_sun_lon - cur + 180.0) % 360.0) - 180.0  # [-180, 180]
        if abs(diff) < 1e-7:
            break
        jd += diff / 0.98564736  # градусов в сутки → сутки
    return jd


def solar_return(b: BirthData, year: int, with_svg: bool, svg_opts: SvgOptions) -> dict[str, Any]:
    """Соляр («карта года»): чарт на момент возврата Солнца к натальной позиции.
    Локация — место рождения (кол-соляр без релокации)."""
    natal = build_subject(b)
    natal_sun_lon = natal.model_dump()["sun"]["abs_pos"]

    jd = _find_solar_return_jd(natal_sun_lon, year, b.month, b.day)
    yy, mm, dd, hour_f = swe.revjul(jd)
    hh = int(hour_f)
    mi = int(round((hour_f - hh) * 60))
    if mi == 60:  # округление минут вверх
        hh, mi = hh + 1, 0
    sr_utc = datetime(yy, mm, dd, hh, mi, tzinfo=timezone.utc)

    tz = b.tz or resolve_tz(b.lat, b.lon)
    sr_subject = AstrologicalSubjectFactory.from_iso_utc_time(
        name=f"Соляр {year}",
        iso_utc_time=sr_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lat=b.lat, lng=b.lon, tz_str=tz,
        city=b.place_label or "-", nation=b.nation,
        online=False,
    )
    _fix_nation(sr_subject, b.nation)
    chart_data = ChartDataFactory.create_natal_chart_data(sr_subject)
    return {
        "year": year,
        "sr_utc": sr_utc.isoformat(),
        "chart": _chart_dict(sr_subject, time_unknown=False),
        "aspects": _aspects(chart_data),
        "svg": _svg(chart_data, svg_opts) if with_svg else None,
    }


SKY_POINTS = (
    "sun", "moon", "mercury", "venus", "mars",
    "jupiter", "saturn", "uranus", "neptune", "pluto",
)


def sky(at_utc: datetime) -> dict[str, Any]:
    """Небо «сейчас» (общее, не по карте): знаки планет, ретроградность, фаза Луны.
    Знаки/ретро/фаза не зависят от локации — берём нейтральную точку."""
    at = at_utc.astimezone(timezone.utc) if at_utc.tzinfo else at_utc.replace(tzinfo=timezone.utc)
    subject = AstrologicalSubjectFactory.from_iso_utc_time(
        name="Sky",
        iso_utc_time=at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lat=55.75, lng=37.62, tz_str="UTC",
        city="-", nation="", online=False,
    )
    d = subject.model_dump()
    planets = [
        {"name": d[p]["name"], "sign": d[p]["sign"], "retrograde": bool(d[p].get("retrograde"))}
        for p in SKY_POINTS
    ]
    lp = d.get("lunar_phase") or {}
    return {
        "at_utc": at.isoformat(),
        "planets": planets,
        "retrogrades": [pl["name"] for pl in planets if pl["retrograde"]],
        "moon": {
            "sign": d["moon"]["sign"],
            "phase_name": lp.get("moon_phase_name"),
            "emoji": lp.get("moon_emoji"),
        },
    }


# Мажорные аспекты и их углы — для сканера ключевых дат
# Те же аспекты, что отдаёт /transits (включая квинконс) — чтобы «ключевые даты»
# были подмножеством транзитов, а не отдельным набором.
_KEY_ASPECTS = {
    "conjunction": 0.0, "sextile": 60.0, "square": 90.0,
    "trine": 120.0, "opposition": 180.0, "quincunx": 150.0,
}
# Транзитные планеты для «ключевых дат»: всё, кроме Луны. Луну исключаем — она
# делает аспект почти к каждой точке ежемесячно, «датой» это называть бессмысленно
# (в /transits Луна остаётся — там показываем активное «сейчас»).
_KEY_TRANSIT_PLANETS = {
    "Sun": swe.SUN, "Mercury": swe.MERCURY, "Venus": swe.VENUS, "Mars": swe.MARS,
    "Jupiter": swe.JUPITER, "Saturn": swe.SATURN,
    "Uranus": swe.URANUS, "Neptune": swe.NEPTUNE, "Pluto": swe.PLUTO,
}
_KEY_NATAL_POINTS = (
    "sun", "moon", "mercury", "venus", "mars",
    "jupiter", "saturn", "uranus", "neptune", "pluto",
)


# Орбис, в пределах которого сближение считается «ключевой датой».
_KEY_ORB = 1.5


def _signed_dev(lon: float, target: float) -> float:
    """Знаковое отклонение долготы от точки точного аспекта, [-180; 180).
    Минус — планета до точки не дошла (по ходу знаков), плюс — уже прошла.
    Через 0°/360° переходит без скачка: скачок знака остаётся только напротив
    точки, на ±180°, далеко за орбисом."""
    return (lon - target + 180.0) % 360.0 - 180.0


def _aspect_targets(natal_lon: float, angle: float) -> tuple[float, ...]:
    """Долготы, в которых транзитная планета делает точный аспект к натальной
    точке. У соединения и оппозиции такая долгота одна, у остальных две ветви:
    натал + угол и натал − угол."""
    if angle in (0.0, 180.0):
        return ((natal_lon + angle) % 360.0,)
    return ((natal_lon + angle) % 360.0, (natal_lon - angle) % 360.0)


def _scan_passes(devs: list[float], planet: int, jd_first: float, target: float) -> list[tuple[int, bool]]:
    """Проходы планеты через точку аспекта в дневном ряду знаковых отклонений:
    (индекс дня, exact).

    Точный проход — смена знака между соседними днями; день берём тот из двух,
    где орбис меньше. Стоянка — внутренний минимум орбиса без смены знака:
    планета подошла, развернулась и ушла. Ряд, который у края только сходится
    или только расходится, не даёт ни того, ни другого: точный момент лежит за
    краем, и выдавать край за дату нельзя."""
    found: list[tuple[int, bool]] = []
    for i in range(len(devs) - 1):
        a, c = devs[i], devs[i + 1]
        if (a < 0.0 <= c or a > 0.0 >= c) and min(abs(a), abs(c)) <= _KEY_ORB:
            j = i if abs(a) <= abs(c) else i + 1
            # Два пересечения вокруг одного дня (разворот прямо на аспекте) — одно событие.
            if not found or found[-1] != (j, True):
                found.append((j, True))
        elif i > 0 and abs(a) <= _KEY_ORB:
            p = devs[i - 1]
            if p * a > 0.0 and a * c > 0.0 and abs(a) < abs(p) and abs(a) <= abs(c):
                # Разворот мог случиться между двумя полуднями и всё-таки
                # задеть точный аспект: проверяем отклонение в момент станции.
                jd = jd_first + i
                station = _refine_station(planet, jd - 1.0, jd + 1.0)
                at_station = _signed_dev(swe.calc_ut(station, planet)[0][0] % 360.0, target)
                found.append((i, at_station * a <= 0.0))
    return found


def key_dates(b: BirthData, start_utc: datetime, days: int = 90) -> dict[str, Any]:
    """Проходы транзитных планет через мажорные аспекты к натальной карте в окне
    из `days` суток, начиная с даты `start_utc`.

    Событие — один проход, а не одна дата на тройку (транзит, аспект, натал).
    Проходов у тройки бывает несколько: ретроградная петля проводит планету
    через одну точку до трёх раз, а у секстиля, квадрата, трина и квинконса
    точек две, по обе стороны от натальной. Каждый проход отдаётся отдельно.
    Поля события:
      date    — день (UTC), ближайший к точному аспекту, а у стоянки — день
                наименьшего орбиса;
      transit, aspect, natal — тройка;
      orb     — орбис в полдень UTC этого дня, градусы;
      exact   — True: аспект в этом проходе становится точным; False — стоянка:
                планета подошла ближе 1.5°, развернулась и ушла, точного
                аспекта не было;
      pass    — номер прохода этой тройки в окне, с 1.
    Аспект, который был точным до окна и в окне только расходится (или станет
    точным уже после него), не отдаётся: его дата лежит вне окна. События
    отсортированы по дате.

    Выборка дневная, на полдень UTC, с запасом в сутки по обе стороны окна,
    чтобы на крайних днях отличить настоящий проход от обрезанного краем.
    Локация для аспектов планета–планета не важна."""
    natal = build_subject(b).model_dump()
    natal_points: dict[str, float] = {natal[k]["name"]: natal[k]["abs_pos"] for k in _KEY_NATAL_POINTS}
    if not b.time_unknown:
        for k in ("ascendant", "medium_coeli"):
            if k in natal:
                natal_points[natal[k]["name"]] = natal[k]["abs_pos"]

    start = start_utc.astimezone(timezone.utc) if start_utc.tzinfo else start_utc.replace(tzinfo=timezone.utc)
    # Индекс 0 — день перед окном, 1..days — окно, days + 1 — день после него.
    jd_first = swe.julday(start.year, start.month, start.day, 12.0) - 1.0

    events = []
    for tp_name, pid in _KEY_TRANSIT_PLANETS.items():
        lons = [swe.calc_ut(jd_first + i, pid)[0][0] % 360.0 for i in range(days + 2)]
        for np_name, nlon in natal_points.items():
            for asp_name, angle in _KEY_ASPECTS.items():
                found: list[tuple[int, float, bool]] = []
                for target in _aspect_targets(nlon, angle):
                    devs = [_signed_dev(lon, target) for lon in lons]
                    found.extend(
                        (i, abs(devs[i]), exact)
                        for i, exact in _scan_passes(devs, pid, jd_first, target)
                        if 1 <= i <= days
                    )
                found.sort()
                for n_pass, (i, orb, exact) in enumerate(found, start=1):
                    events.append({
                        "date": _jd_to_date(jd_first + i),
                        "transit": tp_name, "aspect": asp_name, "natal": np_name,
                        "orb": round(orb, 2),
                        "exact": exact,
                        "pass": n_pass,
                    })
    events.sort(key=lambda e: e["date"])
    return {"start": start.strftime("%Y-%m-%d"), "days": days, "events": events}


def _is_angle_or_cusp(name: str) -> bool:
    return name in TIME_DEPENDENT_POINTS or name.endswith("_House")


def transits(b: BirthData, at_utc: datetime) -> dict[str, Any]:
    natal_subject = build_subject(b)
    at = at_utc.astimezone(timezone.utc) if at_utc.tzinfo else at_utc.replace(tzinfo=timezone.utc)
    transit_subject = AstrologicalSubjectFactory.from_iso_utc_time(
        name="Transit",
        iso_utc_time=at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lat=b.lat, lng=b.lon, tz_str="UTC",
        city=b.place_label or "-", nation=b.nation,
        online=False,
    )
    _fix_nation(transit_subject, b.nation)
    chart_data = ChartDataFactory.create_transit_chart_data(natal_subject, transit_subject)
    drop = TIME_DEPENDENT_POINTS if b.time_unknown else None
    # В аспекте p1 — натальная точка, p2 — транзитная (порядок аргументов
    # create_transit_chart_data). Транзитные Asc/MC/Dsc/IC — углы карты момента:
    # они обходят круг за сутки и транзитами не считаются, так что аспекты от
    # них убираем. Натальные углы как цель аспекта остаются.
    aspects = [a for a in _aspects(chart_data, drop) if not _is_angle_or_cusp(a["p2_name"])]
    return {
        "at_utc": at.isoformat(),
        "transit_positions": _chart_dict(transit_subject, time_unknown=False),
        "aspects": aspects,
    }


# --- Ретроградные периоды ----------------------------------------------------

_RETRO_PLANETS = {
    "Mercury": swe.MERCURY, "Venus": swe.VENUS, "Mars": swe.MARS,
    "Jupiter": swe.JUPITER, "Saturn": swe.SATURN, "Uranus": swe.URANUS,
    "Neptune": swe.NEPTUNE, "Pluto": swe.PLUTO,
}


def _speed(jd: float, planet: int) -> float:
    values, _ = swe.calc_ut(jd, planet)
    return values[3]  # скорость по долготе, °/сутки


def _refine_station(planet: int, lo: float, hi: float) -> float:
    """Момент смены знака скорости (станция) бисекцией до ~минуты."""
    s_lo = _speed(lo, planet)
    for _ in range(40):
        mid = (lo + hi) / 2
        if _speed(mid, planet) * s_lo > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1 / 1440:
            break
    return (lo + hi) / 2


def _jd_to_date(jd: float) -> str:
    yy, mm, dd, _ = swe.revjul(jd)
    return f"{yy:04d}-{mm:02d}-{dd:02d}"


def retrogrades(year: int) -> dict[str, Any]:
    """Периоды ретроградности планет за календарный год.

    Дневное сканирование знака скорости + бисекция станций до минуты.
    Захватываем месяц с обеих сторон, чтобы период, начавшийся в декабре
    прошлого года, не потерял левую границу; отдаём пересекающиеся с годом."""
    jd_from = swe.julday(year - 1, 12, 1, 0.0)
    jd_to = swe.julday(year + 1, 2, 1, 0.0)
    out: dict[str, list[dict[str, Any]]] = {}
    year_start, year_end = f"{year:04d}-01-01", f"{year:04d}-12-31"

    for name, planet in _RETRO_PLANETS.items():
        periods: list[dict[str, Any]] = []
        started: float | None = None
        prev_jd, prev_retro = jd_from, _speed(jd_from, planet) < 0
        if prev_retro:
            started = jd_from
        jd = jd_from + 1
        while jd <= jd_to:
            retro = _speed(jd, planet) < 0
            if retro != prev_retro:
                station = _refine_station(planet, prev_jd, jd)
                if retro:
                    started = station
                elif started is not None:
                    periods.append({"start": started, "end": station})
                    started = None
            prev_jd, prev_retro = jd, retro
            jd += 1
        if started is not None:
            periods.append({"start": started, "end": None})  # уходит за окно

        rows = []
        for p in periods:
            start = _jd_to_date(p["start"])
            end = _jd_to_date(p["end"]) if p["end"] else None
            # пересечение с целевым годом
            if (end or "9999") < year_start or start > year_end:
                continue
            rows.append({"start": start, "end": end})
        out[name] = rows

    return {"year": year, "planets": out}


# --- Лунар (возвращение Луны) ------------------------------------------------

def _moon_longitude(jd_ut: float) -> float:
    values, _ = swe.calc_ut(jd_ut, swe.MOON)
    return values[0] % 360.0


def _find_lunar_return_jd(natal_moon_lon: float, year: int, month: int) -> float:
    """JD (UT) возврата Луны к натальной долготе в заданном месяце.
    Луна: ~13.18°/сутки, полный круг ~27.3 суток — в любом месяце возврат есть.
    Ньютон от середины месяца сходится за несколько итераций."""
    jd = swe.julday(year, month, 15, 0.0)
    for _ in range(20):
        cur = _moon_longitude(jd)
        diff = ((natal_moon_lon - cur + 180.0) % 360.0) - 180.0
        if abs(diff) < 1e-6:
            break
        jd += diff / 13.176396
    return jd


def lunar_return(b: BirthData, year: int, month: int,
                 with_svg: bool, svg_opts: SvgOptions) -> dict[str, Any]:
    """Лунар («карта месяца»): чарт на момент возврата Луны к натальной позиции.
    Полный аналог соляра, только цикл месячный. Локация — место рождения."""
    natal = build_subject(b)
    natal_moon_lon = natal.model_dump()["moon"]["abs_pos"]

    jd = _find_lunar_return_jd(natal_moon_lon, year, month)
    yy, mm, dd, hour_f = swe.revjul(jd)
    hh = int(hour_f)
    mi = int(round((hour_f - hh) * 60))
    if mi == 60:
        hh, mi = hh + 1, 0
    lr_utc = datetime(yy, mm, dd, hh, mi, tzinfo=timezone.utc)

    tz = b.tz or resolve_tz(b.lat, b.lon)
    lr_subject = AstrologicalSubjectFactory.from_iso_utc_time(
        name=f"Лунар {year}-{month:02d}",
        iso_utc_time=lr_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lat=b.lat, lng=b.lon, tz_str=tz,
        city=b.place_label or "-", nation=b.nation,
        online=False,
    )
    _fix_nation(lr_subject, b.nation)
    chart_data = ChartDataFactory.create_natal_chart_data(lr_subject)
    return {
        "year": year,
        "month": month,
        "lr_utc": lr_utc.isoformat(),
        "chart": _chart_dict(lr_subject, time_unknown=False),
        "aspects": _aspects(chart_data),
        "svg": _svg(chart_data, svg_opts) if with_svg else None,
    }


# --- Реллокация ---------------------------------------------------------------

def relocation(b: BirthData, lat: float, lon: float, place_label: str,
               with_svg: bool, svg_opts: SvgOptions, nation: str = "") -> dict[str, Any]:
    """Карта в другом месте: тот же момент рождения (UTC), дома — по новым
    координатам. Планеты не меняются — меняются ASC/MC и распределение по домам.
    Момент UTC восстанавливаем из локального времени рождения и зоны РОДНОГО
    места; зона нового — только для представления времени."""
    from zoneinfo import ZoneInfo

    birth_tz = ZoneInfo(b.tz or resolve_tz(b.lat, b.lon))
    hour, minute = (12, 0) if b.time_unknown else (b.hour, b.minute)
    birth_utc = datetime(b.year, b.month, b.day, hour, minute, tzinfo=birth_tz).astimezone(timezone.utc)

    new_tz = resolve_tz(lat, lon)
    subject = AstrologicalSubjectFactory.from_iso_utc_time(
        name=b.label,
        iso_utc_time=birth_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lat=lat, lng=lon, tz_str=new_tz,
        city=place_label or "-", nation=nation,
        online=False,
    )
    # Страна тут — места ПЕРЕЕЗДА, а не рождения; неизвестна — пусто, но
    # никогда не «GB» из дефолта kerykeion.
    _fix_nation(subject, nation)
    chart_data = ChartDataFactory.create_natal_chart_data(subject)
    return {
        "place_label": place_label,
        "tz_str": new_tz,
        "chart": _chart_dict(subject, time_unknown=b.time_unknown),
        "aspects": _aspects(chart_data),
        "svg": _svg(chart_data, svg_opts) if with_svg else None,
    }
