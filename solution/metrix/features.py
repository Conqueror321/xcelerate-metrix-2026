"""Признаки пары «точка × товар».

Главное правило: собственные продажи пары не попадают в её признаки. Для пары, где товар
стоит, все агрегаты точки считаются без этого товара — так же, как они выглядят для белого
пятна. Иначе модель учится на одном распределении признаков, а применяется на другом.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import DAYS_PER_MONTH, HIST_END, HIST_START, KEYS, Data

LAM_OUTLET = 1.0   # сглаживание эффекта точки (в «виртуальных» товарах)
LAM_GROUP = 2.0    # сглаживание эффекта точки в группе к общему эффекту точки
LAM_CELL = 10.0    # сглаживание эффектов «тип × товар», «район × товар» и т. п.
TWO_WAY_ITERS = 20
ALS_RANK, ALS_REG, ALS_ITERS, ALS_FOLDS = 4, 3.0, 15, 5
REORDER_DAYS = 60  # окно «повторный заказ после постановки»
OLD_OUTLET_AGE = 999.0
DEAD = ["stalled", "single_old", "returned"]  # товар завозили, но он не идёт

CELLS = {
    "eff_type_sku": ["type", "sku_id"],
    "eff_district_sku": ["district", "sku_id"],
    "eff_district_group": ["district", "group"],
    "eff_locality_sku": ["locality", "sku_id"],
}
PASSPORT = ["type_c", "locality_c", "district_c", "group_c", "sku_c", "area_m2", "checkouts",
            "is_key_account", "is_new", "age_days", "price_kzt", "min_pack"]
BEHAVIOUR = ["sku_effect", "outlet_effect", "outlet_group_effect", "n_live", "n_live_group",
             "volume", "volume_group", "breadth", "breadth_group", "dead_share",
             "pen_type_sku", "pen_district_sku", "pen_sku", "rep_coverage"]
# Модель склонности предсказывает сам признак «стоит / не стоит», поэтому ей нельзя давать ничего,
# во что входит статус текущей пары:
#  - агрегаты точки — только без текущего товара (иначе «в точке 0 товаров группы» = пара белая);
#  - проникновение по ячейкам «тип × товар» и т. п. считается внутри model.propensity_oof только
#    по точкам обучающей части (вычитание текущей пары здесь кодировало бы ответ: (C−1)/(n−1) против C/(n−1)).
OUTLET_LOO = ["sku_effect", "outlet_effect", "outlet_group_effect", "n_live", "n_live_group",
              "volume", "volume_group", "breadth", "breadth_group", "dead_share"]
PROPENSITY_FEATURES = PASSPORT + OUTLET_LOO
STRUCT_FEATURES = PASSPORT + BEHAVIOUR + list(CELLS) + ["lowrank", "no_reorder", "propensity"]


def _get(series: pd.Series, *cols: pd.Series) -> np.ndarray:
    """Значения series по ключам из колонок; нет ключа — 0."""
    if len(cols) == 1:
        out = cols[0].map(series).to_numpy(float)
    else:
        out = series.reindex(pd.MultiIndex.from_arrays(cols)).to_numpy(float)
    return np.nan_to_num(out)


def _als(e: np.ndarray, mask: np.ndarray, seed: int) -> np.ndarray:
    """Дозаполнение таблицы низкого ранга только по заполненным клеткам (пустая — «неизвестно»)."""
    rng = np.random.RandomState(seed)
    n, m = e.shape
    u = rng.normal(0, 0.1, (n, ALS_RANK))
    v = rng.normal(0, 0.1, (m, ALS_RANK))
    reg = ALS_REG * np.eye(ALS_RANK)
    em = e * mask
    for _ in range(ALS_ITERS):
        a = np.einsum("om,mr,mq->orq", mask, v, v) + reg
        u = np.linalg.solve(a, (em @ v)[..., None])[..., 0]
        a = np.einsum("om,or,oq->mrq", mask, u, u) + reg
        v = np.linalg.solve(a, (em.T @ u)[..., None])[..., 0]
    return u @ v.T


class Features:
    def __init__(self, d: Data, st: pd.DataFrame, seed: int, hist_end: pd.Timestamp = HIST_END) -> None:
        o, sk = d.outlets, d.skus
        self.outlets, self.skus, self.hist_end = o, sk, hist_end
        self.codes = {c: {v: i for i, v in enumerate(sorted(o[c].unique()))}
                      for c in ("type", "locality", "district")}
        self.codes["group"] = {v: i for i, v in enumerate(sorted(sk["group"].unique()))}
        self.codes["sku_id"] = {v: i for i, v in enumerate(sk["sku_id"])}

        pair = st.merge(o[["outlet_id", "type", "district", "locality", "rep_id", "opened_at"]],
                        on="outlet_id").merge(sk[["sku_id", "group"]], on="sku_id")
        live = pair[(pair["status"] == "live") & (pair["rate_jf"] > 0)].copy()
        live["lr"] = np.log1p(live["rate_jf"])

        # --- ставка = общий уровень + эффект товара + эффект точки + остаток
        self.mu = float(live["lr"].mean())
        a = pd.Series(0.0, index=o["outlet_id"])
        for _ in range(TWO_WAY_ITERS):
            b = (live["lr"] - self.mu - live["outlet_id"].map(a)).groupby(live["sku_id"]).mean()
            r = live["lr"] - self.mu - live["sku_id"].map(b)
            g = r.groupby(live["outlet_id"])
            a = (g.sum() / (g.size() + LAM_OUTLET)).reindex(o["outlet_id"], fill_value=0.0)
        self.b = b.reindex(sk["sku_id"], fill_value=0.0)
        live["r"] = live["lr"] - self.mu - live["sku_id"].map(self.b)  # ставка без эффекта товара
        live["e"] = live["r"] - live["outlet_id"].map(a)               # остаток пары
        self.own = live.set_index(KEYS)[["r", "e"]]

        self.sum_o = live.groupby("outlet_id")["r"].agg(["sum", "size"])
        self.sum_og = live.groupby(["outlet_id", "group"])["r"].agg(["sum", "size"])
        self.cells = {name: live.groupby(cols)["e"].agg(["sum", "size"]) for name, cols in CELLS.items()}

        # --- дозаполнение остатков: перекрёстно, чтобы клетка не видела саму себя
        oi = pd.Series(np.arange(len(o)), index=o["outlet_id"])
        si = pd.Series(np.arange(len(sk)), index=sk["sku_id"])
        rows, cols = live["outlet_id"].map(oi).to_numpy(), live["sku_id"].map(si).to_numpy()
        e = np.zeros((len(o), len(sk)))
        e[rows, cols] = live["e"].to_numpy()
        mask = np.zeros_like(e)
        mask[rows, cols] = 1.0
        fold = np.random.RandomState(seed).randint(0, ALS_FOLDS, len(live))
        cv = np.zeros(len(live))
        for f in range(ALS_FOLDS):
            m = mask.copy()
            hold = fold == f
            m[rows[hold], cols[hold]] = 0.0
            cv[hold] = _als(e, m, seed)[rows[hold], cols[hold]]
        self.lowrank_cv = pd.Series(cv, index=self.own.index)
        self.lowrank_full = _als(e, mask, seed)
        self.oi, self.si = oi, si

        # --- объём и ширина ассортимента: по всем парам, где были отгрузки
        self.any = pair.set_index(KEYS)[["net_units", "status"]]
        self.life = (hist_end - pair.groupby("outlet_id")["first"].min()).dt.days + 1
        self.units_o = pair.groupby("outlet_id")["net_units"].sum()
        self.units_og = pair.groupby(["outlet_id", "group"])["net_units"].sum()
        self.count_o = pair.groupby("outlet_id").size()
        self.count_og = pair.groupby(["outlet_id", "group"]).size()
        dead = pair[pair["status"].isin(DEAD)]
        self.dead_o = dead.groupby("outlet_id").size()

        # --- проникновение товара и покрытие у ТП
        self.c_type_sku = pair.groupby(["type", "sku_id"]).size()
        self.c_district_sku = pair.groupby(["district", "sku_id"]).size()
        self.c_sku = pair.groupby("sku_id").size()
        self.c_rep_group = pair.groupby(["rep_id", "group"]).size()
        self.n_type = o.groupby("type").size()
        self.n_district = o.groupby("district").size()
        self.n_rep = o.groupby("rep_id").size()
        self.n_group = sk.groupby("group").size()

        # --- постановки внутри года: доля без повторного заказа за 60 дней, «тип × группа»
        placed = pair[
            pair["opened_at"].isna()
            & (pair["first"] >= HIST_START + pd.Timedelta(days=REORDER_DAYS))
            & (pair["first"] <= hist_end - pd.Timedelta(days=REORDER_DAYS))
        ]
        no_reorder = ~(placed["first_gap"] <= REORDER_DAYS)
        self.no_reorder = no_reorder.groupby([placed["type"], placed["group"]]).mean()
        self.placements = placed.assign(no_reorder=no_reorder)

    def build(self, pairs: pd.DataFrame) -> pd.DataFrame:
        """Признаки для любых пар. Возвращает таблицу в том же порядке строк."""
        p = pairs[KEYS].merge(
            self.outlets[["outlet_id", "type", "district", "locality", "rep_id", "area_m2",
                          "checkouts", "is_key_account", "opened_at"]], on="outlet_id", how="left"
        ).merge(self.skus[["sku_id", "group", "price_kzt", "min_pack"]], on="sku_id", how="left")
        key = pd.MultiIndex.from_arrays([p["outlet_id"], p["sku_id"]])
        oid, sid, grp = p["outlet_id"], p["sku_id"], p["group"]

        own = self.own.reindex(key)
        k = own["r"].notna().to_numpy().astype(float)         # 1, если пара живая и входит в агрегаты
        own_r, own_e = np.nan_to_num(own["r"].to_numpy()), np.nan_to_num(own["e"].to_numpy())
        any_ = self.any.reindex(key)
        k_any = any_["net_units"].notna().to_numpy().astype(float)
        own_units = np.nan_to_num(any_["net_units"].to_numpy())
        own_dead = any_["status"].isin(DEAD).to_numpy().astype(float)

        f = pd.DataFrame(index=p.index)
        for c in ("type", "locality", "district", "group"):
            f[c + "_c"] = p[c].map(self.codes[c]).to_numpy(float)
        f["sku_c"] = sid.map(self.codes["sku_id"]).to_numpy(float)
        f["area_m2"], f["checkouts"] = p["area_m2"].to_numpy(), p["checkouts"].to_numpy()
        f["is_key_account"] = p["is_key_account"].to_numpy(float)
        f["is_new"] = p["opened_at"].notna().to_numpy(float)
        f["age_days"] = (self.hist_end - p["opened_at"]).dt.days.fillna(OLD_OUTLET_AGE).clip(lower=0).to_numpy()
        f["price_kzt"], f["min_pack"] = p["price_kzt"].to_numpy(float), p["min_pack"].to_numpy(float)

        # эффект точки и точки в группе — без текущего товара
        f["sku_effect"] = sid.map(self.b).to_numpy()
        n_o = _get(self.sum_o["size"], oid) - k
        outlet = (_get(self.sum_o["sum"], oid) - own_r) / (n_o + LAM_OUTLET)
        n_og = _get(self.sum_og["size"], oid, grp) - k
        f["outlet_effect"] = outlet
        f["outlet_group_effect"] = (
            (_get(self.sum_og["sum"], oid, grp) - own_r + LAM_GROUP * outlet) / (n_og + LAM_GROUP)
        )
        f["n_live"], f["n_live_group"] = n_o, n_og

        life = _get(self.life, oid).clip(min=1)
        f["volume"] = np.log1p((_get(self.units_o, oid) - own_units) / life * DAYS_PER_MONTH)
        f["volume_group"] = np.log1p((_get(self.units_og, oid, grp) - own_units) / life * DAYS_PER_MONTH)
        breadth = _get(self.count_o, oid) - k_any
        f["breadth"], f["breadth_group"] = breadth, _get(self.count_og, oid, grp) - k_any
        f["dead_share"] = (_get(self.dead_o, oid) - own_dead) / np.maximum(breadth, 1)

        f["pen_type_sku"] = (_get(self.c_type_sku, p["type"], sid) - k_any) / (_get(self.n_type, p["type"]) - 1)
        f["pen_district_sku"] = (
            (_get(self.c_district_sku, p["district"], sid) - k_any) / (_get(self.n_district, p["district"]) - 1)
        )
        f["pen_sku"] = (_get(self.c_sku, sid) - k_any) / (len(self.outlets) - 1)
        f["rep_coverage"] = (
            (_get(self.c_rep_group, p["rep_id"], grp) - k_any)
            / (_get(self.n_rep, p["rep_id"]) * _get(self.n_group, grp) - 1)
        )

        for name, cols in CELLS.items():
            cell = self.cells[name]
            args = [p[c] for c in cols]
            f[name] = (_get(cell["sum"], *args) - own_e) / (_get(cell["size"], *args) - k + LAM_CELL)

        full = self.lowrank_full[oid.map(self.oi).to_numpy(), sid.map(self.si).to_numpy()]
        cv = self.lowrank_cv.reindex(key).to_numpy()
        f["lowrank"] = np.where(np.isnan(cv), full, cv)
        f["no_reorder"] = _get(self.no_reorder, p["type"], grp)

        # простые суммы эффектов — ступени лестницы без обучения
        f["add_outlet"] = self.mu + f["sku_effect"] + f["outlet_effect"]
        f["add_full"] = (self.mu + f["sku_effect"] + f["outlet_group_effect"]
                         + f["eff_type_sku"] + f["eff_district_sku"])
        # дозаполнение обучено на остатке после эффектов точки и товара, поэтому прибавляется к ним,
        # а не к add_full: иначе эффекты группы и ячеек учитывались бы дважды
        f["add_lowrank"] = f["add_outlet"] + f["lowrank"]
        return f
