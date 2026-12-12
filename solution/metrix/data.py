"""Загрузка данных кейса и общие константы."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

HIST_START = pd.Timestamp("2025-12-01")  # первый день истории
HIST_END = pd.Timestamp("2026-11-29")    # последний день истории
SHIP, RETURN = "отгрузка", "возврат"
KEYS = ["outlet_id", "sku_id"]
DAYS_PER_MONTH = 30.4375


@dataclass(frozen=True)
class Data:
    outlets: pd.DataFrame
    skus: pd.DataFrame
    reps: pd.DataFrame
    ship: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame

    def all_pairs(self) -> pd.DataFrame:
        """Все 120 000 пар «точка × товар» в порядке стартового ноутбука."""
        idx = pd.MultiIndex.from_product(
            [self.outlets["outlet_id"], self.skus["sku_id"]], names=KEYS
        )
        return idx.to_frame(index=False)


def load(data_dir: str | Path) -> Data:
    d = Path(data_dir)
    return Data(
        outlets=pd.read_csv(d / "outlets.csv", parse_dates=["opened_at"]),
        skus=pd.read_csv(d / "skus.csv"),
        reps=pd.read_csv(d / "reps.csv"),
        ship=pd.read_csv(d / "shipments.csv", parse_dates=["date"]),
        val=pd.read_csv(d / "val_pairs.csv"),
        test=pd.read_csv(d / "test_pairs.csv"),
    )
