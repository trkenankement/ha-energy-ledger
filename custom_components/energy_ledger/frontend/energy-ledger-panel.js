/* Energy Ledger · Home Assistant local panel. No third-party assets or storage. */
const TYPE = 'energy_ledger/dashboard_v2';
const BILL = 'energy_ledger/bill_v1';
const BILL_DECIMAL = /^[0-9]{1,10}(?:[.,][0-9]{1,6})?$/;
const MANAGE = '/config/integrations/integration/energy_ledger';
const KINDS = ['electricity', 'gas', 'water'];
const UNITS = {electricity: 'kWh', gas: 'm³', water: 'm³'};
const THEMES = ['all', ...KINDS];
const GAS_UNITS = ['m³', 'kWh'];
const MONEY = ['TRY', 'EUR', 'USD', 'GBP'];
const ICON = {
  all: '<path d="M4 4v16h16M9 16v-4m5 4V8m5 8V5"/>',
  electricity: '<path d="m13 2-9 12h7l-1 8 10-12h-8l1-8Z"/>',
  gas: '<path d="M12 22c4 0 7-3 7-7 0-4-2.5-7-5-9 0 4-2.5 5.5-2.5 5.5S13 6 8 2C8.5 8 5 10 5 15c0 4 3 7 7 7Z"/><path d="M12 22c-1.5 0-3-1-3-3 0-1.3 1-2.5 3-4 2 1.5 3 2.7 3 4 0 2-1.5 3-3 3Z"/>',
  water: '<path d="M12 2C9 7 5 11.4 5 15a7 7 0 0 0 14 0c0-3.6-4-8-7-13Z"/><path d="M8 15a4 4 0 0 0 4 4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 6.7M20 5v6h-6"/>',
  arrow: '<path d="M6 12h12m-5-5 5 5-5 5"/>',
  chev: '<path d="m6 9 6 6 6-6"/>',
};
const icon = name => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none"
  stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"
  aria-hidden="true">${ICON[name]}</svg>`;

const COPY = {
  tr: {
    title: 'Enerji Takip', manage:'Gelişmiş yönetim', add:'Fatura ekle', edit:'Düzenle', review:'Önizle', save:'Kaydet', cancel:'Vazgeç', back:'Geri',
    oldBill:'Mevcut kayıt', newBill:'Yeni kayıt', saved:'Fatura kaydedildi.', changed:'Kayıt değişti. Yeniden önizle.', invalid:'Dönemi, birimi ve sayıları kontrol et.', failed:'İşlem doğrulanamadı. Tekrar denemeden önce kaydı kontrol et.', refresh: 'Yenile', year: 'Fatura yılı',
    recent: 'Son faturalar', all: 'Özet', electricity: 'Elektrik', gas: 'Doğal Gaz', water: 'Su',
    total: 'Toplam fatura tutarı', yearBills: 'Kayıtlı faturalar', period: 'Aylık görünüm',
    cost: 'Tutar', usage: 'Tüketim', details: 'Fatura dökümü', month: 'Dönem',
    service: 'Tür', noBill: 'Kayıt yok', unavailable: 'Faturalar yüklenemedi.',
    loading: 'Faturalar yükleniyor…', forbidden: 'Bu görünüm yalnızca yöneticilere açık.',
    tryAgain: 'Tekrar dene', group: 'Fatura türü', metric: 'Grafik ölçüsü', unit: 'Tüketim birimi', bills: 'fatura',
  },
  en: {
    title: 'Energy Ledger', manage:'Advanced management', add:'Add bill', edit:'Edit', review:'Review', save:'Save', cancel:'Cancel', back:'Back',
    oldBill:'Current bill', newBill:'New bill', saved:'Bill saved.', changed:'The bill changed. Review it again.', invalid:'Check the month, unit and amounts.', failed:'Could not verify the result. Check the ledger before retrying.', refresh: 'Refresh', year: 'Billing year',
    recent: 'Recent bills', all: 'Overview', electricity: 'Electricity', gas: 'Natural Gas', water: 'Water',
    total: 'Total billed', yearBills: 'Recorded bills', period: 'Monthly overview',
    cost: 'Cost', usage: 'Usage', details: 'Bill breakdown', month: 'Period',
    service: 'Type', noBill: 'No bill', unavailable: 'Could not load bills.',
    loading: 'Loading bills…', forbidden: 'This view is only available to administrators.',
    tryAgain: 'Try again', group: 'Bill type', metric: 'Chart measure', unit: 'Consumption unit', bills: 'bills',
  },
};

const validYear = value => Number.isInteger(value) && value > 0 && value <= 9999;
const validMonth = value => typeof value === 'string' && /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(value);
const valuePattern = /^([0-9]{1,10})(?:\.([0-9]{1,6}))?$/;
const SCALE = 1000000n;
function readAmount(value) {
  const match = typeof value === 'string' && valuePattern.exec(value);
  // Ledger's Decimal str() may render the smallest allowed fractions as 1E-6.
  if (!match && typeof value === 'string' && /^[1-9]E-6$/.test(value)) return BigInt(value[0]);
  if (!match) return null;
  const amount = BigInt(match[1]) * SCALE + BigInt((match[2] || '').padEnd(6, '0'));
  return amount <= 1000000000n * SCALE ? amount : null;
}

function decode(raw) {
  if (!raw || !MONEY.includes(raw.currency) || !validYear(raw.year)
      || !validMonth(raw.current_month) || !Array.isArray(raw.records) || raw.records.length > 36
      || !Array.isArray(raw.years) || !raw.years.includes(raw.year)) throw Error('Invalid ledger');
  const seen = new Set();
  const records = raw.records.map(row => {
    if (!row || !KINDS.includes(row.kind) || !validMonth(row.month)
        || Number(row.month.slice(0, 4)) !== raw.year) throw Error('Invalid bill');
    if (row.unit !== UNITS[row.kind] && !(row.kind === 'gas' && row.unit === 'kWh')) throw Error('Invalid unit');
    const cost = readAmount(row.cost);
    const usage = readAmount(row.consumption);
    const key = `${row.kind}:${row.month}`;
    if (cost === null || usage === null || seen.has(key)) throw Error('Invalid amount or duplicate');
    seen.add(key);
    return {kind: row.kind, month: row.month, unit: row.unit, cost, usage};
  });
  const years = [...new Set(raw.years.filter(validYear))].sort((a, b) => b - a);
  return {year: raw.year, years, currency: raw.currency, records, currentMonth: raw.current_month};
}

function sum(rows, metric) { return rows.reduce((total, row) => total + row[metric], 0n); }
function getMonth(year, month) { return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}`; }
function latestMonth(rows) { return rows.map(row => row.month).sort().pop(); }

const STYLE = /* css */ `
:host {
  display:block; min-height:100%; container-type:inline-size; color-scheme:light;
  --surface:#fff; --page:#f4f5fa; --text:#1a2230; --muted:#556174; --line:#dae1ec;
  --subtle:#f1f3f8; --accent:#244eaa; --accent-tint:#e7efff; --sky:#0556c3;
  --electric:#6636a7; --electric-bg:#f0eaff; --gas:#985005; --gas-bg:#fff1df;
  --water:#076594; --water-bg:#e2f4fb; --bar:#547dd3; --shadow:0 2px 4px #15203808,0 12px 34px #15203808;
  background:var(--page); color:var(--text); font:400 16px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Roboto,Arial,sans-serif;
}
:host([dark]) {
  color-scheme:dark; --surface:#1b2431; --page:#121820; --text:#f4f6fb; --muted:#acbbd0;
  --line:#364252; --subtle:#212c3c; --accent:#a2c4ff; --accent-tint:#243959; --sky:#a8cfff;
  --electric:#d9beff; --electric-bg:#392e58; --gas:#ffc581; --gas-bg:#4a3524;
  --water:#8edfff; --water-bg:#233c52; --bar:#729ce8; --shadow:0 2px 4px #0004,0 12px 30px #0002;
}
*,*::before,*::after { box-sizing:border-box; }
h1,h2,h3,p { margin:0; } h1,h2,h3 { line-height:1.15; }
a { color:var(--sky); text-decoration:none; }
button,select,a.action { font:inherit; color:inherit; }
button { border:0; cursor:pointer; background:none; }
button:disabled { cursor:wait; opacity:.6; }
:focus-visible { outline:3px solid var(--sky); outline-offset:3px; }
svg { flex:none; vertical-align:middle; }
.shell { max-width:1140px; margin:auto; padding:clamp(14px,3vw,32px) clamp(12px,3.4vw,40px) 48px; }
.head { display:flex; gap:16px; justify-content:space-between; align-items:center; margin-bottom:24px; flex-wrap:wrap; }
.brand,.actions { display:flex; gap:10px; align-items:center; }
.actions { flex-wrap:wrap; }
h1 { font-size:clamp(1.7rem,4.6vw,2.4rem); font-weight:750; letter-spacing:-.05em; }
.mark { display:grid; place-items:center; border-radius:15px; width:46px; height:46px; flex:none;
  color:#fff; background:linear-gradient(155deg,#619bfa,#2855b5 70%); box-shadow:0 4px 14px #245bb644; }
.mark svg { width:23px; height:23px; }
.action,select { display:inline-flex; gap:8px; align-items:center; justify-content:center; padding:0 14px;
  min-height:44px; border:1px solid var(--line); border-radius:13px; background:var(--surface); font-weight:650; }
a.action.primary { color:#fff; background:#2456b5; border-color:#2456b5; }
a.action.primary:hover { background:#1c458f; border-color:#1c458f; }
:host([dark]) a.action.primary { color:#111d38; background:#a5c4ff; border-color:#a5c4ff; }
:host([dark]) a.action.primary:hover { background:#c3d8ff; border-color:#c3d8ff; }
.top { display:grid; grid-template-columns: minmax(0,1.25fr) minmax(0,.95fr); grid-template-areas:"total recent"; gap:12px; }
.hero { grid-area:total; }
.recent { grid-area:recent; }
.recent ul { list-style:none; margin:8px 0 0; padding:0; }
.recent li { display:grid; grid-template-columns: minmax(0,1fr) minmax(0,auto); gap:4px 12px;
  align-items:center; border-bottom:1px solid var(--line); padding:8px 0; }
.recent li:last-child { border-bottom:0; padding-bottom:0; }
.recent strong { text-align:right; overflow-wrap:anywhere; }
.recent .cat { line-height:1.15; }
.recent .date { font-size:.83rem; margin-left:44px; display:block; }
.recent .cost { align-self:center; }
.action.icon { width:44px; padding:0; }
.action:hover,select:hover { background:var(--subtle); }
select { font-variant-numeric:tabular-nums; cursor:pointer; }
.section { margin-top:24px; }
.hero { isolation:isolate; position:relative; overflow:hidden; display:flex; flex-direction:column;
  justify-content:space-between; gap:22px; min-height:212px; padding:clamp(19px,4vw,34px);
  border-radius:27px; color:#f8fbff; background:#193272 linear-gradient(112deg,#111e47 0%,#1a367b 63%,#2856a5 100%);
  box-shadow:var(--shadow); }
.hero::after,.hero::before { position:absolute; z-index:-1; border:1px solid #a9d1ff49; pointer-events:none; border-radius:50%;
  content:""; right:-1%; top:50%; width:260px; aspect-ratio:1; transform:translateY(-50%); }
.hero::before { width:330px; right:-4%; box-shadow:0 0 0 40px #729df419; }
.hero::after { box-shadow:0 0 0 23px #8bb2ff1c,inset 0 0 0 24px #7ca3f41b; }
.hero-tag { align-self:flex-start; border:1px solid #b8d3ff51; border-radius:100px; padding:5px 11px;
  font-size:.82rem; font-weight:700; letter-spacing:.02em; background:#fff1; }
.hero-label { font-weight:620; color:#d9e6ff; font-size:.99rem; }
.hero-value { overflow-wrap:anywhere; font-size:clamp(2.05rem,6vw,4.1rem); font-weight:750; letter-spacing:-.055em; line-height:1.05; margin:.13em 0; }
.hero-note { color:#d9e6ff; font-size:.89rem; }
.metric-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; }
.card { min-width:0; padding:16px; background:var(--surface); border:1px solid var(--line); border-radius:20px; box-shadow:var(--shadow); }
button.card { display:block; text-align:left; color:inherit; width:100%; }
button.card:hover,button.card[aria-pressed=true] { background:var(--subtle); }
button.card[aria-pressed=true] { border-color:var(--accent); }
.cat { display:flex; align-items:center; gap:8px; font-weight:720; }
.pict { --c:var(--accent); --p:var(--accent-tint); display:inline-grid; flex:none; place-items:center;
  width:36px; height:36px; border-radius:11px; background:var(--p); color:var(--c); }
.electricity .pict,.pict.electricity { --c:var(--electric); --p:var(--electric-bg); }
.gas .pict,.pict.gas { --c:var(--gas); --p:var(--gas-bg); }
.water .pict,.pict.water { --c:var(--water); --p:var(--water-bg); }
.card-value { font-size:clamp(1.15rem,2.9vw,1.8rem); font-weight:740; letter-spacing:-.04em; margin:11px 0 3px; overflow-wrap:anywhere; }
.quiet { color:var(--muted); }
.numeric { font-variant-numeric:tabular-nums; }
.filters { display:flex; gap:10px; align-items:center; flex-wrap:wrap; justify-content:space-between; margin:0 0 16px; }
.segments { display:flex; flex-wrap:wrap; align-items:center; max-width:100%; gap:3px; background:var(--subtle);
  border:1px solid var(--line); border-radius:15px; padding:3px; }
.segment { flex:1 0 auto; min-height:44px; font-size:.93rem; font-weight:650; padding:6px 12px; border-radius:11px; color:var(--muted); }
.segment:hover { color:var(--text); }
.segment[aria-pressed=true] { color:var(--text); background:var(--surface); box-shadow:0 1px 3px #10204024; }
.heading { display:flex; gap:.5rem; align-items:baseline; justify-content:space-between; flex-wrap:wrap; margin-bottom:14px; }
h2 { font-size:clamp(1.25rem,3vw,1.6rem); font-weight:730; letter-spacing:-.035em; }
h3 { font-size:1rem; }
.chart-card { padding:clamp(14px,3vw,24px); }
.chart-scale { margin:0 2px 3px; font-size:.78rem; text-align:right; color:var(--muted); }
.chart { display:grid; grid-template-columns:repeat(12,minmax(0,1fr)); gap:3px; margin:0 0 14px; }
.point { display:grid; grid-template-rows:120px auto; grid-template-columns:minmax(0,1fr); gap:5px;
  min-width:0; min-height:44px; padding:4px 1px 5px; border-radius:8px; color:var(--muted); }
.point:hover,.point[aria-pressed=true] { background:var(--subtle); color:var(--text); font-weight:730; }
.point[aria-pressed=true] { box-shadow:inset 0 0 0 1px var(--accent); }
.well { position:relative; display:grid; align-items:end; justify-items:center; border-bottom:1px solid var(--line);
  background:repeating-linear-gradient(to top,transparent 0,transparent calc(33.333% - 1px),var(--line) calc(33.333% - 1px),var(--line) 33.333%); }
.column { width:65%; max-width:28px; height:max(3px,var(--size)); border-radius:5px 5px 1px 1px; background:var(--bar); }
.point[aria-pressed=true] .column { background:var(--accent); }
.missing { line-height:1; }
.short { display:block; font-size:.77rem; }
.readout { border-top:1px solid var(--line); padding-top:14px; }
.readout-list { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin-top:9px; }
.readout-item { background:var(--subtle); border-radius:12px; padding:9px 11px; min-width:0; overflow-wrap:anywhere; font-size:.92rem; }
.readout-item strong { display:block; font-size:1rem; margin-top:3px; }
.detail { overflow:hidden; padding:0; }
.detail summary { display:flex; justify-content:space-between; align-items:center; list-style:none;
  gap:8px; min-height:54px; padding:14px 17px; cursor:pointer; font-weight:720; }
.detail summary::-webkit-details-marker { display:none; }
.detail summary:focus-visible { outline-offset:-4px; }
.detail[open] summary svg { transform:rotate(180deg); }
.table-wrap { overflow:auto; border-top:1px solid var(--line); padding:0 14px 8px; }
table { border-collapse:collapse; width:100%; font-size:.91rem; text-align:left; }
th,td { padding:10px 6px; border-bottom:1px solid var(--line); }
td.align,th.align { text-align:right; font-variant-numeric:tabular-nums; }
tr:last-child td { border-bottom:0; }
.empty { padding:22px; display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
.sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden;
  clip:rect(0,0,0,0); white-space:nowrap; border:0; }
@container(max-width:610px) {
  .head { margin-bottom:14px; }
  .top { grid-template-columns:minmax(0,1fr); grid-template-areas:"recent" "total"; }
  .hero { min-height:176px; border-radius:21px; } .hero::after,.hero::before { right:-90px; }
  .metric-grid { grid-template-columns:1fr; gap:7px; }
  button.card { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; gap:0 8px; padding:10px 12px; border-radius:16px; }
  button.card .cat { grid-row:span 2; }
  .card-value { margin:0; text-align:right; }
  button.card .quiet { text-align:right; font-size:.83rem; }
  .segments { width:100%; }
  .segment { padding-inline:8px; }
  .chart { grid-template-columns:repeat(6,minmax(0,1fr)); row-gap:5px; }
  .point { grid-template-rows:72px auto; }
  .readout-list { grid-template-columns:repeat(auto-fit,minmax(90px,1fr)); }
}
/* Home-style panels: neutral surfaces, distinct resource glyphs and one primary navigation. */
:host {
  --surface:#fff; --page:#f2f2f7; --text:#1c1c1e; --muted:#505057; --line:#d9d9df;
  --subtle:#ebebf0; --accent:#084ba9; --accent-tint:#e3eeff; --sky:#0055bb;
  --shadow:none; --bar:#437BC9;
}
:host([dark]) {
  --surface:#242426; --page:#1c1c1e; --text:#f5f5f7; --muted:#b8b8be;
  --line:#3a3a3d; --subtle:#303034; --accent:#a4caff; --accent-tint:#22364d;
  --sky:#a4caff; --bar:#729ce8; --shadow:none;
}
.shell { max-width:1100px; padding:clamp(14px,2.7vw,30px) clamp(12px,2.8vw,34px) 40px; }
.head { margin-bottom:14px; gap:9px 14px; }
h1 { font-size:clamp(1.4rem,3vw,1.95rem); letter-spacing:-.035em; }
.mark { width:36px; height:36px; border-radius:11px; color:var(--sky); background:var(--accent-tint); box-shadow:none; }
.mark svg { width:20px; height:20px; }
.action,select { font-size:.92rem; border-radius:12px; }
a.action.primary,:host([dark]) a.action.primary { color:var(--sky); background:var(--accent-tint); border-color:transparent; }
a.action.primary:hover,:host([dark]) a.action.primary:hover { color:var(--sky); background:var(--subtle); border-color:var(--line); }
.categories { width:100%; display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); margin-bottom:12px; border-color:transparent; }
.categories .segment { min-width:0; min-height:44px; padding:5px 3px; font-size:clamp(.78rem,2.1cqw,.94rem); }
.categories .segment[aria-pressed=true] { box-shadow:none; }
.hero.card { display:flex; flex-direction:row; justify-content:space-between; align-items:center; min-height:0;
  gap:12px; padding:clamp(15px,2.6cqw,25px); margin-bottom:10px; border-radius:20px; color:var(--text); background:var(--surface); }
.hero::after,.hero::before { content:none; }
.hero-copy { min-width:0; }
.hero-label,.hero-note { color:var(--muted); font-size:.9rem; }
.hero-value { font-size:clamp(1.8rem,6cqw,3.2rem); margin:.16em 0; }
.hero-pict { width:46px; height:46px; border-radius:14px; }
.metric-grid { grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; }
.metric-grid button.card { display:block; padding:clamp(7px,1.7cqw,15px); border-radius:16px; }
.metric-grid .cat { font-size:clamp(.76rem,2.2cqw,.95rem); }
.metric-grid .card-value { display:block; text-align:left; margin:6px 0 1px; font-size:clamp(.94rem,3.1cqw,1.4rem); }
.metric-grid .quiet { display:block; text-align:left; overflow-wrap:anywhere; font-size:clamp(.73rem,1.9cqw,.88rem); }
.section { margin-top:12px; }
.lower { margin-top:12px; }
.chart-section.electricity { --bar:var(--electric); }
.chart-section.gas { --bar:var(--gas); }
.chart-section.water { --bar:var(--water); }
.point[aria-pressed=true] .column { background:var(--bar); }
.point[aria-pressed=true] { box-shadow:inset 0 0 0 2px var(--accent); }
@container(max-width:500px) {
  .brand,.actions { gap:6px; }
  .head { align-items:start; }
  .actions > * { min-height:44px; }
  .metric-grid .cat { display:flex; flex-direction:column; align-items:flex-start; gap:4px; }
  .metric-grid .pict { width:28px; height:28px; border-radius:8px; }
  .metric-grid .pict svg { width:16px; height:16px; }
}

[hidden] { display:none !important; }
button.action.primary { color:#fff; background:#1457ab; border-color:#1457ab; }
:host([dark]) button.action.primary { color:#152234; background:#a4caff; border-color:#a4caff; }
button.action[data-add-bill] { color:var(--sky); background:var(--accent-tint); border-color:transparent; }
.bill-footer { padding:16px 4px 0; text-align:right; font-size:.9rem; }
.bill-edit { min-height:44px; color:var(--sky); padding-inline:5px; font-size:.85rem; }
.bill-editor { color:var(--text); background:var(--surface); border:1px solid var(--line); border-radius:22px;
  width:min(95vw,460px); max-height:90dvh; padding:20px; box-shadow:0 18px 60px #0005; }
.bill-editor::backdrop { background:#0008; }
.bill-editor h2 { margin-bottom:16px; }
.bill-fields { display:grid; grid-template-columns:minmax(0,1.2fr) minmax(0,1fr); gap:12px; border:0; margin:0; padding:0; min-inline-size:0; }
.bill-fields label { display:grid; align-content:start; gap:4px; min-width:0; color:var(--muted); font-size:.9rem; font-weight:650; }
.bill-fields input,.bill-fields select { width:100%; min-width:0; min-height:44px; border:1px solid var(--line);
 background:var(--page); color:var(--text); border-radius:11px; font:inherit; font-size:16px; padding:8px; }
.bill-cost { grid-column:1/-1; }
.bill-actions { display:flex; justify-content:flex-end; gap:8px; flex-wrap:wrap; margin-top:14px; }
.bill-error:not(:empty) { margin:10px 0; font-size:.9rem; color:var(--gas); }
.bill-preview { padding:12px; background:var(--subtle); border-radius:12px; }
.bill-preview dl { margin:0; }
.bill-preview dt { font-size:.85rem; color:var(--muted); }
.bill-preview dd { margin:3px 0 10px; overflow-wrap:anywhere; font-weight:650; }
.bill-preview dd:last-child { margin-bottom:0; }
.bill-notice:not(:empty) { position:fixed; z-index:5; bottom:12px; right:12px; max-width:calc(100vw - 24px);
  padding:10px 14px; border:1px solid var(--line); border-radius:12px; background:var(--surface); color:var(--text); }

@media(forced-colors:active) {
  .column { background:CanvasText; forced-color-adjust:none; }
  .segment[aria-pressed=true],.point[aria-pressed=true] { outline:2px solid Highlight; outline-offset:-2px; }
}
`;

class EnergyLedgerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: 'open'});
    this.shadowRoot.innerHTML = '<style>' + STYLE + '</style><main class="shell"></main>';
    this.main = this.shadowRoot.querySelector('main');
    this.editor = document.createElement('dialog');
    this.editor.className = 'bill-editor';
    this.editor.setAttribute('aria-labelledby', 'bill-title');
    this.notice = document.createElement('p');
    this.notice.className = 'bill-notice';
    this.notice.setAttribute('role', 'status');
    this.shadowRoot.append(this.notice, this.editor);
    this.editor.addEventListener('cancel', event => { if (this.editorBusy) event.preventDefault(); });
    this.editor.addEventListener('close', () => { if (!this.editor.open) this.clearEditor(); });
    this.category = 'all';
    this.metric = 'cost';
    this.sequence = 0;
    this.onFocus = () => { if (this.data && !this.loading) this.load(this.data.year, true); };
    this.prefersDark = matchMedia('(prefers-color-scheme: dark)');
    this.updateTheme = () => {
      this.toggleAttribute('dark', this._hass?.themes?.darkMode ?? this.prefersDark.matches);
    };
    this.main.addEventListener('click', event => this.click(event));
    this.main.addEventListener('change', event => {
      if (event.target.id === 'ledger-year') this.load(Number(event.target.value));
    });
  }

  set hass(value) {
    const previous = this._hass;
    this._hass = value;
    this.updateTheme();
    const menu = this.shadowRoot.querySelector('ha-menu-button');
    if (menu) menu.hass = value;
    const identityChanged = previous?.user?.id !== value?.user?.id
      || previous?.user?.is_admin !== value?.user?.is_admin || previous?.connection !== value?.connection;
    if (identityChanged) {
      this.clearEditor();
      this.notice.textContent = '';
      this.sequence++;
      this.data = undefined;
      this.month = undefined;
      this.loading = false;
      this.error = false;
      if (this.isConnected && value?.user?.is_admin) this.load();
      else this.render();
    } else if (previous?.language !== value?.language) this.render();
  }

  set narrow(value) {
    this._narrow = value;
    const menu = this.shadowRoot.querySelector('ha-menu-button');
    if (menu) menu.narrow = value;
  }

  connectedCallback() {
    this.updateTheme();
    this.render();
    this.prefersDark.addEventListener('change', this.updateTheme);
    window.addEventListener('focus', this.onFocus);
    if (this._hass?.user?.is_admin && !this.loading) this.load();
  }

  disconnectedCallback() {
    window.removeEventListener('focus', this.onFocus);
    this.clearEditor();
    this.notice.textContent = '';
    this.prefersDark.removeEventListener('change', this.updateTheme);
    this.sequence++;
    this.data = undefined;
    this.month = undefined;
    this.error = this.loading = false;
    this.main.replaceChildren();
  }

  get language() {
    return this._hass?.language?.toLowerCase().startsWith('tr') ? 'tr' : 'en';
  }

  async load(year, quiet = false, preferredMonth) {
    if (!this.isConnected || !this._hass?.user?.is_admin) return;
    const sequence = ++this.sequence;
    this.error = false;
    this.loading = true;
    if (!quiet) this.render();
    try {
      const query = {type: TYPE};
      if (validYear(year)) query.year = year;
      const result = decode(await this._hass.callWS(query));
      if (sequence !== this.sequence) return;
      this.data = result;
      if (preferredMonth?.slice(0, 4) === String(result.year)) this.month = preferredMonth;
      if (this.month?.slice(0, 4) !== getMonth(result.year, 1).slice(0, 4)) this.month = undefined;
    } catch {
      if (sequence !== this.sequence) return;
      if (quiet && this.data) return;
      this.data = undefined;
      this.error = true;
    } finally {
      if (sequence === this.sequence) {
        this.loading = false;
        this.render();
      }
    }
  }

  click(event) {
    const button = event.target.closest('button');
    if (!button || !this._hass?.user?.is_admin) return;
    const {category, metric, month, refresh, unit} = button.dataset;
    if (refresh !== undefined) { this.load(this.data?.year); return; }
    if (button.hasAttribute('data-add-bill')) { this.openEditor(); return; }
    if (button.dataset.editKind) {
      const row = this.data?.records.find(r => r.kind === button.dataset.editKind && r.month === button.dataset.editMonth);
      if (row) this.openEditor(row);
      return;
    }
    if (THEMES.includes(category)) {
      this.category = category;
      if (category === 'all') this.metric = 'cost';
      // A new category opens on its newest actual bill, if available.
      this.month = undefined;
    } else if (['cost', 'usage'].includes(metric) && this.category !== 'all') this.metric = metric;
    else if (GAS_UNITS.includes(unit)) { this.gasUnit = unit; this.month = undefined; }
    else if (validMonth(month)) this.month = month;
    else return;
    this.render();
  }

  clearEditor() {
    this.billForm = undefined;
    this.editorBusy = false;
    if (this.editor.open) this.editor.close();
    this.editor.replaceChildren();
  }

  openEditor(row) {
    if (!this._hass?.user?.is_admin || !this.data || this.editor.open) return;
    const w = COPY[this.language], d = this.data;
    const kind = row?.kind || (KINDS.includes(this.category) ? this.category : 'electricity');
    const month = row?.month || (String(d.year) === d.currentMonth.slice(0,4) ? d.currentMonth :
      this.month || latestMonth(d.records) || getMonth(d.year, 1));
    this.notice.textContent = '';
    this.editor.innerHTML = `<form aria-busy="false"><h2 id="bill-title">${row ? w.edit : w.add}</h2>
      <fieldset class="bill-fields"><label>${w.service}<select name="kind">
        ${KINDS.map(k => `<option value="${k}">${w[k]}</option>`).join('')}</select></label>
      <label>${w.month}<input name="month" type="month" required max="${d.currentMonth}" placeholder="YYYY-MM"></label>
      <label>${w.usage}<input name="consumption" inputmode="decimal" maxlength="18" required placeholder="0,00"></label>
      <label>${w.unit}<select name="unit"></select></label>
      <label class="bill-cost">${w.cost} (${d.currency})<input name="cost" inputmode="decimal" maxlength="18" required placeholder="0,00"></label></fieldset>
      <div class="bill-preview" hidden></div><p class="bill-error" role="alert"></p>
      <div class="bill-actions"><button class="action" type="button" data-cancel>${w.cancel}</button>
        <button class="action" type="button" data-back hidden>${w.back}</button>
        <button class="action primary" type="submit">${w.review}</button></div></form>`;
    const form = this.billForm = this.editor.querySelector('form');
    const find = selector => form.querySelector(selector);
    const input = name => form.elements.namedItem(name);
    const fields = find('fieldset'), preview = find('.bill-preview'), note = find('[role=alert]');
    const submit = find('[type=submit]'), cancel = find('[data-cancel]'), back = find('[data-back]');
    const current = () => this.isConnected && this.editor.open && this.billForm === form && this._hass?.user?.is_admin;
    const formatInput = value => (value / SCALE).toString() + '.' + (value % SCALE).toString().padStart(6,'0').replace(/0+$/,'').padEnd(1,'0');
    const syncUnit = previous => {
      const k = input('kind').value, units = k === 'gas' ? ['kWh','m³'] : [UNITS[k]];
      input('unit').replaceChildren(...units.map(u => new Option(u, u)));
      if (units.includes(previous)) input('unit').value = previous;
    };
    const format = new Intl.NumberFormat(this.language === 'tr' ? 'tr-TR' : 'en-US', {maximumFractionDigits:6});
    const summary = bill => {
      if (!bill || !KINDS.includes(bill.kind) || !validMonth(bill.month) ||
          (bill.unit !== UNITS[bill.kind] && !(bill.kind === 'gas' && bill.unit === 'kWh'))) throw Error('Bill data');
      const usage = readAmount(bill.consumption), cost = readAmount(bill.cost);
      if (usage === null || cost === null) throw Error('Bill amount');
      return [w[bill.kind], bill.month, format.format(Number(usage)/Number(SCALE)) + ' ' + bill.unit,
        format.format(Number(cost)/Number(SCALE)) + ' ' + d.currency].join(' · ');
    };
    let review;
    const resetReview = () => {
      review = undefined; preview.hidden = true; preview.replaceChildren(); fields.hidden = false;
      back.hidden = true; submit.textContent = w.review;
    };
    const busy = value => {
      this.editorBusy = fields.disabled = submit.disabled = cancel.disabled = back.disabled = value;
      form.setAttribute('aria-busy', String(value));
    };
    input('kind').value = kind;
    input('month').value = month;
    if (row) { input('consumption').value = formatInput(row.usage); input('cost').value = formatInput(row.cost); }
    syncUnit(row?.unit);
    input('kind').addEventListener('change', () => syncUnit());
    cancel.addEventListener('click', () => this.clearEditor());
    back.addEventListener('click', () => { resetReview(); note.textContent = ''; input('consumption').focus(); });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (!current() || this.editorBusy) return;
      const bill = review?.bill || Object.fromEntries(['kind','month','unit','consumption','cost'].map(k => [k,input(k).value.trim()]));
      if (!validMonth(bill.month) || bill.month > d.currentMonth || !BILL_DECIMAL.test(bill.consumption) || !BILL_DECIMAL.test(bill.cost)) {
        note.textContent = w.invalid; return;
      }
      busy(true); note.textContent = '';
      let focus;
      try {
        const result = await this._hass.callWS({type:BILL, ...bill, ...(review ? {review:review.token} : {})});
        if (!current()) return;
        if (review) {
          if (result?.saved !== true || result.year !== Number(bill.month.slice(0,4))) throw Error('Save result');
          this.clearEditor(); this.notice.textContent = w.saved;
          await this.load(result.year, false, bill.month);
          return;
        }
        if (!/^[a-f0-9]{64}$/.test(result?.review || '')) throw Error('Review result');
        const dl = document.createElement('dl');
        for (const [label,value] of [[w.oldBill,result.previous],[w.newBill,result.bill]]) {
          if (!value && label === w.oldBill) continue;
          const dt = document.createElement('dt'), dd = document.createElement('dd');
          dt.textContent = label; dd.textContent = summary(value); dl.append(dt,dd);
        }
        preview.replaceChildren(dl); review = {bill,token:result.review};
        preview.hidden = false; fields.hidden = true; back.hidden = false; submit.textContent = w.save;
        focus = submit;
      } catch (error) {
        if (!current()) return;
        resetReview();
        note.textContent = error?.code === 'record_changed' ? w.changed :
          ['invalid_amount','invalid_unit','invalid_period','invalid_format'].includes(error?.code) ? w.invalid : w.failed;
        focus = input('consumption');
      } finally { if (current()) { busy(false); focus?.focus(); } }
    });
    this.editor.showModal();
    if (row) input('consumption').focus();
  }

  render() {
    const wasOpen = this.main.querySelector('details')?.open;
    const focused = this.shadowRoot.activeElement?.dataset?.key;
    const words = COPY[this.language];
    const locale = this.language === 'tr' ? 'tr-TR' : 'en-US';
    const data = this.data;
    const action = `<button type="button" class="action primary" data-add-bill data-key="add-bill" ${data ? '' : 'disabled'}>${icon('plus')}${words.add}</button>`;
    const currency = data && new Intl.NumberFormat(locale, {style:'currency', currency:data.currency});
    const precise = new Intl.NumberFormat(locale, {maximumFractionDigits:6});
    const date = (month, form='long') => new Intl.DateTimeFormat(locale, {month:form, timeZone:'UTC'}).format(
      new Date(`${month}-01T12:00:00Z`));
    const amount = (micro, metric, unit) => metric === 'cost' ? currency.format(Number(micro) / Number(SCALE))
      : `${precise.format(Number(micro) / Number(SCALE))} ${unit}`;
    const tags = data ? [
      `<label for="ledger-year" class="sr-only">${words.year}</label><select id="ledger-year" data-key="year">`,
      data.years.map(year => `<option value="${year}" ${year === data.year ? 'selected' : ''}>${year}</option>`).join(''),
      '</select>',
    ].join('') : '';
    const allowed = this._hass?.user?.is_admin === true;
    const head = `<header class="head"><div class="brand"><ha-menu-button></ha-menu-button>
      <span class="mark">${icon('all')}</span><h1>${words.title}</h1></div>
      ${allowed ? `<div class="actions">${tags}<button class="action icon" type="button" data-refresh
      data-key="refresh" aria-label="${words.refresh}" title="${words.refresh}">${icon('refresh')}</button>${action}</div>` : ''}</header>`;

    let content = '';
    if (!allowed || !data) {
      const message = this._hass?.user && !allowed ? words.forbidden : this.error ? words.unavailable : words.loading;
      content = `<section class="card empty" role="status"><p>${message}</p>
        ${this.error && allowed ? `<button type="button" class="action" data-refresh data-key="retry">${words.tryAgain}</button>` : ''}</section>`;
    } else {
      const records = data.records;
      const rows = this.category === 'all' ? records : records.filter(row => row.kind === this.category);
      const gasUnits = GAS_UNITS.filter(unit => rows.some(row => row.kind === 'gas' && row.unit === unit));
      const chartUnit = this.category === 'gas' ?
        (gasUnits.includes(this.gasUnit) ? this.gasUnit : gasUnits[0] || UNITS.gas) : UNITS[this.category];
      const chartRows = this.metric === 'usage' ? rows.filter(row => row.unit === chartUnit) : rows;
      const monthList = Array.from({length:12}, (_, index) => getMonth(data.year, index + 1));
      const monthly = new Map(monthList.map(month => [month, chartRows.filter(row => row.month === month)]));
      const selected = this.month ?? latestMonth(chartRows);
      const selectedRows = monthly.get(selected) ?? [];
      const peak = Math.max(1, ...[...monthly.values()].map(items => Number(sum(items, this.metric))));
      const shown = (items, metric, unit) => items.length ? amount(sum(items, metric), metric, unit) : '—';
      const segments = (values, active, attribute, label, classes = '') =>
        `<div class="segments ${classes}" role="group" aria-label="${label}">${values.map(key =>
          `<button type="button" class="segment" data-${attribute}="${key}" data-key="${attribute}-${key}"
            aria-pressed="${active === key}">${words[key] || key}</button>`).join('')}</div>`;
      const cards = KINDS.map(kind => {
        const bills = records.filter(row => row.kind === kind);
        const units = (kind === 'gas' ? GAS_UNITS : [UNITS[kind]]).filter(unit => bills.some(row => row.unit === unit));
        const usage = units.map(unit => shown(bills.filter(row => row.unit === unit), 'usage', unit)).join(' · ');
        return `<button class="card ${kind}" type="button" data-key="card-${kind}" data-category="${kind}" aria-pressed="${this.category === kind}">
          <span class="cat"><span class="pict">${icon(kind)}</span>${words[kind]}</span>
          <span class="card-value numeric">${shown(bills, 'cost')}</span>
          <span class="quiet numeric">${bills.length ? usage : words.noBill}</span>
        </button>`;
      }).join('');
      const recent = records.slice().sort((a,b) => b.month.localeCompare(a.month) || KINDS.indexOf(a.kind)-KINDS.indexOf(b.kind))
        .slice(0,3);
      const peakLabel = amount(BigInt(peak === 1 && !chartRows.some(row => row[this.metric] > 0n) ? 0 : peak), this.metric, chartUnit);
      const points = monthList.map(month => {
        const bills = monthly.get(month);
        const number = sum(bills, this.metric);
        const ratio = Math.round(10000 * Number(number) / peak) / 100;
        const value = bills.length ? amount(number, this.metric, chartUnit) : words.noBill;
        return `<button class="point" type="button" data-month="${month}" data-key="point-${month}"
          aria-pressed="${selected === month}" aria-label="${date(month)}: ${value}" title="${date(month)}: ${value}">
          <span class="well" aria-hidden="true">${bills.length ?
            `<span class="column" style="--size:${ratio}%"></span>` : '<span class="missing">·</span>'}</span>
          <span class="short" aria-hidden="true">${date(month,'short')}</span></button>`;
      }).join('');
      const readout = !selected ? '' : `<div class="readout" aria-live="polite"><h3>${date(selected)} ${data.year}</h3>
        ${selectedRows.length ? `<div class="readout-list">${selectedRows.map(row =>
          `<div class="readout-item ${row.kind}"><span class="quiet">${words[row.kind]}</span>
            <strong class="numeric">${amount(row.cost, 'cost')}</strong><span class="quiet numeric">${amount(row.usage, 'usage', row.unit)}</span></div>`).join('')}</div>`
          : `<p class="quiet">${words.noBill}</p>`}</div>`;
      const table = rows.slice().sort((a,b) => b.month.localeCompare(a.month) || KINDS.indexOf(a.kind)-KINDS.indexOf(b.kind));
      const rowHTML = row => `<tr><td>${date(row.month)}</td><td>${words[row.kind]}</td>
        <td class="align">${amount(row.usage, 'usage', row.unit)}</td><td class="align">${amount(row.cost,'cost')}</td>
        <td><button class="bill-edit" data-edit-kind="${row.kind}" data-edit-month="${row.month}" aria-label="${words.edit}: ${words[row.kind]} · ${date(row.month)}">${words.edit}</button></td></tr>`;
      const recentSection = recent.length ? `<section class="recent card lower" aria-labelledby="recent-title">
        <h2 id="recent-title">${words.recent}</h2><ul>${recent.map(row => `<li><div>
          <span class="cat"><span class="pict ${row.kind}">${icon(row.kind)}</span>${words[row.kind]}</span>
          <span class="quiet date">${date(row.month)}</span></div><strong class="numeric cost">${amount(row.cost,'cost')}</strong></li>`).join('')}</ul></section>` : '';
      content = `${segments(THEMES,this.category,'category',words.group,'categories')}
        <section class="hero card ${this.category}" aria-label="${words.total}">
          <div class="hero-copy"><p class="hero-label">${this.category === 'all' ? words.total : words[this.category]}</p>
          <p class="hero-value numeric">${shown(rows,'cost')}</p>
          <p class="hero-note">${rows.length} ${words.bills}</p></div>
          <span class="pict hero-pict">${icon(this.category)}</span></section>
        ${this.category === 'all' ? `<div class="metric-grid" aria-label="${words.group}">${cards}</div>` : ''}
        <section class="section chart-section ${this.category}" aria-labelledby="period-title">
          <div class="card chart-card"><div class="heading"><h2 id="period-title">${words.period}</h2>
            <span class="quiet">${this.metric === 'cost' ? data.currency : chartUnit}</span></div>
            ${this.category === 'all' ? '' : `<div class="filters">${segments(['cost','usage'],this.metric,'metric',words.metric)}
              ${this.category === 'gas' && this.metric === 'usage' && gasUnits.length > 1 ?
                segments(gasUnits, chartUnit, 'unit', words.unit) : ''}</div>`}
            ${rows.length ? `<div class="chart-scale numeric" aria-hidden="true">${peakLabel}</div><div class="chart" role="group" aria-label="${words.period}">${points}</div>${readout}` :
              `<div class="empty"><p class="quiet">${words.noBill}</p></div>`}</div></section>
        ${this.category === 'all' ? recentSection : ''}
        ${rows.length ? `<details class="section card detail" ${wasOpen ? 'open' : ''}><summary data-key="details">${words.details}${icon('chev')}</summary>
          <div class="table-wrap"><table><thead><tr><th scope="col">${words.month}</th>
          <th scope="col">${words.service}</th><th scope="col" class="align">${words.usage}</th>
          <th scope="col" class="align">${words.cost}</th><th scope="col"><span class="sr-only">${words.edit}</span></th></tr></thead><tbody>${table.map(rowHTML).join('')}</tbody></table></div></details>` : ''}
        <footer class="bill-footer"><a href="${MANAGE}">${words.manage}</a></footer>`;
    }
    this.main.lang = this.language;
    this.main.setAttribute('aria-busy', String(this.loading));
    this.main.innerHTML = head + content;
    const menu = this.shadowRoot.querySelector('ha-menu-button');
    menu.hass = this._hass;
    menu.narrow = this._narrow;
    if (focused) [...this.main.querySelectorAll('[data-key]')].find(node => node.dataset.key === focused)?.focus({preventScroll:true});
  }
}
if (!customElements.get('energy-ledger-panel')) customElements.define('energy-ledger-panel', EnergyLedgerPanel);
