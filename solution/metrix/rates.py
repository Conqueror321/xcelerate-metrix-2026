"""Ставка пары «точка × товар»: штук в месяц, статус пары, сезонное приведение."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import DAYS_PER_MONTH, HIST_END, HIST_START, KEYS, RETURN, SHIP

STALL_GAPS = 3        # пара затухла, если пауза больше стольких собственных интервалов…
STALL_MIN_DAYS = 30   # …и больше стольких дней
RECENT_DAYS = 28      # одна отгрузка не старше этого — свежая постановка, а не провал
MIN_SPAN_DAYS = 0     # минимум дней между первой и последней отгрузкой, чтобы считать ставку
JAN, FEB, DEC = 1, 2, 0   # позиции месяцев в индексе: история начинается с декабря 2025
SUMMER = [6, 7, 8]        # июнь, июль, август
SEASONAL_RATIO = 1.3      # группа сезонная, если летом продаёт в 1.3 раза больше, чем в январе–феврале


def summer_groups(idx: pd.DataFrame) -> list[str]:
    """Группы с выраженным летним сезоном — по индексу, а не по названию."""
    ratio = idx.iloc[:, SUMMER].mean(axis=1) / idx.iloc[:, [JAN, FEB]].mean(axis=1)
    return list(ratio[ratio >= SEASONAL_RATIO].index)


def pair_stats(clean: pd.DataFrame, hist_end: pd.Timestamp = HIST_END,
               min_span: int = MIN_SPAN_DAYS) -> pd.DataFrame:
    """Одна строка на пару, у которой была хотя бы одна отгрузка.

    rate = средний размер отгрузки / средний интервал между отгрузками:
    каждая отгрузка покрывает спрос до следующей. Для одной отгрузки не определена.
    Статусы: live — живая; stalled — заказы шли и прекратились; single_recent / single_old —
    ставка не определена (одна отгрузка или отгрузки в пределах двух недель), свежая и старая;
    returned — возвраты покрыли все отгрузки.
    """
    sales = clean[clean["doc_type"] == SHIP]
    daily = (
        sales.groupby(KEYS + ["date"], as_index=False)["units"].sum()
        .sort_values(KEYS + ["date"])
    )
    daily["gap"] = daily.groupby(KEYS)["date"].diff().dt.days
    st = daily.groupby(KEYS).agg(
        n_ship=("units", "size"),
        units=("units", "sum"),
        first=("date", "min"),
        last=("date", "max"),
        first_units=("units", "first"),
        last_units=("units", "last"),
        med_gap=("gap", "median"),
        first_gap=("gap", "first"),  # дней от первой отгрузки до второй; пусто, если второй не было
    ).reset_index()

    ret = (
        clean[clean["doc_type"] == RETURN].groupby(KEYS)["units"].sum()
        .rename("ret_units").reset_index()
    )
    st = st.merge(ret, on=KEYS, how="left")
    st["ret_units"] = st["ret_units"].fillna(0.0)
    st["net_units"] = (st["units"] + st["ret_units"]).clip(lower=0)

    st["span"] = (st["last"] - st["first"]).dt.days
    st["pause"] = (hist_end - st["last"]).dt.days
    st["life"] = (hist_end - st["first"]).dt.days

    n = st["n_ship"]
    # Проверено и не вошло: порог 14 дней между первой и последней отгрузкой (0.5045 против 0.5025),
    # ставка без первой отгрузки (0.5048), объём новой точки без двух недель завоза (0.5023, но хуже
    # у новых точек). Возраст точки модель учитывает сама, а короткой истории жалко каждой отгрузки.
    multi = (n >= 2) & (st["span"] >= min_span)
    st["rate"] = np.where(
        multi, st["net_units"] / st["span"].where(multi) * (n - 1) / n * DAYS_PER_MONTH, np.nan
    )
    stalled = multi & (st["pause"] > STALL_GAPS * st["med_gap"]) & (st["pause"] > STALL_MIN_DAYS)
    st["status"] = np.select(
        [st["net_units"] <= 0, ~multi & (st["pause"] <= RECENT_DAYS), ~multi, stalled],
        ["returned", "single_recent", "single_old", "stalled"],
        default="live",
    )
    return st


def seasonal_index(clean: pd.DataFrame, st: pd.DataFrame, skus: pd.DataFrame,
                   hist_end: pd.Timestamp = HIST_END) -> pd.DataFrame:
    """Индекс месяца к среднему за год по группам товаров.

    Считается только по парам, стоящим весь год: иначе в индекс попадает рост числа точек.
    """
    months = pd.period_range("2025-12", hist_end.to_period("M"), freq="M")
    full = st[
        (st["first"] <= HIST_START + pd.Timedelta(days=45))
        & (st["pause"] <= 30)
        & (st["n_ship"] >= 12)
    ][KEYS]
    s = (
        clean[clean["doc_type"] == SHIP]
        .merge(full, on=KEYS)
        .merge(skus[["sku_id", "group"]], on="sku_id")
    )
    s["m"] = s["date"].dt.to_period("M")
    tab = (
        s.pivot_table(index="group", columns="m", values="units", aggfunc="sum")
        .reindex(columns=months).fillna(0.0)
    )
    days = np.array([
        (min(p.end_time.normalize(), hist_end) - max(p.start_time, HIST_START)).days + 1
        for p in months
    ])
    per_day = tab / days
    return per_day.div(per_day.mean(axis=1), axis=0)


def add_seasonal_rates(st: pd.DataFrame, skus: pd.DataFrame, idx: pd.DataFrame) -> pd.DataFrame:
    """Приводит ставку к уровню января–февраля (rate_jf) и декабря (rate_dec)."""
    st = st.copy()
    group = st["sku_id"].map(skus.set_index("sku_id")["group"])
    gi = idx.index.get_indexer(group)
    m1 = ((st["first"].dt.year - 2025) * 12 + st["first"].dt.month - 12).to_numpy()
    m2 = ((st["last"].dt.year - 2025) * 12 + st["last"].dt.month - 12).to_numpy()
    values = idx.to_numpy()
    cum = np.concatenate([np.zeros((len(values), 1)), values.cumsum(axis=1)], axis=1)
    window = (cum[gi, m2 + 1] - cum[gi, m1]) / (m2 - m1 + 1)  # средний индекс за время жизни пары
    st["season_window"] = window
    st["rate_jf"] = st["rate"] * values[:, [JAN, FEB]].mean(axis=1)[gi] / window
    st["rate_dec"] = st["rate"] * values[:, DEC][gi] / window
    return st
