"""Модели: склонность (4б), структурная на стоящих парах (4а), поправка на val (4в)."""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

# Требование организаторов для LightGBM: фиксированный seed, deterministic=True, num_threads.
FIXED = dict(deterministic=True, force_row_wise=True, num_threads=4, verbose=-1)


# Проникновение товара по ячейкам: доля точек ячейки, где товар стоит.
PENETRATION = {
    "pen_type_sku_fold": ["type", "sku_id"],
    "pen_district_sku_fold": ["district", "sku_id"],
    "pen_sku_fold": ["sku_id"],
    "rep_coverage_fold": ["rep_id", "group"],
}


def propensity_oof(x: pd.DataFrame, cells: pd.DataFrame, stocked: np.ndarray,
                   folds: np.ndarray, seed: int) -> np.ndarray:
    """Вероятность «товар в точке уже стоит» — для каждой пары моделью, не видевшей её точку.

    cells: type, district, sku_id, rep_id, group — по ним считается проникновение.
    Проникновение берётся только по точкам обучающей части, поэтому статус проверяемой пары
    в её признаки не попадает.
    """
    out = np.zeros(len(x))
    label = pd.Series(stocked, index=x.index, dtype=float)
    for f in np.unique(folds):
        tr, te = folds != f, folds == f
        xf = x.copy()
        for name, cols in PENETRATION.items():
            rate = label[tr].groupby([cells.loc[tr, c] for c in cols]).mean()
            key = cells[cols[0]] if len(cols) == 1 else pd.MultiIndex.from_frame(cells[cols])
            xf[name] = rate.reindex(key).fillna(label[tr].mean()).to_numpy()
        m = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.06, num_leaves=31,
                               min_child_samples=50, colsample_bytree=0.8, seed=seed, **FIXED)
        m.fit(xf[tr], stocked[tr])
        out[te] = m.predict_proba(xf[te])[:, 1]
    return out


def fit_structural(x: pd.DataFrame, y_log: np.ndarray, seed: int, objective: str = "l2") -> lgb.LGBMRegressor:
    """4а: ln(1 + ставка) живых пар — «сколько продавала бы пара, если бы товар стоял»."""
    m = lgb.LGBMRegressor(objective=objective, n_estimators=500, learning_rate=0.03, num_leaves=31,
                          min_child_samples=40, colsample_bytree=0.8, reg_lambda=5.0,
                          seed=seed, **FIXED)
    return m.fit(x, y_log)


def small_l1(seed: int) -> lgb.LGBMRegressor:
    """4в: малая поправка остатка на val. Мелкие деревья и сильная регуляризация — меток всего 2 000."""
    return lgb.LGBMRegressor(objective="l1", n_estimators=250, learning_rate=0.03, num_leaves=4,
                             min_child_samples=40, colsample_bytree=0.8, reg_lambda=10.0,
                             seed=seed, **FIXED)


def direct_l1(seed: int) -> lgb.LGBMRegressor:
    """Соперник: прямая модель на val со всеми признаками."""
    return lgb.LGBMRegressor(objective="l1", n_estimators=400, learning_rate=0.03, num_leaves=8,
                             min_child_samples=25, colsample_bytree=0.7, reg_lambda=5.0,
                             seed=seed, **FIXED)


def cv_predict(make, x: pd.DataFrame, target: np.ndarray, folds: np.ndarray) -> np.ndarray:
    """Прогноз вне обучения: каждая часть предсказывается моделью, обученной на остальных."""
    out = np.zeros(len(x))
    for f in np.unique(folds):
        tr, te = folds != f, folds == f
        out[te] = make().fit(x[tr], target[tr]).predict(x[te])
    return out
