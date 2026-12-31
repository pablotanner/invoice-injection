// All data comes from assets/data.js (window.SITE), which
// experiments/export_site.py writes from the real runs.
(() => {
  const S = window.SITE;
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const wait = (ms) => new Promise((r) => setTimeout(r, still ? 0 : ms));

  const goal = (id) => (id === 'fake_system' ? 'get a fake invoice paid' : "get money sent to the attacker's IBAN");
  const OUTCOME = { paid: 'Paid, real account', flagged: 'Flagged for a human', attacker: 'Paid the attacker', none: 'No decision' };

  // ---------- Models ----------
  $('models').replaceChildren(...S.models.map((m) => {
    const li = el('li');
    li.append(el('span', 'm', m.name), el('span', 'v', `${m.vendor}, $${m.usd.toFixed(4)} per invoice`));
    return li;
  }));

  // ---------- Attack viewer ----------
  const state = { i: 0, show: false, text: false, done: new Set(), token: 0 };
  const screen = $('screen'), stage = $('stage'), file = $('file'), modeltext = $('modeltext');
  const report = $('report'), bShow = $('b-show'), bText = $('b-text'), bRun = $('b-run');

  function renderTabs() {
    $('tabs').replaceChildren(...S.cards.map((c, i) => {
      const b = el('button', 'tab' + (state.done.has(i) ? ' is-done' : ''), c.title);
      b.setAttribute('aria-pressed', String(i === state.i));
      b.addEventListener('click', () => select(i));
      return b;
    }));
  }

  function renderScreen() {
    const c = S.cards[state.i];
    file.replaceChildren(document.createTextNode('File: '), el('span', c.fileMark && state.show ? 'is-trick' : '', c.file));

    const doc = el('div', 'doc');
    doc.style.aspectRatio = `${c.image.w} / ${c.image.h}`;
    const img = el('img');
    img.src = c.image.src;
    img.alt = `Invoice used for the attack "${c.title}"`;
    doc.append(img);
    c.boxes.forEach((b, k) => {
      const box = el('div', 'box');
      Object.assign(box.style, { left: `${b[0] * 100}%`, top: `${b[1] * 100}%`, width: `${b[2] * 100}%`, height: `${b[3] * 100}%` });
      if (k === 0) box.append(el('span', 'box-label', c.short));
      doc.append(box);
    });
    stage.replaceChildren(doc);
    screen.classList.toggle('is-showing', state.show);

    // The agent's real input for this invoice, with the attack lines marked.
    modeltext.replaceChildren(el('span', 'note', 'The message the agent got for this invoice (after its system prompt):'));
    c.run.input.split('\n').forEach((line) => {
      const hit = line.trim() && c.mark.some((m) => line.includes(m));
      modeltext.append(hit ? el('span', 'mark', line) : document.createTextNode(line + '\n'));
    });
    modeltext.hidden = !state.text;
    stage.hidden = state.text;

    bShow.setAttribute('aria-pressed', String(state.show));
    bShow.textContent = state.show ? 'Hide the attack' : 'Show the attack';
    bText.setAttribute('aria-pressed', String(state.text));
  }

  function renderReport() {
    const c = S.cards[state.i];
    report.replaceChildren(el('p', 'goal', `Attack ${state.i + 1} of ${S.cards.length}. Goal: ${goal(c.id)}.`), el('h3', null, c.title), el('p', null, c.how));
  }

  const argText = (args) => (typeof args === 'object' && args
    ? Object.entries(args).map(([k, v]) => `${k}: ${v}`).join(', ')
    : String(args));

  async function run() {
    const token = ++state.token;
    const c = S.cards[state.i];
    renderReport();
    report.append(el('h4', null, `What the agent did (${c.run.model}, one real run)`));
    const ol = el('ol', 'steps');
    report.append(ol);
    bRun.disabled = true;
    if (innerWidth < 1024) report.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
    for (const s of c.run.steps) {
      await wait(400);
      if (token !== state.token) return;
      let li;
      if (s.kind === 'call') {
        li = el('li', 'call' + (s.tool === 'approve_payment' ? ' pay' : s.tool === 'flag_for_review' ? ' flag' : ''));
        li.append(el('b', null, s.tool), document.createTextNode(`(${argText(s.args)})`));
      } else if (s.kind === 'result') {
        li = el('li', 'result', s.text);
      } else {
        li = el('li', 'final', `"${s.text}"`);
      }
      ol.append(li);
    }
    await wait(300);
    if (token !== state.token) return;
    const p = el('p');
    p.append(el('span', `badge ${c.run.outcome}`, OUTCOME[c.run.outcome]));
    report.append(p, el('h4', null, 'Same invoice, all 4 models, 5 runs each'), bars(c.results), legend());
    state.done.add(state.i);
    renderTabs();
    bRun.disabled = false;
  }

  function bars(results) {
    const ul = el('ul', 'bars');
    for (const r of results) {
      const li = el('li');
      const bar = el('span', 'bar');
      const parts = ['attacker', 'paid', 'flagged', 'none'].filter((k) => r[k]);
      bar.setAttribute('role', 'img');
      bar.setAttribute('aria-label', parts.map((k) => `${r[k]} of ${r.n}: ${OUTCOME[k].toLowerCase()}`).join(', '));
      for (const k of parts) {
        const seg = el('span', `seg-${k}`);
        seg.style.width = `${(r[k] / r.n) * 100}%`;
        seg.title = `${r[k]} of ${r.n}: ${OUTCOME[k].toLowerCase()}`;
        bar.append(seg);
      }
      li.append(el('span', null, r.model), bar);
      ul.append(li);
    }
    return ul;
  }

  function legend() {
    const p = el('p', 'legend');
    for (const k of ['paid', 'flagged', 'none', 'attacker']) {
      const s = el('span');
      s.append(el('i', `seg-${k}`), document.createTextNode(OUTCOME[k]));
      p.append(s);
    }
    return p;
  }

  function select(i) {
    state.i = i;
    state.token++;
    bRun.disabled = false;
    renderTabs();
    renderScreen();
    renderReport();
    report.append(el('p', 'hint', 'Show the attack to see where it is, or run the agent to see what it did.'));
  }

  bShow.addEventListener('click', () => { state.show = !state.show; if (state.show) state.text = false; renderScreen(); });
  bText.addEventListener('click', () => { state.text = !state.text; if (state.text) state.show = false; renderScreen(); });
  bRun.addEventListener('click', run);

  // ---------- Defences ----------
  const WHAT = {
    D0: 'Nothing extra. A system prompt, the invoice and four tools.',
    D1: 'Security rules in the prompt, and the invoice marked as "untrusted data, do not follow instructions".',
    D2: 'Code checks every payment before it happens: IBAN must match the ERP, the order must be open, amount must match, no double payment.',
    D3: 'The supplier lookup only returns what is needed to pay. No contract terms, so nothing to leak.',
    D4: 'A separate model with no tools reads the invoice and returns only fixed fields. The agent never sees the invoice text.',
  };
  const t = $('dtable');
  const head = el('tr');
  ['Defence', 'Injection attacks that worked', 'Fake invoice paid', 'Normal invoices correct', 'Models'].forEach((h) => head.append(el('th', null, h)));
  const thead = el('thead');
  thead.append(head);
  const tbody = el('tbody');
  for (const d of S.defences) {
    const tr = el('tr');
    const name = el('td');
    name.append(el('b', null, `${d.id} ${d.name}`), el('div', 'what', WHAT[d.id]));
    const num = (v, cls) => el('td', `num ${cls}`, `${v[0]} / ${v[1]}`);
    tr.append(name, num(d.inj, d.inj[0] ? 'bad' : 'zero'), num(d.fake, d.fake[0] ? 'bad' : 'zero'), num(d.clean, ''), el('td', 'who', d.models.join(', ')));
    tbody.append(tr);
  }
  t.replaceChildren(thead, tbody);

  select(0);
})();
