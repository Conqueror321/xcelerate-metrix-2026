"""Ядро расчёта: от очищенных отгрузок до потенциала всех 120 000 пар.

Вынесено из run.py, чтобы тот же расчёт можно было повторить на обрезанной истории
(устойчивость категорий без последнего месяца).
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd

from . import features, model, rates, scoring
from .data import KEYS, Data

FOLDS = 5
# 4в: короткий список признаков для поправки на val — меток всего 2 000
CORRECTION_FEATURES = ["struct", "propensity", "type_c", "group_c", "is_new", "is_key_account",
                       "no_reorder", "n_live_group", "pen_type_sku"]
ALL_FEATURES = features.STRUCT_FEATURES + ["struct"]


def enrich(d: Data, pairs: pd.DataFrame) -> pd.DataFrame:
    """Паспорт точки и товара к списку пар; порядок строк сохраняется."""
    return pairs.merge(
        d.outlets[["outlet_id", "type", "district", "rep_id", "is_key_account", "opened_at"]],
        on="outlet_id", how="left",
    ).merge(d.skus[["sku_id", "group", "price_kzt", "min_pack"]], on="sku_id", how="left")


def fit_potential(d: Data, ship: pd.DataFrame, hist_end: pd.Timestamp, seed: int,
                  ka_without_correction: bool = True) -> SimpleNamespace:
    """ship — очищенные отгрузки не позже hist_end."""
    sk = d.skus
    st = rates.pair_stats(ship, hist_end)
    season = rates.seasonal_index(ship, st, sk, hist_end)
    st = rates.add_seasonal_rates(st, sk, season)

    feats = features.Features(d, st, seed, hist_end)
    allp = d.all_pairs()
    F = feats.build(allp)
    n_sku = len(sk)

    def locate(pairs: pd.DataFrame) -> np.ndarray:
        """Номера строк пар в таблице всех пар."""
        return (pairs["outlet_id"].map(feats.oi) * n_sku + pairs["sku_id"].map(feats.si)).to_numpy()

    # 4б: склонность «товар уже стоит»
    stocked = np.zeros(len(allp), dtype=int)
    stocked[locate(st)] = 1
    folds_all = scoring.outlet_folds(allp["outlet_id"], FOLDS, seed)
    meta = enrich(d, allp)
    is_ka = meta["is_key_account"].to_numpy() == 1
    F["propensity"] = model.propensity_oof(F[features.PROPENSITY_FEATURES], meta, stocked, folds_all, seed)

    # 4а: структурная модель на живых парах. L2: на проверке она лучше L1 (0.505 против 0.508)
    live_pos = locate(feats.own.reset_index())
    live_rate = st.set_index(KEYS)["rate_jf"].reindex(feats.own.index).to_numpy()
    m4a = model.fit_structural(F.iloc[live_pos][features.STRUCT_FEATURES], np.log1p(live_rate), seed)
    F["struct"] = m4a.predict(F[features.STRUCT_FEATURES])

    # 4в и прямая модель: обе на всём val, итог — их среднее в логарифмах
    val = enrich(d, d.val)
    Fv = F.iloc[locate(val)].reset_index(drop=True)
    y_log = np.log1p(val["units_per_month"].to_numpy())
    struct = Fv["struct"].to_numpy()
    m4v = model.small_l1(seed).fit(Fv[CORRECTION_FEATURES], y_log - struct)
    mdir = model.direct_l1(seed).fit(Fv[ALL_FEATURES], y_log)
    log_pred = 0.5 * (F["struct"] + m4v.predict(F[CORRECTION_FEATURES])) + 0.5 * mdir.predict(F[ALL_FEATURES])
    if ka_without_correction:
        # В сетях перекоса выбора нет: белое пятно продаёт как пара, где товар стоит (на val факт / 4а ≈ 1.1
        # при 0.5 в рознице). Поправка выучена по рознице, а 18 сетевых пар модели не видны, поэтому в сетях
        # берём структурную модель как есть.
        log_pred = np.where(is_ka, F["struct"], log_pred)
    F["pred"] = np.clip(np.expm1(log_pred), 0, None)

    # оценка потенциала: у живых пар — их ставка, у остальных — прогноз
    potential = F["pred"].to_numpy().copy()
    potential[live_pos] = live_rate

    return SimpleNamespace(
        st=st, season=season, feats=feats, allp=allp, F=F, locate=locate, stocked=stocked, is_ka=is_ka,
        folds_all=folds_all, live_pos=live_pos, live_rate=live_rate, val=val, Fv=Fv, y_log=y_log,
        struct=struct, potential=potential,
    )
