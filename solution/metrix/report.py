"""Материалы для жюри: method.md, портреты категорий, карточки ТП, сводка супервайзеров.

Все цифры берутся из того же запуска, что и файлы ответа, — расхождений с кодом быть не может.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import plan as plan_mod
from . import rates
from .data import KEYS, SHIP

TIER_NAMES = {"T1": "минимальный", "T2": "низкий", "T3": "ниже среднего", "T4": "средний",
              "T5": "высокий", "T6": "лидеры продаж", "KA": "сети"}
BIG_FORMATS = ["сеть", "супермаркет"]
CHOCOLATE = "Шоколад плиточный"  # группа с зимним сезоном: на ней проверяем сезонную паузу
THIN_HISTORY = 3                 # столько живых товаров в точке и меньше — «истории почти нет»


def money(x: float) -> str:
    return f"{int(round(x)):,}".replace(",", " ")


def md_table(df: pd.DataFrame) -> str:
    head = "| " + " | ".join(str(c) for c in df.columns) + " |"
    sep = "| " + " | ".join("---" for _ in df.columns) + " |"
    rows = ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, sep, *rows])


def backtest_stuck(clean: pd.DataFrame, skus: pd.DataFrame, cut: pd.Timestamp, end: pd.Timestamp) -> dict:
    """Правило «товар не движется» на прошлом: применяем на дату cut, смотрим факт до end.

    «Ожила» — пара после cut отгружалась в темпе не ниже «партия за два месяца».
    Затухшие пары считаем только по шоколаду: это группа, у которой сезон виден в истории дважды.
    """
    st = rates.pair_stats(clean[clean["date"] <= cut], hist_end=cut)
    stuck = plan_mod.stuck_pairs(st, skus).merge(st[KEYS + ["status"]], on=KEYS)
    later = clean[(clean["date"] > cut) & (clean["date"] <= end) & (clean["doc_type"] == SHIP)]
    after = later.groupby(KEYS)["units"].sum().rename("after").reset_index()
    m = stuck.merge(after, on=KEYS, how="left").merge(skus[["sku_id", "min_pack", "group"]], on="sku_id")
    m["after"] = m["after"].fillna(0.0)
    m["revived"] = m["after"] >= m["min_pack"] * (end - cut).days / plan_mod.TWO_MONTHS_DAYS
    single = m[m["status"] == "single_old"]
    stalled = m[(m["status"] == "stalled") & (m["group"] == CHOCOLATE)]
    return {
        "одна отгрузка, пар": len(single), "одна отгрузка, ожили": float(single["revived"].mean()),
        "шоколад затих, пар": len(stalled), "шоколад затих, ожили": float(stalled["revived"].mean()),
        "потерянный объём": float(m["after"].sum() / later["units"].sum()),
    }


def opening_spike(clean: pd.DataFrame, outlets: pd.DataFrame, hist_end: pd.Timestamp) -> dict:
    """Завоз новой точки: во сколько раз первые две недели отгрузок выше установившегося уровня.

    Считаем по недавно открытым точкам, у которых есть хотя бы 56 дней истории.
    """
    s = clean[clean["doc_type"] == SHIP].merge(outlets[["outlet_id", "opened_at"]], on="outlet_id")
    s = s[s["opened_at"].notna()]
    first = s.groupby("outlet_id")["date"].transform("min")
    s = s[(hist_end - first).dt.days >= 56].assign(day=(s["date"] - first).dt.days)
    win = pd.cut(s["day"], [-1, 13, 27, 41, 55], labels=["start", "w2", "steady", "w4"])
    t = s.groupby(["outlet_id", win], observed=True)["units"].sum().unstack().dropna()
    n_sku = s.groupby(["outlet_id", win], observed=True)["sku_id"].nunique().unstack().dropna()
    return {"точек": len(t), "завоз к обычному": float((t["start"] / t["steady"]).median()),
            "товаров на старте": float(n_sku["start"].median()), "товаров потом": float(n_sku["steady"].median())}


def category_portrait(pairs: pd.DataFrame, sku_id: str) -> pd.DataFrame:
    """Портрет каждой категории одного товара: сколько точек, какой оборот группы, точка-пример.

    Пример — белое пятно из середины категории с оборотом группы, ближайшим к медиане категории.
    """
    p = pairs[pairs["sku_id"] == sku_id]
    rows = []
    for cat, g in sorted(p.groupby("category"), key=lambda kv: (kv[0] == "KA", kv[0])):  # сети — последней строкой
        lo, hi = g["potential"].quantile([0.05, 0.95])
        turnover = g["group_turnover"].median()
        mid = g[g["potential"].between(*g["potential"].quantile([0.25, 0.75]))]
        cand = mid[mid["white"]] if mid["white"].any() else mid
        ex = cand.iloc[(cand["group_turnover"] - turnover).abs().argsort().iloc[0]]
        types = g["type"].value_counts(normalize=True).head(2)
        rows.append({
            "Категория": f"{cat} «{TIER_NAMES.get(cat, cat)}»",
            "Точек": len(g),
            "Кто внутри": ", ".join(f"{t} {round(100 * s)}%" for t, s in types.items()),
            "Оборот группы в точке": int(round(turnover)),
            "Товар даёт": f"{lo:.0f}–{hi:.0f}",
            "Точка-пример": f"{ex['outlet_id']}, {ex['type']}: оборот {ex['group_turnover']:.0f}, товар {ex['potential']:.0f}",
            # организаторы: «категорию на защите нужно объяснить одной фразой»
            "Одной фразой": (
                f"сети — своя шкала: товар продаёт {lo:.0f}–{hi:.0f} шт/мес" if cat == "KA" else
                f"точки, где товар продаёт или продал бы {lo:.0f}–{hi:.0f} шт/мес; оборот его группы в точке около "
                f"{turnover:.0f} шт/мес"),
        })
    return pd.DataFrame(rows)


def biggest_misses(vo: pd.DataFrame, skus: pd.DataFrame, n: int = 3) -> pd.DataFrame:
    """Крупнейшие промахи на val и их причина по простым признакам."""
    v = vo.merge(skus[["sku_id", "name"]], on="sku_id")
    v["err"] = np.abs(np.log1p(v["pred"]) - np.log1p(v["units_per_month"]))
    v = v.sort_values("err", ascending=False).head(n)
    n_group = v["n_live_group"].astype(int).astype(str).to_numpy()
    n_all = v["n_live"].astype(int).astype(str).to_numpy()
    under = (v["pred"] < v["units_per_month"]).to_numpy()
    # причина берётся из признаков пары, а не из общего шаблона: каждую можно проверить по val_oof.csv
    why = np.select(
        [v["units_per_month"].to_numpy() == 0,
         v["n_live_group"].to_numpy() == 0,
         v["n_live"].to_numpy() <= THIN_HISTORY,
         under & (v["outlet_group_effect"].to_numpy() <= 0.1)],
        ["нулевой спрос при живых соседних товарах группы",
         "в точке нет ни одного товара группы",
         "в точке всего " + n_all + " живых товара — истории почти нет",
         "по остальным товарам группы (" + n_group + " шт.) точка не выше средней — выстрелила одна позиция"],
        default="спрос на товар не виден по корзине точки",
    )
    return pd.DataFrame({
        "Точка": v["outlet_id"] + ", " + v["type"], "Товар": v["name"],
        "Факт": v["units_per_month"].round(1), "Прогноз": v["pred"].round(1), "Причина": why,
    })


def _why(reason: pd.Series) -> pd.Series:
    return reason.str.split("Почему: ").str[-1]


def _stuck_by_sku(dns: pd.DataFrame, name: pd.Series, place, top: int) -> pd.DataFrame:
    """Товар без движения, свёрнутый по товару: один дорогой товар не должен занять весь список."""
    s = dns[dns["frozen"].notna()]
    if s.empty:
        return pd.DataFrame()
    g = s.groupby("sku_id").agg(n=("frozen", "size"), total=("frozen", "sum")).nlargest(top, "total")
    worst = s.sort_values("frozen", ascending=False).groupby("sku_id").head(1).set_index("sku_id")
    return pd.DataFrame({
        "Товар": g.index.map(name), "Точек": g["n"].to_numpy(),
        "Завезено и стоит, ₸": g["total"].map(money).to_numpy(),
        "Пример": [f"{place(pd.Series([worst.loc[s, 'outlet_id']])).iloc[0]}: {worst.loc[s, 'reason']}" for s in g.index],
    })


def rep_cards(folder: Path, c: dict) -> None:
    """Одна страница на ТП: что берут, что поставить, куда не продавать."""
    folder.mkdir(parents=True, exist_ok=True)
    pl, pairs, st, sk, o = c["plan"], c["pairs"], c["st"], c["skus"], c["outlets"]
    name = sk.set_index("sku_id")["name"]
    price = sk.set_index("sku_id")["price_kzt"]
    info = o.set_index("outlet_id")
    place = lambda ids: ids + " · " + ids.map(info["type"]) + " · " + ids.map(info["district"])
    frozen = st.assign(frozen=st["last_units"] * st["sku_id"].map(price)).set_index(KEYS)["frozen"]
    base = pairs.set_index(KEYS)["base"]

    for rep in c["reps"].itertuples(index=False):
        p = pl[pl["rep_id"] == rep.rep_id]
        cur, new, dns = (p[p["action"] == a] for a in ("current", "new", "do_not_sell"))
        new = new.assign(type=new["outlet_id"].map(info["type"])).sort_values("amount_kzt", ascending=False)
        lines = [
            f"# ТП {rep.rep_name} ({rep.rep_id}) — план на декабрь 2026", "",
            f"**Уже берут:** {len(cur)} позиций, {money(cur['units'].sum())} шт, "
            f"{money(cur['amount_kzt'].sum())} ₸, {money(cur['kg'].sum())} кг в месяц.",
            f"**Новые постановки:** {len(new)} строк в {new['outlet_id'].nunique()} точках → плюс "
            f"{money(new['units'].sum())} шт и {money(new['amount_kzt'].sum())} ₸ в месяц.",
            f"**Сюда не продавать:** {len(dns)} пар.", "",
        ]
        for title, part in (("сети и супермаркеты", new[new["type"].isin(BIG_FORMATS)]),
                            ("розница", new[~new["type"].isin(BIG_FORMATS)])):
            if part.empty:
                continue
            t = pd.DataFrame({
                "Точка": place(part["outlet_id"]), "Товар": part["sku_id"].map(name),
                "шт/мес": part["units"], "₸/мес": part["amount_kzt"].map(money),
                "Почему": _why(part["reason"]),
            })
            lines += [f"## Поставить: {title}", "", md_table(t), ""]

        mine = pairs[(pairs["rep_id"] == rep.rep_id) & pairs["white"] & (pairs["ev"] > 0)]
        taken = set(zip(new["outlet_id"], new["sku_id"]))
        res = mine[~mine["type"].isin(BIG_FORMATS)]
        res = res[[k not in taken for k in zip(res["outlet_id"], res["sku_id"])]].nlargest(5, "ev")
        if not res.empty:
            t = pd.DataFrame({
                "Точка": place(res["outlet_id"]), "Товар": res["sku_id"].map(name),
                "шт/мес": res["pred"].round().astype(int),
                "Вероятность продать партию": (100 * res["p"]).round().astype(int).astype(str) + "%",
            })
            lines += ["## Резерв: следующие постановки в рознице (в план не вошли)", "", md_table(t), ""]

        d = dns.assign(frozen=frozen.reindex(pd.MultiIndex.from_frame(dns[KEYS])).to_numpy())
        stuck = _stuck_by_sku(d, name, place, top=5)
        if not stuck.empty:
            lines += ["## Сюда не продавать: товар лежит без движения", "", md_table(stuck), ""]
        traps = d[d["frozen"].isna()]
        traps = traps.assign(base=base.reindex(pd.MultiIndex.from_frame(traps[KEYS])).to_numpy())
        traps = traps.assign(tempt=traps["base"] * traps["sku_id"].map(price))
        traps = traps.sort_values("tempt", ascending=False).groupby("sku_id").head(2).head(5)  # не больше двух строк на товар
        if not traps.empty:
            t = pd.DataFrame({
                "Точка": place(traps["outlet_id"]), "Товар": traps["sku_id"].map(name),
                "Почему не ставить": traps["reason"],
            })
            lines += ["## Сюда не продавать: выглядит привлекательно, но не продастся", "", md_table(t), ""]
        (folder / f"{rep.rep_id}.md").write_text("\n".join(lines), encoding="utf-8")


def supervisors(path: Path, c: dict) -> None:
    """Сводка для руководителя группы: суммы по ТП, главные постановки, главные риски."""
    pl, st, sk, o, reps = c["plan"], c["st"], c["skus"], c["outlets"], c["reps"]
    name, price = sk.set_index("sku_id")["name"], sk.set_index("sku_id")["price_kzt"]
    info = o.set_index("outlet_id")
    frozen = st.assign(frozen=st["last_units"] * st["sku_id"].map(price)).set_index(KEYS)["frozen"]
    pl = pl.assign(frozen=frozen.reindex(pd.MultiIndex.from_frame(pl[KEYS])).to_numpy(),
                   type=pl["outlet_id"].map(info["type"]))
    lines = ["# Сводка для супервайзеров — декабрь 2026", ""]
    for sv, group in reps.groupby("supervisor_id"):
        p = pl[pl["rep_id"].isin(group["rep_id"])]
        rows = []
        for rep in group.itertuples(index=False):
            r = p[p["rep_id"] == rep.rep_id]
            new, dns = r[r["action"] == "new"], r[r["action"] == "do_not_sell"]
            rows.append({
                "ТП": f"{rep.rep_name} ({rep.rep_id})",
                "Уже берут, ₸/мес": money(r.loc[r["action"] == "current", "amount_kzt"].sum()),
                "Новые, ₸/мес": money(new["amount_kzt"].sum()),
                "Точек с новыми": new["outlet_id"].nunique(),
                "из них сети и супермаркеты": new.loc[new["type"].isin(BIG_FORMATS), "outlet_id"].nunique(),
                "Без движения, пар": int(dns["frozen"].notna().sum()),
                "Завезено и стоит, ₸": money(dns["frozen"].sum()),
            })
        new = p[p["action"] == "new"].sort_values("amount_kzt", ascending=False).groupby("sku_id").head(1).head(3)
        dns = p[p["action"] == "do_not_sell"]
        risk = dns[dns["frozen"].notna()].groupby("sku_id").agg(n=("frozen", "size"), total=("frozen", "sum")).nlargest(3, "total")
        seasonal = dns["reason"].str.startswith("Сезонный спрос").sum()
        lines += [
            f"## {sv}", "",
            f"Новые постановки: плюс {money(p.loc[p['action'] == 'new', 'amount_kzt'].sum())} ₸ в месяц. "
            f"Завезено и стоит без движения: {money(dns['frozen'].sum())} ₸.", "",
            md_table(pd.DataFrame(rows)), "", "**Главные постановки:**", "",
            *[f"- {r.rep_id}: {name[r.sku_id]} → {r.outlet_id} ({r.type}): {r.units} шт/мес, {money(r.amount_kzt)} ₸"
              for r in new.itertuples(index=False)], "",
            "**Главные риски:**", "",
            *[f"- {name[s]}: без движения в {int(r.n)} точках, завезено на {money(r.total)} ₸" for s, r in risk.iterrows()],
            f"- Сезонная пауза: {int(seasonal)} пар летних товаров затихли после сезона — зимой не ставить, вернуться к маю",
            f"- Ловушки: {int(dns['frozen'].isna().sum())} белых пятен, куда правило «как в похожих точках» советует ставить, "
            f"а продать партию не получится", "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def stress_md(path: Path, c: dict) -> None:
    """Устойчивость плана: что будет, если сетевой прогноз завышен, и сколько стоит предел строк на точку."""
    lines = [
        "# Устойчивость плана новых постановок", "",
        "## Если прогноз для сетей завышен", "",
        "Умножаем прогноз во всех сетях и заново отбираем 15 строк на ТП.", "",
        md_table(c["stress_ka"]), "",
        "## Сколько стоит предел строк на одну точку", "",
        "Ожидаемая выгода плана по нашей оценке; 100% — без предела.", "",
        md_table(c["stress_cap"]), "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


SHORT_GROUP = {"Импульс": "импульс", "Корма для животных": "корма", "Напитки и энергетики": "напитки",
               "Снеки": "снеки", "Шоколад плиточный": "шоколад"}
TYPE_ORDER = ["киоск", "кафе", "АЗС", "магазин у дома", "продуктовый", "супермаркет", "сеть"]  # от малых к большим
CARD_REP = "R01"  # ТП для примера карточки на слайде: Айгерим — имя из примера в case.md


def slides_json(path: Path, c: dict, portrait_sku: str) -> None:
    """Все числа для презентации одним файлом — из того же запуска, что и ответ.

    Презентацию собирает deck/build_deck.js; ни одна цифра на слайдах не вводится руками.
    """
    pl, pairs, st, sk, o, reps, lad = c["plan"], c["pairs"], c["st"], c["skus"], c["outlets"], c["reps"], c["ladder"]
    name, price = sk.set_index("sku_id")["name"], sk.set_index("sku_id")["price_kzt"]
    info, pidx = o.set_index("outlet_id"), pairs.set_index(KEYS)
    key = lambda d: pd.MultiIndex.from_frame(d[KEYS])
    frozen = st.assign(frozen=st["last_units"] * st["sku_id"].map(price)).set_index(KEYS)["frozen"]
    pl = pl.assign(type=pl["outlet_id"].map(info["type"]), frozen=frozen.reindex(key(pl)).to_numpy())
    new, cur, dns = (pl[pl["action"] == a] for a in ("new", "current", "do_not_sell"))
    is_trap = dns["reason"].str.startswith("По похожим точкам")
    kind = np.select(
        [is_trap, dns["reason"].str.startswith("Сезонный спрос"), dns["reason"].str.startswith("Товар вернули"),
         dns["reason"].str.startswith("Заказы шли")],
        ["trap", "seasonal", "returned", "stalled"], default="single")
    big = lambda d: d["type"].isin(BIG_FORMATS)
    rs = c["rule_stats"]

    s1 = {
        "rule_yes_share": rs["rule_yes"] / rs["candidates"], "rule_fail_share": rs["rule_fail_share"],
        "candidates_per_rep": rs["candidates"] / len(reps),
        "new_lines": len(new), "new_units": int(new["units"].sum()), "new_amount": int(new["amount_kzt"].sum()),
        "min_p": float(pidx["p"].reindex(key(new)).min()), "turnover": int(cur["amount_kzt"].sum()),
        "traps": int(is_trap.sum()), "trap_precision": c["trap_precision"], "trap_val_pairs": c["trap_val_pairs"],
        "retail_rule_yes": rs["retail_rule_yes"], "retail_traps": rs["retail_traps"], "trap_pack_cost": rs["trap_pack_cost"],
        "stuck_pairs": int((~is_trap).sum()), "frozen": float(dns["frozen"].sum()), "reps": len(reps),
        "val_fail_share": c["val_fail_share"],
    }

    sel = c["selection"]
    s2 = {
        "bias": {SHORT_GROUP[g]: float(v) for g, v in c["bias"].items()},
        "base_over": float(lad.loc["0. базовое (starter)", "прогноз/факт"]),
        "selection": [{"type": t, "rest": float(sel.loc[(t, False), "ratio"]), "pet": float(sel.loc[(t, True), "ratio"]),
                       "n_rest": int(sel.loc[(t, False), "n"]), "n_pet": int(sel.loc[(t, True), "n"])} for t in TYPE_ORDER],
        "ka_err": list(c["ka_err"]), "ka_share_stocked": c["ka_share_stocked"],
    }

    steps = {"base": "0. базовое (starter)", "clean": "1. таблица ставок: очистка + сезон", "simple": "2. таблица + сдвиг на перекос",
             "additive": "4. + группа, тип×товар, район×товар + сдвиг", "model": c["best"]}
    err = {k: float(lad.loc[v, "ошибка"]) for k, v in steps.items()}
    s3 = {
        "clean": c["clean_report"], "err": err, "times": {k: float(np.exp(v)) for k, v in err.items()},
        "share_simple": (err["base"] - err["simple"]) / (err["base"] - err["model"]),
        "calibration": c["calibration"], "seconds": c["seconds"],
        "ladder": [{"step": k, "err": float(r["ошибка"]), "points": float(r["S1≈"])} for k, r in lad.iterrows()],
    }

    v = c["vo"].assign(e=lambda d: np.abs(np.log1p(d["pred"]) - np.log1p(d["units_per_month"])),
                       b=lambda d: np.abs(np.log1p(d["base"]) - np.log1p(d["units_per_month"])))
    heat = v.groupby(["group", "type"]).agg(ours=("e", "mean"), base=("b", "mean"), n=("e", "size")).reset_index()
    top = v.nlargest(12, "e")
    s4 = {
        "heat": [{"group": SHORT_GROUP[r.group], "type": r.type, "ours": float(r.ours), "base": float(r.base), "n": int(r.n)}
                 for r in heat.itertuples()],
        "by_group": {SHORT_GROUP[g]: {"ours": float(r["наше"]), "base": float(r["базовое"])} for g, r in c["by"]["group"].iterrows()},
        "by_new": {"new": float(c["by"]["is_new"].loc[True, "наше"]), "old": float(c["by"]["is_new"].loc[False, "наше"])},
        "misses": c["misses"].to_dict("records"),
        "top12_groups": {SHORT_GROUP[g]: int(n) for g, n in top["group"].value_counts().items()},
    }

    e = pairs[pairs["sku_id"] == portrait_sku].merge(o[["outlet_id", "area_m2"]], on="outlet_id")
    nk = e[e["category"] != "KA"]
    top_cat = sorted(nk["category"].unique())[-1]
    t6 = nk[nk["category"] == top_cat]
    port = c["portrait"].set_index(c["portrait"]["Категория"].str.split(" ").str[0])
    kiosk = t6[t6["type"] == "киоск"].nlargest(1, "potential").iloc[0]
    s5 = {
        "sku": c["portrait_name"], "phrase": "Категория — это уровень продаж товара в точке: фактический, если товар стоит, и ожидаемый, если нет",
        "tiers": [{"cat": cat, "name": TIER_NAMES[cat], "n": len(g), "area": float(g["area_m2"].median()),
                   "turnover": float(g["group_turnover"].median()), "range": port.loc[cat, "Товар даёт"],
                   "phrase": port.loc[cat, "Одной фразой"], "example": port.loc[cat, "Точка-пример"]}
                  for cat, g in sorted(e.groupby("category"), key=lambda kv: (kv[0] == "KA", kv[0]))],
        "top_mix": [{"type": t, "n": int(n), "share_of_type": float(n / (nk["type"] == t).sum())}
                    for t, n in t6["type"].value_counts().items()],
        "top_n": len(t6), "small_top": int((t6["area_m2"] < 15).sum()),
        "big_bottom": int((nk["category"].isin(["T1", "T2"]) & (nk["area_m2"] >= 100)).sum()),
        "kiosk": {"outlet": kiosk["outlet_id"], "area": float(kiosk["area_m2"]), "turnover": float(kiosk["group_turnover"]),
                  "units": float(kiosk["potential"])},
        "s2": {k: float(x) for k, x in c["s2"].items()}, "rule_near": c["rule_near"],
        "stability": {k: float(x) for k, x in c["stability"].items() if k in ("сохранили", "соседний", "дальше")},
    }

    def place(oid: str) -> str:
        return f"{oid} · {info.loc[oid, 'type']}"

    rep = reps.set_index("rep_id").loc[CARD_REP]
    rnew = new[new["rep_id"] == CARD_REP].sort_values("amount_kzt", ascending=False)
    rdns = dns[dns["rep_id"] == CARD_REP]
    mine = pairs[(pairs["rep_id"] == CARD_REP) & pairs["white"] & (pairs["ev"] > 0) & ~pairs["type"].isin(BIG_FORMATS)]
    taken = set(zip(rnew["outlet_id"], rnew["sku_id"]))
    res = mine[[k not in taken for k in zip(mine["outlet_id"], mine["sku_id"])]].nlargest(3, "ev")
    rt = rdns[rdns["reason"].str.startswith("По похожим точкам")]
    rt = rt.join(pidx[["base", "pred", "p"]], on=KEYS)
    rt = rt.assign(tempt=rt["base"] * rt["sku_id"].map(price)).sort_values("tempt", ascending=False).groupby("sku_id").head(1).head(2)
    lines_per_rep = new.assign(retail=~big(new)).groupby("rep_id")["retail"].sum()
    s6 = {
        "rep": {"id": CARD_REP, "name": rep["rep_name"], "supervisor": rep["supervisor_id"],
                "cur_pairs": int((cur["rep_id"] == CARD_REP).sum()),
                "cur_amount": int(cur.loc[cur["rep_id"] == CARD_REP, "amount_kzt"].sum()),
                "new_lines": len(rnew), "new_outlets": int(rnew["outlet_id"].nunique()),
                "new_units": int(rnew["units"].sum()), "new_amount": int(rnew["amount_kzt"].sum()), "dns": len(rdns)},
        "put": [{"place": place(r.outlet_id), "sku": name[r.sku_id], "units": int(r.units), "amount": int(r.amount_kzt),
                 "why": r.reason.split("Почему: ")[-1]} for r in rnew.head(3).itertuples()],
        "reserve": [{"place": place(r.outlet_id), "sku": name[r.sku_id], "units": int(round(r.pred)),
                     "amount": int(round(r.pred) * price[r.sku_id]), "p": float(r.p)} for r in res.itertuples()],
        "bans": [{"place": place(r.outlet_id), "sku": name[r.sku_id], "base": int(round(r.base)), "pred": int(round(r.pred)),
                  "p": float(r.p)} for r in rt.itertuples()],
        "mix": {"сети": int((new["type"] == "сеть").sum()), "супермаркеты": int((new["type"] == "супермаркет").sum()),
                "розница": int((~big(new)).sum())},
        "reps_no_retail": int((lines_per_rep == 0).sum()), "reps": len(reps),
        "ka_val": c["ka_val"], "cap": c["stress_cap"].to_dict("records"),
    }

    sv_rows = []
    for sv, g in reps.groupby("supervisor_id"):
        p = pl[pl["rep_id"].isin(g["rep_id"])]
        d = p[p["action"] == "do_not_sell"]
        stuck = d[d["frozen"].notna()]
        risk = stuck.groupby("sku_id").agg(n=("frozen", "size"), total=("frozen", "sum")).nlargest(1, "total")
        sv_rows.append({
            "id": sv, "reps": len(g), "current": int(p.loc[p["action"] == "current", "amount_kzt"].sum()),
            "new": int(p.loc[p["action"] == "new", "amount_kzt"].sum()), "stuck_pairs": len(stuck),
            "frozen": float(stuck["frozen"].sum()), "traps": int(d["frozen"].isna().sum()),
            "risk_sku": name[risk.index[0]], "risk_outlets": int(risk["n"].iloc[0]), "risk_amount": float(risk["total"].iloc[0]),
        })
    s6["supervisor"] = next(r for r in sv_rows if r["id"] == rep["supervisor_id"])

    tr = dns[is_trap].join(pidx[["base", "pred", "p"]], on=KEYS)
    ex = tr[tr["type"].isin(["киоск", "магазин у дома", "кафе"]) & (tr["p"] <= 0.10)].sort_values(
        ["base", "outlet_id"], ascending=[False, True]).iloc[0]
    kinds = pd.Series(kind).value_counts()
    s7 = {
        "traps": int(is_trap.sum()), "trap_precision": c["trap_precision"], "trap_val_pairs": c["trap_val_pairs"],
        "trap_example": {"place": place(ex["outlet_id"]), "sku": name[ex["sku_id"]], "base": int(round(ex["base"])),
                         "pred": int(round(ex["pred"])), "p": float(ex["p"])},
        "stuck": {k: int(kinds.get(k, 0)) for k in ("single", "seasonal", "stalled", "returned")},
        "frozen": float(dns["frozen"].sum()), "backtest": c["backtest"], "backtest_off": c["backtest_offseason"],
        "seasonal_groups": c["seasonal_groups"], "opening": c["opening"],
    }

    data = {
        "team": "Nurik Team", "members": ["Карбузов Дастан", "Каньшин Арсений", "Калмурат Нуржан"],
        "s1": s1, "s2": s2, "s3": s3, "s4": s4, "s5": s5, "s6": s6, "s7": s7,
        "appendix": {"supervisors": sv_rows, "stress_ka": c["stress_ka"].to_dict("records"),
                     "stress_cap": c["stress_cap"].to_dict("records")},
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def method_md(path: Path, c: dict) -> None:
    """Одна страница по шаблону из case.md. Все числа — из этого же запуска."""
    lad, by, s2 = c["ladder"], c["by"], c["s2"]
    cr, bt, bt_off, bias, stab = c["clean_report"], c["backtest"], c["backtest_offseason"], c["bias"], c["stability"]
    err = lambda k: f"{lad.loc[k, 'ошибка']:.3f}"
    pct = lambda x: f"{100 * x:.0f}%"
    num = lambda x: f"{int(x):,}".replace(",", " ")
    grp, typ, new = by["group"], by["type"], by["is_new"]
    base, simple, best = "0. базовое (starter)", "2. таблица + сдвиг на перекос", c["best"]
    share_simple = (lad.loc[base, "ошибка"] - lad.loc[simple, "ошибка"]) / (lad.loc[base, "ошибка"] - lad.loc[best, "ошибка"])
    fixed = cr["штуки завышены в 10 раз"] + cr["в штуках 1–2 вместо партий"] + cr["штуки = 0, восстановлены по сумме"]
    ka_before, ka_after = c["ka_err"]
    lo, hi = typ["наше"].idxmin(), typ["наше"].idxmax()
    lines = [
        "# method.md — команда Nurik Team", "",
        "**1. Метод.** Потенциал пары «точка × товар» — среднее двух моделей: первая учится на парах, где товар стоит, и "
        "получает малую поправку на `val_pairs`; вторая учится прямо на `val_pairs`. Категории — уровни потенциала, план — "
        "отбор по ожидаемой выгоде с риском не продать партию. Причина: перекос выбора не лечится по парам, где товар уже стоит.", "",
        f"**2. Данные.** Отгрузки, паспорт точки, цена, партия. Убрали {num(cr['полных дублей'])} дубля; в {num(fixed)} строках "
        f"восстановили количество по сумме документа: штуки завышены в 10 раз — {num(cr['штуки завышены в 10 раз'])}, 1–2 штуки "
        f"вместо партий — {num(cr['в штуках 1–2 вместо партий'])}, ноль штук — {num(cr['штуки = 0, восстановлены по сумме'])}. "
        "Ставка = средняя отгрузка / средний интервал, приведена к январю–февралю. Признаки точки — без текущего товара.", "",
        f"**3. Категории.** Шесть уровней продаж товара в точке и сети отдельно: где товар стоит — по факту, иначе по прогнозу. "
        f"{c['portrait_name']}, шт/мес:", "",
        md_table(c["portrait"].drop(columns=["Кто внутри", "Одной фразой"])), "",
        f"Ошибка при 3 / 4 / 5 / 6 уровнях: {s2['3 уровня, границы по белым пятнам']:.3f} / "
        f"{s2['4 уровня, границы по белым пятнам']:.3f} / {s2['5 уровней, границы по белым пятнам']:.3f} / "
        f"{s2['6 уровней, границы по белым пятнам']:.3f}; «тип точки» — {s2['тип точки (базовое)']:.3f}. Правило «оборот группы + "
        f"тип точки» угадывает уровень до соседнего в {pct(c['rule_near'])} случаев. Без ноября уровень сохраняют "
        f"{pct(stab['сохранили'])} пар, {pct(stab['соседний'])} сдвигаются на соседний.", "",
        f"**4. Ошибка на `val_pairs`** (ln(1 + шт), проверка по точкам; в скобках базовое): {err(best)} ({err(base)}). Группы: "
        + ", ".join(f"{SHORT_GROUP[g]} {r['наше']:.2f} ({r['базовое']:.2f})" for g, r in grp.iterrows())
        + f". Типы точек: лучший — {lo} {typ.loc[lo, 'наше']:.2f} ({typ.loc[lo, 'базовое']:.2f}), худший — {hi} "
        f"{typ.loc[hi, 'наше']:.2f} ({typ.loc[hi, 'базовое']:.2f}). Новые точки {new.loc[True, 'наше']:.2f} "
        f"({new.loc[True, 'базовое']:.2f}).", "",
        "**5. Перекос выбора.** Есть. Новая постановка даёт долю от ставки там, где товар стоит: "
        + ", ".join(f"{SHORT_GROUP[g]} {r:.2f}" for g, r in bias.items())
        + f". Поправку учим на `val_pairs`: один сдвиг по «группа × тип» снижает ошибку с {err('1. таблица ставок: очистка + сезон')} "
        f"до {err(simple)}. В сетях перекоса нет — там поправку не применяем: ошибка {ka_after:.2f} против {ka_before:.2f}.", "",
        f"**6. Новые точки.** Те же признаки по короткой истории, в пересчёте на месяц жизни точки, плюс возраст, тип и район. "
        f"Первые две недели новой точки — завоз: отгрузки в {c['opening']['завоз к обычному']:.1f} раза выше обычных, "
        f"{c['opening']['товаров на старте']:.0f} товара против {c['opening']['товаров потом']:.0f}; возраст точки это учитывает. "
        f"Ошибка {new.loc[True, 'наше']:.2f} против {new.loc[False, 'наше']:.2f} у старых.", "",
        f"**7. Сюда не продавать.** (а) Не движется (пар: {num(c['n_stuck'])}): с последней отгрузки прошло больше 61 дня на каждую "
        f"завезённую партию. На прошлом из {num(bt['одна отгрузка, пар'])} пар с одной отгрузкой ожил {pct(bt['одна отгрузка, ожили'])}. "
        f"Затихший шоколад в несезон вернулся в {pct(bt_off['шоколад затих, ожили'])} точек из {bt_off['шоколад затих, пар']}, с "
        f"сезоном — в {pct(bt['шоколад затих, ожили'])}; поэтому сезонным товарам причина «вернуться к маю». (б) Ловушки "
        f"(пар: {num(c['n_traps'])}): привычное правило советует ставить, вероятность продать партию не выше "
        f"{round(100 * plan_mod.TRAP_P)}%; на `val_pairs` {pct(c['trap_precision'])} таких пар партию не продали бы.", "",
        "**8. Где ошибаемся.**", "", md_table(c["misses"]), "",
        f"Худшая группа — {SHORT_GROUP[grp['наше'].idxmax()]}: спрос задаёт то, чего нет в данных. Нули завышаем, пары с "
        "потенциалом 25+ занижаем вдвое.", "",
        f"**9. Простое против сложного.** Базовое {err(base)} → таблица «товар × тип» со сдвигом {err(simple)} → модель {err(best)}. "
        f"Простое правило берёт {pct(share_simple)} выигрыша; модель нужна для отбора в план. Не помогли: поправка по типу точки, "
        "L1 для структурной модели, категория «товар уже стоит».", "",
        "**10. Каждый месяц.** (1) Делить точки по обороту группы товаров, а не по площади. (2) Прогноз «как в похожих точках» "
        "умножать на поправку из п. 5; в сетях не умножать. (3) Новую точку оценивать по типу, району и первым отгрузкам. "
        "(4) Ставить товар, если прогноз за два месяца не меньше 1,5 партии. (5) Не продавать, если с последней отгрузки прошло "
        "больше 61 дня на партию; сезонные — вернуть к сезону.", "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


