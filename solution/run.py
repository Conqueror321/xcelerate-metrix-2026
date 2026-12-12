"""Весь ответ одним запуском: python run.py

Читает папку DATA. Пишет в OUT: categories.csv, forecast.csv, plan.csv, method.md и архив;
в REPORTS — карточки ТП, сводку супервайзеров и таблицы для разбора ошибок.
"""
from __future__ import annotations

import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.tree import DecisionTreeRegressor

from metrix import baseline, categories, clean, data, ladder, model, pipeline, plan, rates, report, scoring

DATA = Path(__file__).resolve().parent.parent / "xcelerate-metrix-case" / "data"  # путь к данным — только здесь
OUT = Path(__file__).resolve().parent / "submission"
REPORTS = Path(__file__).resolve().parent / "reports"  # карточки ТП, сводки, таблицы для разбора ошибок
SEED = 2026
TEAM = "Nurik_Team"  # название команды — в имя архива
FOLDS = pipeline.FOLDS  # частей в проверке по точкам
REPEATS = 3    # повторов проверки с разными разбиениями
PROXY_K = 3    # сколько проверочных пар на ТП берём в приближении S3
# Схема категорий для сдачи: число уровней; по каким парам режем границы («white» — по белым
# пятнам, «all» — по всем); выделять ли отдельную категорию «товар уже стоит».
CATEGORY_SCHEME = (6, "white", False)
STABILITY_CUT = pd.Timestamp("2026-10-31")  # «без последнего месяца»
PORTRAIT_SKU = "S19"                        # товар-пример для портрета категорий

pd.set_option("display.width", 220, "display.max_columns", 30)


def tier_number(cat: np.ndarray) -> np.ndarray:
    return np.array([int(c[1:]) for c in cat])


def main() -> None:
    t0 = time.time()
    d = data.load(DATA)
    sk = d.skus
    base = baseline.Baseline(d.ship, d.outlets)  # базовое решение: точка отсчёта

    ship, report_clean = clean.clean_shipments(d.ship, sk)
    m = pipeline.fit_potential(d, ship, data.HIST_END, SEED)
    st, F, allp, val, Fv, stocked, locate = m.st, m.F, m.allp, m.val, m.Fv, m.stocked, m.locate

    print("== Очистка")
    for k, v in report_clean.items():
        print(f"  {k}: {v}")
    print("== Статусы пар"); print(st["status"].value_counts().to_string())
    no_group = (F["breadth_group"] == 0).to_numpy()
    print(f"== Склонность: AUC {roc_auc_score(stocked, F['propensity']):.3f}; в точках без других товаров группы — "
          f"белые {F['propensity'][no_group & (stocked == 0)].mean():.3f}, "
          f"стоящие {F['propensity'][no_group & (stocked == 1)].mean():.3f}")

    # ------------------------------------------------------------------ проверка на val
    test = pipeline.enrich(d, d.test)
    y, y_log, struct = val["units_per_month"].to_numpy(), m.y_log, m.struct
    table = ladder.RateTable(st, d.outlets)
    val_base, val_rate = base.predict(val), table.predict(val)

    def with_shift(log_pred: np.ndarray):
        """Ступень «прогноз + сдвиг по группа × тип», сдвиг учится вне проверяемой части."""
        def run(folds: np.ndarray) -> np.ndarray:
            out = np.zeros(len(val))
            for f in range(FOLDS):
                tr, te = folds != f, folds == f
                s = ladder.LogShift().fit(val[tr], y_log[tr] - log_pred[tr])
                out[te] = log_pred[te] + s.predict(val[te])
            return np.clip(np.expm1(out), 0, None)
        return run

    steps = {
        "0. базовое (starter)": lambda folds: val_base,
        "1. таблица ставок: очистка + сезон": lambda folds: val_rate,
        "2. таблица + сдвиг на перекос": with_shift(np.log1p(val_rate)),
        "3. эффект точки + товара + сдвиг": with_shift(Fv["add_outlet"].to_numpy()),
        "4. + группа, тип×товар, район×товар + сдвиг": with_shift(Fv["add_full"].to_numpy()),
        "5. точка + товар + дозаполнение остатков + сдвиг": with_shift(Fv["add_lowrank"].to_numpy()),
        "6. модель 4а + сдвиг": with_shift(struct),
        "7. модель 4а + малая поправка 4в": lambda folds: np.clip(np.expm1(struct + model.cv_predict(
            lambda: model.small_l1(SEED), Fv[pipeline.CORRECTION_FEATURES], y_log - struct, folds)), 0, None),
        "8. прямая модель на val (соперник)": lambda folds: np.clip(np.expm1(model.cv_predict(
            lambda: model.direct_l1(SEED), Fv[pipeline.ALL_FEATURES], y_log, folds)), 0, None),
    }
    steps["9. среднее 7 и 8 в логарифмах"] = lambda folds: np.expm1(
        0.5 * np.log1p(steps["7. модель 4а + малая поправка 4в"](folds))
        + 0.5 * np.log1p(steps["8. прямая модель на val (соперник)"](folds)))

    def with_type_shift(folds: np.ndarray) -> np.ndarray:
        log_pred = np.log1p(steps["9. среднее 7 и 8 в логарифмах"](folds))
        out = np.zeros(len(val))
        for f in range(FOLDS):
            tr, te = folds != f, folds == f
            s = ladder.TypeShift().fit(val["type"][tr], y_log[tr] - log_pred[tr])
            out[te] = log_pred[te] + s.predict(val["type"][te])
        return np.clip(np.expm1(out), 0, None)

    steps["10. + сглаженная поправка по типу точки"] = with_type_shift
    ka_val = (val["is_key_account"] == 1).to_numpy()
    steps["11. как 9, но в сетях без поправки на перекос"] = lambda folds: np.where(
        ka_val, np.expm1(struct), steps["9. среднее 7 и 8 в логарифмах"](folds))
    base_err = scoring.log_mae(val_base, y)
    rows, oof = {}, {}
    for name, fn in steps.items():
        preds = [fn(scoring.outlet_folds(val["outlet_id"], FOLDS, SEED + r)) for r in range(REPEATS)]
        errs = [scoring.log_mae(p, y) for p in preds]
        r = scoring.self_check(preds[0], y)
        r["ошибка"] = round(float(np.mean(errs)), 4)
        r["разброс"] = round(float(np.std(errs)), 4)
        r["S1≈"] = scoring.points(r["ошибка"], base_err)
        rows[name], oof[name] = r, preds[0]
    lad = pd.DataFrame(rows).T
    print("== Лестница на val_pairs (ошибка — среднее по повторам проверки)")
    print(lad.drop(columns="в разах").to_string())

    best_name = "11. как 9, но в сетях без поправки на перекос"  # ступень 10 проверена и не помогла
    oof_pred = oof[best_name]
    v = val.assign(pred=oof_pred, is_new=val["opened_at"].notna())
    by = {}
    for col in ("group", "type", "is_new"):
        by[col] = pd.DataFrame({k: {"пар": len(g), "базовое": round(scoring.log_mae(val_base[g.index], g["units_per_month"]), 3),
                                    "наше": round(scoring.log_mae(g["pred"], g["units_per_month"]), 3)}
                                for k, g in v.groupby(col)}).T
        print(f"== {best_name}: ошибка по «{col}»"); print(by[col].to_string())

    # ------------------------------------------------------------------ риск: продаст ли точка партию за два месяца
    ok = (2 * y >= val["min_pack"]).to_numpy().astype(int)
    Xr = plan.risk_features(oof_pred, val["min_pack"], Fv["no_reorder"], val["is_key_account"])
    folds0 = scoring.outlet_folds(val["outlet_id"], FOLDS, SEED)
    p_oof = np.zeros(len(val))
    for f in range(FOLDS):
        tr, te = folds0 != f, folds0 == f
        p_oof[te] = plan.SuccessModel().fit(Xr[tr], ok[tr]).predict(Xr[te])
    uplift = float(y[ok == 1].sum() / oof_pred[ok == 1].sum())  # средний факт / медианный прогноз при успехе
    ev_oof = plan.expected_value(oof_pred, p_oof, val["price_kzt"], val["min_pack"], uplift)
    oracle = scoring.placement_value(y, val["price_kzt"], val["min_pack"])
    rule = np.where(2 * oof_pred >= plan.SAFETY * val["min_pack"], oof_pred * val["price_kzt"], 0.0)
    base_rule = np.where(2 * val_base >= val["min_pack"], val_base * val["price_kzt"], 0.0)
    cal = pd.DataFrame({"p": p_oof, "ok": ok}).assign(bin=pd.cut(p_oof, [0, .2, .4, .6, .8, 1.0]))
    print(f"== Риск: успешных пар {ok.mean():.2f}; поправка к прогнозу при успехе ×{uplift:.2f}")
    print(cal.groupby("bin", observed=True).agg(пар=("ok", "size"), прогноз=("p", "mean"), факт=("ok", "mean")).round(2).to_string())
    s3 = {}
    for k in (1, 3, 5):
        s3[f"{k} на ТП"] = {
            "базовое": scoring.s3_proxy(val.assign(score=base_rule), "score", k),
            "прогноз с запасом": scoring.s3_proxy(val.assign(score=rule), "score", k),
            "ожидаемая выгода": scoring.s3_proxy(val.assign(score=ev_oof), "score", k),
            "идеальный отбор": scoring.s3_proxy(val.assign(score=oracle), "score", k),
        }
    s3 = (pd.DataFrame(s3).T / 1000).round()
    s3["S3≈"] = (100 * (s3["ожидаемая выгода"] - s3["базовое"]) / (s3["идеальный отбор"] - s3["базовое"])).round(1)
    print("== Отбор новых постановок на val, тыс. ₸"); print(s3.to_string())

    # ------------------------------------------------------------------ категории
    val_pos, test_pos = locate(val), locate(test)
    sku_arr = allp["sku_id"].to_numpy()
    o_idx = d.outlets.set_index("outlet_id")
    is_ka = allp["outlet_id"].map(o_idx["is_key_account"]).to_numpy() == 1
    in_test = np.zeros(len(allp), dtype=bool)
    in_test[test_pos] = True
    white_like = stocked == 0  # товар не отгружался: белые пятна, включая val и test

    potential_cv = m.potential.copy()
    potential_cv[val_pos] = oof_pred  # для честной проверки на val — прогноз вне обучения

    def scheme(k: int, fit: str, separate: bool) -> np.ndarray:
        return categories.assign(sku_arr, potential_cv, stocked, is_ka, k, fit, separate)

    schemes = {
        "тип точки (базовое)": allp["outlet_id"].map(base.category).to_numpy(),
        "3 уровня, границы по белым пятнам": scheme(3, "white", False),
        "4 уровня, границы по белым пятнам": scheme(4, "white", False),
        "5 уровней, границы по белым пятнам": scheme(5, "white", False),
        "6 уровней, границы по белым пятнам": scheme(6, "white", False),
        "6 уровней, границы по всем парам": scheme(6, "all", False),
        "5 уровней по белым + «уже стоит»": scheme(5, "white", True),
    }
    s2 = {name: scoring.s2_proxy(sku_arr, cat, potential_cv, in_test, val_pos, y) for name, cat in schemes.items()}
    print("== Категории: приближение S2 на val_pairs")
    print(pd.DataFrame({"ошибка": {k: round(e, 4) for k, e in s2.items()},
                        "S2≈": {k: scoring.points(e, s2["тип точки (базовое)"]) for k, e in s2.items()}}).to_string())
    final_cat = categories.assign(sku_arr, m.potential, stocked, is_ka, *CATEGORY_SCHEME)

    # простое правило: насколько уровень белого пятна угадывается по обороту группы и типу точки
    wm = white_like & ~is_ka
    Xt, tt, ft = F.loc[wm, ["volume_group", "group_c", "type_c", "n_live_group"]], tier_number(final_cat[wm]), m.folds_all[wm]
    guess = np.zeros(len(tt))
    for f in range(FOLDS):
        tree = DecisionTreeRegressor(max_depth=4, min_samples_leaf=200, random_state=SEED).fit(Xt[ft != f], tt[ft != f])
        guess[ft == f] = np.clip(np.rint(tree.predict(Xt[ft == f])), 1, CATEGORY_SCHEME[0])
    rule_exact, rule_near = float((guess == tt).mean()), float((np.abs(guess - tt) <= 1).mean())
    print(f"  простое правило (оборот группы + тип точки): уровень угадан точно — {rule_exact:.2f}, до соседнего — {rule_near:.2f}")

    # устойчивость: те же категории по истории без последнего месяца
    mc = pipeline.fit_potential(d, ship[ship["date"] <= STABILITY_CUT], STABILITY_CUT, SEED)
    cat_cut = categories.assign(sku_arr, mc.potential, mc.stocked, is_ka, *CATEGORY_SCHEME)
    nk = ~is_ka
    diff = np.abs(tier_number(final_cat[nk]) - tier_number(cat_cut[nk]))
    kind = np.select([(mc.stocked[nk] == 0) & (stocked[nk] == 1), stocked[nk] == 1],
                     ["товар поставили в ноябре", "товар стоит: изменился темп"], default="белое пятно: изменился прогноз")
    stability = {"сохранили": float((diff == 0).mean()), "соседний": float((diff == 1).mean()), "дальше": float((diff > 1).mean()),
                 "кто сменил": pd.Series(kind[diff > 0]).value_counts(normalize=True).round(2).to_dict(),
                 "доля сменивших внутри вида": pd.Series(diff > 0).groupby(kind).mean().round(2).to_dict()}
    print("== Категории без ноября:", stability)

    # ------------------------------------------------------------------ файлы ответа
    OUT.mkdir(exist_ok=True)
    cat_out = allp.assign(category=final_cat)
    cat_out.to_csv(OUT / "categories.csv", index=False)

    # ответ кратен 0.5 — прогноз округляем к той же сетке
    fc = d.test[["outlet_id", "sku_id"]].assign(units_per_month=np.round(F["pred"].to_numpy()[test_pos] * 2) / 2)
    fc.to_csv(OUT / "forecast.csv", index=False)

    shipped = set(zip(d.ship["outlet_id"], d.ship["sku_id"]))  # любая строка в истории, включая нулевые
    val_set = set(zip(d.val["outlet_id"], d.val["sku_id"]))
    is_white = np.array([(o, s) not in shipped and (o, s) not in val_set
                         for o, s in zip(allp["outlet_id"], allp["sku_id"])])
    risk = plan.SuccessModel().fit(Xr, ok)  # обучена на прогнозах вне обучения, применяется к итоговым
    price = allp["sku_id"].map(sk.set_index("sku_id")["price_kzt"]).to_numpy()
    pack = allp["sku_id"].map(sk.set_index("sku_id")["min_pack"]).to_numpy()

    def score(pred: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        p = risk.predict(plan.risk_features(pred, pack, F["no_reorder"], is_ka))
        return p, plan.expected_value(pred, p, price, pack, uplift)

    F["p"], F["ev"] = score(F["pred"].to_numpy())
    white = allp[is_white].assign(**{c: F[c].to_numpy()[is_white] for c in ("pred", "p", "ev", "n_live_group")})
    white["base"], white["min_pack"] = base.predict(white), pack[is_white]
    white["type"], white["rep_id"] = white["outlet_id"].map(o_idx["type"]), white["outlet_id"].map(o_idx["rep_id"])
    white["group_strength"] = np.exp(F["outlet_group_effect"].to_numpy()[is_white])  # точка в группе к средней точке
    white["type_strength"] = np.exp(F["eff_type_sku"].to_numpy()[is_white])          # товар в этом типе точек к среднему

    seasonal = tuple(rates.summer_groups(m.season))
    traps = plan.find_traps(white)
    v_trap = (2 * val_base >= val["min_pack"]) & (p_oof <= plan.TRAP_P)  # то же правило на val, вне обучения
    stuck = plan.stuck_pairs(st, sk, seasonal)
    print(f"== Сюда не продавать: товар не движется — {len(stuck)} пар; ловушки — {len(traps)} пар "
          f"(на val: {int(v_trap.sum())} пар, партию не продали бы {1 - ok[v_trap].mean():.2f}); сезонные группы: {seasonal}")
    pl = plan.build_plan(st, white, traps, d.outlets, sk, seasonal)
    plan.check_plan(pl, d.outlets, sk, shipped, val_set)
    pl.to_csv(OUT / "plan.csv", index=False)

    assert len(cat_out) == len(d.outlets) * len(sk)
    assert cat_out.groupby("sku_id")["category"].nunique().max() <= 7
    assert len(fc) == len(d.test) and fc["units_per_month"].ge(0).all()

    with zipfile.ZipFile(OUT / f"{TEAM}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("categories.csv", "forecast.csv", "plan.csv"):
            z.write(OUT / name, name)

    # ------------------------------------------------------------------ устойчивость плана
    chosen = plan.select_new(white)
    chosen_set = set(zip(chosen["outlet_id"], chosen["sku_id"]))
    rows_ka = []
    for mult in (1.0, 0.5, 0.33):
        pred_s = F["pred"].to_numpy().copy()
        pred_s[is_ka] *= mult
        ch = plan.select_new(white.assign(ev=score(pred_s)[1][is_white]))
        same = len(chosen_set & set(zip(ch["outlet_id"], ch["sku_id"])))
        rows_ka.append({"Сетевой прогноз": f"×{mult}", "Строк в сетях": int((ch["type"] == "сеть").sum()),
                        "Строк плана без изменений": f"{same} из {len(chosen_set)}"})
    rows_cap = []
    for cap in (None, 5, 3, 2, 1):
        ch = plan.select_new(white, cap)
        rows_cap.append({"Предел строк на точку": cap or "нет",
                         "Ожидаемая выгода": f"{100 * ch['ev'].sum() / chosen['ev'].sum():.0f}%",
                         "Точек с новыми на ТП": round(ch.groupby("rep_id")["outlet_id"].nunique().mean(), 1),
                         "Строк в сетях": int((ch["type"] == "сеть").sum()),
                         "Строк в рознице": int((~ch["type"].isin(report.BIG_FORMATS)).sum())})
    stress_ka, stress_cap = pd.DataFrame(rows_ka), pd.DataFrame(rows_cap)
    print("== Устойчивость плана к сетевому прогнозу"); print(stress_ka.to_string(index=False))
    print("== Цена предела строк на точку"); print(stress_cap.to_string(index=False))

    # ------------------------------------------------------------------ таблицы и материалы для жюри
    REPORTS.mkdir(exist_ok=True)
    vo = val.assign(base=val_base, pred=oof_pred, p=p_oof, ev=ev_oof, ok=ok, value=oracle, category=final_cat[val_pos],
                    **{c: Fv[c].to_numpy() for c in ("propensity", "outlet_group_effect", "n_live", "n_live_group", "no_reorder")})
    vo.to_csv(REPORTS / "val_oof.csv", index=False)
    status = st.set_index(data.KEYS)["status"].reindex(pd.MultiIndex.from_frame(allp)).to_numpy()
    pairs = allp.assign(category=final_cat, status=status, potential=np.round(m.potential, 2),
                        pred=np.round(F["pred"], 2), p=np.round(F["p"], 3), ev=np.round(F["ev"]),
                        base=np.round(base.predict(allp), 2), white=is_white,
                        group_turnover=np.round(np.expm1(F["volume_group"])))
    for col in ("type", "district", "rep_id"):
        pairs[col] = pairs["outlet_id"].map(o_idx[col])
    pairs.to_csv(REPORTS / "pairs.csv", index=False)
    lad.to_csv(REPORTS / "ladder.csv")

    live_group = st.loc[st["status"] == "live"].merge(sk[["sku_id", "group"]], on="sku_id")
    ctx = {
        "ladder": lad, "by": by, "s2": s2, "s3": s3, "best": best_name, "clean_report": report_clean,
        "backtest": report.backtest_stuck(ship, sk, pd.Timestamp("2026-08-31"), data.HIST_END),
        "backtest_offseason": report.backtest_stuck(ship, sk, pd.Timestamp("2026-05-31"), pd.Timestamp("2026-08-31")),
        "bias": val.groupby("group")["units_per_month"].median() / live_group.groupby("group")["rate_jf"].median(),
        "portrait": report.category_portrait(pairs, PORTRAIT_SKU),
        "portrait_name": sk.set_index("sku_id").loc[PORTRAIT_SKU, "name"],
        "misses": report.biggest_misses(vo, sk), "rule_near": rule_near, "stability": stability,
        "opening": report.opening_spike(ship, d.outlets, data.HIST_END),
        "ka_err": (scoring.log_mae(oof["9. среднее 7 и 8 в логарифмах"][ka_val], y[ka_val]),
                   scoring.log_mae(oof_pred[ka_val], y[ka_val])),
        "n_stuck": len(stuck), "n_traps": len(traps), "trap_precision": float(1 - ok[v_trap].mean()),
        "stress_ka": stress_ka, "stress_cap": stress_cap,
        "plan": pl, "pairs": pairs, "st": st, "skus": sk, "outlets": d.outlets, "reps": d.reps,
    }
    # --- числа для презентации: всё, что стоит на слайдах, берётся отсюда
    rule_yes = 2 * white["base"] >= white["min_pack"]          # привычное правило «как в похожих точках» советует ставить
    retail = ~white["type"].isin(report.BIG_FORMATS)
    trap_keys = set(zip(traps["outlet_id"], traps["sku_id"]))
    is_trap = np.array([k in trap_keys for k in zip(white["outlet_id"], white["sku_id"])])
    pack_cost = white["min_pack"] * white["sku_id"].map(sk.set_index("sku_id")["price_kzt"])
    sel = vo.assign(ratio=y_log - struct, pet=vo["group"] == "Корма для животных")
    ka_stocked = stocked[is_ka].mean()
    ctx.update({
        "vo": vo, "seconds": round(time.time() - t0),
        "rule_stats": {"candidates": len(white), "rule_yes": int(rule_yes.sum()),
                       "rule_fail_share": float((white.loc[rule_yes, "p"] < 0.5).mean()),
                       "retail_rule_yes": int((rule_yes & retail).sum()), "retail_traps": int((is_trap & retail).sum()),
                       "trap_pack_cost": float(pack_cost[is_trap].mean())},
        "trap_val_pairs": int(v_trap.sum()), "val_fail_share": float(1 - ok.mean()),
        "selection": sel.groupby(["type", "pet"])["ratio"].agg(n="size", ratio=lambda x: float(np.exp(x.median()))),
        "ka_share_stocked": float(ka_stocked),
        "ka_val": {"pairs": int(ka_val.sum()), "success": int(ok[ka_val].sum()),
                   "mean_value": float(oracle[ka_val].mean())},
        "calibration": [{"bin": str(b), "n": int(r["пар"]), "pred": float(r["прогноз"]), "fact": float(r["факт"])}
                        for b, r in cal.groupby("bin", observed=True).agg(
                            пар=("ok", "size"), прогноз=("p", "mean"), факт=("ok", "mean")).iterrows()],
        "seasonal_groups": list(seasonal),
    })
    report.slides_json(REPORTS / "slides.json", ctx, PORTRAIT_SKU)
    report.method_md(OUT / "method.md", ctx)
    (REPORTS / "categories.md").write_text(
        f"# Категории: {ctx['portrait_name']}\n\n" + report.md_table(ctx["portrait"]) + "\n", encoding="utf-8")
    report.rep_cards(REPORTS / "cards", ctx)
    report.supervisors(REPORTS / "supervisors.md", ctx)
    report.stress_md(REPORTS / "stress.md", ctx)
    print("== «Товар не движется» на прошлом, правило на 31.08:", {k: round(e, 3) for k, e in ctx["backtest"].items()})
    print("   то же на 31.05 (несезон шоколада продолжается):", {k: round(e, 3) for k, e in ctx["backtest_offseason"].items()})

    print("== План"); print(pl.groupby("action").agg(строк=("units", "size"), штук=("units", "sum"), тенге=("amount_kzt", "sum")).to_string())
    print(f"готово за {time.time() - t0:.0f} с: {sorted(p.name for p in OUT.iterdir())}")


if __name__ == "__main__":
    main()
