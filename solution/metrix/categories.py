"""Категории точек по каждому товару.

Организаторы прогнозируют пару медианой настоящего потенциала её категории, а медиану берут
по всем точкам категории — и по тем, где товар стоит, и по белым пятнам. Оценивают на белых.
Поэтому категория — это уровень потенциала, а границы уровней режутся по белым пятнам.
"""
from __future__ import annotations

import numpy as np

KA = "KA"        # ключевые клиенты (сети) — своя шкала
IN_STOCK = "IN"  # товар в точке уже стоит
LLOYD_ITERS = 50


def lloyd_edges(x: np.ndarray, k: int) -> np.ndarray:
    """Границы k уровней, минимизирующие сумму |x − медиана уровня| (одномерные k-медианы)."""
    x = np.sort(x)
    edges = np.quantile(x, np.arange(1, k) / k)
    for _ in range(LLOYD_ITERS):
        b = np.searchsorted(edges, x, side="right")
        med = np.array([np.median(x[b == i]) if (b == i).any() else np.nan for i in range(k)])
        new = (med[:-1] + med[1:]) / 2  # граница — посередине между медианами соседних уровней
        new = np.where(np.isnan(new), edges, new)
        if np.allclose(new, edges):
            break
        edges = new
    return edges


def assign(sku: np.ndarray, potential: np.ndarray, stocked: np.ndarray, is_ka: np.ndarray,
           k: int, fit: str = "white", separate_stocked: bool = False) -> np.ndarray:
    """Категория каждой пары: уровень потенциала по своему товару, сети — отдельно.

    fit: «white» — границы уровней режутся по белым пятнам, «all» — по всем парам.
    """
    fit_mask = (stocked == 0) if fit == "white" else np.ones(len(sku), dtype=bool)
    cat = tiers(sku, np.log1p(potential), fit_mask & ~is_ka, k)
    if separate_stocked:
        cat[stocked == 1] = IN_STOCK
    cat[is_ka] = KA
    return cat


def tiers(sku: np.ndarray, log_pot: np.ndarray, fit_mask: np.ndarray, k: int) -> np.ndarray:
    """Уровни T1 (низкий) … Tk (высокий) отдельно по каждому товару.

    fit_mask — по каким парам режутся границы; уровень присваивается всем парам товара.
    """
    out = np.empty(len(sku), dtype=object)
    for s in np.unique(sku):
        m = sku == s
        edges = lloyd_edges(log_pot[m & fit_mask], k)
        b = np.searchsorted(edges, log_pot[m], side="right")
        out[m] = [f"T{i + 1}" for i in b]
    return out
