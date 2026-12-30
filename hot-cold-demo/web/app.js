let demo = null;
let mode = 'demo';

const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pretty = (value) => JSON.stringify(value, null, 2);
// Font Awesome Free "database" icon (fa-database), rendered inline so the demo remains offline.
const databaseIcon = () => '<svg viewBox="0 0 448 512" aria-hidden="true"><path d="M448 80c0 44.2-100.3 80-224 80S0 124.2 0 80 100.3 0 224 0 448 35.8 448 80zM0 160c0 44.2 100.3 80 224 80s224-35.8 224-80v80c0 44.2-100.3 80-224 80S0 284.2 0 240v-80zm0 160c0 44.2 100.3 80 224 80s224-35.8 224-80v80c0 44.2-100.3 80-224 80S0 444.2 0 400v-80z"/></svg>';

function renderThemeButton() {
  const dark = document.documentElement.dataset.theme === 'dark';
  $('theme-toggle').textContent = dark ? '☀ Light' : '☾ Dark';
  $('theme-toggle').setAttribute('aria-pressed', String(dark));
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  localStorage.setItem('demo-theme', next);
  renderThemeButton();
}

async function api(path, options = {}) {
  const response = await fetch(path, {headers:{'Content-Type':'application/json'}, ...options});
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `Request failed: ${response.status}`);
  return body;
}

function notice(message = '', kind = 'info') { $('notice').innerHTML = message ? `<div class="${kind}">${esc(message)}</div>` : ''; }
function metric(label, value) { return `<div class="metric"><span class="muted">${esc(label)}</span><strong>${esc(value)}</strong></div>`; }

function renderSteps() {
  $('steps').innerHTML = demo.stepLabels.map((label, i) => {
    const number = i + 1;
    if (number === demo.currentStep) return `<button class="step current" data-current="1">▶ CURRENT · ${number} · ${esc(label)}</button>`;
    if (number <= demo.state.step) return `<button class="step done" data-review="${number}">✓ ${number} · ${esc(label)}</button>`;
    return `<div class="step future">○ ${number} · ${esc(label)}</div>`;
  }).join('');
  document.querySelector('[data-current]')?.addEventListener('click', showDemo);
  document.querySelectorAll('[data-review]').forEach(button => button.addEventListener('click', () => showReview(Number(button.dataset.review))));
  $('prepare-all').classList.toggle('hidden', demo.state.step >= 2);
}

function rowsTable(item) {
  if (!item) return '<div class="info"><span class="spinner dark-spinner"></span>Loading this collection independently…</div>';
  if (!item.exists) return `<div class="info">Collection is absent</div>`;
  if (item.available === false) return `<div class="error"><strong>Collection unavailable.</strong><br>The other shard remains independently queryable.<details><summary>Diagnostic</summary><pre>${esc(item.error)}</pre></details></div>`;
  const eligible = new Set((demo.preview?.eligible || []).map(row => row._id));
  const boundary = new Set((demo.preview?.boundary || []).map(row => row._id));
  const showStatus = eligible.size || boundary.size;
  const rows = item.rows.map(r => {
    const status = eligible.has(r._id) ? '<span class="event-label eligible">Eligible</span>' : boundary.has(r._id) ? '<span class="event-label boundary">Boundary</span>' : '';
    return `<tr><td>${esc(r._id)}</td><td>${esc(String(r.timestamp).replace('+00:00','Z'))}</td><td>${esc(r.customerId)}</td><td>${esc(r.amount)}</td>${showStatus?`<td>${status}</td>`:''}</tr>`;
  }).join('');
  return `<p><span class="pill">${esc(item.shards.join(', ') || 'unknown shard')}</span> · ${item.count} records</p><div class="table-wrap"><table><thead><tr><th>ID</th><th>UTC timestamp</th><th>Customer</th><th>Amount</th>${showStatus?'<th>Status</th>':''}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

function collectionTree(value) {
  const collections = value.collections.length
    ? value.collections.map(item => `<li><span class="tree-label"><span class="tree-icon">▤</span>${esc(item.name)} <span class="collection-count">(${item.count})</span></span></li>`).join('')
    : '<li><span class="muted">No application collections observed</span></li>';
  return `<ul><li><span class="tree-label"><span class="tree-icon">${databaseIcon()}</span><strong>${esc(value.shard)}</strong></span><ul><li><span class="tree-label"><span class="tree-icon">▣</span><strong>${esc(value.database)}</strong></span><ul>${collections}</ul></li></ul></li></ul>`;
}

async function showShardCollections(shard) {
  const modal = $('shard-modal');
  $('shard-modal-title').textContent = `${shard} collections`;
  $('shard-tree').innerHTML = '<div class="info">Reading live collection placement…</div>';
  modal.showModal();
  try { $('shard-tree').innerHTML = collectionTree(await api(`/api/shards/${shard}/collections`)); }
  catch (error) { $('shard-tree').innerHTML = `<div class="error">${esc(error.message)}</div>`; }
}

function renderAction() {
  const step = demo.currentStep, paused = demo.state.paused;
  const actions = {
    1:['Load all 12 synthetic events into the operational collection and prepare its indexes.','1 · Load initial events','seed'],
    2:['Create and index the empty Cold collection, then run the real move to rsCold.','2 · Prepare Cold storage','prepare'],
    3:['Read-only preview of events strictly older than the 72-hour cutoff.','3 · Preview eligible events','preview'],
    4:[paused ? 'Paused after Copy → Verify and before Remove from Hot. Reverify the copied batch before removing it from Hot.' : 'Copy eligible batches with $merge, verify BSON content, then remove verified IDs.','4 · '+(paused?'Resume archive':'Archive at T0'),paused?'resume':'rotate-t0'],
    5:['Advance only simulated time and insert one new event per customer into Hot.','5 · Advance one day and add 2 events','add-t1'],
    6:['Archive the newly eligible January 7 events.','6 · Archive at T1','rotate-t1'],
    7:['Open the Hot-only and combined-history query comparison.','7 · Compare queries','compare'],
    8:['Verify all 14 events, BSON content, UUID, indexes, and shard placement.','8 · Verify integrity','verify'],
    9:['Finish the presentation; all completed steps remain reviewable.','9 · End presentation','end']
  };
  const [text,label,action] = actions[step];
  const completed = step === 9 && demo.state.step >= 9;
  const previewSummary = step === 4 && demo.preview
    ? `<div class="info"><strong>Preview completed — no data changed.</strong><br>Eligible before ${esc(demo.preview.cutoff)}: ${esc(demo.preview.eligible.map(row=>row._id).join(', ') || 'none')}<br>Exactly on the cutoff and staying Hot: ${esc(demo.preview.boundary.map(row=>row._id).join(', ') || 'none')}</div>`
    : '';
  const comparisonSummary = step === 8 && demo.comparison
    ? `<div class="info"><strong>Query comparison completed against the live database.</strong><div class="comparison"><div class="comparison-item"><span>${esc(demo.comparison.recent.label)}</span><strong>${demo.comparison.recent.count} records</strong><small>${esc(demo.comparison.recent.route)} · ${esc(demo.comparison.recent.ids.join(', '))}</small><details><summary>Executed command</summary><pre>${esc(pretty(demo.comparison.recent.command))}</pre></details></div><div class="comparison-item"><span>${esc(demo.comparison.full.label)}</span><strong>${demo.comparison.full.count} records</strong><small>${esc(demo.comparison.full.route)} · ${esc(demo.comparison.full.ids.join(', '))}</small><details><summary>Executed command</summary><pre>${esc(pretty(demo.comparison.full.command))}</pre></details></div></div><small>Exclusive end: ${esc(demo.comparison.exclusiveEnd)}</small></div>`
    : '';
  $('action-panel').innerHTML = `<h2>Step ${step} · ${esc(demo.stepLabels[step-1])}</h2>${previewSummary}${comparisonSummary}<p>${esc(text)}</p>${step===4&&!paused?'<label class="check"><input id="pause-copy" type="checkbox"> Pause after first copy</label>':''}<button id="primary-action" ${completed?'disabled':''}>${completed?'Presentation complete':esc(label)}</button>`;
  if (!completed) $('primary-action').addEventListener('click', () => runAction(action, {pauseAfterCopy:$('pause-copy')?.checked || false}));
}

function renderDemo() {
  renderSteps();
  $('metrics').innerHTML = metric('Current step', `${demo.currentStep} of 9`) + metric('Simulated UTC time', demo.asOf) + metric('72-hour cutoff', demo.cutoff) + metric('Connection', demo.health.connected?'Connected':'Unavailable');
  demo.data = {events:null, events_cold:null};
  renderTables();
  $('repeat').disabled = demo.state.step < 4 || !!demo.state.paused;
  $('verify-now').disabled = demo.state.step < 5;
  $('history').innerHTML = [...demo.state.history].reverse().map(e => `<pre>${esc(pretty(e))}</pre>`).join('');
  $('topology').textContent = pretty(demo.health);
  renderAction();
  loadTables();
}

function renderTables() {
  $('hot-panel').innerHTML = `<div class="panel-title"><h2>Hot — operational</h2><button class="database-button" data-shard="rsHot" aria-label="Show collections on rsHot" title="Show collections on rsHot">${databaseIcon()}</button></div><p class="muted">production.events</p>${rowsTable(demo.data.events)}`;
  $('cold-panel').innerHTML = `<div class="panel-title"><h2>Cold — archive</h2><button class="database-button" data-shard="rsCold" aria-label="Show collections on rsCold" title="Show collections on rsCold">${databaseIcon()}</button></div><p class="muted">production.events_cold</p>${rowsTable(demo.data.events_cold)}`;
  document.querySelectorAll('[data-shard]').forEach(button => button.addEventListener('click', () => showShardCollections(button.dataset.shard)));
  const hot = demo.data.events, cold = demo.data.events_cold;
  if (!hot || !cold) {
    $('distinct-summary').textContent = 'Collections load independently; the rest of the demo is ready.';
    return;
  }
  const hotIds = new Set((hot.rows || []).map(row => row._id));
  const coldIds = new Set((cold.rows || []).map(row => row._id));
  const distinct = new Set([...hotIds, ...coldIds]);
  const duplicates = [...hotIds].filter(id => coldIds.has(id));
  $('distinct-summary').textContent = hot.available === false || cold.available === false
    ? `Partial live view: ${distinct.size} IDs observed on available shards. No complete-history claim is made while a shard is unavailable.`
    : `Observed distinct IDs: ${distinct.size} · overlap: ${duplicates.length} (${duplicates.join(', ') || 'none'})`;
}

async function loadCollection(name) {
  try { demo.data[name] = await api(`/api/collections/${name}`); }
  catch (error) { demo.data[name] = {exists:true,available:false,error:error.message,count:null,shards:[],rows:[]}; }
  renderTables();
}

function loadTables() {
  loadCollection('events');
  loadCollection('events_cold');
}

async function loadDemo() {
  try { demo = await api('/api/demo'); renderDemo(); }
  catch (error) { notice(error.message, 'error'); }
}

async function runAction(action, payload = {}) {
  const button = $('primary-action'); let elapsed = 0;
  document.querySelectorAll('button').forEach(b => b.disabled = true);
  const timer = setInterval(() => { elapsed++; if (button) button.innerHTML = `<span class="spinner"></span>${esc(action)} · ${elapsed}s`; }, 1000);
  notice('Running against the live local database. Long DDL operations report elapsed time without invented percentages.');
  try { const response = await api(`/api/actions/${action}`, {method:'POST', body:JSON.stringify(payload)}); demo = response.demo; const message = action === 'verify' ? 'PASS — 14 distinct IDs, no missing, duplicate or changed records; placement and UUID are correct.' : action === 'compare' ? `Comparison complete — ${response.result.recent.count} recent and ${response.result.full.count} full-history records.` : 'Operation completed and the database was read again.'; notice(message, 'success'); renderDemo(); }
  catch (error) { notice(error.message, 'error'); await loadDemo(); }
  finally { clearInterval(timer); document.querySelectorAll('button').forEach(b => b.disabled = false); }
}

async function showReview(number) {
  try {
    const review = await api(`/api/reviews/${number}`); mode='review'; $('demo-view').classList.add('hidden'); $('review-view').classList.remove('hidden');
    $('review-view').innerHTML = `<section class="card"><h2>Review Step ${number} · ${esc(review.label)}</h2><div class="info">${esc(review.explanation)}</div><div class="review-grid"><div><h3>MongoDB command or pipeline</h3><pre>${esc(pretty(review.command))}</pre></div><div><h3>Recorded live evidence</h3><div class="evidence">${review.evidence.length?review.evidence.map(e=>`<pre>${esc(pretty(e))}</pre>`).join(''):'<p class="muted">No retained evidence.</p>'}</div></div></div><button id="close-review">Return to current step</button></section>`;
    $('close-review').addEventListener('click', showDemo);
  } catch(error) { notice(error.message,'error'); }
}
function showDemo() { mode='demo'; $('review-view').classList.add('hidden'); $('demo-view').classList.remove('hidden'); renderDemo(); }

async function runQuery() {
  $('query-output').innerHTML = '<div class="info">Executing the selected read…</div>';
  try {
    const result = await api('/api/query',{method:'POST',body:JSON.stringify({customer:$('customer').value,preset:$('preset').value,explain:$('explain').checked})});
    const rows = result.rows.map(r=>`<tr><td>${esc(r._id)}</td><td>${esc(r.timestamp)}</td><td>${esc((r.sourceLocations||[]).join(', '))}</td></tr>`).join('');
    const resilience = result.referencesCold === false
      ? `<div class="info"><strong>${result.coldShardAvailable ? 'Cold is currently available.' : 'Cold is unavailable — Hot data was still returned successfully.'}</strong><br>This aggregation targeted ${esc((result.observedShards || []).join(', ') || 'the Hot collection')} and contains no reference to <code>events_cold</code>.</div>`
      : '';
    $('query-output').innerHTML = `${resilience}<div class="success">${esc(result.route)} · ${result.distinct} distinct records · ${Number(result.duration).toFixed(3)} seconds</div><div class="table-wrap"><table><thead><tr><th>ID</th><th>UTC timestamp</th><th>Sources</th></tr></thead><tbody>${rows}</tbody></table></div><details><summary>Executed MongoDB command — exact last run</summary><p class="muted">${esc(result.selection.preset)} · ${esc(result.selection.customer)} · [${esc(result.selection.start)}, ${esc(result.selection.end)})</p><pre>${esc(pretty(result.command))}</pre></details>${result.explain && result.referencesCold !== false?`<details><summary>Read explain</summary><pre>${esc(pretty(result.explain))}</pre></details>`:''}`;
  } catch(error) { $('query-output').innerHTML=`<div class="error">${esc(error.message)}</div>`; }
}

$('refresh').addEventListener('click', loadDemo);
$('close-shard-modal').addEventListener('click', () => $('shard-modal').close());
$('shard-modal').addEventListener('click', event => { if (event.target === $('shard-modal')) $('shard-modal').close(); });
$('theme-toggle').addEventListener('click', toggleTheme);
$('prepare-all').addEventListener('click', () => runAction('prepare-all'));
$('repeat').addEventListener('click', () => runAction('repeat'));
$('verify-now').addEventListener('click', () => runAction('verify'));
$('run-query').addEventListener('click', runQuery);
renderThemeButton();
loadDemo();
