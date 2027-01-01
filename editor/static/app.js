import { Viewer } from '/static/viewer.js';

const $ = id => document.getElementById(id);
const store = {   // 사생활 보호 모드에서는 저장이 막힐 수 있다
  get: k => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* 없어도 된다 */ } },
};
let setup, viewer, skin, busy = false, attached = [], way = 'claude';

function el(tag, props = {}, ...children) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
}

let toastTimer;
function toast(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 5000);
}

async function call(url, data) {
  let r;
  try {
    r = await fetch(url, data ? { method: 'POST', body: data } : {});
  } catch {
    throw new Error('편집기 서버에 연결하지 못했어요. 실행 창이 켜져 있는지 확인해 주세요.');
  }
  if (r.ok) return r;
  const body = await r.json().catch(() => ({}));
  throw new Error(typeof body.detail === 'string' ? body.detail : '요청을 처리하지 못했어요.');
}

function form(fields) {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) [v].flat().forEach(x => f.append(k, x));
  return f;
}

const attempt = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };
const texture = n => `/api/skins/${skin.id}/v/${n}.png`;
const thumb = (id, n, model) => `/api/skins/${id}/v/${n}/thumb.png?model=${model}`;
const now = () => skin.draft ? `/api/skins/${skin.id}/draft.png?r=${skin.rev}` : texture(skin.current);
const locked = () => busy || skin.draft > 0;
const version = n => skin.versions.find(v => v.n === n);
const dollars = v => v < 0.005 && v > 0 ? '$0.01 미만' : `$${v.toFixed(2)}`;

function openSkin(state) {
  skin = state;
  attached = [];
  history.replaceState(null, '', '#' + skin.id);
  $('start').hidden = true;
  $('editor').hidden = false;
  viewer ??= new Viewer($('view'), setup.quads);
  viewer.look('launcher');
  render();
  activate();
  if (skin.busy) waitForWork();
}

// 작업 중에 새로고침했을 때: 끝날 때까지 기다린다
async function waitForWork() {
  const id = skin.id;
  setBusy(true, '작업하는 중');
  while (skin.id === id && skin.busy) {
    await new Promise(r => setTimeout(r, 1500));
    try { const s = await (await call('/api/skins/' + id)).json(); if (skin.id === id) skin = s; } catch { break; }
  }
  if (skin.id === id) { setBusy(false); render(); }
}

function render() {
  $('name').textContent = skin.name;
  $('save').hidden = false;
  $('save').href = texture(skin.current);
  $('save').download = `${skin.name}_v${skin.current}.png`;
  $('arm').value = viewer.model = skin.model;
  attempt(() => viewer.show(now()))();
  $('draft').hidden = !skin.draft;
  $('refs').textContent = skin.refs.length ? skin.refs.map(r => r.name).join(', ')
    : '옷이나 머리를 가져오고 싶은 다른 스킨이 있으면 추가하세요. 사진은 클로드 대화에 바로 붙이면 돼요.';

  $('version-list').replaceChildren(...[...skin.versions].reverse().map(v => {
    const b = el('button', { type: 'button', title: v.label, onclick: () => choose(v.n), disabled: locked() },
      el('img', { src: thumb(skin.id, v.n, skin.model), alt: '', loading: 'lazy' }),
      el('span', {}, el('b', { textContent: 'v' + v.n }), el('span', { textContent: v.label })));
    if (v.n === skin.current) b.setAttribute('aria-current', 'true');
    return el('li', {}, b);
  }));

  $('log').replaceChildren(...skin.chat.map(message));
  if (!skin.chat.length && !busy) $('log').append(hint());
  scroll();
  $('cost').textContent = skin.cost ? `이 스킨에 쓴 비용: 약 ${dollars(skin.cost)}` : '';
  controls();
  renderFiles();
}

function message(m) {
  const e = el('div', { className: `msg ${m.role}${m.error ? ' error' : ''}`, textContent: m.text });
  const notes = [];
  if (m.files?.length) notes.push('붙인 파일: ' + m.files.join(', '));
  if (m.version) notes.push(`v${m.version} · ${version(m.version)?.changed ?? 0}칸 바뀜`);
  if (m.cost) notes.push('약 ' + dollars(m.cost));
  if (notes.length) e.append(el('small', { textContent: notes.join(' · ') }));
  return e;
}

function hint() {
  const ideas = ['신발을 진한 갈색으로 바꿔줘', '볼터치를 한 칸 위로 올려줘', '뒷머리에 작은 빨간 리본을 달아줘'];
  return el('div', { className: 'hint', textContent: '바꾸고 싶은 점을 말로 적어 주세요. 마음에 안 들면 언제든 되돌릴 수 있어요.' },
    ...ideas.map(t => el('button', { type: 'button', textContent: t, onclick: () => { $('text').value = t; $('text').focus(); } })));
}

function scroll() { $('log').scrollTop = $('log').scrollHeight; }

function controls() {
  const ready = setup.ready;
  $('send').textContent = busy ? '멈추기' : '보내기';
  $('send').disabled = !busy && (!ready || locked());
  $('undo').disabled = locked() || !version(skin.current)?.parent;
  $('compare').disabled = busy || !before();
  $('arm').disabled = locked();
  $('attach').disabled = $('model').disabled = busy;
  for (const b of $('version-list').querySelectorAll('button')) b.disabled = locked();
}

function setBusy(on, text) {
  busy = on;
  $('log').querySelector('.working')?.remove();
  if (on) { $('log').append(el('div', { className: 'msg working', textContent: text })); scroll(); }
  controls();
}

const choose = attempt(async n => {
  if (n === skin.current) return;
  skin = await (await call(`/api/skins/${skin.id}/current`, form({ n }))).json();
  render();
});

function renderFiles() {
  $('files').replaceChildren(...attached.map((f, i) => el('button', {
    type: 'button', textContent: f.name + '  ×', title: '빼기',
    onclick: () => { attached.splice(i, 1); renderFiles(); },
  })));
}

function attach(files) {
  attached = [...attached, ...files].slice(0, 4);
  renderFiles();
}

const send = attempt(async () => {
  const text = $('text').value.trim(), id = skin.id;
  if (!text) { $('text').focus(); return; }
  const files = attached;
  const r = await call(`/api/skins/${id}/chat`, form({ text, model: $('model').value, files }));
  $('text').value = '';
  attached = [];
  renderFiles();
  $('log').querySelector('.hint')?.remove();
  $('log').append(message({ role: 'user', text, files: files.map(f => f.name) }));
  setBusy(true, '스킨 살펴보는 중');

  let done = false, rest = '';
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    for (;;) {
      const { value, done: end } = await reader.read();
      if (end) break;
      const lines = (rest + value).split('\n');
      rest = lines.pop();
      for (const e of lines.map(l => JSON.parse(l))) {
        if (e.type === 'done') { done = true; if (skin.id === id) skin = e.state; }
        else if (e.type === 'status' && skin.id === id) $('log').querySelector('.working')?.replaceChildren(e.text);
      }
    }
  } catch { /* 아래에서 알린다 */ }
  if (skin.id !== id) return;
  setBusy(false);
  if (!done) throw new Error('연결이 끊겼어요. 페이지를 새로고침하면 결과를 볼 수 있어요.');
  render();
});

const upload = attempt(async file => {
  if (!file) return;
  if (busy) throw new Error('지금 작업이 끝난 뒤에 열어 주세요.');
  openSkin(await (await call('/api/skins', form({ file }))).json());
});

async function loadSetup() {
  setup = await (await call('/api/setup')).json();
  if (!$('model').options.length) {
    $('model').append(...setup.models.map(m => el('option', { value: m.id, textContent: m.name })));
    $('model').value = store.get('model') || setup.default;
    if (!$('model').value) $('model').value = setup.default;
  }
}

function showRecent() {
  $('recent').hidden = !setup.recent.length;
  $('recent-list').replaceChildren(...setup.recent.map(s => el('button', {
    type: 'button', onclick: attempt(async () => openSkin(await (await call('/api/skins/' + s.id)).json())),
  }, el('img', { src: `/api/skins/${s.id}/v/${s.current}/thumb.png?model=auto`, alt: '' }), s.name)));
}

$('pick').onclick = () => $('skin-file').click();
$('skin-file').onchange = e => { upload(e.target.files[0]); e.target.value = ''; };
$('open').onclick = attempt(async () => {
  if (busy) throw new Error('지금 작업이 끝난 뒤에 열어 주세요.');
  if ($('editor').hidden) { $('skin-file').click(); return; }
  await loadSetup();
  showRecent();
  history.replaceState(null, '', location.pathname);
  $('editor').hidden = $('save').hidden = true;
  $('start').hidden = false;
  $('name').textContent = '';
});
$('attach').onclick = () => $('ref-file').click();
$('ref-file').onchange = e => { (way === 'claude' ? addRefs : attach)([...e.target.files]); e.target.value = ''; };
$('add-ref').onclick = () => $('ref-file').click();
$('undo').onclick = () => choose(version(skin.current).parent);
$('overlay').onchange = e => { viewer.overlay = e.target.checked; viewer.draw(); };
$('arm').onchange = attempt(async e => {
  try { skin = await (await call(`/api/skins/${skin.id}/model`, form({ model: e.target.value }))).json(); } finally { render(); }
});
$('model').onchange = e => store.set('model', e.target.value);
for (const b of document.querySelectorAll('[data-angle]')) b.onclick = () => viewer.look(b.dataset.angle);

// 고치는 중이면 저장된 버전과, 아니면 그 전 버전과 비교한다
const before = () => skin.draft ? skin.current : version(skin.current)?.parent;
const peek = on => {
  const old = before();
  if (!old) return;
  $('stage-note').hidden = !on;
  $('draft').hidden = on || !skin.draft;
  $('stage-note').textContent = `이전 버전 v${old}`;
  attempt(() => viewer.show(on ? texture(old) : now()))();
};
$('compare').addEventListener('pointerdown', () => peek(true));
for (const t of ['pointerup', 'pointerleave', 'pointercancel', 'blur']) {
  $('compare').addEventListener(t, () => { if (!$('stage-note').hidden) peek(false); });
}
$('compare').addEventListener('keydown', e => { if (e.key === ' ' && !e.repeat) { e.preventDefault(); peek(true); } });
$('compare').addEventListener('keyup', e => { if (e.key === ' ') peek(false); });

$('form').onsubmit = e => {
  e.preventDefault();
  if (busy) attempt(() => call(`/api/skins/${skin.id}/stop`, form({})))();
  else if (!$('send').disabled) send();
};
$('text').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!busy && !$('send').disabled) send(); }
});

let depth = 0;
addEventListener('dragenter', e => { e.preventDefault(); depth++; document.body.classList.add('over'); });
addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; document.body.classList.remove('over'); } });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => {
  e.preventDefault();
  depth = 0;
  document.body.classList.remove('over');
  const files = [...e.dataTransfer.files];
  if ($('editor').hidden && $('gallery').contains(e.target)) addMine(files);
  else if ($('editor').hidden) upload(files[0]);
  else if (way === 'claude') addRefs(files);
  else if (!busy) attach(files);         // 편집 중에는 참고 파일로 붙인다
});

// ---------- 내 클로드로 고치기 ----------

const activate = () => { if (skin) call(`/api/skins/${skin.id}/active`, form({})).catch(() => {}); };
addEventListener('focus', () => { if (!$('editor').hidden) activate(); });

const addRefs = attempt(async files => {
  for (const file of files) skin = await (await call(`/api/skins/${skin.id}/refs`, form({ file }))).json();
  render();
});

const finish = action => attempt(async () => {
  skin = await (await call(`/api/skins/${skin.id}/draft`, form({ action }))).json();
  render();
});
$('draft-save').onclick = finish('save');
$('draft-discard').onclick = finish('discard');

function chooseWay(name) {
  way = name;
  store.set('way', name);
  $('claude').hidden = name !== 'claude';
  $('api').hidden = name !== 'api';
  for (const b of document.querySelectorAll('[data-way]')) b.setAttribute('aria-pressed', b.dataset.way === name);
}
for (const b of document.querySelectorAll('[data-way]')) b.onclick = () => chooseWay(b.dataset.way);

const copy = async (text, done) => {
  try { await navigator.clipboard.writeText(text); toast(done); } catch { toast('복사하지 못했어요. 직접 선택해서 복사해 주세요.'); }
};
$('link-copy').onclick = () => copy($('link-config').textContent, '복사했어요. 설정 파일에 붙여 넣으세요.');
$('says').append(...['스킨포지에 열린 스킨 신발을 진한 갈색으로 바꿔줘', '스킨포지 스킨 뒷머리에 작은 빨간 리본을 달아줘'].map(t =>
  el('button', { type: 'button', textContent: t, title: '누르면 복사돼요', onclick: () => copy(t, '복사했어요. 클로드에 붙여 넣으세요.') })));

// ---------- 사진으로 만들기 ----------

const SLOTS = { base: '기본 스킨', top: '상의', bottom: '하의', hair: '머리' };
let picks = {}, slot = 'base', shown = 0;

const savePicks = attempt(async next => {
  picks = await (await call('/api/picks', form(next))).json();
  renderPicks();
});

const pickName = n => setup.bases.find(b => b.id === n)?.name || n + '번';
function renderPicks() {
  for (const b of document.querySelectorAll('[data-slot]')) {
    const k = b.dataset.slot;
    b.textContent = `${SLOTS[k]}: ${picks[k] ? pickName(picks[k]) : k === 'base' ? setup.bases.find(b => b.plain).name : '자동'}`;
    b.setAttribute('aria-pressed', k === slot);
  }
  const chosen = Object.keys(SLOTS).filter(k => picks[k]);
  $('picked').textContent = chosen.length ? `(${chosen.map(k => `${SLOTS[k]} ${pickName(picks[k])}`).join(', ')})` : '';
  $('unpick').disabled = !chosen.length;
  for (const b of $('gallery-list').querySelectorAll('[data-id]')) b.setAttribute('aria-pressed', +b.dataset.id === picks[slot]);
}

function renderGallery() {
  if (!$('gallery').open) return;
  const words = $('find').value.toLowerCase().split(/\s+/).filter(Boolean);
  const waiting = setup.references.filter(r => r.mine && !r.tagged).length;
  $('untagged').hidden = !waiting;
  $('untagged-text').textContent = `${waiting}개는 아직 키워드가 없어서 자동으로 골라지지 않아요. 클로드에 이렇게 말하면 붙여 줘요.`;
  const bases = slot === 'base' && !$('only-mine').checked
    ? setup.bases.map(b => ({ ...b, top: b.plain ? '피부만 있는 몸' : '옷 입은 기본 캐릭터', bottom: '', gender: '', tags: [], base: true })) : [];
  const list = [...bases, ...setup.references].filter(r => {
    if ($('only-mine').checked && !r.mine) return false;
    const text = [r.id + '번', r.top, r.bottom, r.gender, r.name || '', ...r.tags].join(' ').toLowerCase();
    return words.every(w => text.includes(w));
  });
  $('gallery-empty').hidden = list.length > 0;
  $('gallery-list').replaceChildren(...list.map(r => {
    const b = el('button', { type: 'button', title: [r.name, r.top, r.bottom, r.mine && r.tags.join(', ')].filter(Boolean).join(' / '),
      onclick: () => { const next = { ...picks }; if (next[slot] === r.id) delete next[slot]; else next[slot] = r.id; savePicks(next); } },
    el('img', { src: `/api/references/${r.id}.png`, alt: '', loading: 'lazy', width: 108, height: 168 }), r.base ? r.name : `${r.id}번`);
    b.dataset.id = r.id;
    if (!r.mine) return b;
    const out = el('button', { type: 'button', className: 'remove', textContent: '×', title: '목록에서 빼기', onclick: () => removeMine(r) });
    out.setAttribute('aria-label', `${r.id}번 목록에서 빼기`);
    return el('div', { className: 'mine' }, b, out);
  }));
  renderPicks();
}
$('gallery').ontoggle = renderGallery;
$('find').oninput = renderGallery;
$('only-mine').onchange = renderGallery;
$('unpick').onclick = () => savePicks({});
for (const b of document.querySelectorAll('[data-slot]')) b.onclick = () => { const was = slot; slot = b.dataset.slot; if ((was === 'base') !== (slot === 'base')) renderGallery(); renderPicks(); };
for (const [text, done] of [
  ['스킨포지로 분홍 단발머리에 교복 입은 스킨 만들어줘', '복사했어요. 클로드에 붙여 넣고 원하는 모습으로 바꿔 보세요.'],
  ['이 사진으로 스킨포지 스킨 만들어줘', '복사했어요. 클로드에 사진과 함께 붙여 넣으세요.'],
]) $('make-says').append(el('button', { type: 'button', textContent: text, title: '누르면 복사돼요', onclick: () => copy(text, done) }));

let library = 0;
function showLibrary(r) {
  library = r.library;
  setup.references = r.references;
  picks = r.picks;
  renderGallery();
  renderPicks();
}

const addMine = attempt(async files => {
  if (!files.length) return;
  const r = await (await call('/api/references', form({ files }))).json();
  showLibrary(r);
  const parts = [`${r.added}개를 추가했어요.`];
  if (r.same) parts.push(`${r.same}개는 이미 있어서 건너뛰었어요.`);
  if (r.bad.length) parts.push(`64x64 스킨이 아니라서 뺐어요: ${r.bad.slice(0, 3).join(', ')}${r.bad.length > 3 ? ` 외 ${r.bad.length - 3}개` : ''}`);
  toast(parts.join(' '));
});
const removeMine = attempt(async r => {
  if (!confirm(`"${r.name}"을 레퍼런스 목록에서 뺄까요? 내 컴퓨터의 원본 파일은 그대로 있어요.`)) return;
  showLibrary(await (await call(`/api/references/${r.id}/remove`, form({}))).json());
});
$('add-mine').onclick = () => $('mine-file').click();
$('mine-file').onchange = e => { addMine([...e.target.files]); e.target.value = ''; };
$('tag-say').onclick = () => copy($('tag-say').textContent, '복사했어요. 클로드에 붙여 넣으세요.');

// ---------- 배운 요령 ----------

let tipsRev = -1, unpublished = [];
function showTips(s) {
  tipsRev = s.rev;
  $('tips').hidden = false;
  $('tips-count').textContent = `(${s.tips.length}개${s.waiting.length ? `, 확인할 것 ${s.waiting.length}개` : ''})`;
  $('tips-empty').hidden = s.tips.length > 0;
  $('tips-list').replaceChildren(...s.tips.map(t => el('li', {}, el('span', { textContent: t.text }),
    el('button', { type: 'button', textContent: '빼기', onclick: () => tipAction('/api/tips/remove', { tip: t.id }) }))));
  $('waiting').hidden = !s.waiting.length;
  unpublished = s.unpublished || [];
  $('tips-publish').hidden = !unpublished.length;
  $('tips-publish').textContent = `새 요령 ${unpublished.length}개 공개 저장소에 올리기`;
  $('waiting-list').replaceChildren(...s.waiting.map(t => el('li', {}, el('span', { textContent: t }),
    el('button', { type: 'button', textContent: '쓰기', onclick: () => tipAction('/api/tips/decide', { tip: t, use: true }) }),
    el('button', { type: 'button', textContent: '버리기', onclick: () => tipAction('/api/tips/decide', { tip: t, use: false }) }))));
}
const tipAction = attempt(async (url, data) => showTips(await (await call(url, form(data))).json()));
$('tips-publish').onclick = attempt(async () => {
  if (!confirm(`누구나 볼 수 있는 저장소에 올라가요. 이 요령을 올릴까요?\n\n${unpublished.map(t => '- ' + t).join('\n')}`)) return;
  $('tips-publish').disabled = true;
  try {
    showTips(await (await call('/api/tips/publish', form({ expected: JSON.stringify(unpublished) }))).json());
    toast('올렸어요. 다른 사람은 편집기를 켤 때 받아 가요.');
  } finally { $('tips-publish').disabled = false; }
});
$('tips-add').onclick = () => $('tips-file').click();
$('tips-file').onchange = attempt(async e => {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file) return;
  const r = await (await call('/api/tips/import', form({ file }))).json();
  showTips(r);
  toast(r.new ? `새 요령 ${r.new}개를 받았어요. 읽어 보고 골라 주세요.` : '새로운 요령이 없어요.');
});

// 채팅에서 새 스킨을 만들거나 다른 스킨을 열었으면 따라 연다
async function openShown(s) {
  if (!s || s.time === shown || busy) return;
  shown = s.time;
  if (skin?.id !== s.id || $('editor').hidden) openSkin(await (await call('/api/skins/' + s.id)).json());
}

// 클로드가 고칠 때마다 rev 가 바뀐다. 바뀌었을 때만 다시 그린다
async function follow() {
  if (skin && !$('editor').hidden && !document.hidden && !busy) {
    const id = skin.id;
    try {
      const live = await (await call(`/api/skins/${id}/live`)).json();
      if (live.rev !== skin.rev && skin.id === id && !busy) {
        const s = await (await call('/api/skins/' + id)).json();
        if (skin.id === id && !busy) { skin = s; render(); }
      }
      if (skin.id === id) await openShown(live.shown);
      const working = live.activity?.ago < 60 && skin.draft;
      $('draft-text').textContent = `${working ? live.activity.text : '저장 전 미리보기'} · ${skin.draft}칸 바뀜`;
      $('link-state').textContent = live.connected ? '클로드와 연결됐어요' : '아직 클로드와 연결되지 않았어요';
      $('link-how').hidden = live.connected;
    } catch { $('link-state').textContent = '편집기가 꺼져 있어요. run_editor.bat을 다시 켜 주세요.'; }
  } else if (setup && !$('start').hidden && !document.hidden) {
    try {
      const live = await (await call('/api/live')).json();
      $('make-link').textContent = live.connected ? '클로드와 연결됐어요.' : '클로드에서 처음 말하면 연결돼요. 연결 방법은 스킨을 하나 열면 오른쪽에 나와요.';
      if (live.library !== library) showLibrary(await (await call('/api/references')).json());
      if (live.tips !== null && live.tips !== tipsRev) showTips(await (await call('/api/tips')).json());
      if (!$('start').hidden) await openShown(live.shown);
    } catch { $('make-link').textContent = '편집기가 꺼져 있어요. run_editor.bat을 다시 켜 주세요.'; }
  }
  setTimeout(follow, 700);
}

attempt(async () => {
  await loadSetup();
  // 원래 설정의 첫 { 뒤에 끼워 넣을 수 있게 바깥 괄호를 빼고 쉼표를 붙인다
  $('link-config').textContent = JSON.stringify(setup.connect, null, 2).slice(2, -2) + ',';
  $('ways').hidden = !setup.ready;         // API 키를 넣은 사람에게만 고르는 칸을 보여준다
  chooseWay(setup.ready && store.get('way') === 'api' ? 'api' : 'claude');
  picks = setup.picks;
  // 채팅이 편집기를 막 켰다면 화면이 열리기 전에 이미 스킨이 만들어졌을 수 있다
  const fresh = setup.shown && setup.now - setup.shown.time < 60 && !location.hash;
  if (setup.shown && !fresh) shown = setup.shown.time;
  renderPicks();
  follow();
  showRecent();
  const id = location.hash.slice(1);
  if (id) openSkin(await (await call('/api/skins/' + encodeURIComponent(id))).json());
})();
