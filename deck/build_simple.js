// Простая версия презентации: node build_simple.js
// Правило: на слайде одна мысль, один график, обычные слова, строка «как читать» и строка «откуда цифра».
// Числа — из ../solution/reports/slides.json (его пишет run.py).
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");
const D = JSON.parse(fs.readFileSync(path.join(__dirname, "../solution/reports/slides.json"), "utf8"));
const OUT = path.join(__dirname, "Nurik_Team_simple.pptx");
const K = { ink: "17232B", dark: "0C2A32", tile: "16404B", white: "FFFFFF", tint: "F2F5F6", mute: "5F6B73", light: "C9D6DB",
            blue: "257DE0", orange: "F47230", grid: "E7E7E7", gray: "9AA5AD" };
const FONT = "Arial";
const ru = (x, d = 0) => Number(x).toLocaleString("ru-RU", { minimumFractionDigits: d, maximumFractionDigits: d });
const mln = (x, d = 1) => ru(x / 1e6, d);
const pct = (x) => Math.round(x * 100) + "%";
const SRC = "Откуда цифры: отгрузки дистрибьютора за 12 месяцев и 2 000 пар «точка × товар», по которым организаторы дали настоящий ответ.";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.theme = { headFontFace: FONT, bodyFontFace: FONT };
pres.title = "Nurik Team — кейс metriX";
const master = (title, bg, color, foot) => pres.defineSlideMaster({ title, background: { color: bg }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.4, w: 12.1, h: 1.1, fontSize: 30, bold: true, color, align: "left",
    valign: "top", margin: 0, fontFace: FONT }, text: "" } },
  { text: { text: "Nurik Team · кейс metriX · XCELERATE 2026", options: { x: 0.6, y: 7.02, w: 8, h: 0.3, fontSize: 10, color: foot, margin: 0 } } }],
  slideNumber: { x: 12.2, y: 7.02, w: 0.6, h: 0.3, fontSize: 10, color: foot, align: "right" } });
master("LIGHT", K.white, K.ink, K.mute);
master("DARK", K.dark, K.white, K.light);

let uid = 0;
const T = (s, text, o) => s.addText(text, Object.assign({ isTextBox: true, margin: 0, valign: "top", color: K.ink, fontSize: 15, objectName: "t" + ++uid }, o));
const card = (s, x, y, w, h, color = K.tint) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.08, fill: { color },
  line: { type: "none" }, objectName: "c" + ++uid });
const chart = (s, series, o) => s.addChart(pres.charts.BAR, series, Object.assign({ catAxisLabelColor: K.mute, valAxisLabelColor: K.mute,
  catAxisLabelFontSize: 12, valAxisLabelFontSize: 11, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT, dataLabelFontFace: FONT,
  legendFontFace: FONT, valGridLine: { color: K.grid, size: 0.75 }, catGridLine: { style: "none" }, showValue: true, dataLabelColor: K.ink,
  dataLabelFontSize: 13, dataLabelPosition: "outEnd", barDir: "col", barGapWidthPct: 80, showLegend: false, catAxisLabelRotate: 0 }, o));
// правая колонка: «что это значит», «как читать», «откуда цифра»
const explain = (s, what, how, x = 8.2, w = 4.55) => {
  card(s, x, 1.75, w, 4.6);
  T(s, "ЧТО ЭТО ЗНАЧИТ", { x: x + 0.25, y: 1.92, w: w - 0.5, h: 0.3, fontSize: 11, bold: true, color: K.mute });
  T(s, what, { x: x + 0.25, y: 2.25, w: w - 0.5, h: 2.0, fontSize: 15 });
  T(s, "КАК ЧИТАТЬ ГРАФИК", { x: x + 0.25, y: 4.3, w: w - 0.5, h: 0.3, fontSize: 11, bold: true, color: K.mute });
  T(s, how, { x: x + 0.25, y: 4.63, w: w - 0.5, h: 1.6, fontSize: 14 });
  T(s, SRC, { x: 0.6, y: 6.5, w: 12.1, h: 0.4, fontSize: 11, color: K.mute });
};
const slide = (title, masterName = "LIGHT") => { const s = pres.addSlide({ masterName }); s.addText(title, { placeholder: "title" }); return s; };

// 1. Задача и результат
{
  const s = slide("Куда поставить товар, чтобы он не остался лежать на полке", "DARK"), a = D.s1;
  T(s, `У торгового представителя (ТП) около ${ru(a.candidates_per_rep)} свободных мест «точка × товар», а сделать за месяц он успевает 15 постановок. Мы подсказываем, какие 15 выбрать и куда не ставить.`,
    { x: 0.6, y: 1.55, w: 12.1, h: 0.9, fontSize: 18, color: K.light });
  [[pct(a.val_fail_share), "новых постановок не продают и одной минимальной партии (коробки) за два месяца. Деньги магазина заморожены", K.white],
   [`+${mln(a.new_amount)} млн ₸`, `в месяц принесут ${a.new_lines} постановок, которые выбрали мы: по 15 на каждого из ${a.reps} ТП`, K.orange],
   [ru(a.traps), "мест, куда ставить не надо, хотя обычное правило советует. Мы называем их заранее", K.white]].forEach(([num, label, color], i) => {
    const x = 0.6 + i * 4.1;
    card(s, x, 2.85, 3.9, 2.7, K.tile);
    T(s, num, { x: x + 0.3, y: 3.05, w: 3.3, h: 0.8, fontSize: 40, bold: true, color });
    T(s, label, { x: x + 0.3, y: 4.0, w: 3.3, h: 1.45, fontSize: 15, color: K.light });
  });
  T(s, SRC, { x: 0.6, y: 5.8, w: 12.1, h: 0.4, fontSize: 12, color: K.light });
  T(s, D.members.join("  ·  "), { x: 0.6, y: 6.4, w: 12.1, h: 0.35, fontSize: 14, color: K.light });
  s.addNotes("У торгового представителя тысячи свободных мест на полках и пятнадцать постановок в месяц. Больше половины мест убыточны: товар не продаёт даже одну коробку за два месяца. Мы выбираем пятнадцать лучших и заранее называем места, куда ставить не надо.");
}

// 2. Почему обычное правило ошибается
{
  const s = slide("Обычное правило завышает прогноз: новая точка продаёт втрое меньше"), b = D.s2.bias;
  const g = Object.keys(b).sort((p, q) => b[q] - b[p]);
  T(s, "Сколько продаёт новая точка, если точки, где товар уже стоит, продают 100%", { x: 0.6, y: 1.75, w: 7.3, h: 0.35, fontSize: 14, bold: true });
  chart(s, [{ name: "Новая точка", labels: g, values: g.map((k) => b[k]) }], { x: 0.5, y: 2.15, w: 7.4, h: 4.1, chartColors: [K.blue],
    dataLabelFormatCode: "0%", valAxisLabelFormatCode: "0%", valAxisMaxVal: 1, valAxisMajorUnit: 0.25 });
  explain(s, "Обычное правило: «в похожих магазинах товар продаётся по 10 штук, значит, и здесь будет 10». Но товар уже стоит там, где он продаётся лучше всего. Там, где его нет, он продаёт заметно меньше.",
    `Столбец «${g[0]}» — ${pct(b[g[0]])}: если точки, где ${g[0]} уже стоят, продают 100 штук, новая точка продаст ${Math.round(b[g[0]] * 100)}. По кормам — всего ${Math.round(b["корма"] * 100)}.`);
  s.addNotes("Обычное правило смотрит на похожие точки, где товар уже стоит. Но товар стоит там, где он продаётся лучше всего. Поэтому новая точка продаёт в среднем втрое меньше, а по кормам — в восемь раз меньше.");
}

// 3. В сетях этой ошибки нет
{
  const s = slide("Чем крупнее точка, тем меньше эта ошибка. В сетях её нет"), sel = D.s2.selection, m = D.s6.mix;
  const labels = sel.map((r) => (r.type === "магазин у дома" ? "магазин" : r.type));
  T(s, "Во сколько раз новая точка продаёт меньше похожих, по типам точек (1,0 — столько же)", { x: 0.6, y: 1.75, w: 7.3, h: 0.35, fontSize: 14, bold: true });
  chart(s, [{ name: "Новая точка к похожим", labels, values: sel.map((r) => +r.rest.toFixed(2)) }], { x: 0.5, y: 2.15, w: 7.4, h: 4.1,
    chartColors: [K.blue], dataLabelFormatCode: "0.00", valAxisMaxVal: 1, valAxisMajorUnit: 0.25, catAxisLabelFontSize: 11 });
  explain(s, `В киоске пустое место на полке значит, что товар там не нужен. В сети ассортимент решает головной офис, и пустое место ничего не говорит о спросе. Поэтому главный резерв — в сетях: ${m["сети"]} из ${D.s1.new_lines} наших постановок.`,
    `Киоск — ${ru(sel[0].rest, 2)}: новая точка продаёт вдвое меньше похожих. Сеть — ${ru(sel[sel.length - 1].rest, 2)}: почти столько же. (Все товары, кроме кормов.)`);
  s.addNotes("Важная находка. Эта ошибка зависит от размера точки. В киоске новая постановка даёт половину от похожих точек, а в сети — почти столько же. Поэтому поправку к сетям мы не применяем, и больше всего постановок у нас в сетях.");
}

// 4. Насколько точнее и где ошибаемся
{
  const s = slide("Наш прогноз точнее обычного правила по всем товарам. Хуже всего — корма"), a = D.s4, t = D.s3.times;
  const g = Object.keys(a.by_group).sort((p, q) => a.by_group[p].ours - a.by_group[q].ours);
  T(s, "Во сколько раз ошибается прогноз (1 — точное попадание, чем ниже, тем лучше)", { x: 0.6, y: 1.75, w: 7.3, h: 0.35, fontSize: 14, bold: true });
  chart(s, [{ name: "Обычное правило", labels: g, values: g.map((k) => +Math.exp(a.by_group[k].base).toFixed(2)) },
            { name: "Наш прогноз", labels: g, values: g.map((k) => +Math.exp(a.by_group[k].ours).toFixed(2)) }],
    { x: 0.5, y: 2.15, w: 7.4, h: 4.1, chartColors: [K.gray, K.blue], showLegend: true, legendPos: "t", legendFontSize: 13, legendColor: K.ink,
      dataLabelFormatCode: "0.0", valAxisMaxVal: 4, valAxisMajorUnit: 1, barGapWidthPct: 60 });
  const miss = a.misses.find((r) => r["Причина"].includes("нет ни одного")) || a.misses[0];
  explain(s, `В среднем обычное правило ошибается в ${ru(t.base, 1)} раза, мы — в ${ru(t.model, 1)}. Слабое место — корма для животных: пример — магазин без кормов на полке, прогноз ${ru(miss["Прогноз"], 1)} штуки, а продал бы ${ru(miss["Факт"], 1)}. Спрос на корм зависит от того, кто живёт рядом, а этого в данных нет.`,
    `«Ошибается в 2 раза» значит: при настоящих продажах 10 штук прогноз был около 20 или около 5. Серый столбец — обычное правило, синий — мы.`);
  s.addNotes("Прогноз стал точнее по всем группам товаров. Честно о слабом месте: корма для животных. Все двенадцать самых больших ошибок — корма. Спрос на корм зависит от того, кто живёт рядом с точкой, а этого в данных нет.");
}

// 5. Категории
{
  const s = slide("Сильную точку делает не площадь, а то, сколько она продаёт в этой группе товаров"), a = D.s5;
  const t = a.tiers.filter((r) => r.cat !== "KA"), labels = t.map((r, i) => String(i + 1));
  [["Площадь точки, м²", t.map((r) => r.area), 0.5], ["Продажи напитков в точке, шт/мес", t.map((r) => r.turnover), 4.25]].forEach(([cap, values, x]) => {
    T(s, cap, { x: x + 0.1, y: 1.75, w: 3.6, h: 0.35, fontSize: 14, bold: true });
    chart(s, [{ name: cap, labels, values }], { x, y: 2.15, w: 3.75, h: 3.6, chartColors: [K.blue], dataLabelFormatCode: "0", valAxisHidden: true,
      valGridLine: { style: "none" } });
  });
  T(s, "Шесть категорий точек по энергетику 0,45 л: от 1 (продают меньше всех) до 6 (больше всех)", { x: 0.6, y: 5.85, w: 7.4, h: 0.5, fontSize: 12, color: K.mute });
  explain(s, `Мы делим точки на шесть категорий по каждому товару: сколько этот товар продаёт или продал бы в точке. Площадь при этом почти одинаковая, а продажи напитков различаются в 10 раз. В лучшей категории ${a.small_top} точки меньше 15 м².`,
    `Слева: типичная площадь точки в каждой категории — столбцы почти ровные. Справа: сколько напитков продаёт типичная точка — столбцы растут с ${ru(t[0].turnover)} до ${ru(t[t.length - 1].turnover)} штук.`);
  s.addNotes("Категории. Обычно точки делят по площади. Но по площади категории почти не отличаются, а по продажам напитков — в десять раз. Категория — это уровень продаж товара в точке: фактический, если товар стоит, и ожидаемый, если нет.");
}

// 6. Что получает ТП
{
  const s = slide("Что получает торговый представитель: 15 строк с причиной"), a = D.s6, r = a.rep, sv = a.supervisor;
  T(s, `Пример — ТП ${r.name}. План на месяц: ${r.new_lines} постановок, плюс ${ru(r.new_units)} штук и ${mln(r.new_amount)} млн ₸`, { x: 0.6, y: 1.72, w: 8.3, h: 0.35, fontSize: 14, bold: true });
  const c = (t, o) => ({ text: String(t), options: Object.assign({ color: K.ink, fontSize: 12, valign: "middle" }, o) });
  const sec = (t) => [c(t, { colspan: 3, bold: true, fontSize: 11, color: K.mute, fill: { color: K.tint } })];
  const rows = [sec("ПОСТАВИТЬ")];
  a.put.forEach((p) => rows.push([c(p.place), c(p.sku), c(`ждём ${ru(p.units)} шт и ${ru(p.amount)} ₸ в месяц`)]));
  rows.push(sec("ЗАПАС, ЕСЛИ ОСТАНЕТСЯ ВРЕМЯ"));
  a.reserve.slice(0, 2).forEach((p) => rows.push([c(p.place), c(p.sku), c(`ждём ${ru(p.units)} шт; шанс продать партию ${pct(p.p)}`)]));
  rows.push(sec("НЕ СТАВИТЬ"));
  a.bans.forEach((p) => rows.push([c(p.place), c(p.sku), c(`правило обещает ${p.base} шт, будет около ${p.pred}`)]));
  s.addTable(rows, { x: 0.6, y: 2.15, w: 8.3, colW: [2.2, 2.9, 3.2], rowH: 0.4, border: { type: "solid", pt: 0.75, color: K.grid }, fontFace: FONT });
  card(s, 9.2, 1.75, 3.55, 4.6);
  T(s, "РУКОВОДИТЕЛЬ ГРУППЫ ВИДИТ", { x: 9.4, y: 1.92, w: 3.15, h: 0.3, fontSize: 11, bold: true, color: K.mute });
  T(s, `+${mln(sv.new)} млн ₸`, { x: 9.4, y: 2.25, w: 3.15, h: 0.6, fontSize: 30, bold: true });
  T(s, `новых продаж в месяц у его ${sv.reps} ТП`, { x: 9.4, y: 2.9, w: 3.15, h: 0.6, fontSize: 14 });
  T(s, `${mln(sv.frozen)} млн ₸`, { x: 9.4, y: 3.75, w: 3.15, h: 0.6, fontSize: 30, bold: true });
  T(s, `товара уже лежит без движения в ${ru(sv.stuck_pairs)} местах`, { x: 9.4, y: 4.4, w: 3.15, h: 0.9, fontSize: 14 });
  T(s, "Откуда: файл plan.csv — он собирается одним запуском кода. Такая карточка есть у каждого из 30 ТП.", { x: 0.6, y: 6.5, w: 12.1, h: 0.4, fontSize: 11, color: K.mute });
  s.addNotes("Что получает торговый представитель: список, куда поставить, сколько это даст в штуках и деньгах, и куда не ставить. Руководитель группы видит сумму по своим ТП и сколько товара уже лежит без движения.");
}

// 7. Куда не продавать
{
  const s = slide("Куда не продавать: три списка"), a = D.s7, ex = a.trap_example, b = a.backtest, bo = a.backtest_off;
  const stuck = a.stuck.single + a.stuck.seasonal + a.stuck.stalled + a.stuck.returned;
  [["1. Товар уже лежит", `${mln(a.frozen, 0)} млн ₸`, `лежит на полках в ${ru(stuck)} местах: товар завезли, а нового заказа нет дольше двух месяцев на каждую коробку`,
    `Проверили на прошлом: из ${ru(b["одна отгрузка, пар"])} таких мест за три месяца ожил ${pct(b["одна отгрузка, ожили"])}`],
   ["2. Ловушки", ru(a.traps), "мест, куда обычное правило советует ставить, а товар не продастся",
    `Пример: правило обещает ${ex.base} штук в месяц, будет около ${ex.pred}. Проверка: ${pct(a.trap_precision)} таких мест действительно не продали бы коробку`],
   ["3. Сезонная пауза", `${pct(bo["шоколад затих, ожили"])} → ${pct(b["шоколад затих, ожили"])}`, "Шоколад, который перестали заказывать к лету, летом не вернулся никуда, а осенью вернулся в 70% точек",
    `Поэтому ${ru(a.stuck.seasonal)} местам с напитками мы пишем «вернуться к маю», а не «не продавать никогда»`]].forEach(([cap, num, what, proof], i) => {
    const x = 0.6 + i * 4.1;
    card(s, x, 1.75, 3.9, 4.6);
    T(s, cap, { x: x + 0.25, y: 1.92, w: 3.4, h: 0.35, fontSize: 15, bold: true });
    T(s, num, { x: x + 0.25, y: 2.4, w: 3.4, h: 0.7, fontSize: 34, bold: true });
    T(s, what, { x: x + 0.25, y: 3.2, w: 3.4, h: 1.4, fontSize: 14 });
    T(s, proof, { x: x + 0.25, y: 4.75, w: 3.4, h: 1.5, fontSize: 12.5, color: K.mute });
  });
  T(s, SRC, { x: 0.6, y: 6.5, w: 12.1, h: 0.4, fontSize: 11, color: K.mute });
  s.addNotes("Список «куда не продавать» состоит из трёх частей. Товар, который уже лежит без движения. Ловушки — места, куда обычное правило советует ставить, а товар не продастся. И сезонная пауза: товар не умер, он вернётся с сезоном.");
}

// 8. Что делать каждый месяц
{
  const s = slide("Пять простых правил, которые работают и без нашей программы", "DARK"), bias = D.s2.bias;
  ["Сравнивать точки по продажам группы товаров, а не по площади",
   `Прогноз «как в похожих точках» уменьшать: напитки и снеки — втрое, корма — в ${Math.round(1 / bias["корма"])} раз. Для сетей не уменьшать`,
   "В новой точке первые две недели не считать: это завоз, продажи втрое выше обычных",
   "Ставить товар, только если за два месяца точка продаст не меньше полутора коробок",
   "Если после завоза два месяца нет нового заказа — больше не ставить. Сезонный товар вернуть к сезону"].forEach((t, i) => {
    const y = 1.75 + i * 0.9;
    s.addShape(pres.shapes.OVAL, { x: 0.6, y: y + 0.08, w: 0.52, h: 0.52, fill: { color: K.orange }, line: { type: "none" }, objectName: "r" + i });
    T(s, String(i + 1), { x: 0.6, y: y + 0.08, w: 0.52, h: 0.52, fontSize: 16, bold: true, color: K.dark, align: "center", valign: "middle" });
    T(s, t, { x: 1.35, y, w: 7.3, h: 0.7, fontSize: 16, color: K.white, valign: "middle" });
  });
  card(s, 9.05, 1.75, 3.7, 4.4, K.tile);
  T(s, "ЧТО ДАЛЬШЕ", { x: 9.3, y: 1.95, w: 3.2, h: 0.3, fontSize: 12, bold: true, color: K.light });
  T(s, "Подключить чеки", { x: 9.3, y: 2.3, w: 3.2, h: 0.5, fontSize: 26, bold: true, color: K.orange });
  T(s, "Сейчас мы видим, сколько товара привезли в точку, но не видим, сколько купили покупатели. С чеками ошибку будет видно через неделю, а не через два месяца",
    { x: 9.3, y: 2.95, w: 3.2, h: 3.0, fontSize: 14, color: K.white });
  T(s, D.team + ": " + D.members.join("  ·  "), { x: 0.6, y: 6.4, w: 12, h: 0.35, fontSize: 13, color: K.light });
  s.addNotes("Этими пятью правилами аналитик может пользоваться уже завтра, без нашей программы. Следующий шаг — подключить чеки, чтобы видеть продажи с полки, а не только отгрузки.");
}

pres.writeFile({ fileName: OUT }).then(() => console.log("готово:", OUT));
