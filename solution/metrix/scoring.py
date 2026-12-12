"""Локальный счётчик: те же показатели, что у организаторов, насколько их можно посчитать на val."""
from __future__ import annotations

import numpy as np
import pandas as pd


def log_mae(pred, y) -> float:
    """Ошибка S1: средняя абсолютная по ln(1 + штуки)."""
    pred = np.clip(np.asarray(pred, float), 0, None)
    return float(np.mean(np.abs(np.log1p(pred) - np.log1p(np.asarray(y, float)))))


def self_check(pred, y) -> dict:
    """Показатели из стартового ноутбука."""
    y = np.asarray(y, float)
    pred = np.clip(np.asarray(pred, float), 0, None)
    err = log_mae(pred, y)
    pos = y > 0
    return {
        "ошибка": round(err, 4),
        "в разах": round(float(np.exp(err)), 3),
        "WAPE": round(float(np.abs(pred - y).sum() / y.sum()), 3),
        "±30%": round(float((np.abs(pred[pos] - y[pos]) <= 0.3 * y[pos]).mean()), 3),
        "прогноз/факт": round(float(pred.sum() / y.sum()), 2),
    }


def points(err: float, base_err: float) -> float:
    """Шкала организаторов: 0 — базовое решение, 100 — нулевая ошибка."""
    return round(100.0 * (base_err - err) / base_err, 1)


def placement_value(y, price, min_pack) -> np.ndarray:
    """Правило S3 для одной строки new.

    Продала бы партию за два месяца → выручка за месяц; иначе → минус стоимость партии.
    """
    y, price, min_pack = (np.asarray(a, float) for a in (y, price, min_pack))
    return np.where(2 * y >= min_pack, y * price, -min_pack * price)


def s2_proxy(sku, category, potential, in_test, val_pos, y) -> float:
    """Приближение S2: пара прогнозируется медианой потенциала своей категории.

    Медиана — по всем парам «товар × категория», кроме test_pairs, как у организаторов.
    Настоящий потенциал нам неизвестен, вместо него — наша оценка: ставка у стоящих пар,
    прогноз у остальных. Ошибка считается на val_pairs.
    """
    frame = pd.DataFrame({"sku": sku, "cat": category, "pot": potential})
    med = frame[~np.asarray(in_test)].groupby(["sku", "cat"])["pot"].median()
    sku_med = frame.groupby("sku")["pot"].median()
    v = frame.iloc[val_pos]
    pred = med.reindex(pd.MultiIndex.from_arrays([v["sku"], v["cat"]])).to_numpy()
    pred = np.where(np.isnan(pred), v["sku"].map(sku_med).to_numpy(), pred)
    return log_mae(pred, y)


def outlet_folds(outlet_ids, k: int, seed: int) -> np.ndarray:
    """Номер части для каждой строки; точка целиком попадает в одну часть."""
    ids = np.asarray(outlet_ids)
    unique = np.sort(np.unique(ids))
    perm = np.random.RandomState(seed).permutation(len(unique))
    fold_of = dict(zip(unique[perm], np.arange(len(unique)) % k))
    return np.array([fold_of[o] for o in ids])


def s3_proxy(df: pd.DataFrame, score_col: str, k: int) -> float:
    """Сумма S3, если каждому ТП дать k лучших по score проверочных пар (только с score > 0).

    df: rep_id, units_per_month, price_kzt, min_pack и колонка со score.
    Это приближение: настоящий план выбирает из всех белых пятен, а не из val.
    """
    value = placement_value(df["units_per_month"], df["price_kzt"], df["min_pack"])
    d = df.assign(_value=value)
    d = d[d[score_col] > 0].sort_values(score_col, ascending=False)
    return float(d.groupby("rep_id").head(k)["_value"].sum())
