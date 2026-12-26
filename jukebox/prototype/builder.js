'use strict';
/* Spin-O-Matic deck builder (host only). Talks to /api/host/* on the jukebox service; see service/host_api.py.
   Steps: Source, Filters, Ranking, Size, Preview, Install. The preview is the real guest page (index.html?preview=1) in a frame. */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (n) => Number(n).toLocaleString('en-US');
let token = ''; try { token = sessionStorage.getItem('hostToken') || ''; } catch (e) { /* not remembered */ }

async function host(path, body) {
  const opts = { headers: { 'X-Host-Token': token } };
  if (body !== undefined) { opts.method = 'POST'; opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  let r;
  try { r = await fetch('api/host/' + path, opts); } catch (e) { return { status: 0, data: { ok: false, msg: 'The jukebox is not answering.' } }; }
  let data;
  try { data = await r.json(); } catch (e) { data = { ok: false, msg: 'The jukebox gave an answer this page cannot read.' }; }
  if (r.status === 401 && path !== 'login') { token = ''; showLogin('Please sign in again.'); }
  return { status: r.status, data };
}

/* ---------- sign-in ---------- */
function showLogin(msg) {
  $('app').hidden = true; $('login').hidden = false; $('loginMsg').textContent = msg || ''; $('pin').value = ''; $('pin').focus();
}
$('loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const { status, data } = await host('login', { pin: $('pin').value });
  if (status === 200 && data.token) {
    token = data.token; try { sessionStorage.setItem('hostToken', token); } catch (err) { /* ignore */ }
    start();
  } else { $('loginMsg').textContent = data.msg || 'That did not work.'; $('pin').value = ''; }
});

let setupInfo = null;
const getSetup = () => fetch('api/setup/status').then((r) => r.json()).catch(() => null);
async function loadDeckNow(id) {                                  // the same call the 111 window makes: for every screen
  return fetch('api/deck', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) }).then((x) => x.json()).catch(() => ({ ok: false, msg: 'The jukebox is not answering.' }));
}
async function start() {
  setupInfo = await getSetup();
  if (setupInfo && !setupInfo.pin_set) return showSetup();           // a brand-new install: the first step needs no sign-in
  if (!token) return showLogin('');
  const { status, data } = await host('status');
  if (status !== 200) return;
  $('login').hidden = true; $('app').hidden = false;
  if (setupInfo && !setupInfo.ready) return showSetup();
  if (data.state === 'running') return showProgress();
  showTab('decks');
}

/* ---------- tabs ---------- */
function showTab(name) {
  [...$('tabs').children].forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
  $('progress').hidden = true; clearTimeout(pollTimer);
  $('decksView').hidden = name !== 'decks'; $('wizard').hidden = name !== 'new'; $('libraryView').hidden = name !== 'library'; $('settingsView').hidden = name !== 'settings';
  if (name === 'decks') showDecks(); else if (name === 'library') showLibrary(); else if (name === 'settings') showSettings(); else newDeck();
}
$('tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) showTab(b.dataset.tab); });

/* ---------- the installed decks ---------- */
let decks = [], examples = [];
async function showDecks() {
  $('decksView').innerHTML = '<p>Loading…</p>';
  const { status, data } = await host('decks');
  if (status !== 200) { $('decksView').innerHTML = `<p class="note">${esc(data.msg || 'Could not read the decks.')}</p>`; return; }
  decks = data.decks; examples = data.examples || [];
  $('decksView').innerHTML = decks.map((d) => `<div class="deck">
    <div><span class="nm">${esc(d.name)}</span>${d.loaded ? '<span class="tag on">LOADED</span>' : ''}${d.updating ? '<span class="tag">UPDATING POPULARITY</span>' : ''}${d.built === false ? '<span class="tag">NOT BUILT YET</span>' : ''}${d.own && !d.built_in ? '<span class="tag">YOURS</span>' : ''}${d.built_in ? '<span class="tag">BUILT-IN</span>' : ''}
      <div class="bl">${esc(d.blurb)}${d.cards ? ` · ${d.cards} cards, ${d.cards / 5} letters` : ''}</div></div>
    <div class="acts">
      ${d.loaded || d.built === false ? '' : `<button class="btn small" data-act="load" data-id="${esc(d.id)}">Load now</button>`}
      ${d.recipe ? `<button class="btn small" data-act="edit" data-id="${esc(d.id)}">Edit</button>` : ''}
      <button class="btn small${d.built === false ? ' go' : ''}" data-act="rebuild" data-id="${esc(d.id)}">${d.built === false ? 'Build' : 'Rebuild'}</button>
      ${d.built === false ? '' : `<button class="btn small warn" data-act="delete" data-id="${esc(d.id)}" ${d.loaded ? 'disabled title="Load another deck first"' : ''}>Delete</button>`}
    </div></div>`).join('') + (examples.length ? '<h3 class="exh">Examples to start from</h3>' + examples.map((x) => `<div class="deck">
    <div><span class="nm">${esc(x.name)}</span><span class="tag">EXAMPLE</span><div class="bl">${esc(x.blurb)}</div></div>
    <div class="acts"><button class="btn small go" data-act="example" data-id="${esc(x.id)}">Start from this</button></div></div>`).join('') : '') + '<p class="msg" id="decksMsg" role="status"></p>';
}
let sureTimer;
$('decksView').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-act]'); if (!b) return;
  const id = b.dataset.id, msg = $('decksMsg');
  if (b.dataset.act === 'load') {
    const r = await loadDeckNow(id);
    msg.textContent = r.msg || ''; if (r.ok) showDecks();
  } else if (b.dataset.act === 'example') {
    editDeck({ recipe: examples.find((x) => x.id === id).recipe }, true);
  } else if (b.dataset.act === 'edit') {
    editDeck(decks.find((d) => d.id === id));
  } else if (b.dataset.act === 'rebuild') {
    const { status, data } = await host('rebuild', { id });
    if (status === 200) showProgress(); else msg.textContent = data.msg || 'Could not start the build.';
  } else if (b.dataset.act === 'delete') {
    if (b.dataset.sure !== '1') {                     // the first press only asks
      b.dataset.sure = '1'; b.textContent = 'Sure? Delete'; clearTimeout(sureTimer);
      sureTimer = setTimeout(() => { b.dataset.sure = ''; b.textContent = 'Delete'; }, 4000); return;
    }
    const { data } = await host('delete', { id });
    await showDecks(); $('decksMsg').textContent = data.msg || '';
  }
});

/* ---------- the new-deck steps ---------- */
const STEPS = ['Source', 'Filters', 'Ranking', 'Size', 'Preview', 'Install'];
let m = null, step = 0, sources = null, preview = null, forceShort = false, shortHave = 0;      // a preview found too few cards: how many

const freshModel = () => ({ id: '', name: '', blurb: '', srcType: 'library', mood: '', likeKind: 'song', likeSong: null, likeLists: [], playlists: [], minRating: 5, yearFrom: '', yearTo: '', genre: '', genrePick: [], genreAll: false, holiday: false, split: 'auto',
  exclude: '', maxArtist: '', rank: 'popularity', pages: 24, short: 'round', shortList: [], seed: null, lookup: false, deep: false, editing: false });

async function newDeck(model) {
  m = model || freshModel(); step = 0; preview = null; forceShort = false;
  $('panel').innerHTML = '<p>Reading the library…</p>'; renderSteps();
  if (!sources) {
    const { status, data } = await host('sources');
    if (status !== 200 || !data.ok) { $('panel').innerHTML = `<p class="note">${esc((data.problems || [data.msg || 'Could not read the library.']).join(' '))}</p>`; return; }
    sources = data;
  }
  renderStep();
}
const HANDLED = new Set(['schema', 'id', 'name', 'blurb', 'source', 'rank', 'cards', 'short', 'short_playlists', 'seed', 'years', 'genre', 'genre_any', 'exclude_artist', 'max_per_artist', 'split_cards', 'deep_cuts']);
function editDeck(d, asNew) {
  let r = d.recipe; const n = freshModel();
  n.extra = Object.fromEntries(Object.entries(r).filter(([k]) => !HANDLED.has(k)));          // settings this page has no field for stay as they were
  Object.assign(n, { id: asNew ? '' : r.id, name: asNew ? r.name.replace(/\s*\(example\)$/i, '') : r.name, blurb: r.blurb || '', editing: !asNew, rank: r.rank || 'popularity', pages: (r.cards || 240) / 10, seed: r.seed == null ? null : r.seed });
  const s = r.source || { type: 'library' };
  n.srcType = s.type || 'library'; n.playlists = s.type === 'playlists' ? s.playlists || [] : [];
  n.mood = s.text || ''; n.likeSong = s.song || null; n.likeLists = s.type === 'like' ? s.playlists || [] : []; n.likeKind = n.likeLists.length ? 'playlists' : 'song'; n.minRating = s.min_rating || 5;
  if (r.years) { n.yearFrom = r.years[0]; n.yearTo = r.years[1]; }
  const unesc = (x) => x.replace(/\\(.)/g, '$1'), known = new Set((sources && sources.genres_all || []).map((g) => g.name)), words = [];
  for (const key of ['genre', 'genre_any']) {
    if (!r[key]) continue;
    if (key === 'genre_any' && /(^|\|)\^holiday\$(\||$)/.test(r[key])) {                       // the Holiday songs entry
      n.holiday = true; r = { ...r, genre_any: r.genre_any.replace(/^\^holiday\$\|?|\|\^holiday\$/, '') }; if (!r.genre_any) continue;
    }
    const pk = r[key].match(/^\^\(((?:\\.|[^)\\])*)\)\$(?:\|(.*))?$/);                 // ^(Name|Name)$ is a genre list; anything after a | is typed words
    const names = pk ? pk[1].split(/(?<!\\)\|/).map(unesc) : [];
    if (pk && names.every((x) => known.has(x))) { n.genrePick.push(...names); if (pk[2]) words.push(...pk[2].split('|').map(unesc)); }
    else if (/^[\w &'|-]+$/.test(r[key])) words.push(...r[key].split('|'));
    else n.extra[key] = r[key];                                                                  // a pattern this page cannot show stays as it was
  }
  n.genre = words.join(', ');
  n.split = r.split_cards === false ? 'never' : r.split_cards === true ? 'always' : 'auto';
  n.exclude = (r.exclude_artist || []).join(', '); n.maxArtist = r.max_per_artist || ''; n.deep = !!r.deep_cuts;
  if (r.short) n.short = r.short; n.shortList = r.short_playlists || [];
  $('decksView').hidden = true; $('wizard').hidden = false; [...$('tabs').children].forEach((b) => b.classList.remove('on'));
  newDeck(n);
}

function renderSteps() {
  $('steps').innerHTML = STEPS.map((s, i) => `<li class="${i === step ? 'on' : i < step ? 'done' : ''}">${i + 1}. ${s}</li>`).join('');
  $('prev').disabled = step === 0; $('next').hidden = step === STEPS.length - 1;
}
function renderStep() {
  renderSteps(); $('stepMsg').textContent = '';
  const f = [stepSource, stepFilters, stepRanking, stepSize, stepPreview, stepInstall][step];
  $('panel').innerHTML = f();
  if (step === 4) runPreview();
}

const opt = (field, value, on, title, text, extra, off) => `<div class="opt${on ? ' on' : ''}${off ? ' off' : ''}"><label><input type="radio" name="${field}" data-f="${field}" value="${esc(value)}" ${on ? 'checked' : ''} ${off ? 'disabled' : ''}>
  <span><b>${title}</b><small>${text}</small></span></label>${extra ? `<div class="extra">${extra}</div>` : ''}</div>`;
const total = (list) => list.reduce((a, b) => a + b, 0);
const ratedAtLeast = (n) => total([1, 2, 3, 4, 5].filter((k) => k >= n).map((k) => sources.rated[k] || 0));
const BY_SOUND = ['mood', 'like'];
function sourceSongs() {
  if (['library', ...BY_SOUND].includes(m.srcType)) return Infinity;             // by sound: the preview finds out
  if (m.srcType === 'playlists') return total(sources.playlists.filter((p) => m.playlists.includes(p.name)).map((p) => p.songs));
  return m.srcType === 'starred' ? sources.starred : ratedAtLeast(m.minRating);
}
const estCards = () => { const s = sourceSongs(); return s === Infinity ? Infinity : Math.floor(s / 2 * 0.93); };
const cards = () => m.pages * 10;
const needsShort = () => forceShort || estCards() < cards();

/* 1. Source */
function stepSource() {
  const st = sources.starred, note = sources.notes.length ? `<div class="note">${esc(sources.notes.join(' '))}</div>` : '';
  const lists = sources.playlists.map((p) => `<label class="pick"><input type="checkbox" data-f="playlist" value="${esc(p.name)}" ${m.playlists.includes(p.name) ? 'checked' : ''}>
    <b>${esc(p.name)}</b> <small>${p.songs} songs${p.owner ? ' · ' + esc(p.owner) : ''}</small></label>`).join('') || '<small>Navidrome has no playlists yet.</small>';
  const rate = `<select data-f="minRating">${[5, 4, 3, 2, 1].map((n) => `<option value="${n}" ${m.minRating === n ? 'selected' : ''}>${n} star${n > 1 ? 's' : ''} or more (${fmt(ratedAtLeast(n))} songs)</option>`).join('')}</select>`;
  return `<h2>Where should the songs come from?</h2>${note}
    ${opt('srcType', 'library', m.srcType === 'library', 'The whole library', `${fmt(sources.songs)} songs. The jukebox picks the best of them.`)}
    ${opt('srcType', 'playlists', m.srcType === 'playlists', 'Playlists', 'Every song of the playlists you tick goes on the deck, shuffled.', m.srcType === 'playlists' ? lists : '')}
    ${opt('srcType', 'starred', m.srcType === 'starred', 'Starred songs', `${fmt(st)} starred${st ? '' : ': none yet for this account'}.`, '', st === 0)}
    ${opt('srcType', 'rating', m.srcType === 'rating', 'Rated songs', 'Songs you gave a rating.', m.srcType === 'rating' ? rate : '', ratedAtLeast(1) === 0)}${soundSources()}`;
}
/* Two more ways in, for a host who runs AudioMuse (Settings tab). A deck made that way still shows them if it was since removed. */
function soundSources() {
  if (!sources.audiomuse && !BY_SOUND.includes(m.srcType)) return '';
  const moodBox = `<input type="text" data-f="mood" value="${esc(m.mood)}" maxlength="200" aria-label="The mood" placeholder="upbeat party songs to dance to" style="width:100%">
    <small>English works best. It hears energy and feel better than style: for jazz or country, tick the genre in the next step too.</small>`;
  const lists = sources.playlists.map((p) => `<label class="pick"><input type="checkbox" data-f="likeList" value="${esc(p.name)}" ${m.likeLists.includes(p.name) ? 'checked' : ''}> <b>${esc(p.name)}</b> <small>${p.songs} songs</small></label>`).join('') || '<small>There are no playlists yet.</small>';
  const likeBox = `<div class="row"><select data-f="likeKind" aria-label="Sounds like"><option value="song" ${m.likeKind === 'song' ? 'selected' : ''}>A song</option><option value="playlists" ${m.likeKind === 'playlists' ? 'selected' : ''}>My playlists</option></select></div>
    ${m.likeKind === 'playlists' ? `${lists}<small>Songs from all over the library that sound like these. The playlist's own songs may be on the deck too.</small>`
      : `${m.likeSong ? `<p><b>${esc(m.likeSong.title)}</b> by ${esc(m.likeSong.artist)}</p>` : ''}<input type="text" data-f="likeFind" aria-label="Find a song" placeholder="${m.likeSong ? 'Find another song' : 'Find a song: title, artist or both'}" style="width:100%"><div id="likeList"></div>`}`;
  return `${opt('srcType', 'mood', m.srcType === 'mood', 'Describe a mood', 'Say how it should sound, and AudioMuse finds the songs that do.', m.srcType === 'mood' ? moodBox : '')}
    ${opt('srcType', 'like', m.srcType === 'like', 'Sounds like', 'Songs that sound like one you pick, or like your playlists.', m.srcType === 'like' ? likeBox : '')}`;
}
let findTimer, findTurn = 0;
function findSongs(words) {
  clearTimeout(findTimer); const mine = ++findTurn;
  findTimer = setTimeout(async () => {
    const { data } = words.trim().length < 3 ? { data: { ok: true, songs: [] } } : await host('songs?q=' + encodeURIComponent(words)), box = $('likeList');
    if (mine !== findTurn || !box) return;
    box.innerHTML = !data.ok ? `<small>${esc(data.msg || 'Could not search.')}</small>` : data.songs.length ? data.songs.map((s) => `<button type="button" class="song" data-act="likeSong" data-id="${esc(s.id)}" data-title="${esc(s.title)}" data-artist="${esc(s.artist)}"><b>${esc(s.title)}</b> <small>${esc(s.artist)} · ${esc(s.album)}</small></button>`).join('')
      : words.trim().length < 3 ? '' : '<small>No song found.</small>';
  }, 350);
}
const popText = (p) => !p.mode ? '' :
  p.mode === 'none' ? 'No popularity data yet, so decks rank songs by what this library knows: your stars, ratings and plays, how much of each artist you own, and a song\'s place on its album. A free ListenBrainz token, with a rebuild, adds what the world listens to.'
  : `${fmt(p.with_data)} of ${fmt(p.songs)} songs have popularity data. Decks ranked by popularity take the best-known first. Songs with no data are ranked by your own plays and ratings and are not turned away.`;
/* 2. Filters */
const genreSongs = () => (sources.genres || []).filter((g) => m.genrePick.includes(g.name)).reduce((a, g) => a + g.songs, 0);
function genrePicker() {
  const hol = sources.holiday ? `<label class="pick gp" data-n="holiday songs christmas"><input type="checkbox" data-f="holiday" ${m.holiday ? 'checked' : ''}><b>Holiday songs</b> <small style="color:var(--dim)">${fmt(sources.holiday)}, any song tagged Christmas or holiday in any genre${sources.skip_pattern ? ', kept off regular decks by your settings' : ''}</small></label>` : '';
  const gs = [...((m.genreAll ? sources.genres_all : sources.genres) || [])].sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true }));   // alphabetical
  if (!gs.length && !hol) return '';
  const list = gs.map((g) => `<label class="pick gp" data-n="${esc(g.name.toLowerCase())}"><input type="checkbox" data-f="genrePick" value="${esc(g.name)}" ${m.genrePick.includes(g.name) ? 'checked' : ''}>${esc(g.name)} <small style="color:var(--dim)">${fmt(g.songs)}${m.genreAll && !g.first ? ', not a first genre' : ''}${g.hidden ? ', kept off regular decks by your settings' : ''}</small></label>`).join('');
  return `<div class="row" style="align-items:flex-start"><label>Genres in your library</label><div style="flex:1;min-width:260px">
    <input type="text" data-f="genreFind" placeholder="Find a genre" style="width:100%;margin-bottom:6px">
    <label class="pick"><input type="checkbox" data-f="genreAll" ${m.genreAll ? 'checked' : ''}>Show every genre tag, not just each song's first <small style="color:var(--dim)">(${fmt((sources.genres_all || []).length)} in all, a long-list view)</small></label>
    <div id="gpList" style="max-height:230px;overflow:auto;border:1px solid var(--line, #444);border-radius:6px;padding:4px 10px;columns:2 240px">${hol}${list}</div>
    <small id="gpCount" style="color:var(--dim)">${genreCountText()}</small></div></div>`;
}
const genreCountText = () => m.holiday && !m.genrePick.length ? `Holiday songs chosen (${fmt(sources.holiday)} songs).` : m.genrePick.length ? `${m.genrePick.length} chosen${m.genreAll ? '' : `, ${fmt(genreSongs())} songs`}. A first genre matches the song's first genre only; any other tag matches wherever it appears.` : 'Tick any number of genres, or leave all unticked for no genre filter.';
function stepFilters() {
  return `<h2>Narrow it down <small style="color:var(--dim)">(all optional)</small></h2>
    <div class="row"><label>Years</label><input type="number" data-f="yearFrom" value="${esc(m.yearFrom)}" placeholder="from" style="width:110px"> to <input type="number" data-f="yearTo" value="${esc(m.yearTo)}" placeholder="to" style="width:110px"></div>
    <p class="hint" style="margin:-4px 0 10px;color:var(--dim);font-size:.9em">Years come from your files' tags: the original date when there is one, otherwise the album's year.
      Compilations and reissues often carry the wrong year (a 1990 "Remasters" album holding songs from the 1970s). The Library tab shows how many
      songs have no year. The jukebox also asks MusicBrainz for first release dates, in the background, and corrects the decks. Tagging your files with MusicBrainz Picard fixes the source.</p>
    ${genrePicker()}
    <div class="row"><label>Or type words</label><input type="text" data-f="genre" value="${esc(m.genre)}" placeholder="rock, punk, christmas (matches any of a song's genres)" style="flex:1;min-width:260px"></div>
    <div class="row"><label>Leave out artists</label><input type="text" data-f="exclude" value="${esc(m.exclude)}" placeholder="names, separated by commas" style="flex:1;min-width:260px"></div>
    <div class="row"><label>Cards per artist</label><select data-f="maxArtist"><option value="">Automatic</option><option value="1" ${m.maxArtist == 1 ? 'selected' : ''}>1</option><option value="2" ${m.maxArtist == 2 ? 'selected' : ''}>2</option><option value="3" ${m.maxArtist == 3 ? 'selected' : ''}>3</option><option value="999" ${m.maxArtist == 999 ? 'selected' : ''}>No limit</option></select></div>
    <div class="row"><label>Two-artist cards</label><select data-f="split"><option value="auto" ${m.split === 'auto' ? 'selected' : ''}>Only if the deck needs them to fill</option><option value="never" ${m.split === 'never' ? 'selected' : ''}>Never</option><option value="always" ${m.split === 'always' ? 'selected' : ''}>Allowed freely</option></select></div>
    <small style="color:var(--dim)">A strip normally holds two songs by one artist. A two-artist card puts two artists' songs on one strip, which lets artists with a single song on the deck. Songs with no genre or year tag are left out when you filter by it. The preview says how many.</small>`;
}
/* 3. Ranking */
function stepRanking() {
  const haveStars = sources.starred + ratedAtLeast(1) > 0, account = sources.account ? ` (account: ${esc(sources.account)})` : '';
  return `<h2>How should the best songs be chosen?</h2>
    ${opt('rank', 'popularity', m.rank === 'popularity', 'Most popular', 'What the world listens to (ListenBrainz), where the library has it. Songs without it rank by your own plays, ratings and what you own.')}
    ${opt('rank', 'stars', m.rank === 'stars', 'My stars and ratings', `Starred first, then rated, then played${account}.`, '', !haveStars)}
    ${opt('rank', 'plays', m.rank === 'plays', 'Most played', `The songs you play the most${account}.`, '', !sources.played)}
    ${opt('rank', 'random', m.rank === 'random', 'A random draw', 'Any songs from the source, drawn by chance.')}
    ${m.rank === 'popularity' ? `<p><label><input type="checkbox" data-f="deep" ${m.deep ? 'checked' : ''}> <b>Mix in deep cuts</b></label><br>
      <small style="color:var(--dim)">A quarter of the deck goes to less-known songs by the artists on it, chosen by your stars, ratings and plays, and where you have none, by a high place on the album.</small></p>` : ''}
    ${m.srcType === 'playlists' ? '<div class="note">A playlist keeps all its songs; this only matters if the playlists hold more than fit on the deck.</div>' : ''}`;
}
/* 4. Size */
function stepSize() {
  const est = estCards(), c = cards(), page = (n) => `${n} page${n > 1 ? 's' : ''}`;
  let short = '';
  if (needsShort()) {
    const have = forceShort ? shortHave : est, round = Math.floor(have / 10) * 10, others = sources.playlists.filter((p) => !m.playlists.includes(p.name));
    short = `<div class="note">${forceShort ? `The preview found ${have} cards, too few` : `This source gives about ${have} cards`} for ${c} cards. What should happen?</div>
      ${opt('short', 'round', m.short === 'round', 'Make the deck smaller', round >= 20 ? `About ${round} cards (${page(round / 10)}).` : 'Not possible: a deck needs at least 20 cards (2 pages, 40 songs).', '', round < 20)}
      ${opt('short', 'playlists', m.short === 'playlists', 'Add songs from other playlists', 'Chosen by the ranking you picked.', m.short === 'playlists' ? others.map((p) => `<label class="pick"><input type="checkbox" data-f="shortList" value="${esc(p.name)}" ${m.shortList.includes(p.name) ? 'checked' : ''}> ${esc(p.name)} <small>(${p.songs} songs)</small></label>`).join('') || '<small>No other playlists.</small>' : '', !others.length)}
      ${opt('short', 'random', m.short === 'random', 'Fill with random songs', 'Random songs from the whole library.')}
      ${opt('short', 'similar', m.short === 'similar', 'Fill with similar songs', 'Other songs by the same artists first, then the same genre and decade, then the same decade, the same genre, anything.')}`;
  }
  return `<h2>How big should the deck be?</h2>
    <div class="row"><span class="stepper"><button class="btn" data-act="pages-" ${m.pages <= 2 ? 'disabled' : ''}>−</button><b>${page(m.pages)}</b><button class="btn" data-act="pages+" ${m.pages >= 24 ? 'disabled' : ''}>+</button></span>
      <span>${c} cards · ${c * 2} songs · ${c / 5} letters</span></div>
    <small style="color:var(--dim)">A page is two letters of five strips. Guests see two pages at once, so the smallest deck is two pages (40 songs).</small>${short}`;
}
/* 5. Preview */
function stepPreview() { return '<h2>Preview</h2><p id="pvStatus">Building a preview…</p><div id="pvBody"></div>'; }
let pvToken = 0, pvFrame = null, pvReady = false, pvDeck = null;
function recipe(forPreview) {
  const r = { ...(m.extra || {}), schema: 2, id: forPreview ? 'preview' : (m.id || slug(m.name)), name: forPreview ? (m.name.trim() || 'Preview') : m.name.trim(), blurb: m.blurb.trim(), rank: m.rank, cards: cards() };
  r.source = m.srcType === 'playlists' ? { type: 'playlists', playlists: m.playlists } : m.srcType === 'rating' ? { type: 'rating', min_rating: m.minRating } : m.srcType === 'mood' ? { type: 'mood', text: m.mood.trim() }
    : m.srcType === 'like' ? { type: 'like', ...(m.likeKind === 'playlists' ? { playlists: m.likeLists } : { song: m.likeSong }) } : { type: m.srcType };
  if (m.yearFrom !== '' || m.yearTo !== '') r.years = [+m.yearFrom || 1900, +m.yearTo || 2100];
  const esc2 = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), words = m.genre.split(/[,;]+/).map((w) => w.trim()).filter(Boolean);
  const firstSet = new Set((sources.genres || []).map((g) => g.name)), first = m.genrePick.filter((x) => firstSet.has(x)), other = m.genrePick.filter((x) => !firstSet.has(x));
  const list = (a) => `^(${a.map(esc2).join('|')})$`, anyParts = [];
  if (first.length) r.genre = list(first);                                                  // a first genre: matched on the song's first genre only
  if (other.length) anyParts.push(list(other));                                             // any other tag: matched on every genre of the song
  if (m.holiday) anyParts.push('^holiday$');                                                // the Holiday songs entry: the builder's own holiday mark
  if (words.length) anyParts.push(words.map(esc2).join('|'));        // typed words: any genre of the song contains them
  if (anyParts.length) r.genre_any = anyParts.join('|');
  const skip = sources.skip_pattern && new RegExp(sources.skip_pattern, 'i');                // genres the settings keep off the decks: asking for one by name allows it
  if (skip && (m.holiday || [...m.genrePick, ...words].some((x) => skip.test(x)))) r.allow_genre = sources.skip_pattern;
  const ex = m.exclude.split(/[,\n]+/).map((w) => w.trim()).filter(Boolean);
  if (ex.length) r.exclude_artist = ex;
  if (m.maxArtist) r.max_per_artist = +m.maxArtist;
  if (m.deep && m.rank === 'popularity') r.deep_cuts = true;
  if (m.split === 'never') r.split_cards = false; else if (m.split === 'always') r.split_cards = true; else delete r.split_cards;
  if (needsShort()) { r.short = m.short; if (m.short === 'playlists') r.short_playlists = m.shortList; }
  if (m.seed != null) r.seed = m.seed;
  return r;
}
const slug = (s) => (s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)) || 'deck';
async function runPreview() {
  const mine = ++pvToken; preview = null;
  const { status, data } = await host('preview', { recipe: recipe(true) });
  if (mine !== pvToken || step !== 4) return;
  const st = $('pvStatus'); if (!st) return;
  if (!data.ok) {
    if (data.short) { forceShort = true; shortHave = data.short.have; step = 3; renderStep(); $('stepMsg').textContent = 'The source is smaller than the deck. Choose what to do.'; return; }
    st.innerHTML = `<span class="note" style="display:block">${esc((data.problems || [data.msg || 'The preview failed.']).join(' '))}</span>`; return;
  }
  preview = data; if (data.seed != null) m.seed = data.seed;                 // the same seed builds the deck you are looking at
  st.textContent = (data.about || '') + (data.cards !== cards() ? `. The deck has ${data.cards} cards.` : '.');
  $('pvBody').innerHTML = `<div class="pv-grid"><div class="pv" id="pv"><iframe src="index.html?preview=1" title="What guests will see"></iframe></div>
    <div class="report">${reportHtml(data)}${m.rank === 'random' || m.srcType === 'playlists' ? '<p><button class="btn small" data-act="reshuffle">Shuffle again</button></p>' : ''}</div></div>`;
  pvFrame = $('pv').firstChild; pvReady = false; pvDeck = { name: m.name.trim() || 'Preview', letters: data.letters, records: data.records };
  fitPreview();
}
function fitPreview() { const box = $('pv'); if (box && pvFrame) pvFrame.style.transform = `scale(${box.clientWidth / 1024})`; }
addEventListener('resize', fitPreview);
addEventListener('message', (e) => {
  if (e.origin !== location.origin || !e.data || e.data.type !== 'spin-preview-ready' || !pvFrame || e.source !== pvFrame.contentWindow) return;
  pvReady = true; pvFrame.contentWindow.postMessage({ type: 'spin-preview', deck: pvDeck }, location.origin);
});
function reportHtml(d) {
  const rep = d.report || {}, lib = rep.library || {}, pct = (k) => (lib.songs ? Math.round(lib[k] * 100 / lib.songs) : 0);
  const left = Object.entries(rep.left_out || {}).map(([k, n]) => `<tr><td>${fmt(n)}</td><td>${esc(k)}</td></tr>`).join('');
  return `<h3>What went on the deck</h3><p>${fmt(rep.songs_considered || 0)} songs could go on it${rep.filler_cards ? `; ${rep.filler_cards} cards are filler` : ''}.</p>
    ${left ? `<h3>What was left out</h3><table>${left}</table>` : ''}
    <h3>The library's tags</h3><p>${fmt(lib.songs || 0)} songs count as music. No genre: ${fmt(lib['no genre'] || 0)} (${pct('no genre')}%). No year: ${fmt(lib['no year'] || 0)} (${pct('no year')}%). No MusicBrainz id: ${fmt(lib['no MusicBrainz id'] || 0)} (${pct('no MusicBrainz id')}%).</p>`;
}
/* 6. Install */
function stepInstall() {
  return `<h2>Name it and install</h2>
    <div class="row"><label>Name</label><input type="text" data-f="name" value="${esc(m.name)}" maxlength="40" placeholder="Friday night" style="flex:1;min-width:260px"></div>
    <div class="row"><label>A line about it</label><input type="text" data-f="blurb" value="${esc(m.blurb)}" maxlength="80" placeholder="shown in the deck list" style="flex:1;min-width:260px"></div>
    <h3>Popularity</h3>
    ${opt('lookup', 'no', !m.lookup, 'Build it now', 'From what the jukebox already knows. Ready in about a minute.')}
    ${opt('lookup', 'yes', m.lookup, 'Build it now, and update it with new popularity', 'Ready in about a minute too. Then the jukebox looks up artists it has not seen before, in the background (up to an hour on a big library, and it needs a ListenBrainz token), and builds the deck again with what it found. Some songs may change.')}
    <h3>About to install</h3><p>${esc((preview && preview.about) || '')}${m.editing ? ' This replaces the deck you are editing.' : ''}</p>
    <p><button class="btn go" data-act="install">Build and install</button></p><p class="msg" id="installMsg" role="status"></p>`;
}

/* ---------- moving between steps ---------- */
function problemHere() {
  if (step === 0) {
    if (m.srcType === 'playlists' && !m.playlists.length) return 'Tick at least one playlist.';
    if (m.srcType === 'mood' && !m.mood.trim()) return 'Describe the mood first.';
    if (m.srcType === 'like' && (m.likeKind === 'song' ? !m.likeSong : !m.likeLists.length)) return m.likeKind === 'song' ? 'Find a song and tap it.' : 'Tick at least one playlist.';
    if (m.srcType === 'starred' && !sources.starred) return 'No songs are starred yet.';
    if (m.srcType === 'rating' && !ratedAtLeast(m.minRating)) return 'No songs have that rating.';
  }
  if (step === 4 && !preview) return 'The preview is not ready yet.';
  if (step === 1 && m.yearFrom !== '' && m.yearTo !== '' && +m.yearFrom > +m.yearTo) return 'The first year is after the last.';
  if (step === 3 && needsShort()) {
    if (!['round', 'playlists', 'random', 'similar'].includes(m.short)) return 'Choose what to do about the short source.';
    if (m.short === 'playlists' && !m.shortList.length) return 'Tick at least one playlist to add from.';
    if (m.short === 'round' && (forceShort ? shortHave : estCards()) < 20) return 'Too few songs to round down. Choose another option.';
  }
  return '';
}
$('next').addEventListener('click', () => {
  const p = problemHere(); if (p) { $('stepMsg').textContent = p; return; }
  step++; renderStep();
});
$('prev').addEventListener('click', () => { step = Math.max(0, step - 1); renderStep(); });

/* fields: remember each change; redraw the step when a choice (not typing) changes what it shows */
function field(e) {
  const t = e.target, f = t.dataset.f; if (!f) return;
  const v = t.type === 'checkbox' ? t.checked : t.value;
  if (f === 'holiday') { m.holiday = v; m.seed = null; forceShort = false; $('gpCount').textContent = genreCountText(); return; }
  if (f === 'genreAll') { m.genreAll = v; renderStep(); return; }
  if (f === 'genreFind') { const q = v.trim().toLowerCase(); document.querySelectorAll('#gpList .gp').forEach((l) => { l.hidden = !!q && !l.dataset.n.includes(q); }); return; }
  if (f === 'genrePick') {
    const i = m.genrePick.indexOf(t.value);
    if (v && i < 0) m.genrePick.push(t.value); if (!v && i >= 0) m.genrePick.splice(i, 1);
    m.seed = null; forceShort = false; $('gpCount').textContent = genreCountText(); return;
  }
  if (f === 'likeFind') { if (e.type === 'input') findSongs(v); return; }
  if (f === 'playlist' || f === 'shortList' || f === 'likeList') {
    const list = f === 'playlist' ? m.playlists : f === 'likeList' ? m.likeLists : m.shortList, i = list.indexOf(t.value);
    if (v && i < 0) list.push(t.value); if (!v && i >= 0) list.splice(i, 1);
  } else if (f === 'minRating') m.minRating = +v;
  else if (f === 'srcType') { m.srcType = v; if (v === 'starred' || v === 'rating') m.rank = 'stars'; m.seed = null; }
  else if (f === 'lookup') m.lookup = v === 'yes';
  else m[f] = v;
  if (['rank', 'srcType', 'playlist', 'mood', 'likeKind', 'likeList'].includes(f)) { forceShort = false; m.seed = null; }
  if (e.type === 'change' && (t.type === 'radio' || t.type === 'checkbox' || t.tagName === 'SELECT')) { const y = $('panel').scrollTop; renderStep(); $('panel').scrollTop = y; }
}
$('panel').addEventListener('input', field); $('panel').addEventListener('change', field);
$('panel').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-act]'); if (!b) return;
  if (b.dataset.act === 'pages-' || b.dataset.act === 'pages+') { m.pages = Math.max(2, Math.min(24, m.pages + (b.dataset.act === 'pages+' ? 1 : -1))); forceShort = false; renderStep(); }
  else if (b.dataset.act === 'likeSong') { m.likeSong = { id: b.dataset.id, title: b.dataset.title, artist: b.dataset.artist }; m.seed = null; forceShort = false; renderStep(); }
  else if (b.dataset.act === 'reshuffle') { m.seed = null; renderStep(); }
  else if (b.dataset.act === 'install') {
    if (!m.name.trim()) { $('installMsg').textContent = 'Give the deck a name first.'; return; }
    if (!m.editing && decks.some((d) => d.id === slug(m.name))) { $('installMsg').textContent = 'A deck with that name already exists. Choose another name, or edit it from the deck list.'; return; }
    b.disabled = true;
    const { status, data } = await host('build', { recipe: recipe(false), lookup: m.lookup });
    if (status === 200) showProgress();
    else { b.disabled = false; $('installMsg').textContent = (data.problems || [data.msg || 'Could not start the build.']).join(' '); }
  }
});

/* ---------- a build in progress ---------- */
let pollTimer;
function showProgress() {
  $('decksView').hidden = true; $('wizard').hidden = true; $('progress').hidden = false;
  [...$('tabs').children].forEach((b) => b.classList.remove('on'));
  poll();
}
async function poll() {
  clearTimeout(pollTimer);
  const { status, data } = await host('status');
  if (status !== 200) { $('progress').innerHTML = `<p class="note">${esc(data.msg || 'Lost touch with the jukebox.')}</p>`; return; }
  const running = data.state === 'running', ok = data.state === 'done';
  $('progress').innerHTML = `<h2>${running ? 'Building…' : ok ? 'Done' : 'It did not work'} <small style="color:var(--dim)">${esc(data.id || '')}${data.seconds != null ? ` · ${data.seconds} s` : ''}</small></h2>
    ${running ? `<div class="bar"><i></i></div><p>${esc(data.expect || '')}</p>` : ''}
    ${!running && !ok ? '<div class="note">Nothing was installed. The deck list is as it was.</div>' : ''}
    <pre class="log">${esc((data.lines || []).join('\n'))}</pre>
    ${running ? '' : `<p>${ok ? `<button class="btn go" data-act="loadnew" data-id="${esc(data.id)}">Load this deck now</button> ` : ''}<button class="btn" data-act="back">Back to the decks</button></p><p class="msg" id="pgMsg"></p>`}`;
  const log = $('progress').querySelector('pre'); log.scrollTop = log.scrollHeight;
  if (running) pollTimer = setTimeout(poll, 2000);
}
$('progress').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-act]'); if (!b) return;
  if (b.dataset.act === 'back') showTab('decks');
  else if (b.dataset.act === 'loadnew') {
    const r = await loadDeckNow(b.dataset.id);
    $('pgMsg').textContent = r.msg || '';
  }
});

/* ---------- the library's health ---------- */
const VERDICT = {
  plenty: 'The library has plenty to choose from: every deck should fill, with room to vary.',
  enough: 'Enough for a deck, but not much choice: decks will share many of the same songs. More music will help.',
  tight: 'Just enough, with some artists on up to three cards. A few more artists with two songs each would make it comfortable.',
  small: 'Too small for a full deck. Add more music (at least two songs each from more artists) and let Navidrome scan again. You can still build smaller decks.' };
function gapRow(label, n, usable, cost) {
  const pct = Math.round(n * 100 / Math.max(1, usable)), lvl = pct >= 25 ? 'bad' : pct >= 5 ? 'warn' : 'ok';
  return `<tr class="lvl-${lvl}"><td>${fmt(n)}</td><td><b>${label}</b> · ${pct}%<br><small>${cost}</small></td></tr>`;
}
/* What decks leave out unless asked, found in this library, each with a way back on. */
function leftOffHtml(d) {
  const row = (attr, off, name, n) => `<label class="pick"><input type="checkbox" ${attr} ${off ? 'checked' : ''}> <b>${esc(name)}</b> <small style="color:var(--dim)">${fmt(n)} song${n === 1 ? '' : 's'}</small></label>`;
  const rows = (d.christmas ? row('data-off="xmas"', !!d.skip_genres, 'Christmas and holiday songs', d.christmas) : '') + (d.not_music || []).map((g) => row(`data-off="genre" value="${esc(g.name)}"`, g.off, g.name, g.songs)).join('');
  return `<h3>Left off your decks</h3>
    ${rows ? `<p>These are in your library, and the ticked ones stay off every deck unless the deck asks for that genre. Untick any you want to hear.</p>${rows}<p class="msg" id="offMsg" role="status"></p>`
      : '<p>Nothing. Christmas songs, podcasts, spoken word and the like would be listed here, but this library has none.</p>'}
    <div class="row"><label for="offPick">Leave off another genre</label><select id="offPick"><option value="">Choose a genre</option>${(d.genre_names || []).filter((g) => !(d.not_music || []).some((x) => x.name === g)).map((g) => `<option>${esc(g)}</option>`).join('')}</select>
      <button class="btn" id="offAdd">Leave it off</button></div>${rows ? '' : '<p class="msg" id="offMsg" role="status"></p>'}
    <p><small style="color:var(--dim)">Live songs, remixes and demos are not left off. When you own more than one version of a song, the studio version usually goes first.</small></p>`;
}
function healthHtml(d, choose) {                    // choose: setup asks about the account here; later it is on the Settings tab
  const acc = choose && ((d.accounts || []).length > 1 || d.account) ? `<h3>Whose stars, ratings and plays</h3>
    <p><select id="acct"><option value="">Nobody's (do not use them)</option>${(d.accounts || []).map((a) => `<option ${a === d.account ? 'selected' : ''}>${esc(a)}</option>`).join('')}</select>
    <small style="color:var(--dim)"> Navidrome keeps stars, ratings and play counts per account.</small></p><p class="msg" id="acctMsg" role="status"></p>` : '';
  return `<div class="note verdict lvl-${d.verdict}">${VERDICT[d.verdict] || ''}</div>
    <p>${fmt(d.usable)} songs by ${fmt(d.artists)} artists can go on a deck (${fmt(d.artists_two)} artists have two or more songs). A full deck is ${d.need} cards; this library can make about ${fmt(d.cards_one)} with one card per artist, or ${fmt(d.cards_three)} with up to three.</p>
    <h3>Gaps in the tags</h3><div class="report"><table>
      ${gapRow('No genre', d.no_genre, d.usable, "Can't go on a deck that filters by genre (Goth, Hip-Hop). Decks that don't filter by genre still use them.")}
      ${gapRow('No year', d.no_year, d.usable, "Can't go on a decade deck unless MusicBrainz knows the year. The jukebox asks it in the background.")}
      ${gapRow('No MusicBrainz id', d.no_id, d.usable, 'Popularity is looked up by artist and title instead: slower, and it can miss songs. Tagging with MusicBrainz Picard or beets fixes it.')}
    </table></div>
    <h3>Popularity</h3><p>${popText(d.popularity || {})}</p>
    <h3>Genres</h3><p>Your library has ${fmt(d.genres_used || 0)} genres. The biggest, ${esc(d.genre_top || '')}, is ${d.genre_top_share || 0}% of your songs.</p>
    ${leftOffHtml(d)}
    ${(d.genre_hints || []).length ? `<h3>Genres you might add</h3><p>These artists have songs with no genre. This is the genre of the artists their listeners also play. Nothing is written to your files.</p><div class="report"><table>${d.genre_hints.map((h) => `<tr><td>${esc(h.artist)}</td><td>${fmt(h.songs)} songs</td><td>${esc(h.genre)}</td></tr>`).join('')}</table></div>` : ''}
    <h3>Your own listening</h3><p>${fmt(d.starred)} starred · ${fmt(d.rated)} rated · ${fmt(d.played)} played. Used by decks ranked by stars or plays.</p>${acc}
    ${(d.notes || []).length ? `<div class="note">${esc(d.notes.join(' '))}</div>` : ''}`;
}
function wireAccount(box) {
  box.querySelectorAll('input[data-off]').forEach((x) => x.addEventListener('change', async () => {
    const { data } = await host('settings', x.dataset.off === 'xmas' ? { keep_christmas_off: x.checked } : { genre: x.value, keep_off: x.checked });
    if (!data.ok) x.checked = !x.checked;
    box.querySelector('#offMsg').textContent = data.ok ? 'Saved. New builds and previews will follow it.' : (data.msg || 'Could not save.');
    sources = null;                                                // the new-deck steps say what is left off
  }));
  const add = box.querySelector('#offAdd');
  if (add) add.addEventListener('click', async () => {
    const g = box.querySelector('#offPick').value; if (!g) return;
    const { data } = await host('settings', { genre: g, keep_off: true });
    sources = null;
    if (data.ok) box === $('libraryView') ? showLibrary() : renderSetup(); else box.querySelector('#offMsg').textContent = data.msg || 'Could not save.';
  });
  const sel = box.querySelector('#acct'); if (!sel) return;
  sel.addEventListener('change', async () => {
    const { data } = await host('settings', { navidrome_user: sel.value });
    box.querySelector('#acctMsg').textContent = data.ok ? 'Saved. New builds and previews will use it.' : (data.msg || 'Could not save.');
    sources = null;                                                // the builder's counts depend on the account
  });
}
async function showLibrary() {
  const box = $('libraryView'); box.innerHTML = '<p>Reading the library… this takes a few seconds.</p>';
  const { status, data } = await host('health');
  if (status !== 200 || !data.ok) { box.innerHTML = `<p class="note">${esc((data.problems || [data.msg || 'Could not read the library.']).join(' '))}</p>`; return; }
  box.innerHTML = `<h2>The library</h2>${healthHtml(data)}<h3>Blocked from every deck</h3><div id="blockedBox"><small style="color:var(--dim)">Loading…</small></div><h3>Cards swapped for similar artists</h3><div id="swapBox"></div>`; wireAccount(box);
  showBlocked(box);
  showSwaps(box);
}
/* ---------- settings ---------- */
async function showSettings(note) {
  const box = $('settingsView'); box.innerHTML = '<p>Reading the settings…</p>';
  const { status, data: c } = await host('config');
  if (status !== 200 || !c.ok) { box.innerHTML = `<p class="note">${esc(c.msg || 'Could not read the settings.')}</p>`; return; }
  const fixed = (k) => c.fixed.includes(k), pathsFixed = fixed('MUSIC_PATH') || fixed('NAVIDROME_DB');
  const outside = '<p class="note">Set outside the jukebox (in Docker, by the compose file). Change it there.</p>';
  const field = (id, label, type, value, extra, after) => `<div class="row"><label for="${id}">${label}</label><input type="${type}" id="${id}" value="${esc(value || '')}" autocomplete="off" style="flex:1;min-width:220px" ${extra || ''}>${after || ''}</div>`;
  const serverFixed = c.fixed.some((k) => k.startsWith('SUBSONIC_')), sv = c.server || {};
  const info = await getSetup();
  box.innerHTML = `<h2>Settings</h2>
    ${addressNote(info)}
    <h3>Codes on the jukebox's number keys</h3>
    <p><b>1 1 1</b>: choose a deck, and get to these settings<br><b>9 9 9</b>: skip the song that is playing<br><b>8 6</b>, then tap a title: take that song off the deck</p>
    <p><small style="color:var(--dim)">Forgot them? Press and hold the Spin-O-Matic logo, then enter your host PIN.</small></p>
    <h3>ListenBrainz</h3>
    <p>A free ListenBrainz token adds what the world listens to when songs are ranked.
      ${c.token_set ? '<b>A token is saved.</b> It is never shown again.' : `No token is saved. ${TOKEN_LINK}`}</p>
    ${fixed('LISTENBRAINZ_TOKEN') ? outside : `${field('stToken', 'User token', 'password', '', `placeholder="${c.token_set ? 'saved: paste here to replace it' : 'paste your token'}"`)}
      <p><button class="btn go" data-st="token">Save</button> <button class="btn" data-st="test">Test</button> ${c.token_set ? '<button class="btn warn" data-st="remove">Remove</button>' : ''}</p>`}
    <p class="msg" id="mToken" role="status"></p>
    <h3>Your library</h3>
    ${field('stMusic', 'Music folder', 'text', c.music_path, pathsFixed ? 'disabled' : '', pathsFixed ? '' : '<button class="btn" type="button" data-browse="stMusic">Browse</button>')}
    ${field('stDb', 'Navidrome database', 'text', c.navidrome_db, pathsFixed ? 'disabled' : '', pathsFixed ? '' : '<button class="btn" type="button" data-browse="stDb" data-db="1">Browse</button>')}
    ${pathsFixed ? outside : '<p><button class="btn" data-st="paths">Save and restart</button> <small style="color:var(--dim)">This stops any song that is playing.</small></p>'}
    <p class="msg" id="mPaths" role="status"></p>
    <h3>Music server</h3>
    <p>Sign in to Navidrome, or another server with the Subsonic API, and the library is read through it.
      ${c.server ? '<b>Signed in.</b> The password is never shown again.' : 'Without this the library is read from the database file above, and never changed.'}</p>
    ${serverFixed ? outside : `${field('stSrv', 'Server address', 'url', sv.url, 'placeholder="http://localhost:4533"')}
      ${field('stSrvUser', 'Account', 'text', sv.user)}
      ${field('stSrvPass', 'Password', 'password', '', `placeholder="${c.server ? 'saved' : ''}"`)}
      <p><button class="btn go" data-st="server">Save</button> <button class="btn" data-st="servertest">Test</button> ${c.server ? '<button class="btn warn" data-st="serverremove">Remove</button>' : ''}</p>`}
    <p class="msg" id="mServer" role="status"></p>
    <p><label><input type="checkbox" id="stBack" ${c.write_back ? 'checked' : ''} ${c.server ? '' : 'disabled'}> Send plays to the music server</label></p>
    <p><small style="color:var(--dim)">Off unless you turn it on. Spin-O-Matic keeps its own count either way. If your server passes plays on to Last.fm or ListenBrainz, songs played at the party go there too.${c.server ? '' : ' Needs the sign-in above.'}</small></p>
    <p class="msg" id="mBack" role="status"></p>
    <div class="row"><label for="stAcct">Stars and plays of</label><select id="stAcct"><option value="">Nobody (do not use them)</option>${c.accounts.map((a) => `<option ${a === c.account ? 'selected' : ''}>${esc(a)}</option>`).join('')}</select></div>
    <p class="msg" id="mAcct" role="status"></p>
    <h3>Similar-artist matches</h3>
    <p><label><input type="checkbox" id="stSimilar" ${c.similar ? 'checked' : ''}> Improve filler with similar-artist matches</label></p>
    <p><small style="color:var(--dim)">Filler is what tops up a deck that runs short. With this on, the jukebox asks ListenBrainz which artists go with yours, sending only their public MusicBrainz ids (no account or token needed), and swaps filler cards for songs by those artists when nothing is queued. The Library tab lists each swap, with undo. Decks built before this need one rebuild.</small></p>
    <p class="msg" id="mSimilar" role="status"></p>
    <h3>AudioMuse</h3>
    <p>If you run <a href="https://github.com/NeptuneHub/AudioMuse-AI" target="_blank" rel="noopener">AudioMuse-AI</a> on the same music server, a deck can start from a mood you describe, or from a song or playlist to sound like.
      ${c.audiomuse ? '<b>Connected.</b> The password is never shown again.' : 'It is off until you give its address.'} The jukebox only asks it for songs.</p>
    ${c.fixed.some((k) => k.startsWith('AUDIOMUSE_')) ? outside : `${field('stAm', 'AudioMuse address', 'url', (c.audiomuse || {}).url, 'placeholder="http://localhost:8000"')}
      ${field('stAmUser', 'User', 'text', (c.audiomuse || {}).user)}
      ${field('stAmPass', 'Password', 'password', '', `placeholder="${c.audiomuse ? 'saved' : ''}"`)}
      <p><button class="btn go" data-st="muse">Save</button> <button class="btn" data-st="musetest">Test</button> ${c.audiomuse ? '<button class="btn warn" data-st="museremove">Remove</button>' : ''}</p>`}
    <p class="msg" id="mMuse" role="status"></p>
    <h3>Host PIN</h3>
    ${field('stPinNow', 'Present PIN', 'password', '', 'inputmode="numeric"')}
    ${field('stPinNew', 'New PIN', 'password', '', 'inputmode="numeric" placeholder="6 or more is safest"')}
    <p><button class="btn" data-st="pin">Change the PIN</button></p>
    <p class="msg" id="mPin" role="status"></p>`;
  if (note) $(note[0]).textContent = note[1];
  const say = (id, data) => { $(id).textContent = data.msg || (data.ok ? 'Saved.' : 'Could not save.'); };
  box.querySelectorAll('button[data-st]').forEach((b) => b.addEventListener('click', async () => {
    const act = b.dataset.st; b.disabled = true;
    if (act === 'test') say('mToken', (await host('token-test', { token: $('stToken').value })).data);
    else if (act === 'token' || act === 'remove') {
      if (act === 'token' && !$('stToken').value.trim()) $('mToken').textContent = 'Paste a token first.';
      else {
        const { data } = await host('token', { token: act === 'remove' ? '' : $('stToken').value });
        if (data.ok) return showSettings(['mToken', data.msg]);
        say('mToken', data);
      }
    } else if (act.startsWith('server')) {
      const off = act === 'serverremove';
      if (!off && !$('stSrv').value.trim()) $('mServer').textContent = 'Give the server\'s address first.';
      else {
        $('mServer').textContent = 'Checking…';
        const { data } = await host('server', off ? { url: '' } : { url: $('stSrv').value, user: $('stSrvUser').value, password: $('stSrvPass').value, test: act === 'servertest' });
        if (data.ok && act !== 'servertest') { sources = null; return showSettings(['mServer', data.msg]); }
        say('mServer', data);
      }
    } else if (act.startsWith('muse')) {
      const off = act === 'museremove';
      if (!off && !$('stAm').value.trim()) $('mMuse').textContent = 'Give the address first.';
      else {
        $('mMuse').textContent = 'Checking…';
        const { data } = await host('audiomuse', off ? { url: '' } : { url: $('stAm').value, user: $('stAmUser').value, password: $('stAmPass').value, test: act === 'musetest' });
        if (data.ok && act !== 'musetest') { sources = null; return showSettings(['mMuse', data.msg]); }
        say('mMuse', data);
      }
    } else if (act === 'paths') {
      const { data } = await host('paths', { music_path: $('stMusic').value, navidrome_db: $('stDb').value });
      say('mPaths', data);
      if (data.ok) { sources = null; setTimeout(() => location.reload(), 6000); return; }
    } else if (act === 'pin') {
      const { data } = await host('pin', { current: $('stPinNow').value, new: $('stPinNew').value });
      if (data.ok) { token = data.token; try { sessionStorage.setItem('hostToken', token); } catch (e) { /* not remembered */ } $('stPinNow').value = $('stPinNew').value = ''; }
      say('mPin', data);
    }
    b.disabled = false;
  }));
  $('stAcct').addEventListener('change', async () => { say('mAcct', (await host('settings', { navidrome_user: $('stAcct').value })).data); sources = null; });
  $('stSimilar').addEventListener('change', async () => { say('mSimilar', (await host('similar', { on: $('stSimilar').checked })).data); });
  $('stBack').addEventListener('change', async () => { say('mBack', (await host('write-back', { on: $('stBack').checked })).data); });
}

/* Filler cards swapped for similar artists, each with a way back. */
async function showSwaps(box) {
  const el = box.querySelector('#swapBox'); if (!el) return;
  const { data } = await host('swaps'), rows = (data && data.swaps) || [];
  el.innerHTML = rows.length
    ? rows.map((s) => `<div class="row"><span style="flex:1"><small style="color:var(--dim)">${esc(s.deck)}</small> ${esc(s.was)} &rarr; ${esc(s.now)}</span>${s.undone ? '<small style="color:var(--dim)">put back</small>' : `<button class="btn" data-id="${s.id}">Undo</button>`}</div>`).join('') + '<p class="msg" role="status"></p>'
    : '<small style="color:var(--dim)">No card has been swapped. This is turned on under Settings.</small>';
  el.querySelectorAll('button[data-id]').forEach((b) => b.addEventListener('click', async () => {
    b.disabled = true;
    const { data: r } = await host('undo-swap', { id: +b.dataset.id });
    if (r.ok) return showSwaps(box);
    el.querySelector('.msg').textContent = r.msg || 'That did not work.'; b.disabled = false;
  }));
}

/* Songs and artists someone 86'd and chose to keep off every deck. They come back the next time decks are built. */
async function showBlocked(box, got) {
  const { data } = got || await host('blocked'), el = box.querySelector('#blockedBox'); if (!el) return;
  const rows = [...(data.artists || []).map((a) => ['artist', a, null, `All songs by ${a}`]), ...(data.songs || []).map(([a, t]) => ['song', a, t, `${t} by ${a}`])];
  el.innerHTML = rows.length
    ? rows.map(([k, a, t, label], i) => `<div class="row"><span style="flex:1">${esc(label)}</span><button class="btn" data-i="${i}">Let back in</button></div>`).join('') + '<small id="blockedMsg" style="color:var(--dim)">A block takes effect the next time decks are built, and so does letting one back in.</small>'
    : '<small style="color:var(--dim)">Nothing is blocked. After an 86 on the jukebox, a song or an artist can be kept off every deck, and they are listed here.</small>';
  el.querySelectorAll('button[data-i]').forEach((b) => b.addEventListener('click', async () => {
    const [k, a, t] = rows[+b.dataset.i], r = await host('unblock', { kind: k, artist: a, title: t });
    showBlocked(box, r); const m = box.querySelector('#blockedMsg'); if (m && r.data.msg) m.textContent = r.data.msg;
  }));
}

/* ---------- first run: PIN, folders, a look at the library, a first deck ---------- */
let ss = 'pin', ssHealth = null;
const SETUP_LABELS = { pin: 'Host PIN', music: 'Your music', check: 'The library', deck: 'First deck', sound: 'Sound', done: 'Start' };
function showSetup() {
  $('login').hidden = true; $('app').hidden = true; $('setup').hidden = false;
  const i = setupInfo || {};
  ss = !i.pin_set ? 'pin' : !(i.music_ok && i.db_ok) ? 'music' : !i.decks ? 'check' : 'sound';
  renderSetup();
}
function setupShell(body) {
  const order = Object.keys(SETUP_LABELS);
  $('setup').innerHTML = `<h1>Welcome to Spin-O-Matic</h1>
    <ol class="steps">${order.map((k) => `<li class="${k === ss ? 'on' : order.indexOf(k) < order.indexOf(ss) ? 'done' : ''}">${SETUP_LABELS[k]}</li>`).join('')}</ol>${body}`;
}
async function renderSetup() {
  const i = setupInfo || {};
  if (ss === 'pin') {
    setupShell(`<h2>Choose a host PIN</h2><p>The PIN keeps guests out of this page. Anyone on your network can reach it until you set one, so do this first.</p>
      <form id="sf"><input id="spin" type="password" autocomplete="off" placeholder="PIN (6 or more is safest, at least 4)" style="min-width:260px"> <button class="btn go" type="submit">Set the PIN</button></form><p class="msg" id="sm"></p>`);
    $('sf').addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await fetch('api/setup/pin', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pin: $('spin').value }) }).then((x) => x.json()).catch(() => ({ ok: false, msg: 'The jukebox is not answering.' }));
      if (!r.token) { $('sm').textContent = r.msg || 'That did not work.'; return; }
      token = r.token; try { sessionStorage.setItem('hostToken', token); } catch (err) { /* ignore */ }
      setupInfo = await getSetup(); showSetup();
    });
  } else if (ss === 'music') {
    setupShell(`<h2>Where is your music?</h2>
      <p>Spin-O-Matic plays your files and reads their details from <b>Navidrome</b>, the free music server, which has to be set up and have scanned your music first.</p>
      ${i.mpv ? '' : '<div class="note">The music player <b>mpv</b> is not installed on this computer. Install it before the last step.</div>'}
      ${i.ffmpeg ? '' : '<div class="note">ffmpeg is not installed, so the loudness of songs cannot be measured. Songs will still play.</div>'}
      <div id="sfound" class="note" role="status">Looking for Navidrome on this computer…</div>
      <div class="row"><label>Music folder</label><input type="text" id="smusic" placeholder="/home/you/Music" style="flex:1;min-width:260px"><button class="btn" type="button" data-browse="smusic">Browse</button></div>
      <div class="row"><label>Navidrome database</label><input type="text" id="sdb" placeholder="/path/to/navidrome/data/navidrome.db" style="flex:1;min-width:260px"><button class="btn" type="button" data-browse="sdb" data-db="1">Browse</button></div>
      <details><summary>Or sign in to the music server instead of giving the database</summary>
        <div class="row"><label>Server address</label><input type="url" id="ssrv" placeholder="http://localhost:4533" style="flex:1;min-width:300px"></div>
        <div class="row"><label>Account</label><input type="text" id="ssrvu" autocomplete="off" style="flex:1;min-width:300px"></div>
        <div class="row"><label>Password</label><input type="password" id="ssrvp" autocomplete="off" style="flex:1;min-width:300px"></div>
        <small style="color:var(--dim)">Leave the database box empty. The music folder is still needed. In Navidrome, "Report Real Path" must be on for the spin-o-matic player (Settings, Players).</small></details>
      <div class="row"><label>ListenBrainz token</label><input type="password" id="stok" autocomplete="off" placeholder="optional: adds what the world listens to" style="flex:1;min-width:300px"></div>
      <small style="color:var(--dim)">Both paths are on the computer that runs the jukebox. ${i.token_set ? '' : TOKEN_LINK} It stays on this computer, in <code>.env</code>.</small>
      <p><button class="btn go" id="ssave">Check and save</button></p><p class="msg" id="sm" role="status"></p>`);
    $('ssave').addEventListener('click', async () => {
      $('sm').textContent = 'Checking…';
      if ($('ssrv').value.trim() && ($('ssrvu').value.trim() || $('ssrvp').value || !$('sdb').value.trim())) {      // an address alone is not a sign-in
        const got = (await host('server', { url: $('ssrv').value, user: $('ssrvu').value, password: $('ssrvp').value, music_path: $('smusic').value })).data;
        if (!got.ok) { $('sm').textContent = got.msg || 'The server did not accept that.'; return; }
      }
      const { status, data } = await host('setup', { music_path: $('smusic').value, navidrome_db: $('sdb').value, listenbrainz_token: $('stok').value });
      if (status !== 200 || !data.ok) { $('sm').textContent = (data.problems || [data.msg || 'That did not work.']).join(' '); return; }
      setupInfo = await getSetup(); ss = 'check'; renderSetup();
    });
    findLibraries();
  } else if (ss === 'check') {
    setupShell('<h2>A look at your library</h2><p>Reading it… a few seconds.</p>');
    const { status, data } = await host('health');
    if (status !== 200 || !data.ok) { setupShell(`<p class="note">${esc((data.problems || [data.msg || 'Could not read the library.']).join(' '))}</p><p><button class="btn" id="sback">Back</button></p>`); $('sback').onclick = () => { ss = 'music'; renderSetup(); }; return; }
    ssHealth = data; setupShell(`<h2>A look at your library</h2>${healthHtml(data, true)}<p><button class="btn go" id="scont">${i.decks ? 'Continue' : 'Build a first deck'}</button></p>`);
    wireAccount($('setup'));
    $('scont').onclick = () => { ss = i.decks ? 'sound' : 'deck'; renderSetup(); };
  } else if (ss === 'deck') {
    setupShell(`<h2>Your first deck</h2><p>This builds one deck so there is something to see${i.token_set ? ', ranked by what people listen to' : ''}. You can build more, or your own, afterwards.</p>
      ${i.token_set ? '' : '<div class="note">There is no ListenBrainz token, so this deck ranks songs by what the library knows: your stars, ratings and plays, and how much of each artist you own. Add a token later, on the Settings tab, and rebuild to bring in what the world listens to. ${TOKEN_LINK}</div>'}
      <p><button class="btn go" id="sbuild">Build it</button></p><p class="msg" id="sm" role="status"></p><div id="sprog"></div>`);
    $('sbuild').onclick = async () => {
      $('sbuild').disabled = true;
      const { status, data } = await host('first-deck', {});
      if (status !== 200) { $('sm').textContent = data.msg || 'Could not start the build.'; $('sbuild').disabled = false; return; }
      setupPoll();
    };
  } else if (ss === 'sound') {
    const pick = (value, title, text, on, off) => `<div class="opt${on ? ' on' : ''}${off ? ' off' : ''}"><label><input type="radio" name="sout" value="${value}" ${on ? 'checked' : ''} ${off ? 'disabled' : ''}><span><b>${title}</b><small>${text}</small></span></label></div>`;
    setupShell(`<h2>Where should the music play?</h2>
      ${pick('server', 'The computer running the jukebox', i.mpv ? 'Through its speakers or stereo. Screens only send the picks.' : 'Not possible yet: the music player mpv is not installed on it.', i.mpv, !i.mpv)}
      ${pick('device', 'This device', 'The tablet or computer used as the jukebox screen plays the sound. It asks for one tap to start.', !i.mpv)}
      <p><small style="color:var(--dim)">You can change this later: on the jukebox, tap 1 1 1.</small></p>
      <p><button class="btn go" id="ssound">Continue</button></p><p class="msg" id="sm" role="status"></p>`);
    $('setup').querySelectorAll('input[name="sout"]').forEach((r) => r.addEventListener('change', () => $('setup').querySelectorAll('.opt').forEach((o) => o.classList.toggle('on', o.querySelector('input').checked))));
    $('ssound').onclick = async () => {
      const { status, data } = await host('output', { output: $('setup').querySelector('input[name="sout"]:checked').value });
      if (status !== 200) { $('sm').textContent = data.msg || 'That did not work.'; return; }
      ss = 'done'; renderSetup();
    };
  } else {
    setupShell(`<h2>All set</h2><p>The jukebox is ready to start. This restarts it with your music and the deck.</p>${addressNote(i)}<p><button class="btn go" id="sgo">Start the jukebox</button></p><p class="msg" id="sm" role="status"></p>`);
    $('sgo').onclick = async () => {
      const { status, data } = await host('finish', {});
      if (status !== 200) { $('sm').textContent = data.msg || 'Could not start.'; return; }
      $('sm').textContent = 'Starting…';
      const wait = async () => { const st = await fetch('api/state').then((r) => r.json()).catch(() => null); if (st && !st.setup) location.href = './'; else setTimeout(wait, 1500); };
      setTimeout(wait, 2500);
    };
  }
}
const TOKEN_LINK = '<a href="https://listenbrainz.org/settings/" target="_blank" rel="noopener">Get your free token at listenbrainz.org</a> (sign up or sign in, then copy the <b>user token</b>).';

/* Where a tablet or another computer finds the jukebox. The address in the bar will do, unless it means "this computer". */
function screenAddress(info) {
  const h = location.hostname;
  if (!(h === 'localhost' || h === '[::1]' || h.startsWith('127.'))) return location.origin;
  return info && info.address ? `http://${info.address}:${location.port || 80}` : '';
}
const addressNote = (info) => { const a = screenAddress(info); return `<div class="note">To use the jukebox on a tablet or web browser on your network, go to <b>${a ? esc(a) : `the address of the computer running it, ending :${esc(location.port || '80')}`}</b></div>`; };

/* Setup looks for Navidrome itself; typing and Browse are there for when it cannot find it. */
async function findLibraries() {
  const { data } = await host('find'), box = $('sfound'); if (!box) return;
  const found = (data && data.found) || [];
  if (data && data.server && !$('ssrv').value) $('ssrv').value = data.server;
  if (!found.length) { box.textContent = 'Navidrome was not found automatically. Use Browse, or type where things are on the computer that runs the jukebox.'; return; }
  const use = (f) => { $('smusic').value = f.music; $('sdb').value = f.db; };
  const line = (f) => `<b>a Navidrome library with ${fmt(f.songs)} songs.</b><br><small>Database: ${esc(f.db)}<br>Music: ${f.music ? esc(f.music) : 'not found: choose it with Browse'}</small>`;
  box.innerHTML = found.length === 1 ? `Found ${line(found[0])}<br>It is filled in below.`
    : 'Found more than one. Choose yours:' + found.map((f, n) => `<p>${line(f).replace('<b>a ', '<b>A ')}<br><button class="btn small" type="button" data-n="${n}">Use this one</button></p>`).join('');
  if (found.length === 1 && !$('smusic').value && !$('sdb').value) use(found[0]);
  box.querySelectorAll('button[data-n]').forEach((b) => b.addEventListener('click', () => use(found[+b.dataset.n])));
}
/* Browse: walk the folders of the computer that runs the jukebox (not of the device in your hand). */
document.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-browse]'); if (!b) return;
  const row = b.closest('.row'), open = row.nextElementSibling;
  if (open && open.classList.contains('browser')) { open.remove(); return; }
  const box = document.createElement('div'); box.className = 'browser'; row.after(box);
  const input = $(b.dataset.browse), wantDb = !!b.dataset.db;
  const show = async (path) => {
    const { status, data } = await host('browse?path=' + encodeURIComponent(path));
    if (status !== 200) { box.textContent = data.msg || 'Could not read the folders.'; return; }
    box.innerHTML = `<p><small>On the computer that runs the jukebox:</small><br><b>${esc(data.path)}</b></p>
      ${wantDb ? (data.db ? '<p><button class="btn small go" type="button" data-pick>Use the navidrome.db in this folder</button></p>' : '<p><small>Open folders until you reach the one holding navidrome.db.</small></p>')
        : '<p><button class="btn small go" type="button" data-pick>Use this folder</button></p>'}
      <ul>${data.parent ? '<li><button type="button" data-go="..">&#8617; Up one folder</button></li>' : ''}${data.folders.map((f, n) => `<li><button type="button" data-go="${n}">${esc(f)} &rsaquo;</button></li>`).join('')}</ul>`;
    box.querySelectorAll('button[data-go]').forEach((x) => x.addEventListener('click', () => show(x.dataset.go === '..' ? data.parent : data.path.replace(/\/$/, '') + '/' + data.folders[+x.dataset.go])));
    const pickBtn = box.querySelector('button[data-pick]');
    if (pickBtn) pickBtn.addEventListener('click', () => { input.value = wantDb ? data.db : data.path; box.remove(); });
  };
  show(input.value);
});

async function setupPoll() {
  const { status, data } = await host('status'); if (status !== 200) return;
  const running = data.state === 'running';
  $('sprog').innerHTML = `${running ? `<div class="bar"><i></i></div><p>${esc(data.expect || '')}</p>` : ''}<pre class="log">${esc((data.lines || []).join('\n'))}</pre>
    ${data.state === 'failed' ? '<div class="note">That did not work. The lines above say why.</div><p><button class="btn" id="sretry">Try again</button></p>' : ''}`;
  const log = $('sprog').querySelector('pre'); if (log) log.scrollTop = log.scrollHeight;
  if (data.state === 'done') { setupInfo = await getSetup(); ss = 'sound'; return renderSetup(); }
  if (data.state === 'failed') { $('sretry').onclick = () => { ss = 'deck'; renderSetup(); }; return; }
  setTimeout(setupPoll, 2000);
}

start();

/* ---------- the volume being evened out, in the background ---------- */
async function levelingWatch() {
  const data = await fetch('api/leveling').then((r) => r.json()).catch(() => null), l = data && data.leveling;
  const n = document.getElementById('leveling');
  n.hidden = !l;
  if (l) n.textContent = `Evening out the volume in the background: ${l.done} of ${l.total} songs. You can use the jukebox now; until this finishes, some songs may play louder or softer than others.`;
  setTimeout(levelingWatch, l ? 4000 : 10000);
}
levelingWatch();
