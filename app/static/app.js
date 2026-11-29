const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (n, d = 0) => n == null ? '-' : Number(n).toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d}).replace(/,/g, ' ');
const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const mlabel = m => MONTHS[parseInt(m.slice(5, 7), 10) - 1] || m;
const C = {red: 'var(--danger)', teal: 'var(--accent)', ink: 'var(--ink)', muted: 'var(--muted-2)', line: 'var(--line)'};
const TOPIC = {shipping_price: 'Shipping price', product_quality: 'Product quality', delivery_delay: 'Delivery delay', product_price: 'Product price', other: 'Other'};
const UNIT = {retention: '%', cac: ' DT', revenue: ' DT', profit: ' DT'};
let DATA = null;
let DATA_ORIGIN = 'User-provided CSV';
const safeUrl = value => /^https?:\/\//i.test(String(value || '')) ? String(value) : '';

/* ---------- small SVG line chart ---------- */
function niceScale(lo, hi, n = 4) {
  const span = (hi - lo) || 1, raw = span / n, p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
  return {lo: Math.floor(lo / step + 1e-9) * step, hi: Math.ceil(hi / step - 1e-9) * step, step};
}
function lineChart({labels, series, marks = [], yFmt = v => fmt(v), w = 420, h = 210, yMin = null, yMax = null, every = 1}) {
  const pad = {l: 56, r: 14, t: 14, b: 28};
  const all = series.flatMap(s => s.values);
  const ns = niceScale(yMin ?? Math.min(...all), yMax ?? Math.max(...all));
  const lo = ns.lo, hi = ns.hi;
  const X = i => pad.l + (w - pad.l - pad.r) * i / (labels.length - 1);
  const Y = v => pad.t + (h - pad.t - pad.b) * (1 - (v - lo) / (hi - lo));
  let g = '';
  for (let v = lo; v <= hi + ns.step / 1000; v += ns.step) {
    const y = Y(v);
    g += `<line x1="${pad.l}" x2="${w - pad.r}" y1="${y}" y2="${y}" stroke="${C.line}"/><text x="${pad.l - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="${C.muted}">${yFmt(v)}</text>`;
  }
  labels.forEach((l, i) => { if (i % every === 0) g += `<text x="${X(i)}" y="${h - 8}" text-anchor="middle" font-size="11" fill="${C.muted}">${l}</text>`; });
  series.forEach(s => {
    g += `<polyline fill="none" stroke="${s.color}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round" points="${s.values.map((v, i) => X(i) + ',' + Y(v)).join(' ')}"/>`;
  });
  marks.forEach(mk => { g += `<circle cx="${X(mk.i)}" cy="${Y(mk.v)}" r="6" fill="var(--surface)" stroke="${mk.color || C.red}" stroke-width="3"/>`; });
  return `<svg viewBox="0 0 ${w} ${h}" role="img">${g}</svg>`;
}

/* ---------- sections ---------- */
function renderInside(d) {
  const s = d.summary, months = d.months.map(mlabel);
  const bad = s.runway_months != null && s.runway_months < 6;
  const marksFor = metric => d.flags.filter(f => f.kind === 'zscore' && f.metric === metric).map(f => ({i: f.index, v: d.series[metric][f.index]}));
  $('s-inside').innerHTML = `
    <h2>Inside ${esc(d.startup)}</h2>
    <p class="sub">${esc(d.industry)} &middot; ${esc(s.month_first)} to ${esc(s.month_last)}. Numbers from formulas, not AI.</p>
    <div class="tiles">
      <div class="tile ${bad ? 'bad' : ''}"><div class="l">Cash left</div><div class="v">${s.runway_months == null ? 'No loss' : fmt(s.runway_months, 1) + ' months'}</div><div class="s">${fmt(s.cash)} DT · -${fmt(s.monthly_loss)} DT/month</div></div>
      <div class="tile bad"><div class="l">Returning customers</div><div class="v">${fmt(s.retention_start)}% &rarr; ${fmt(s.retention_now)}%</div><div class="s">${fmt(s.retention_drop_points, 0)} points lost</div></div>
      <div class="tile bad"><div class="l">Cost per customer</div><div class="v">${fmt(s.cac_start)} &rarr; ${fmt(s.cac_now)} DT</div><div class="s">+${s.cac_increase_pct}%</div></div>
      <div class="tile"><div class="l">Monthly revenue</div><div class="v">${fmt(s.revenue_start)} &rarr; ${fmt(s.revenue_now)}</div><div class="s">DT</div></div>
    </div>
    <div class="charts">
      <div class="chart"><h3>Returning customers (%)</h3>${lineChart({labels: months, series: [{values: d.series.retention, color: C.ink}], marks: marksFor('retention'), yFmt: v => fmt(v)})}</div>
      <div class="chart"><h3>Cost per customer (DT)</h3>${lineChart({labels: months, series: [{values: d.series.cac, color: C.ink}], marks: marksFor('cac'), yFmt: v => fmt(v)})}</div>
      <div class="chart"><h3>Cash (DT)</h3>${lineChart({labels: months, series: [{values: d.series.cash, color: C.ink}], yFmt: v => fmt(v)})}</div>
    </div>
    <p class="proof">Red circles: alarm months.</p>`;
}

function renderOutside(d) {
  const o = d.outside, cm = o.comments;
  const comp = o.competitors.map(c => {
    const ch = c.change, sg = c.signal;
    const rows = [...ch.removed.map(t => `<div class="rm">- ${esc(t)}</div>`), ...ch.added.map(t => `<div class="ad">+ ${esc(t)}</div>`)].join('');
    const sourceUrl = safeUrl(ch.url);
    const sourceLabel = sourceUrl ? `<a class="source-link" href="${esc(sourceUrl)}" target="_blank" rel="noopener noreferrer">Open page ↗</a>` : esc(ch.url || 'Local demo');
    const note = ch.changed ? `<div class="diff">${rows}</div>`
      : `<p class="sub">${esc(ch.error || (sg ? 'Baseline saved.' : (ch.note || 'No change.')))}</p>`;
    const signal = sg ? `<div class="signal"><b>${esc(sg.summary)}</b>${sg.first_snapshot ? 'Current snapshot' : `Observed ${esc(sg.date || 'date not provided')}`}<br>${sourceLabel}<br><span class="tag">${sg.method === 'llm' ? 'LLM · checked' : 'Rules'}</span>${sg.evidence ? `<div style="margin-top:6px;color:#607483;font-size:12px">Evidence: ${esc(sg.evidence)}</div>` : ''}</div>` : (sourceUrl ? `<div class="signal">${sourceLabel}</div>` : '');
    return `<p style="font-weight:700;font-size:11px;margin-bottom:8px">${esc(ch.name)}</p>${note}${signal}`;
  }).join('');
  const bars = cm ? Object.entries(cm.negative_by_topic).sort((a, b) => b[1] - a[1]).map(([t, n]) =>
    `<div class="bar"><span>${TOPIC[t] || t}: ${n}</span><i style="width:${Math.round(100 * n / cm.negative_recent)}%"></i></div>`).join('') : '';
  const commentsBox = cm ? `<div class="bignum">${cm.shipping_share_pct}%</div><p style="margin:8px 0 12px">of negative comments since ${esc(cm.recent_from)} mention shipping (${cm.shipping_negative_recent}/${cm.negative_recent}).</p>${bars}<span class="tag">${cm.total} comments · ${cm.method === 'llm' ? 'LLM' : 'rules'}</span><p class="proof">Source: ${esc(cm.source_label || 'comments CSV')}. ${cm.fallback_reason ? `Fallback: ${esc(cm.fallback_reason)}. ` : ''}Authors not verified.</p>` : `<p class="sub">${esc(d.comments_error || 'No comments file.')}</p>`;
  const news = o.news.slice(0, 12).map(n => {
    const link = safeUrl(n.link);
    const title = link ? `<a href="${esc(link)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} ↗</a>` : esc(n.title);
    return `<li>${title}<span class="chip ${esc(n.tag)}">${esc(n.tag.replace('_', ' '))}</span><small>${esc(n.source)} · ${esc(n.date)}</small></li>`;
  }).join('');
  $('s-outside').innerHTML = `
    <h2>Market signals</h2>
    <p class="sub">Competitors, customers and news — linked to sources.</p>
    <div class="cols3">
      <div class="box"><h3>Competitor pages</h3>${o.competitor_note ? `<p class="sub" style="margin-bottom:10px">${esc(o.competitor_note)}</p>` : ''}${comp || '<p class="sub">No competitor URL.</p>'}</div>
      <div class="box"><h3>Customer voice</h3>${commentsBox}</div>
      <div class="box"><h3>Live news</h3>${news ? `<ul class="news">${news}</ul>` : '<p class="sub">No news returned right now.</p>'}<p class="proof">Keyword tags. Links go to publishers. Verify before acting.</p></div>
    </div>`;
}

function renderAlert(d) {
  const ew = d.early_warning, s = d.summary;
  if (!d.flags.length) {
    $('s-alert').innerHTML = `<div class="alert-banner ok"><h2>No alarm</h2><p>All numbers are in range.</p></div>`;
    return;
  }
  const by = {};
  d.flags.forEach(f => { (by[f.metric] = by[f.metric] || {label: f.label}); if (f.kind === 'zscore' && !by[f.metric].z) by[f.metric].z = f; if (f.kind === 'trend') by[f.metric].t = f; });
  const cards = Object.entries(by).map(([m, x]) => `<div class="flag"><b>${esc(x.label)}</b>${x.z ? `${mlabel(x.z.month)}: ${fmt(x.z.value)}${UNIT[m]} vs ${fmt(x.z.normal)}${UNIT[m]} (z ${x.z.z})` : ''}${x.t ? `<br>${x.t.months} months worsening` : ''}</div>`).join('');
  $('s-alert').innerHTML = `
    <div class="alert-banner"><h2>Tripwire alert</h2>
      <p>${ew ? `First alarm: <b>${esc(mlabel(ew.month))}</b>, ${ew.months_earlier} months ago. Cash runway then: ${fmt(ew.runway_then, 0)} months. Now: ${fmt(s.runway_months, 1)} months.` : 'Unusual changes found.'}</p></div>
    <div class="flags">${cards}</div>
    <p class="proof">Rule: z-score above 3 vs the previous 4 months, or 3 months in the wrong direction.</p>`;
}

function renderTest(d) {
  const p = d.scenario.params;
  $('s-test').innerHTML = `
    <h2>Test before you decide</h2>
    <p class="sub">Adjust assumptions. Formula-calculated.</p>
    <div class="testgrid">
      <div class="box">
        <div class="ctl"><label>Spend less on ads <output id="o_ad">${p.ad_cut_pct}%</output></label><input id="r_ad" type="range" min="0" max="50" step="1" value="${p.ad_cut_pct}"></div>
        <div class="ctl"><label>Returning customers (points) <output id="o_ret">+${p.retention_gain_pts}</output></label><input id="r_ret" type="range" min="0" max="30" step="1" value="${p.retention_gain_pts}"></div>
        <div class="ctl"><label>Lower shipping cost <output id="o_ship">${p.shipping_discount} DT</output></label><input id="r_ship" type="range" min="0" max="5" step="0.5" value="${p.shipping_discount}"></div>
        <details><summary>More assumptions</summary>
          <div class="ctl"><label>Ad cut that loses new customers <output id="o_eff">${p.ad_efficiency}</output></label><input id="r_eff" type="range" min="0" max="1" step="0.1" value="${p.ad_efficiency}"></div>
          <div class="ctl"><label>Materials per order <output id="o_var">${p.var_cost} DT</output></label><input id="r_var" type="range" min="0" max="15" step="0.5" value="${p.var_cost}"></div>
        </details>
      </div>
      <div class="box"><div id="testOut"></div></div>
    </div>`;
  ['ad', 'ret', 'ship', 'eff', 'var'].forEach(k => $('r_' + k).addEventListener('input', () => { syncLabels(); debounceTest(); }));
  paintTest(d.scenario, d.projection);
}
function syncLabels() {
  $('o_ad').textContent = $('r_ad').value + '%'; $('o_ret').textContent = '+' + $('r_ret').value;
  $('o_ship').textContent = $('r_ship').value + ' DT'; $('o_eff').textContent = $('r_eff').value; $('o_var').textContent = $('r_var').value + ' DT';
}
function paintTest(sc, pj) {
  const idx = Array.from({length: 13}, (_, i) => i);
  const zero = arr => { const i = arr.findIndex(v => v <= 0); return i < 0 ? [] : [{i, v: 0, color: null}]; };
  const gain = sc.runway_gain;
  const nowTxt = sc.runway_now == null ? '—' : fmt(sc.runway_now, 1) + ' months';
  const newTxt = sc.runway_months == null ? 'No loss' : fmt(sc.runway_months, 1) + ' months';
  const gainTxt = gain == null ? '' : (gain >= 0 ? '+' : '') + fmt(gain, 1) + ' months';
  $('testOut').innerHTML = `
    <div class="result">
      <div class="result-stat"><span>Today</span><b>${nowTxt}</b></div>
      <div class="result-stat is-new"><span>New plan</span><b>${newTxt}</b>${gainTxt ? `<em>${gainTxt}</em>` : ''}</div>
    </div>
    <p style="font-size:14px;color:var(--muted)">Monthly loss: ${fmt(sc.monthly_loss_now)} DT &rarr; ${fmt(sc.monthly_loss)} DT</p>
    ${lineChart({labels: idx.map(String), series: [{values: pj.baseline, color: C.red}, {values: pj.scenario, color: C.teal}], marks: [sc.runway_now, sc.runway_months].map((r, k) => r != null && r <= 12 ? {i: r, v: 0, color: k ? C.teal : C.red} : null).filter(Boolean), w: 520, h: 230, every: 2, yMin: 0})}
    <p style="font-size:13px;color:var(--muted);margin-top:4px"><span style="color:${C.red}">&#9632;</span> Today's plan &nbsp; <span style="color:${C.teal}">&#9632;</span> New plan &nbsp; (months from today, cash in DT)</p>
    <div class="assume"><b>Assumptions, not facts:</b> shipping +${sc.params.retention_gain_pts} pts retention; ad cut loses ${fmt(sc.params.ad_cut_pct * sc.params.ad_efficiency, 0)}% of new customers; materials ${sc.params.var_cost} DT/order.</div>`;
}
let tTimer;
function debounceTest() { clearTimeout(tTimer); tTimer = setTimeout(runTest, 120); }
async function runTest() {
  const body = {base: DATA.summary.base, ad_cut_pct: +$('r_ad').value, retention_gain_pts: +$('r_ret').value, shipping_discount: +$('r_ship').value, ad_efficiency: +$('r_eff').value, var_cost: +$('r_var').value};
  const r = await fetch('/api/scenario', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const j = await r.json(); paintTest(j.scenario, j.projection);
}

function renderAdvice(d) {
  const e = d.explanation, dec = d.decision;
  const chips = [['continue', 'Continue'], ['improve', 'Improve'], ['pivot', 'Pivot'], ['explore', 'Explore'], ['recheck', 'Re-check']]
    .map(([k, l]) => `<span class="dchip ${k === dec.code ? 'on' : ''}">${l}</span>`).join('');
  const li = a => a.map(x => `<li>${esc(x)}</li>`).join('');
  const how = e.method === 'llm' ? `Explained by ${esc(d.ai.model)}. Numbers checked.` : (d.ai.mode === 'live' ? `Template used: ${esc(e.fallback_reason || 'validation failed')}.` : 'Offline: rules and template.');
  $('s-advice').innerHTML = `
    <h2>Advice</h2>
    <div class="decision">${chips}</div>
    <p class="headline">${esc(e.headline)}</p>
    <div class="four">
      <div class="box"><h3>Facts</h3><ul>${li(e.facts)}</ul></div>
      <div class="box"><h3>Likely causes</h3><ul>${li(e.likely_causes)}</ul></div>
      <div class="box chk"><h3>To check</h3><ul>${li(e.to_check)}</ul></div>
      <div class="box"><h3>Next steps</h3><ul>${li(e.next_steps)}</ul></div>
    </div>
    <p class="proof"><b>Why this advice:</b> ${dec.reasons.map(esc).join(' ')}<br>${how}</p>
    <div class="founder"><b>Your decision:</b>
      <button class="primary" style="padding:10px 20px;font-size:15px" data-d="accept">Accept</button>
      <button class="secondary" data-d="think">Think about it</button><span id="founderOut" class="accepted"></span></div>`;
  document.querySelectorAll('[data-d]').forEach(b => b.addEventListener('click', () => {
    $('founderOut').textContent = b.dataset.d === 'accept' ? 'Recorded: ' + dec.label + '.' : 'Alarm keeps watching.';
  }));
}

function renderFuture() {
  const roadmap = [
    ['User accounts', 'Save each report and compare your own months over time.'],
    ['Weekly automatic runs', 'Schedule the watch so a competitor change is caught without clicking Run.'],
    ['Accounting tool connections', 'Import cash and costs directly instead of uploading a CSV.'],
    ['Arabic and dialect support', 'Read comments in Arabic and Tunisian dialect with the same number checks.']
  ];
  const cards = roadmap.map(([title, text], i) => `<div class="box roadmap-card"><span class="road-num">0${i + 1}</span><h3>${esc(title)}</h3><p class="sub" style="margin:0">${esc(text)}</p><button class="roadmap-status" type="button" data-roadmap="${i}"><span></span>Future capability</button></div>`).join('');
  $('s-future').innerHTML = `
    <h2>Future roadmap</h2>
    <p class="sub">Planned product directions. These are future capabilities, not current errors or bugs.</p>
    <div class="roadmap">${cards}</div>
    <p class="proof">Available now: CSV analysis, alarms, market signals, scenario tests, verified LLM reading.</p>`;
}

/* ---------- run ---------- */
const STAGES = [['s-inside', 'Calculating metrics'], ['s-outside', 'Collecting signals'], ['s-alert', 'Checking alarms'], ['s-test', 'Testing scenarios'], ['s-advice', 'Preparing advice'], ['s-future', 'Loading roadmap']];
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function show(d) {
  DATA = d;
  updateOverview(d);
  $('reportLabel').hidden = false;
  $('reportNav').hidden = false;
  $('reportMeta').textContent = `${d.startup} · ${d.summary.month_first} to ${d.summary.month_last} · generated ${d.generated}`;
  $('dataDisclaimer').textContent = DATA_ORIGIN;
  document.querySelectorAll('.stage').forEach(s => s.classList.remove('show'));
  const wire = document.querySelector('.wire');
  if (wire) wire.classList.remove('alarm');
  setWire(0); $('error').hidden = true; $('printBtn').hidden = true;
  renderInside(d); renderOutside(d); renderAlert(d); renderTest(d); renderAdvice(d); renderFuture();
  $('loader').hidden = false;
  for (let i = 0; i < STAGES.length; i++) {
    $('loaderText').textContent = STAGES[i][1];
    await sleep(i === 0 ? 280 : 220);
    const sec = $(STAGES[i][0]);
    if (!sec) {
      console.warn(`Tripwire report section is missing: ${STAGES[i][0]}; skipping it.`);
      continue;
    }
    sec.classList.add('show');
    setWire((i + 1) / STAGES.length);
    if (wire && STAGES[i][0] === 's-alert' && d.flags.length) wire.classList.add('alarm');
    sec.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  $('loader').hidden = true; $('printBtn').hidden = false;
}
function setWire(p) {
  const fill = $('wireFill'), dot = $('wireDot');
  if (fill) fill.style.width = (p * 100) + '%';
  if (dot) dot.style.left = `calc(${p * 100}% - 9px)`;
}
function fail(msg) { $('loader').hidden = true; const e = $('error'); e.textContent = msg; e.hidden = false; }

async function call(url, opts) {
  $('loader').hidden = false; $('loaderText').textContent = 'Preparing your analysis'; $('error').hidden = true;
  $('reportLabel').hidden = true;
  $('reportNav').hidden = true;
  document.querySelectorAll('.stage').forEach(s => s.classList.remove('show'));
  try {
    const r = await fetch(url, opts);
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || 'Something went wrong');
    await show(j);
  } catch (e) { fail(e.message); }
}
$('sampleBtn').addEventListener('click', async () => {
  const choice = $('sampleSelect').value;
  if (choice === 'artisana') {
    DATA_ORIGIN = 'Fictional demo';
    return call('/api/demo');
  }
  const names = {steady: 'Steady shop', growth: 'Growing shop', pressure: 'Cash pressure', retention: 'Retention drop',
    fashion_boutique: 'Fashion boutique', beauty_store: 'Beauty store', electronics_shop: 'Electronics shop',
    coffee_food_shop: 'Coffee & food shop', home_goods: 'Home goods shop'};
  const industries = {steady: 'Online retail', growth: 'Online retail', pressure: 'Online retail', retention: 'Online retail',
    fashion_boutique: 'Fashion retail', beauty_store: 'Beauty and personal care retail', electronics_shop: 'Consumer electronics retail',
    coffee_food_shop: 'Coffee and food retail', home_goods: 'Home goods retail'};
  DATA_ORIGIN = 'Synthetic test data';
  try {
    $('loader').hidden = false; $('loaderText').textContent = 'Loading test scenario'; $('error').hidden = true;
    const response = await fetch(`/static/examples/${encodeURIComponent(choice)}.csv`);
    if (!response.ok) throw new Error('Could not load the sample CSV.');
    const fd = new FormData();
    fd.append('file', new Blob([await response.text()], {type: 'text/csv'}), `${choice}.csv`);
    fd.append('startup', names[choice]); fd.append('industry', industries[choice]);
    fd.append('competitor_url', $('competitorUrl').value.trim());
    if ($('commentsFile').files[0]) fd.append('comments_file', $('commentsFile').files[0]);
    await call('/api/analyze', {method: 'POST', body: fd});
  } catch (e) { fail(e.message); }
});
$('csvFile').addEventListener('change', e => { $('fileName').textContent = e.target.files[0]?.name || 'Choose monthly CSV'; });
$('commentsFile').addEventListener('change', e => { $('commentsFileName').textContent = e.target.files[0]?.name || 'Add matching comments CSV (optional)'; });
$('uploadForm').addEventListener('submit', e => {
  e.preventDefault();
  const file = $('csvFile').files[0];
  if (!file) return fail('Choose a CSV file first.');
  DATA_ORIGIN = 'Uploaded data';
  const fd = new FormData(); fd.append('file', file); fd.append('startup', $('startupName').value || 'My startup');
  fd.append('industry', $('industryName').value || 'Online retail');
  fd.append('competitor_url', $('competitorUrl').value.trim());
  if ($('commentsFile').files[0]) fd.append('comments_file', $('commentsFile').files[0]);
  call('/api/analyze', {method: 'POST', body: fd});
});
$('printBtn').addEventListener('click', () => window.print());
function updateOverview(d) {
  const cards = document.querySelectorAll('.metric-card strong');
  const smalls = document.querySelectorAll('.metric-card small');
  const status = document.querySelector('.live-label');
  const statusTitle = document.querySelector('.status-card h2');
  if (cards[0]) cards[0].textContent = d.summary.runway_months == null ? 'No loss' : `${fmt(d.summary.runway_months, 1)} mo`;
  if (cards[1]) cards[1].textContent = `${fmt(d.summary.retention_now)}%`;
  if (cards[2]) cards[2].textContent = String(d.flags.length);
  if (smalls[0]) smalls[0].textContent = `${fmt(d.summary.monthly_loss)} DT / month`;
  if (smalls[1]) smalls[1].textContent = `${fmt(d.summary.retention_drop_points, 0)} pt change`;
  if (smalls[2]) smalls[2].textContent = d.flags.length ? 'Active risk signals' : 'No active alarm';
  if (status) status.innerHTML = '<i></i>Report ready';
  if (statusTitle) statusTitle.textContent = `${esc(d.startup)} review is ready`;
}

function badge(text, cls, note) {
  const b = $('aiBadge'); b.textContent = text; b.className = 'badge' + cls; b.title = note || '';
  const n = $('llmNote'); n.hidden = !note; n.textContent = note || '';
}
async function checkLLM() {
  badge('AI: checking…', '');
  try {
    const j = await (await fetch('/api/llm/check')).json();
    if (j.status === 'ok') badge(`AI: live · ${j.model}`, ' live');
    else if (j.status === 'offline') badge('AI: offline mode', '');
    else badge('AI: LLM error', ' err', j.error || 'LLM check failed.');
  } catch (e) { badge('AI: LLM error', ' err', e.message); }
}
fetch('/api/source-examples').then(r => r.json()).then(payload => {
  const links = (payload.items || []).map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer"><b>${esc(x.name)}</b><small>${esc(x.kind)}</small><span>${esc(x.url)}</span></a>`).join('');
  $('realSources').innerHTML = links || 'No public URLs configured.';
}).catch(() => { $('realSources').textContent = 'Could not load the source directory.'; });
fetch('/api/health').then(r => r.json()).then(h => {
  if (h.ai_mode !== 'live') { badge('AI: offline mode', ''); return; }
  $('checkLlmBtn').hidden = false;
  badge(`AI: live · ${h.model}`, ' live');
  checkLLM(); // verify key + model for real, so the badge cannot lie
}).catch(() => {});
$('checkLlmBtn').addEventListener('click', checkLLM);


// ===== Flow stepper =====
(function initFlow(){
  const panels = Array.from(document.querySelectorAll('.flow-panel'));
  const chips = Array.from(document.querySelectorAll('.flow-step'));
  const fill = document.getElementById('flowFill');
  const label = document.getElementById('flowStepLabel');
  if (!panels.length || !fill) return;
  let step = 0;
  function showStep(n, shouldScroll = true){
    step = Math.max(0, Math.min(panels.length - 1, n));
    panels.forEach((p,i)=>p.classList.toggle('active', i===step));
    chips.forEach((c,i)=>{ c.classList.toggle('active', i===step); c.classList.toggle('done', i<step); });
    fill.style.width = ((step+1)/panels.length*100) + '%';
    if (label) label.textContent = `Step ${step+1} of ${panels.length}`;
    const top = document.querySelector('.workbench');
    if (shouldScroll && top) top.scrollIntoView({behavior:'smooth', block:'nearest'});
  }
  document.querySelectorAll('.flow-next').forEach(b=>b.addEventListener('click', ()=>{
    if (step === 0 && !$('startupName').value.trim()) { $('startupName').focus(); return; }
    if (step === 1 && !$('industryName').value.trim()) { $('industryName').focus(); return; }
    showStep(step+1);
  }));
  document.querySelectorAll('.flow-back').forEach(b=>b.addEventListener('click', ()=>showStep(step-1)));
  chips.forEach(c=>c.addEventListener('click', ()=>showStep(parseInt(c.dataset.step,10)||0)));
  document.querySelectorAll('.choice[data-fill], .hint[data-fill]').forEach(b=>b.addEventListener('click', ()=>{
    const el = document.getElementById(b.dataset.fill);
    if (el) { el.value = b.dataset.value || ''; el.dispatchEvent(new Event('input',{bubbles:true})); el.focus(); }
  }));
  document.querySelectorAll('.flow-input').forEach(inp=>inp.addEventListener('keydown', e=>{
    if (e.key === 'Enter') { e.preventDefault(); const next = inp.closest('.flow-panel')?.querySelector('.flow-next'); if (next) next.click(); }
  }));
  showStep(0, false);
})();


// ===== Theme toggle =====
(function initTheme(){
  const btn = document.getElementById('themeToggle');
  const root = document.documentElement;
  const saved = localStorage.getItem('tripwire-theme-v2');
  function apply(theme){
    root.setAttribute('data-theme', theme);
    if (btn) { btn.textContent = '◐'; btn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'); }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#11140f' : '#f6f5f0');
  }
  apply(saved || 'light');
  btn?.addEventListener('click', ()=>{ const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; localStorage.setItem('tripwire-theme-v2', next); apply(next); });
})();


// ===== Overview demo shortcut =====
(function initOverviewDemo(){
  const btn = document.getElementById('overviewSampleBtn');
  const sample = document.getElementById('sampleBtn');
  if (!btn || !sample) return;
  btn.addEventListener('click', () => {
    const start = document.getElementById('start');
    start?.scrollIntoView({behavior: 'smooth', block: 'start'});
    setTimeout(() => {
      const market = document.querySelector('[data-step="1"]');
      market?.click();
    }, 350);
  });
})();

// ===== No decorative cursor effect: keep the workspace calm and precise =====


// ===== Sidebar navigation =====
(function initSideNav(){
  const links = Array.from(document.querySelectorAll('.side-nav a'));
  if (!links.length) return;
  const targets = links.map(a => document.querySelector(a.getAttribute('href'))).filter(Boolean);
  links.forEach(a => a.addEventListener('click', (e) => {
    const target = document.querySelector(a.getAttribute('href'));
    if (!target) return;
    if (a.getAttribute('href').startsWith('#s-') && !target.classList.contains('show')) {
      e.preventDefault();
      document.getElementById('start')?.scrollIntoView({behavior: 'smooth', block: 'start'});
      return;
    }
    links.forEach(l => l.classList.toggle('active', l === a));
  }));
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        const link = links.find(l => l.getAttribute('href') === '#' + entry.target.id);
        if (link) links.forEach(l => l.classList.toggle('active', l === link));
      });
    }, {rootMargin: '-15% 0px -70% 0px'});
    targets.forEach(t => io.observe(t));
  }
})();
