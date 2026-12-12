"""Простые ступени лестницы «простое → сложное».

Ступень 1 — таблица ставок «товар × тип точки» по живым парам (очищенные данные, сезон янв–фев).
Ступень 2 — та же таблица + поправка на перекос выбора: сдвиг в логарифмах по «группа × тип».
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_CELL = 15     # меньше стольких проверочных пар в ячейке — берём поправку уровнем выше
TYPE_SHRINK = 20  # поправка по типу точки весит n / (n + 20)


class RateTable:
    """Медиана ставки по «товар × тип точки» среди живых пар."""

    def __init__(self, st: pd.DataFrame, outlets: pd.DataFrame, col: str = "rate_jf") -> None:
        live = st[(st["status"] == "live") & st[col].notna()].merge(
            outlets[["outlet_id", "type"]], on="outlet_id"
        )
        self.cell = live.groupby(["sku_id", "type"])[col].median()
        self.sku = live.groupby("sku_id")[col].median()

    def predict(self, pairs: pd.DataFrame) -> np.ndarray:
        """pairs: sku_id, type."""
        key = pd.MultiIndex.from_arrays([pairs["sku_id"], pairs["type"]])
        cell = self.cell.reindex(key).to_numpy()
        sku = pairs["sku_id"].map(self.sku).to_numpy()
        return np.nan_to_num(np.where(np.isnan(cell), sku, cell), nan=0.0)


class LogShift:
    """Поправка на перекос выбора: медианный сдвиг ln(1+факт) − ln(1+ставка).

    Медиана — потому что S1 считает абсолютную ошибку в логарифмах.
    """

    def fit(self, df: pd.DataFrame, resid: np.ndarray) -> "LogShift":
        """df: group, type."""
        d = df[["group", "type"]].assign(resid=resid)
        cell = d.groupby(["group", "type"])["resid"].agg(["median", "size"])
        self.cell = cell.loc[cell["size"] >= MIN_CELL, "median"]
        self.group = d.groupby("group")["resid"].median()
        self.overall = float(d["resid"].median())
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        key = pd.MultiIndex.from_arrays([df["group"], df["type"]])
        cell = self.cell.reindex(key).to_numpy()
        group = df["group"].map(self.group).to_numpy()
        shift = np.where(np.isnan(cell), group, cell)
        return np.nan_to_num(shift, nan=self.overall)


class TypeShift:
    """Последняя поправка: остаток по типу точки, сжатый к нулю тем сильнее, чем меньше пар.

    Нужна сетям: у них своя шкала и всего 18 проверочных пар, деревья их не выделяют.
    """

    def fit(self, types: pd.Series, resid: np.ndarray) -> "TypeShift":
        g = pd.Series(resid).groupby(types.to_numpy())
        self.shift = g.median() * g.size() / (g.size() + TYPE_SHRINK)
        return self

    def predict(self, types: pd.Series) -> np.ndarray:
        return np.nan_to_num(types.map(self.shift).to_numpy(float))


def apply_shift(base: np.ndarray, shift: np.ndarray) -> np.ndarray:
    return np.clip(np.expm1(np.log1p(base) + shift), 0, None)
