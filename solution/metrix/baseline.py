"""Базовое решение из starter.ipynb — точка отсчёта «0 баллов».

Логика повторена один в один, чтобы локальные баллы считались от той же базы,
что и у организаторов. Ничего здесь не улучшаем.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import HIST_END, KEYS, SHIP


class Baseline:
    def __init__(self, ship: pd.DataFrame, outlets: pd.DataFrame) -> None:
        s = ship.drop_duplicates(["doc_id", "sku_id", "units", "doc_type"])
        sales = s[(s["doc_type"] == SHIP) & (s["units"] > 0)]
        g = sales.groupby(KEYS)
        st = pd.DataFrame({"first": g["date"].min(), "last": g["date"].max(), "n_ship": g.size()})
        st["units"] = s.groupby(KEYS)["units"].sum().reindex(st.index).clip(lower=0)
        months = (
            (HIST_END.year - st["first"].dt.year) * 12
            + (HIST_END.month - st["first"].dt.month) + 1
        )
        st["q"] = st["units"] / months.clip(lower=1)
        self.st = st.reset_index()

        o = outlets.set_index("outlet_id")
        self.category = pd.Series(
            np.where(o["is_key_account"] == 1, "KA", o["type"]), index=o.index, name="category"
        )
        stocked = self.st[self.st["n_ship"] >= 2].copy()
        stocked["category"] = stocked["outlet_id"].map(self.category)
        self.rate = stocked.groupby(["sku_id", "category"])["q"].median()
        self.sku_median = stocked.groupby("sku_id")["q"].median()

    def predict(self, pairs: pd.DataFrame) -> np.ndarray:
        cat = pairs["outlet_id"].map(self.category)
        key = pd.MultiIndex.from_arrays([pairs["sku_id"], cat])
        rate = self.rate.reindex(key).to_numpy()
        fallback = pairs["sku_id"].map(self.sku_median).to_numpy()
        return np.nan_to_num(np.where(np.isnan(rate), fallback, rate), nan=0.0)
