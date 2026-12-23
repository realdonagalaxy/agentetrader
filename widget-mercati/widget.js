const UP = "#7DF5B8", DOWN = "#FFB3AB", INK = "#FFFFFF", GRAY = "#FFFFFFC7", GROUND = "#111722";
const TILE_UP = "#173A2E", TILE_DOWN = "#43262B", TILE_FLAT = "#232C3B";
const WIDE = { maxWidth: "infinity" }, LEFT = { maxWidth: "infinity", frameAlign: "leading" };

const settingsOf = ctx => ctx.settings ?? Object.fromEntries(Object.entries(widget.settings).map(([key, s]) => [key, s.default]));
const nasdaqSymbol = ctx => (settingsOf(ctx).option === "Indice NDX" ? "^NDX" : "NQ=F");
const address = symbol => "https://query1.finance.yahoo.com/v8/finance/chart/" + encodeURIComponent(symbol) + "?range=1d&interval=15m";

async function quote(symbol) {
  const r = await fetch(address(symbol), { headers: { "User-Agent": "Mozilla/5.0" } });
  if (!r.ok) throw new Error("HTTP " + r.status + " for quote: " + (await r.text()).slice(0, 200));
  const result = (await r.json()).chart.result[0], meta = result.meta;
  const closes = (result.indicators.quote[0].close ?? []).filter(v => typeof v === "number");
  const price = meta.regularMarketPrice, previous = meta.chartPreviousClose ?? meta.previousClose;
  if (!(price > 0) || !(previous > 0)) throw new Error("No price for quote");
  const step = Math.max(1, Math.ceil(closes.length / 48));
  const line = closes.filter((_, i) => i % step === 0 && i < closes.length - 1).concat(price);
  if (line.length < 2) line.unshift(previous);
  return { symbol, price, previous, line, high: meta.regularMarketDayHigh ?? Math.max(...line), low: meta.regularMarketDayLow ?? Math.min(...line) };
}

const nameOf = q => (q.symbol === "EURUSD=X" ? "EURUSD" : "NASDAQ");
const change = q => (q.price / q.previous - 1) * 100;
const rounded = q => Math.round(change(q) * 100) / 100;
const colorOf = q => (rounded(q) > 0 ? UP : rounded(q) < 0 ? DOWN : GRAY);
const fillOf = q => (rounded(q) > 0 ? TILE_UP : rounded(q) < 0 ? TILE_DOWN : TILE_FLAT);
const format = (ctx, v, digits) => new Intl.NumberFormat(ctx.locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
const priceOf = (ctx, q) => format(ctx, q.price, q.symbol === "EURUSD=X" ? 4 : 0);
const valueOf = (ctx, q, v) => format(ctx, v, q.symbol === "EURUSD=X" ? 4 : 0);
const percent = (ctx, q) => (rounded(q) > 0 ? "+" : "") + format(ctx, rounded(q), 2) + "%";

const t = (s, font, weight, o = {}) => Text(String(s), { font, weight, color: INK, lineLimit: 1, ...o });
const chart = (q, height, o = {}) => Chart({ type: "line", data: q.line, color: colorOf(q), lineWidth: 2.5, goal: q.previous,
  domain: [Math.min(q.previous, ...q.line), Math.max(q.previous, ...q.line)], xAxis: false, yAxis: false, height, ...WIDE, ...o });
const link = (q, ...kids) => Link("https://finance.yahoo.com/quote/" + encodeURIComponent(q.symbol), ...kids);
const pct = (ctx, q, font) => t(percent(ctx, q), font, "bold", { color: colorOf(q), fixedSize: true, contentTransition: "numericText", accentable: true });
const refresh = () => Button({ action: "refresh" }, Icon("arrow-clockwise", { label: "Aggiorna", font: 17, color: GRAY, width: 32, height: 32 }));
const stale = ctx => ctx.state.at && ctx.now - ctx.state.at > 1800000;
const meta = (ctx, label) => HStack({ spacing: 4, ...LEFT },
  t(label, 15, "semibold", { color: GRAY, minScale: 0.8 }),
  stale(ctx) ? Text({ date: ctx.state.at, style: "time" }, { font: 13, color: GRAY, lineLimit: 1, fixedSize: true }) : null);

const smallTile = (ctx, q, h) => VStack({ spacing: 3, padding: { horizontal: 8, vertical: 6 }, height: h, ...WIDE, background: fillOf(q), cornerRadius: 14 },
  HStack({ spacing: 4, ...WIDE }, t(nameOf(q), 13, "semibold", { minScale: 0.8, ...LEFT }), pct(ctx, q, 13)),
  chart(q, h - 31));

const mediumTile = (ctx, q, h, button) => VStack({ align: "leading", spacing: 2, padding: { horizontal: 10, vertical: 8 }, height: h, ...WIDE, background: fillOf(q), cornerRadius: 16 },
  HStack({ spacing: 0, height: 32, ...WIDE }, meta(ctx, nameOf(q)), button ? refresh() : null),
  link(q, VStack({ align: "leading", spacing: 2, ...LEFT },
    pct(ctx, q, 28),
    t(priceOf(ctx, q), 15, "regular", { color: GRAY }),
    chart(q, h - 108))));

const fact = (label, value) => HStack({ spacing: 4, ...LEFT },
  t(label, 13, "regular", { color: GRAY }), t(value, 13, "semibold", { minScale: 0.8 }));

const bigTile = (ctx, q, h, button, previous) => VStack({ align: "leading", spacing: 6, padding: { horizontal: 10, vertical: 8 }, height: h, ...WIDE, background: fillOf(q), cornerRadius: 16 },
  HStack({ spacing: 8, height: 34, ...WIDE }, meta(ctx, nameOf(q)), pct(ctx, q, 28), button ? refresh() : null),
  link(q, VStack({ align: "leading", spacing: 6, ...LEFT },
    t(priceOf(ctx, q), 20, "semibold", { contentTransition: "numericText" }),
    chart(q, h - (previous ? 140 : 118)),
    HStack({ spacing: 8, ...WIDE }, fact("Min", valueOf(ctx, q, q.low)), fact("Max", valueOf(ctx, q, q.high))),
    previous ? fact("Chiusura precedente", valueOf(ctx, q, q.previous)) : null)));

const lockRow = (ctx, q) => HStack({ spacing: 4, ...LEFT },
  Text(nameOf(q), { font: 15, weight: "semibold", lineLimit: 1, ...LEFT }),
  Text(percent(ctx, q), { font: 15, lineLimit: 1, fixedSize: true }));

widget = {
  layout: 2,
  settings: { option: { title: "Fonte NASDAQ", type: "list", choices: ["Future NQ", "Indice NDX"], default: "Future NQ", reload: true } },
  perSettings: ["quotes", "at"],
  initialState: { quotes: [], at: null },
  refreshMinutes: 15,
  async load(ctx) {
    ctx.state.quotes = await Promise.all([quote("EURUSD=X"), quote(nasdaqSymbol(ctx))]);
    ctx.state.at = ctx.now;
  },
  actions: { async refresh(ctx) { await widget.load(ctx); } },
  leftOut: { small: ["refresh"] },
  render(ctx) {
    const [eur, nas] = ctx.state.quotes, f = ctx.family, H = ctx.height;
    const root = { containerBackground: { linear: [GROUND, GROUND] }, color: INK, tint: INK, fullBleed: true, padding: 16, maxWidth: "infinity", maxHeight: "infinity" };
    if (!eur || !nas) return VStack({ ...root, spacing: 6 },
      Icon("chart-line", { font: 40, color: GRAY }),
      t("EURUSD e NASDAQ", 15, "semibold", { minScale: 0.8 }),
      t(ctx.loadError ? "Prezzi non disponibili" : "Carico i prezzi", 13, "regular", { color: GRAY, minScale: 0.8 }),
      f === "small" ? null : refresh());
    if (f === "small") return VStack({ ...root, spacing: 6 }, smallTile(ctx, eur, (H - 38) / 2), smallTile(ctx, nas, (H - 38) / 2));
    if (f === "medium") return HStack({ ...root, spacing: 8 }, mediumTile(ctx, eur, H - 32, false), mediumTile(ctx, nas, H - 32, true));
    if (f === "extraWide") return HStack({ ...root, spacing: 16 }, bigTile(ctx, eur, H - 32, false, true), bigTile(ctx, nas, H - 32, true, true));
    const h = (H - 40) / 2, previous = f === "extraLarge";
    return VStack({ ...root, spacing: 8 }, bigTile(ctx, eur, h, true, previous), bigTile(ctx, nas, h, false, previous));
  },
  extraWide: ctx => widget.render(ctx),
  lockScreen: {
    circular: ctx => {
      const q = ctx.state.quotes[0];
      return VStack({ spacing: 0 }, Text("EUR", { font: 13, weight: "semibold", lineLimit: 1 }),
        Text(q ? percent(ctx, q) : "-", { font: 15, lineLimit: 1, minScale: 0.6 }));
    },
    rectangular: ctx => {
      const [eur, nas] = ctx.state.quotes;
      if (!eur || !nas) return VStack({ align: "leading", spacing: 0, ...LEFT }, Text("Mercati", { font: 15, weight: "semibold" }), Text("In attesa dei prezzi", { font: 15, lineLimit: 1 }));
      return VStack({ align: "leading", spacing: 0, ...LEFT }, lockRow(ctx, eur), lockRow(ctx, nas));
    },
    inline: ctx => {
      const q = ctx.state.quotes[0];
      return Text(q ? "EURUSD " + percent(ctx, q) : "EURUSD e NASDAQ");
    },
  },
};
