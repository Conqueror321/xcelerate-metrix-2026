"""План на месяц для каждого ТП: current, new, do_not_sell."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from .data import DAYS_PER_MONTH, KEYS

MAX_NEW_PER_REP = 15
SAFETY = 1.5  # простое правило для сравнения: прогноз за 2 месяца ≥ 1.5 партии
PLAN_COLS = ["rep_id", "outlet_id", "sku_id", "action", "units", "amount_kzt", "kg", "reason"]
MIN_PRED = 0.05
TWO_MONTHS_DAYS = 61
SUMMER_MONTHS = [7, 8, 9]  # последняя отгрузка в эти месяцы — товар ушёл с полки после летнего сезона
TRAP_P = 0.15  # белое пятно — ловушка, если вероятность продать партию не выше этого
STRONG = 1.15  # множитель, с которого эффект называем в объяснении
KEY_ACCOUNT = "сеть"


def find_traps(white: pd.DataFrame) -> pd.DataFrame:
    """Белые пятна, куда привычное правило «как в похожих точках» советует ставить, а ставить
    не стоит. white: pred, p, base (прогноз базового правила), min_pack."""
    t = white[(2 * white["base"] >= white["min_pack"]) & (white["p"] <= TRAP_P)].copy()
    t["reason"] = (
        "По похожим точкам ждали бы " + np.rint(t["base"]).astype(int).astype(str)
        + " шт/мес, а новая постановка даст около " + np.rint(t["pred"]).astype(int).astype(str)
        + "; вероятность продать партию за 2 месяца — " + (100 * t["p"]).round().astype(int).astype(str) + "%"
    )
    return t[KEYS + ["reason"]]


def risk_features(pred, min_pack, no_reorder, is_ka) -> np.ndarray:
    """Признаки риска: запас прогноза над партией (в логарифмах), доля постановок без
    повторного заказа в ячейке «тип × группа», признак сети."""
    margin = np.log(np.maximum(2 * np.asarray(pred, float), MIN_PRED) / np.asarray(min_pack, float))
    return np.column_stack([margin, np.asarray(no_reorder, float), np.asarray(is_ka, float)])


class SuccessModel:
    """Вероятность «точка продаст хотя бы одну партию за два месяца»."""

    def fit(self, x: np.ndarray, ok: np.ndarray) -> "SuccessModel":
        self.model = LogisticRegression(C=1.0, max_iter=1000).fit(x, ok)
        return self

    def predict(self, x: np.ndarray) -> np.ndarray:
        return self.model.predict_proba(x)[:, 1]


def expected_value(pred, p, price, min_pack, uplift: float) -> np.ndarray:
    """Ожидаемый результат строки new по правилу S3.

    Успех → выручка за месяц (uplift переводит медианный прогноз в средний при успехе),
    провал → минус стоимость партии.
    """
    pred, p, price, min_pack = (np.asarray(a, float) for a in (pred, p, price, min_pack))
    return p * uplift * pred * price - (1 - p) * min_pack * price


def _finish(df: pd.DataFrame, outlets: pd.DataFrame, skus: pd.DataFrame) -> pd.DataFrame:
    """Целые штуки; тенге и килограммы — строго units × цена и units × вес."""
    df = df.merge(outlets[["outlet_id", "rep_id"]], on="outlet_id").merge(
        skus[["sku_id", "price_kzt", "weight_kg"]], on="sku_id"
    )
    df["units"] = df["units"].astype(int)
    df["amount_kzt"] = df["units"] * df["price_kzt"]
    df["kg"] = (df["units"] * df["weight_kg"]).round(3)
    return df[PLAN_COLS]


def _why(w: pd.DataFrame) -> np.ndarray:
    """Одна фраза, почему товар — в эту точку. w: type, group_strength, type_strength, n_live_group."""
    og, ts = w["group_strength"].round(1).astype(str).to_numpy(), w["type_strength"].round(1).astype(str).to_numpy()
    first = np.select(
        [w["type"].to_numpy() == KEY_ACCOUNT,
         w["n_live_group"].to_numpy() == 0, w["group_strength"].to_numpy() >= STRONG,
         w["group_strength"].to_numpy() <= 1 / STRONG],
        ["в сетях новый товар продаётся как уже стоящий (перекоса выбора нет); эту группу сеть продаёт в " + og
         + " раза больше обычной точки",
         "товаров этой группы в точке пока нет — оценка по типу точки и району",
         "точка сильна в этой группе товаров: продаёт её в " + og + " раза лучше средней",
         "в этой группе точка слабее средней (×" + og + "), но товар для неё подходит"],
        default="по этой группе товаров точка близка к средней",
    )
    second = np.where(
        w["type_strength"].to_numpy() >= STRONG,
        "; в точках типа «" + w["type"].to_numpy() + "» товар идёт в " + ts + " раза лучше обычного", "",
    )
    return first + second


def select_new(white: pd.DataFrame, per_outlet: int | None = None) -> pd.DataFrame:
    """До 15 белых пятен на ТП с наибольшей положительной ожидаемой выгодой.

    white: rep_id, outlet_id, sku_id, ev. per_outlet — необязательный предел строк на одну точку.
    """
    w = white[white["ev"] > 0].sort_values(["ev", "outlet_id", "sku_id"], ascending=[False, True, True])
    if per_outlet is not None:
        w = w.groupby("outlet_id").head(per_outlet)
    return w.groupby("rep_id").head(MAX_NEW_PER_REP)


def stuck_pairs(st: pd.DataFrame, skus: pd.DataFrame, seasonal: tuple[str, ...] = ()) -> pd.DataFrame:
    """Товар завезли, а он не движется.

    Порог организаторов — «одна партия за два месяца». Последняя отгрузка в N партий при таком
    темпе закончилась бы за 61·N дней. Если с неё прошло больше, а нового заказа нет — точка
    продаёт медленнее порога. seasonal — группы с летним сезоном: им причина «вернуться к маю».
    """
    d = st[st["status"].isin(["stalled", "single_old", "returned"])].merge(
        skus[["sku_id", "min_pack", "group"]], on="sku_id"
    )
    d["cover_days"] = TWO_MONTHS_DAYS * d["last_units"] / d["min_pack"]
    d = d[(d["pause"] > d["cover_days"]) | (d["status"] == "returned")].copy()
    # Затухание сезонного товара после лета — пауза, а не отказ: проверка на прошлом показала, что
    # такие пары молчат, пока длится несезон, и возвращаются с сезоном. Решение на зиму то же, причина другая.
    summer = ((d["status"] == "stalled") & d["last"].dt.month.isin(SUMMER_MONTHS)
              & d["group"].isin(list(seasonal)))
    d["reason"] = np.select(
        [d["status"] == "returned", summer, d["status"] == "stalled", d["n_ship"] > 1],
        ["Товар вернули: возвраты покрыли все отгрузки",
         "Сезонный спрос: заказы прекратились после лета (" + d["pause"].astype(str) + " дн. назад). Зимой не ставить, вернуться к маю",
         "Заказы шли и прекратились " + d["pause"].astype(str) + " дн. назад; последний завоз за это время не распродан",
         "Отгрузки только на старте, последняя " + d["pause"].astype(str) + " дн. назад, дальше заказов не было"],
        default="Одна отгрузка " + d["pause"].astype(str) + " дн. назад, повторного заказа не было",
    )
    return d[KEYS + ["reason"]]


def build_plan(
    st: pd.DataFrame, white: pd.DataFrame, traps: pd.DataFrame, outlets: pd.DataFrame, skus: pd.DataFrame,
    seasonal: tuple[str, ...] = (),
) -> pd.DataFrame:
    """st — статистика пар с отгрузками; white — белые пятна: rep_id, pred (шт/мес), p (вероятность
    успеха), ev (ожидаемый результат по правилу S3, ₸); traps — белые пятна-ловушки с reason."""
    # do_not_sell: товар не движется + ловушки среди белых пятен
    dead = pd.concat([stuck_pairs(st, skus, seasonal), traps[KEYS + ["reason"]]], ignore_index=True)
    dead["units"] = 0
    dead["action"] = "do_not_sell"

    # current: пары с живыми отгрузками, ожидание на декабрь
    cur = st[st["status"].isin(["live", "single_recent"])].copy()
    fresh_rate = cur["net_units"] * DAYS_PER_MONTH / (cur["life"] + 14).clip(lower=30)
    cur["units"] = np.maximum(1, np.rint(cur["rate_dec"].fillna(fresh_rate)))
    cur["action"] = "current"
    cur["reason"] = np.where(
        cur["status"] == "live", "Регулярные заказы, темп с поправкой на декабрь",
        "Свежая постановка: первая отгрузка меньше месяца назад",
    )

    # new: до 15 белых пятен на ТП с наибольшей положительной ожидаемой выгодой
    new = select_new(white).drop(columns="rep_id").copy()
    new["units"] = np.maximum(1, np.rint(new["pred"]))
    new["action"] = "new"
    new["reason"] = (
        "В точках типа «" + new["type"] + "», где товар стоит, — " + np.rint(new["base"]).astype(int).astype(str)
        + " шт/мес; у новой постановки ждём " + new["units"].astype(int).astype(str)
        + " шт/мес; риск не продать партию за 2 месяца — " + (100 * (1 - new["p"])).round().astype(int).astype(str)
        + "%. Почему: " + _why(new)
    )

    cols = KEYS + ["action", "units", "reason"]
    plan = pd.concat([cur[cols], new[cols], dead[cols]], ignore_index=True)
    return _finish(plan, outlets, skus)


def check_plan(plan: pd.DataFrame, outlets: pd.DataFrame, skus: pd.DataFrame,
               shipped: set, val_pairs: set) -> None:
    """Проверки формата и правил организаторов. Падает, если что-то нарушено."""
    assert plan["action"].isin(["current", "new", "do_not_sell"]).all()
    new = plan[plan["action"] == "new"]
    assert new.groupby("rep_id").size().max() <= MAX_NEW_PER_REP, "больше 15 new на ТП"
    owner = outlets.set_index("outlet_id")["rep_id"]
    assert (plan["outlet_id"].map(owner) == plan["rep_id"]).all(), "точка чужого ТП"
    pairs = set(zip(new["outlet_id"], new["sku_id"]))
    assert not pairs & shipped, "new: товар уже отгружался"
    assert not pairs & val_pairs, "new: пара из val_pairs"
    assert not plan.duplicated(KEYS).any(), "пара встречается в плане дважды"
    sk = skus.set_index("sku_id")
    assert (plan["amount_kzt"] == plan["units"] * plan["sku_id"].map(sk["price_kzt"])).all()
    assert np.allclose(plan["kg"], plan["units"] * plan["sku_id"].map(sk["weight_kg"]), atol=5e-4)
