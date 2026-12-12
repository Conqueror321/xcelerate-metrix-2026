"""Очистка отгрузок: дубли и три вида ошибок количества.

Количество восстанавливается по сумме документа: у нормальных строк
сумма / (штуки × цена) лежит в узком коридоре (скидка ~3.5%), поэтому
строка вне коридора — ошибка в штуках, а не в деньгах.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import RETURN

RATIO_LOW, RATIO_HIGH = 0.5, 1.5      # границы «цена за штуку / прайс», вне которых штуки считаем ошибкой
NORMAL_LOW, NORMAL_HIGH = 0.85, 1.05  # коридор нормальных строк, по ним оцениваем скидку
TENTH_TOLERANCE = 0.08                # допуск при проверке «штуки // 10» по сумме


def clean_shipments(ship: pd.DataFrame, skus: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Возвращает очищенные строки и счётчики исправлений для method.md."""
    n_raw = len(ship)
    s = ship.drop_duplicates().merge(
        skus[["sku_id", "price_kzt", "min_pack"]], on="sku_id", how="left"
    )
    n_dup = n_raw - len(s)

    units = s["units"].abs().to_numpy(float)
    amount = s["amount_kzt"].abs().to_numpy(float)
    price = s["price_kzt"].to_numpy(float)
    pack = s["min_pack"].to_numpy(float)

    has_amount = amount > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = amount / (units * price)
    normal = (ratio > NORMAL_LOW) & (ratio < NORMAL_HIGH)
    discount = float(np.median(ratio[normal]))

    implied = amount / (price * discount)                      # штуки, восстановленные по сумме
    by_pack = np.maximum(1.0, np.round(implied / pack)) * pack  # округление до целых партий
    tenth = np.floor(units / 10)                               # «приписанная цифра»: 242 → 24

    kind = np.select(
        [~has_amount, units == 0, ratio < RATIO_LOW, ratio > RATIO_HIGH],
        ["ok", "zero", "x10", "low"],
        default="ok",
    )
    tenth_ok = (kind == "x10") & (np.abs(tenth - implied) <= TENTH_TOLERANCE * implied)
    fixed = np.where(kind == "ok", units, np.where(tenth_ok, tenth, by_pack))

    sign = np.where(s["doc_type"].to_numpy() == RETURN, -1.0, 1.0)
    out = s[["doc_id", "date", "outlet_id", "sku_id", "doc_type", "amount_kzt"]].copy()
    out["units"] = sign * fixed
    out["fix"] = kind
    out = out[out["units"] != 0].reset_index(drop=True)  # строки без штук и без суммы восстановить нечем

    report = {
        "строк в выгрузке": n_raw,
        "полных дублей": n_dup,
        "штуки завышены в 10 раз": int((kind == "x10").sum()),
        "в штуках 1–2 вместо партий": int((kind == "low").sum()),
        "штуки = 0, восстановлены по сумме": int((kind == "zero").sum()),
        "строк возвратов": int((s["doc_type"] == RETURN).sum()),
        "типичная скидка": round(discount, 4),
        "строк после очистки": len(out),
    }
    return out, report
