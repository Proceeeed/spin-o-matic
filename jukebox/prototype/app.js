/* Jukebox layout prototype. Data comes from deck.json; queue and playback are stubs. */
const PER_COL = 5;
const MAX_WAIT = 100, COOLDOWN_MS = 1500, DEMO_SONG_MS = 12000;   // match service/jukebox_service.py

function familyOf(genre) {
  const g = (genre || '').toLowerCase();
  if (/punk|wave|goth|hardcore/.test(g)) return 'punk';
  if (/metal|stoner|rock|industrial|grunge/.test(g)) return 'rock';
  if (/indie|alternative|psychedelic|progressive/.test(g)) return 'indie';
  if (/hip|rap/.test(g)) return 'hiphop';
  if (/electronic|dance|ambient|dubstep/.test(g)) return 'electronic';
  if (/soul|r&b|jazz|blues|reggae|world|funk/.test(g)) return 'soul';
  if (/country|folk|bluegrass|americana/.test(g)) return 'roots';
  return 'other';
}

const $ = (id) => document.getElementById(id);

/* The stage: the page is drawn at a fixed size (768 px high; 1024 to 1365 wide, following the screen's shape between 4:3 and 16:9)
   and scaled to fit, with dark bars where the screen is a different shape. A portrait or near-square screen gets a notice instead. */
const STAGE_H = 768;
// Side lights (the 111 window has the button): auto = wherever the screen is wider than 16:9 (always there on wide screens), on = on any screen (the picture shrinks to make room).
let lampMode = 'auto';
try { lampMode = localStorage.getItem('jukeboxLights') === 'on' ? 'on' : 'auto'; } catch (e) { /* not remembered */ }
if (location.search.includes('preview')) lampMode = 'auto';             // the builder's preview frame never shrinks
const LAMP_EDGE = 8, LAMP_GAP = 8, LAMP_TUBE = 34, LAMP_FROST = 38, LAMP_W = 2 * LAMP_EDGE + LAMP_GAP + LAMP_TUBE + LAMP_FROST;   // the lights are a slim set hugging the stage; the frosted part is narrow
function fitStage() {
  const vw = innerWidth, vh = innerHeight, shape = Math.min(16 / 9, Math.max(4 / 3, vw / vh));
  const forced = lampMode === 'on' || location.search.includes('lamps');   // on: show the side lights even where the screen has no bars (the picture shrinks)
  const w = Math.round(STAGE_H * shape), fit = Math.min(vw / w, vh / STAGE_H), app = $('app');
  // forced: where the screen has no side bars of its own, shrink the picture just enough to leave room for slim lights (letterboxing grows top and bottom too); a wide screen is left as it is
  const s = forced && (vw - w * fit) / 2 < LAMP_W ? Math.min(fit, (vw - 2 * LAMP_W) / w) : fit;
  app.style.setProperty('--stage-w', w + 'px'); app.style.setProperty('--stage-h', STAGE_H + 'px');
  app.style.transform = `translate(${Math.round((vw - w * s) / 2)}px, ${Math.round((vh - STAGE_H * s) / 2)}px) scale(${s})`;
  document.body.classList.toggle('too-narrow', vw < vh * 1.2 || vw < 640);
  const tkEl = document.querySelector('.ticker'), top = Math.max(0, Math.round(tkEl ? tkEl.getBoundingClientRect().top : (vh - STAGE_H * s) / 2));
  sideLights(Math.floor((vw - w * s) / 2), top, Math.round((vh - STAGE_H * s) / 2 + STAGE_H * s), s);   // the lights are letterboxed like the stage: from the ticker's top to the stage's bottom
}
addEventListener('load', fitStage);                                      // the ticker's final height is known once fonts are in

/* Easter egg: on a screen wider than 16:9 the dark bars at the sides hold Wurlitzer-style lights. Beside the stage is an amber glass tube
   with single-file bubbles rising from the bottom to the chrome cap at the top; outside it is a frosted white glass lamp lit by a rainbow that
   travels upward while a song plays. The bubbles rise faster than the rainbow and take on its colour as they pass through it. */
const CAP_LIP = 7;                      // the side caps hang this many stage pixels below the ticker, so they read as separate coved pieces
const lamps = { on: false, H: 0, tg: 0, lit: 0, last: 0, raf: 0, bubbles: [], glows: [] };
function sideLights(bar, top, bottom, scale) {
  const tk = (document.querySelector('.ticker') || { offsetHeight: 56 }).offsetHeight, capH = Math.round((tk + CAP_LIP) * scale);
  const on = bar >= 70, vh = bottom - top, H = Math.max(0, vh - capH), tw = LAMP_TUBE, edge = LAMP_EDGE, gap = LAMP_GAP, lw = Math.min(bar, LAMP_W), fw = lw - 2 * edge - tw - gap;
  const key = on ? `${bar}x${lw}x${top}x${vh}x${capH}` : '';
  lamps.on = on;
  for (const id of ['lampL', 'lampR']) $(id).classList.toggle('on', on);
  if (!on) { cancelAnimationFrame(lamps.raf); lamps.raf = 0; return; }
  if (lamps.key !== key) {
    lamps.key = key; lamps.H = H; lamps.bubbles = []; lamps.glows = [];
    for (const id of ['lampL', 'lampR']) {
      const lamp = $(id), left = id === 'lampL', hasFrost = fw >= 28;
      lamp.style.top = top + 'px'; lamp.style.bottom = 'auto'; lamp.style.height = vh + 'px'; lamp.style.width = lw + 'px'; lamp.style[left ? 'left' : 'right'] = (bar - lw) + 'px'; lamp.style[left ? 'right' : 'left'] = 'auto';
      const tubeX = hasFrost ? (left ? edge + fw + gap : edge) : Math.round((lw - tw) / 2), frostX = left ? edge : edge + tw + gap;
      lamp.style.setProperty('--tx', tubeX + 'px'); lamp.style.setProperty('--tw', tw + 'px'); lamp.style.setProperty('--fx', frostX + 'px'); lamp.style.setProperty('--fw', fw + 'px');
      lamp.classList.toggle('no-frost', !hasFrost); lamp.style.setProperty('--cap', capH + 'px'); lamp.style.setProperty('--u', scale + 'px');
      lamp.innerHTML = '<div class="cap"></div><div class="frost"><i class="glow"></i></div><div class="tube"></div>';
      const glow = lamp.querySelector('.glow'), tube = lamp.querySelector('.tube');
      glow.style.backgroundSize = `100% ${H}px`; lamps.glows.push(glow);
      const n = Math.max(3, Math.round(H / 95));
      for (let i = 0; i < n; i++) {
        const el = document.createElement('i'); el.className = 'bub'; tube.appendChild(el);
        lamps.bubbles.push({ el, u: i / n + Math.random() * 0.05, size: 10 + Math.random() * 8, k: 0.85 + Math.random() * 0.3, sway: Math.random() * 6.28 });
      }
    }
  }
  if (!lamps.raf) { lamps.last = performance.now(); lamps.raf = requestAnimationFrame(lampFrame); }
}
function lampFrame(now) {
  const dt = Math.min(0.05, (now - lamps.last) / 1000); lamps.last = now;
  const target = document.body.classList.contains('lit') ? 1 : 0, still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  lamps.lit += (target - lamps.lit) * Math.min(1, dt * 2.5);
  if (!still) lamps.tg = (lamps.tg + dt * 0.045 * lamps.lit) % 1;            // the rainbow travels up, slowly, and only while a song plays
  const H = lamps.H, speed = still ? 0 : 0.16 + 0.12 * lamps.lit;           // the bubbles rise a good deal faster than that
  for (const g of lamps.glows) g.style.backgroundPosition = `0 ${-lamps.tg * H}px`;
  for (const b of lamps.bubbles) {
    b.u += dt * speed * b.k;
    if (b.u > 1) { b.u -= 1; b.size = 10 + Math.random() * 8; b.k = 0.85 + Math.random() * 0.3; }
    const y = -b.size + b.u * (H + b.size), g = 1 - Math.min(1, Math.max(0, y / H)), hue = ((g + lamps.tg) % 1) * 360;
    b.el.style.width = b.el.style.height = b.size + 'px'; b.el.style.marginLeft = -b.size / 2 + 'px';
    b.el.style.transform = `translate(${Math.sin(b.sway + y / 60) * 2}px, ${-y}px)`;
    b.el.style.setProperty('--c', `hsl(${hue.toFixed(0)} ${(18 + 77 * lamps.lit).toFixed(0)}% ${(76 - 14 * lamps.lit).toFixed(0)}%)`);
  }
  lamps.raf = still ? 0 : requestAnimationFrame(lampFrame);
}
fitStage(); addEventListener('resize', fitStage); addEventListener('orientationchange', fitStage);
const book = $('book'), dots = $('dots');
const prevBtns = [...document.querySelectorAll('.nav.prev')], nextBtns = [...document.querySelectorAll('.nav.next')];

let LETTERS = [], deck = [], pages = [], pageIndex = 0, turning = false;
let queue = [], nowPlaying = null, lastPickAt = 0, pendingLetter = null, pendingTimer = null;
let party = false, paused = false, songEndsAt = 0, songLeft = 0, songTimer, pauseTimer;   // player state (stub)
let codeBuf = '', lastCodeAt = 0, pickTimer;                                                           // hidden host codes: 999 skips, 111 opens the deck window, 86 removes a song
let deckId = '', deckName = '', deckIndex = [];
const recent = [];                                                                          // codes played lately, kept out of the random pick
const PAUSE_STOP_MS = 5 * 60 * 1000;
const REPEAT_GAP = 15;                      // a song can be picked again once this many songs have played since
const tickerEl = document.querySelector('.ticker'), nowLabel = document.querySelector('.now-label');

const colsPerPage = () => 2;                    // a page is two columns; landscape screens only, so always a spread of two pages
const step = () => 2;                           // pages visible at once

/* ---------- pages ---------- */
// A page = two columns of 5 strips. The screen always shows two pages (a spread); phones and portrait screens are not supported.
function buildPages() {
  const columns = LETTERS.map((letter, ci) => ({ letter, records: deck.slice(ci * PER_COL, ci * PER_COL + PER_COL) }));
  pages = [];
  for (let i = 0; i < columns.length; i += colsPerPage()) pages.push(columns.slice(i, i + colsPerPage()));
}
const pageOfLetter = (L) => pages.findIndex((p) => p.some((c) => c.letter === L));
const viewStart = (p) => p - (p % step());

/* ---------- strip look ----------
   Selection codes are printed on the leaf (the red rail), not on the strip. The strip is paper that slides in:
   title A, an artist banner with HIT / OLDY / advisory labels at its ends, title B.
   Colour: ?color=genre (default) | era | random.   Shape/typeface: ?style=random (default) | year.
   Release year is not in deck.json yet, so a stand-in year is derived from the record's position. */
const PALETTE = {                        // [paper, accent]
  rock: ['#ffb7a3', '#e8512f'], punk: ['#e1a6e3', '#8b1a8f'], indie: ['#c4d7f1', '#3f72d6'],
  hiphop: ['#ffc7a0', '#f07a28'], electronic: ['#ffd0ee', '#cf1f98'], soul: ['#c8e7c4', '#2f8a46'],
  roots: ['#eddfae', '#9a7418'], other: ['#d9d9e6', '#5d5d80']
};
const ERA_PALETTE = [PALETTE.roots, PALETTE.soul, PALETTE.hiphop, PALETTE.rock, PALETTE.punk, PALETTE.indie, PALETTE.electronic];
const FONTS = ['serif', 'sans', 'mono'];
const XMAS_PALETTE = ['#c30d23', '#06451f'];     // any strip with a Christmas song: red paper, dark green highlights, white titles
const hash = (n) => (Math.imul(n + 7, 2654435761) >>> 0);
const flags = new URLSearchParams(location.search);
const ADV = /fuck|shit|cocksuck|bitch/i;     // stand-in until the host can mark explicit titles
function styleOf(rec, gi) {
  const year = rec.year || 1958 + (hash(gi) % 56);         // stand-in
  const h = hash(gi * 3 + 1), decade = Math.min(6, Math.max(0, Math.floor((year - 1950) / 10)));
  let pal = PALETTE[familyOf(rec.genre)];
  if (flags.get('color') === 'era') pal = ERA_PALETTE[decade];
  else if (flags.get('color') === 'random') pal = Object.values(PALETTE)[h % 8];
  if (rec.xmas) pal = XMAS_PALETTE;                        // shape and typeface still vary
  let sty = STYLES[STYLE_NAMES[h % STYLE_NAMES.length]], font = FONTS[(h >> 3) % 3];
  if (flags.get('style') === 'year') { sty = STYLES[STYLE_NAMES[decade % STYLE_NAMES.length]]; font = FONTS[Math.floor(decade / 2) % 3]; }
  if (flags.get('strip') && STYLES[flags.get('strip')]) sty = STYLES[flags.get('strip')];   // ?strip=hex forces one style
  return { pal, sty, font, oldy: year < 1990, year };
}

/* ---------- strip artwork from strip-styles/*.svg (drawn in Illustrator) ----------
   Layers used: decor, banner (drawn), name-area, cap-left, cap-right, title-a-area, title-b-area (invisible position rectangles).
   Placeholder colours: aqua stroke = genre accent. Magenta paper is drawn in CSS so the strip can fill any slot height. */
const STYLE_NAMES = ['arrows', 'bars', 'hex', 'stars'];
const STYLES = {};
const LABEL_ON_ACCENT = { arrows: true, bars: true, hex: false, stars: false };   // white label text where the cap is a solid accent bar
async function loadStyles() {
  /* Titles are sized by measuring them, so the strip fonts have to be in before the first page. */
  if (document.fonts) await Promise.all(['Spin Sans', 'Spin Serif', 'Spin Mono'].flatMap((f) => [400, 700].map((w) => document.fonts.load(`${w} 16px "${f}"`).catch(() => null))));
  await Promise.all(STYLE_NAMES.map(async (name) => {
    const svg = new DOMParser().parseFromString(await (await fetch(`design/strip-styles/${name}.svg`)).text(), 'image/svg+xml').documentElement;
    const [, , vw, vh] = svg.getAttribute('viewBox').split(/\s+/).map(Number);
    const area = (id) => {
      const r = svg.querySelector('#' + id + ' rect'); if (!r) return null;
      const g = (k) => parseFloat(r.getAttribute(k) || 0);
      return { x: g('x') / vw * 100, y: g('y') / vh * 100, w: g('width') / vw * 100, h: g('height') / vh * 100 };
    };
    const art = ['decor', 'banner'].map((id) => svg.querySelector('#' + id)).filter(Boolean)
      .map((g) => g.outerHTML.replace(/ stroke="aqua"/g, ' class="s-acc"')).join('');
    STYLES[name] = { name, vw, vh, art: `<svg viewBox="0 0 ${vw} ${vh}" aria-hidden="true">${art}</svg>`,
      nameA: area('name-area'), capL: area('cap-left'), capR: area('cap-right'), ta: area('title-a-area'), tb: area('title-b-area'),
      onAccent: !!LABEL_ON_ACCENT[name] };
  }));
}
const box = (a) => (a ? `left:${a.x}%;top:${a.y}%;width:${a.w}%;height:${a.h}%` : 'display:none');

function stripEl(rec, letter, slot, isRight) {
  const gi = LETTERS.indexOf(letter) * PER_COL + slot, st = styleOf(rec, gi), y = st.sty;
  const codeA = letter + (slot * 2 + 1), codeB = letter + (slot * 2 + 2);
  const adv = ADV.test(rec.titleA + ' ' + rec.titleB);
  const artist = rec.artistB ? `${esc(rec.artistA)} / ${esc(rec.artistB)}` : esc(rec.artistA);
  const rightLab = adv ? 'PA' : st.oldy ? 'OLDY' : '';
  const side = (cls, code, title, a) => `<button class="side ${cls}" data-code="${code}" aria-label="${code}: ${esc(title)}" style="left:${a.x}%;width:${a.w}%"><span class="title">${esc(title)}</span></button>`;
  const el = document.createElement('div');
  el.className = 'slot' + (isRight ? ' right' : '');
  el.innerHTML = `
    <div class="rail"><span data-code="${codeA}">${codeA}</span><i></i><span data-code="${codeB}">${codeB}</span></div>
    <div class="holder">
      <div class="strip font-${st.font}${y.onAccent ? ' lab-on-accent' : ''}${rec.xmas ? ' xmas' : ''}" style="--paper:${st.pal[0]};--accent:${st.pal[1]}">
        <div class="art">${y.art}
          <span class="name" style="${box(y.nameA)}"><span>${artist}</span></span>
          <i class="lab l" style="${box(y.capL)}">${rec.hit ? 'HIT' : ''}</i>
          <i class="lab r${adv ? ' adv' : ''}" style="${box(y.capR)}">${rightLab}</i>
        </div>
        ${side('a', codeA, rec.titleA, y.ta)}${side('b', codeB, rec.titleB, y.tb)}
      </div>
    </div>`;
  return el;
}
/* Fit to the available space: every title and artist name gets the largest font that fits its area.
   Titles may wrap (as many lines as fit); a name stays on one line.
   Results are cached by text and box size, so turning pages back and forth costs no measuring. */
const fitCache = new Map();
function fitSize(el, maxPx, minPx, fits) {
  el.classList.remove('clip');
  el.style.fontSize = maxPx + 'px';
  if (fits()) return { size: maxPx, clip: false };
  let lo = minPx, hi = maxPx;
  for (let i = 0; i < 8; i++) { const mid = (lo + hi) / 2; el.style.fontSize = mid + 'px'; if (fits()) lo = mid; else hi = mid; }
  el.style.fontSize = lo + 'px';
  const clip = !fits();                          // still too long at the minimum: cut at two lines with an ellipsis
  el.classList.toggle('clip', clip);
  return { size: lo, clip };
}
function fitAll(root) {
  // Read every box first (one layout), then write, so measuring never thrashes layout.
  const jobs = [];
  root.querySelectorAll('.side').forEach((side) => {
    const t = side.firstElementChild, h = side.clientHeight, w = side.clientWidth;
    if (!h || !w) return;
    const cap = Math.min(h * 0.8, side.parentElement.clientWidth * 0.07);
    jobs.push({ el: t, key: `t|${side.parentElement.className}|${t.textContent}|${w}|${h}|${cap}`, max: cap, min: 9,
      fits: () => t.offsetHeight <= h + 0.5 && t.scrollWidth <= t.clientWidth + 0.5 });
  });
  root.querySelectorAll('.name').forEach((box) => {
    const sp = box.firstElementChild, h = box.clientHeight, w = box.clientWidth;
    if (!h || !w) return;
    jobs.push({ el: sp, key: `n|${box.parentElement.parentElement.className}|${sp.textContent}|${w}|${h}`, max: h * 0.74, min: 7,
      fits: () => sp.scrollWidth <= w - 6 });
  });
  for (const j of jobs) {
    const r = fitCache.get(j.key);
    if (r) { j.el.style.fontSize = r.size + 'px'; j.el.classList.toggle('clip', r.clip); }
    else fitCache.set(j.key, fitSize(j.el, j.max, j.min, j.fits));
  }
}
function esc(s) { return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

function emptyCol(isRight) {
  const c = document.createElement('div');
  c.className = 'col';
  for (let i = 0; i < PER_COL; i++) {
    const el = document.createElement('div');
    el.className = 'slot empty' + (isRight ? ' right' : '');
    el.innerHTML = '<div class="rail"><span></span><i></i><span></span></div><div class="holder"><div class="strip-empty"></div></div>';
    c.appendChild(el);
  }
  return c;
}
function pageEl(page) {
  const el = document.createElement('div');
  el.className = 'page';
  el.style.setProperty('--cols', colsPerPage());
  const cols = page || [];
  cols.forEach((col, ci) => {
    const c = document.createElement('div');
    c.className = 'col';
    col.records.forEach((rec, slot) => c.appendChild(stripEl(rec, col.letter, slot, ci === 1)));
    el.appendChild(c);
  });
  for (let ci = cols.length; ci < colsPerPage(); ci++) el.appendChild(emptyCol(ci === 1));   // unused slots on the last leaf
  const shade = document.createElement('i'); shade.className = 'shade'; el.appendChild(shade);
  return el;
}
const half = (side, page) => { const h = document.createElement('div'); h.className = 'half ' + side; h.appendChild(pageEl(page)); return h; };

function showPage(i) {
  book.innerHTML = '';
  pageIndex = viewStart(i);
  book.appendChild(half('left', pages[pageIndex]));
  book.appendChild(half('right', pages[pageIndex + 1]));
  syncNav(); syncQueuedMarks();
  requestAnimationFrame(() => fitAll(book));
}

const TURN_MS = 760, EASE = 'cubic-bezier(.55,0,.25,1)';
// Turn to the view starting at page `target`. One sheet (front face + back face) swings about the spine.
function goTo(target) {
  target = viewStart(target);
  if (turning || target === pageIndex || target < 0 || target >= pages.length) return;
  turning = true;
  const dir = target > pageIndex ? 1 : -1, from = pageIndex;
  const leftHalf = () => book.querySelector('.half.left'), rightHalf = () => book.querySelector('.half.right');
  const swap = (h, page) => { h.replaceChildren(pageEl(page)); };
  const sheet = document.createElement('div');
  sheet.className = 'sheet';
  const face = (cls, page) => { const f = document.createElement('div'); f.className = 'face ' + cls; f.appendChild(pageEl(page)); return f; };
  let frames, finish;

  if (dir > 0) {                   // right page lifts and lands on the left; new pages appear beneath
    sheet.append(face('front', pages[from + 1]), face('back', pages[target]));
    swap(rightHalf(), pages[target + 1]);
    frames = [{ transform: 'rotateY(0deg)' }, { transform: 'rotateY(-180deg)' }];
    finish = () => swap(leftHalf(), pages[target]);
  } else {                         // left page lifts and lands on the right
    sheet.append(face('front', pages[target + 1]), face('back', pages[from]));
    swap(leftHalf(), pages[target]);
    frames = [{ transform: 'rotateY(-180deg)' }, { transform: 'rotateY(0deg)' }];
    finish = () => swap(rightHalf(), pages[target + 1]);
  }
  rightHalf().appendChild(sheet);
  pageIndex = target; syncNav();
  requestAnimationFrame(() => fitAll(book));

  // Shade: front face darkens as it lifts; back face lightens as it lands (reverse when turning back).
  const sf = sheet.querySelector('.front .shade'), sb = sheet.querySelector('.back .shade');
  const opts = { duration: TURN_MS, easing: EASE, fill: 'forwards' };
  const fwd = (el, from0, to) => el && el.animate([{ opacity: from0 }, { opacity: to }], opts);
  if (dir > 0) { fwd(sf, 0, .75); fwd(sb, .75, 0); }
  else { fwd(sf, .75, 0); fwd(sb, 0, .75); }
  sheet.animate(frames, opts).finished.then(() => {
    finish(); sheet.remove(); turning = false; syncQueuedMarks(); fitAll(book);
  });
}

function syncNav() {
  prevBtns.forEach((b) => (b.disabled = pageIndex <= 0));
  nextBtns.forEach((b) => (b.disabled = pageIndex + step() >= pages.length));
  const views = Math.ceil(pages.length / step()), cur = Math.floor(pageIndex / step());
  dots.innerHTML = Array.from({ length: views }, (_, i) => `<span class="dot${i === cur ? ' on' : ''}"></span>`).join('');
  syncKeys();
}
/* The letter keys show A-Z on the first 24 columns and AA-ZZ on the second 24, following the page being viewed. */
let doubled = false;
function syncKeys() {
  const cur = pages[pageIndex] && pages[pageIndex][0].letter;
  const dbl = !!cur && cur.length > 1;
  if (dbl !== doubled) { doubled = dbl; pendingLetter = null; }
  document.querySelectorAll('#letters .key').forEach((k) => {
    const L = doubled ? k.dataset.base + k.dataset.base : k.dataset.base;
    k.dataset.letter = L; k.textContent = L;
    k.classList.toggle('on', L === pendingLetter);
  });
}

/* ---------- keypad ---------- */
function buildKeypad() {
  $('letters').innerHTML = [...new Set(LETTERS.map((L) => L[0]))].map((L) => `<button class="key" data-base="${L}" data-letter="${L}">${L}</button>`).join('');
  $('keypad').style.setProperty('--kn', new Set(LETTERS.map((L) => L[0])).size);          // the keypad centres itself around the keys it has
  $('numkeys').innerHTML = Array.from({ length: 10 }, (_, i) => `<button class="key" data-num="${i + 1}">${i + 1}</button>`).join('');
}
function setPending(L) {
  pendingLetter = L; clearTimeout(pendingTimer);
  if (L) pendingTimer = setTimeout(() => { pendingLetter = null; syncNav(); }, 8000);
  syncNav();
}
$('letters').addEventListener('click', (e) => {
  const k = e.target.closest('.key'); if (!k) return;
  codeBuf = ''; clearTimeout(pickTimer);
  setPending(k.dataset.letter);
  const p = pageOfLetter(k.dataset.letter); if (p >= 0) goTo(p);
});
$('numbers').addEventListener('click', (e) => {
  const k = e.target.closest('.key'); if (!k) return;
  clearTimeout(pickTimer);                                  // another key: still typing
  if (!pendingLetter) {
    // Hidden host codes: number keys only, no letter, each within 4 s of the last. 999 skips the song; 111 opens the deck window; 86, then a tap on a title, replaces that song.
    const now = Date.now();
    codeBuf = ((now - lastCodeAt < 4000 ? codeBuf : '') + k.dataset.num).slice(-3);
    lastCodeAt = now;
    if (codeBuf === '999') { codeBuf = ''; hostSkip(); return; }
    if (codeBuf === '111') { codeBuf = ''; openAdmin(); return; }
    if (codeBuf.endsWith('86')) { codeBuf = ''; set86(!eightySix); return; }
    pickTimer = setTimeout(() => toast('Pick a letter first'), 1500); return;      // wait: it may be the start of a host code
  }
  codeBuf = '';
  const code = pendingLetter + k.dataset.num;
  setPending(null);
  select(code);
});

/* ---------- selection and queue ----------
   Live mode: when the playback service answers (service/jukebox_service.py), it owns the queue, random play,
   pause and skip, and this page only sends taps and shows its state. Without the service (a plain static server) the page falls
   back to the stub below, with 12-second demo songs. */
let live = false, lastSig = '', deckStamp = '', seenStamp = '';   // stamp: which build of the deck this page loaded
const api = (path, body) => fetch('api/' + path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
  .then((r) => { if (!r.ok) throw new Error(path); return r.json(); });
function applyState(st) {
  if (!st) return;
  seenStamp = st.stamp || '';
  handleSound(st);
  showLeveling(st.leveling);
  const sig = JSON.stringify([st.deck, st.stamp, st.queue.map((q) => q.deck + q.code), st.now && st.now.deck + st.now.code, st.paused, st.party]);
  if (sig === lastSig) return;                          // nothing changed: leave the ticker (and its scroll) alone
  lastSig = sig;
  queue = st.queue; nowPlaying = st.now; paused = st.paused; party = st.party;
  const rebuilt = st.deck === deckId && !!st.stamp && !!deckStamp && st.stamp !== deckStamp;      // the same deck, rebuilt on the server
  if ((st.deck !== deckId || rebuilt) && deckIndex.some((d) => d.id === st.deck)) { loadDeck(st.deck, { announce: rebuilt ? false : !!deckId, keepPage: rebuilt }); return; }
  syncQueuedMarks(); updateTicker();
}
const pollState = () => api('state?pid=' + encodeURIComponent(PID)).then(applyState).catch(() => {});
/* ---------- sound on this screen ----------
   By default the computer running the jukebox plays the music. When the host picks "play on this screen", the service
   names one screen (by the id kept here) as the player. That screen asks for each song's file, plays it, levels it, and
   tells the service when it ends. Only one screen plays at a time. */
const PID = (() => { try { let v = localStorage.getItem('jukeboxScreen'); if (!v) { v = Math.random().toString(36).slice(2, 12) + Date.now().toString(36); localStorage.setItem('jukeboxScreen', v); } return v; } catch (e) { return 'screen' + Math.random().toString(36).slice(2, 12); } })();
const snd = { out: 'server', player: null, canServer: true, gen: -1, id: null, audio: null, ctx: null, gain: null, timer: 0, blocked: false, last: null };
/* Every window in one browser has the same PID, so among them one holds the sound: the last one opened, shown or tapped. */
const TAB = Math.random().toString(36).slice(2);
const myTurn = () => { try { return (localStorage.getItem('jukeboxSoundTab') || TAB) === TAB; } catch (e) { return true; } };
const takeTurn = () => { try { localStorage.setItem('jukeboxSoundTab', TAB); } catch (e) { /* storage off: nothing to share */ } };
const hush = () => { if (snd.audio) snd.audio.pause(); clearTimeout(snd.timer); snd.gen = -1; snd.id = null; };
takeTurn();
window.addEventListener('pointerdown', takeTurn, true);
document.addEventListener('visibilitychange', () => { if (!document.hidden) takeTurn(); });
window.addEventListener('storage', (e) => { if (e.key === 'jukeboxSoundTab' && !myTurn()) hush(); });      // another window took over
const chosen = () => snd.out === 'device' && snd.player === PID;          // this browser was picked to play
const iPlay = () => chosen() && myTurn();                                 // and this window is the one that does
/* Chrome and Firefox cannot play Apple Lossless: they ask the service for FLAC instead (it only converts the songs that need it). */
const FLAC = (() => { try { return new Audio().canPlayType('audio/mp4; codecs="alac"') ? '' : '?flac=1'; } catch (e) { return ''; } })();
function soundEngine() {
  if (snd.audio) return snd.audio;
  const a = new Audio(); a.preload = 'auto'; snd.audio = a;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) { snd.ctx = new AC(); snd.gain = snd.ctx.createGain(); snd.ctx.createMediaElementSource(a).connect(snd.gain); snd.gain.connect(snd.ctx.destination); }
  } catch (e) { snd.ctx = snd.gain = null; }
  a.addEventListener('ended', () => { if (iPlay() && snd.gen >= 0) api('device/ended', { gen: snd.gen }).then(applyState).catch(() => {}); });
  a.addEventListener('error', () => { if (iPlay() && snd.gen >= 0) api('device/error', { gen: snd.gen }).then(applyState).catch(() => {}); });
  return a;
}
function setLevel(db) {
  const g = Math.pow(10, (db || 0) / 20);
  if (snd.gain) { snd.audio.volume = 1; snd.gain.gain.value = g; } else snd.audio.volume = Math.min(1, g);
}
function unlockSound() {     // must run inside a tap: browsers only let a page make sound after one
  const a = soundEngine();
  if (snd.ctx && snd.ctx.state === 'suspended') snd.ctx.resume().catch(() => {});
  return a;
}
function startSong(p) {
  const a = soundEngine(); clearTimeout(snd.timer);
  snd.gen = p.gen; snd.id = p.id;
  a.pause(); a.src = 'api/audio/' + p.id + FLAC; setLevel(p.gainDb);
  const go = () => {
    const seek = () => { try { if (p.startAt > 0.5) a.currentTime = p.startAt; } catch (e) { /* not seekable yet */ } };
    a.addEventListener('loadedmetadata', seek, { once: true });
    if (a.readyState >= 1) seek();
    if (!paused) tryPlay();
  };
  if (p.leadMs > 0 && p.startAt <= 0.5) snd.timer = setTimeout(go, p.leadMs); else go();
}
function tryPlay() {
  const a = snd.audio; if (!a) return;
  if (snd.ctx && snd.ctx.state === 'suspended') snd.ctx.resume().catch(() => {});
  const r = a.play();
  if (r && r.then) r.then(() => { snd.blocked = false; showSoundNotice(); }).catch((e) => { if (e && e.name === 'NotAllowedError') { snd.blocked = true; showSoundNotice(); } });
}
function handleSound(st) {
  const was = iPlay();
  snd.out = st.output || 'server'; snd.player = st.player || null; snd.canServer = st.canServer !== false;
  if (iPlay()) {
    const p = st.play;
    if (!p) { if (snd.audio) { snd.audio.pause(); clearTimeout(snd.timer); } snd.gen = -1; }
    else if (p.gen !== snd.gen || p.id !== snd.id) startSong(p);
    else if (st.paused) { if (snd.audio) snd.audio.pause(); }
    else if (snd.audio && snd.audio.paused && !snd.timer) tryPlay();
    if (FLAC && p && p.next && p.next !== snd.last) { snd.last = p.next; fetch('api/audio/' + p.next + FLAC + '&prepare=1').catch(() => {}); }   // convert the next song ahead
    if (p && snd.audio && !st.paused && snd.audio.currentTime && Math.abs(snd.audio.currentTime - (st.elapsed - (p.leadMs || 0) / 1000)) > 6 && !snd.audio.seeking) {
      try { snd.audio.currentTime = Math.max(0, st.elapsed - (p.leadMs || 0) / 1000); } catch (e) { /* ignore */ }   // far off the service's clock: follow it
    }
  } else if ((was || snd.gen >= 0) && snd.audio) hush();
  showSoundNotice(); showSoundBtn();
}
function showLeveling(l) {
  const n = $('levelNote'); if (!n) return;
  n.hidden = !l;
  if (l) n.textContent = `Evening out the volume: ${l.done} of ${l.total} songs. Until it is done, some may play louder or softer.`;
}
function showSoundNotice() {
  const n = $('soundNotice'); if (!n) return;
  const none = snd.out === 'device' && !snd.player;
  const need = iPlay() && snd.blocked;
  n.hidden = !(none || need);
  n.textContent = need ? 'TAP HERE TO START THE SOUND' : 'NO DEVICE IS PLAYING THE SOUND. TAP HERE TO PLAY ON THIS DEVICE';
}
/* "Play on: Server | This device" in the 111 window. Both choices are always shown; the one in use is lit. */
function showSoundBtn() {
  const box = $('playOn'); if (!box) return;
  box.hidden = !live;
  const server = snd.out === 'server', here = iPlay();
  $('playServer').classList.toggle('on', server); $('playServer').setAttribute('aria-pressed', server); $('playServer').disabled = !snd.canServer;
  $('playDevice').classList.toggle('on', here); $('playDevice').setAttribute('aria-pressed', here);
  $('playNote').textContent = server || here ? (snd.canServer ? '' : 'The server has no sound of its own.')
    : snd.player ? 'Playing on another device.' : 'No device is playing yet.';
}
function chooseSound(mode) {
  if (mode === 'device') unlockSound();
  return api('output', { mode, pid: PID }).then((r) => { if (r && r.state) { applyState(r.state); handleSound(r.state); } if (r && r.msg && !r.ok) toast(r.msg); }).catch(() => {});
}

const flashCode = (code) => document.querySelectorAll(`.side[data-code="${code}"], .rail span[data-code="${code}"]`).forEach((s) => { s.classList.remove('flash'); void s.offsetWidth; s.classList.add('flash'); });
function lookup(code) {
  const L = code.replace(/\d+$/, ''), n = parseInt(code.slice(L.length), 10);
  const ci = LETTERS.indexOf(L), slot = Math.ceil(n / 2) - 1, rec = deck[ci * PER_COL + slot];
  if (!rec) return null;
  const a = n % 2 === 1;
  return { code, deck: deckId, title: a ? rec.titleA : rec.titleB, artist: a ? rec.artistA : (rec.artistB || rec.artistA) };
}
/* Queued songs are objects, not codes, so they keep playing after a deck swap; `deck` says which deck's code they carry. */
const isLive = (code) => [...queue, nowPlaying].some((q) => q && q.code === code && q.deck === deckId);
function select(code) {
  if (eightySix) { remove86(code); return; }
  if (live) {
    api('select', { code }).then((r) => { toast(r.msg); if (r.ok) flashCode(code); applyState(r.state); }).catch(() => toast('The jukebox is not answering'));
    return;
  }
  const song = lookup(code);
  if (!song) { toast('No such selection'); return; }
  if (isLive(code)) { toast('Already in the queue'); return; }
  if (recent.slice(-REPEAT_GAP).includes(code)) { toast('Played a moment ago. Try again later.'); return; }
  if (queue.length >= MAX_WAIT) { toast('Queue is full. Try again in a minute.'); return; }
  const wait = lastPickAt + COOLDOWN_MS - Date.now();
  if (wait > 0) { toast('One moment...'); return; }
  lastPickAt = Date.now();
  queue.push(song);
  document.querySelectorAll(`.side[data-code="${code}"], .rail span[data-code="${code}"]`).forEach((s) => { s.classList.remove('flash'); void s.offsetWidth; s.classList.add('flash'); });
  toast(`${code} added: ${song.title}`);
  syncQueuedMarks(); updateTicker();
  party = true;
  if (!nowPlaying) playNext();
}
/* Random mode: once the jukebox has been started (play button, or a first selection) it never goes quiet.
   When the queue is empty it plays a random song; anything selected waits for the current song, then plays. */
const allCodes = () => LETTERS.flatMap((L, ci) => deck.slice(ci * PER_COL, ci * PER_COL + PER_COL).flatMap((_, slot) => [L + (slot * 2 + 1), L + (slot * 2 + 2)]));
function randomSong() {
  const codes = allCodes();
  const last = nowPlaying && nowPlaying.artist;
  let pool = codes.filter((c) => !recent.includes(c) && !isLive(c));
  const fresh = pool.filter((c) => lookup(c).artist !== last);
  if (fresh.length) pool = fresh;
  if (!pool.length) pool = codes;
  const code = pool[Math.floor(Math.random() * pool.length)];
  return { ...lookup(code), random: true };
}
function playNext() {
  clearTimeout(songTimer);
  nowPlaying = queue.shift() || (party ? randomSong() : null);
  if (nowPlaying) { recent.push(nowPlaying.code); if (recent.length > 40) recent.shift(); }
  songLeft = DEMO_SONG_MS;
  if (nowPlaying && !paused) { songEndsAt = Date.now() + songLeft; songTimer = setTimeout(playNext, songLeft); }   // demo: every song lasts 12 s
  syncQueuedMarks(); updateTicker();
}
function hostSkip() {
  if (live) { api('skip', {}).then((r) => { if (r.ok) toast('Skipped'); applyState(r.state); }).catch(() => {}); return; }
  if (!nowPlaying) return;
  clearTimeout(pauseTimer); paused = false;
  toast('Skipped');
  playNext();                                      // next queued song, else a random one while the jukebox is on
}

/* 86 (diner slang for "take it off"): after 8, 6 the next title tapped leaves the deck and a fresh one takes its place,
   chosen by the deck's own rules (tools/eighty_six.py, run by the service). Tap the banner, or 8, 6 again, to cancel. */
let eightySix = false, eightyTimer;
function set86(on) {
  eightySix = on; clearTimeout(eightyTimer); setPending(null);
  $('eighty').hidden = !on;
  if (on) {
    eightyTimer = setTimeout(() => set86(false), 30000);      // never leave it armed for the next guest
  }
}
function remove86(code) {
  const song = lookup(code);
  set86(false);
  if (!song) { toast('No such selection'); return; }
  if (!live) { toast('86 needs the jukebox service'); return; }
  toast(`86: ${song.title} - finding another...`, 20000);
  api('86', { code, deck: deckId, title: song.title }).then((r) => { toast(r.msg, 4000); applyState(r.state); if (r.ok) askBlock(song); }).catch(() => toast('The jukebox is not answering'));
}
/* After an 86, offer to keep the song or its artist off every deck from the next build on. Closes itself after 15 s: not answering means no. */
let blockTimer;
function askBlock(song) {
  $('blockWhat').textContent = `${song.title} by ${song.artist}`;
  $('blockArtist').textContent = 'ALL BY ' + String(song.artist).toUpperCase().slice(0, 18);
  $('blockAsk').hidden = false; clearTimeout(blockTimer); blockTimer = setTimeout(() => { $('blockAsk').hidden = true; }, 15000);
}
$('blockAsk').addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return;
  $('blockAsk').hidden = true; clearTimeout(blockTimer);
  if (b.dataset.kind) api('block', { kind: b.dataset.kind }).then((r) => toast(r.msg, 4000)).catch(() => toast('The jukebox is not answering'));
});
$('eighty').addEventListener('click', () => set86(false));

/* Paused for more than 5 minutes = the party has wandered off: random play stops.
   A random song that was paused is dropped; a guest's queued song stays paused; the queue is kept. */
function stopRandomAfterPause() {
  party = false;
  if (nowPlaying && nowPlaying.random) { nowPlaying = null; paused = false; songLeft = 0; }
  toast('Random play stopped. Press play to start again.');
  syncQueuedMarks(); updateTicker();
}
function togglePause() {
  if (live) { api('pause', {}).then((r) => applyState(r.state)).catch(() => {}); return; }
  if (!nowPlaying) { party = true; playNext(); return; }      // play with nothing playing = start random play (or the queue)
  if (!paused) { songLeft = Math.max(0, songEndsAt - Date.now()); clearTimeout(songTimer); paused = true; pauseTimer = setTimeout(stopRandomAfterPause, PAUSE_STOP_MS); }
  else { clearTimeout(pauseTimer); paused = false; songEndsAt = Date.now() + songLeft; songTimer = setTimeout(playNext, songLeft); }
  updateTicker();
}
$('pp').addEventListener('click', togglePause);
function updateTicker() {
  $('qn').textContent = queue.length;
  const pp = $('pp');
  pp.classList.toggle('idle', !nowPlaying); pp.classList.toggle('playing', !!nowPlaying && !paused); pp.setAttribute('aria-label', !nowPlaying ? 'Start random play' : paused ? 'Resume' : 'Pause');
  nowLabel.textContent = nowPlaying && paused ? 'PAUSED' : nowPlaying && nowPlaying.random ? 'RANDOM' : 'NOW PLAYING';
  tickerEl.classList.toggle('is-paused', !!nowPlaying && paused);
  tickerEl.classList.toggle('is-playing', !!nowPlaying && !paused);                       // lights the logo
  document.body.classList.toggle('lit', !!nowPlaying && !paused);                         // and the side lights
  tickerEl.classList.toggle('is-random', !!nowPlaying && !!nowPlaying.random && !paused);
  $('tickerText').textContent = nowPlaying
    ? `${nowPlaying.code}  •  "${nowPlaying.title}"  •  ${nowPlaying.artist}`
    : 'Make a selection, or press play for random.';
  fitMarquee();
}
function fitMarquee() {
  const span = $('tickerText'), box = span.parentElement;
  span.classList.remove('scroll');
  const over = span.scrollWidth - box.clientWidth;
  if (over > 4) {
    span.style.setProperty('--shift', over + 'px');
    span.style.setProperty('--dur', Math.max(6, over / 25) + 's');
    span.classList.add('scroll');
  }
}
function syncQueuedMarks() {
  const live = new Set([...queue, nowPlaying].filter((q) => q && q.deck === deckId).map((q) => q.code));
  document.querySelectorAll('.side, .rail span').forEach((s) => s.classList.toggle('queued', live.has(s.dataset.code)));
}
book.addEventListener('click', (e) => { const s = e.target.closest('.side, .rail span'); if (s && !turning) select(s.dataset.code); });

let toastTimer;
function toast(msg, ms = 1600) {
  const t = $('toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), ms);
}

/* ---------- navigation input ---------- */
prevBtns.forEach((b) => b.addEventListener('click', () => goTo(pageIndex - step())));
nextBtns.forEach((b) => b.addEventListener('click', () => goTo(pageIndex + step())));
let sx = null, sy = null;
book.addEventListener('pointerdown', (e) => { sx = e.clientX; sy = e.clientY; });
book.addEventListener('pointerup', (e) => {
  if (sx === null) return;
  const dx = e.clientX - sx, dy = e.clientY - sy; sx = null;
  if (Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 1.5) goTo(pageIndex + step() * (dx < 0 ? 1 : -1));
});
addEventListener('keydown', (e) => { if (e.key === 'ArrowRight') goTo(pageIndex + step()); if (e.key === 'ArrowLeft') goTo(pageIndex - step()); });

/* ---------- boot ---------- */
/* ---------- decks ----------
   decks/index.json lists the decks built from recipes/ (tools/build_decks.py); the chosen one is remembered on this device. */
const getJSON = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u); return r.json(); });
async function loadDeck(id, opts) { showDeck(await getJSON(`decks/${id}.json`), id, opts); }
function showDeck(d, id, { announce, keepPage } = {}) {
  const at = keepPage && pages[pageIndex] ? pages[pageIndex][0].letter : null;
  LETTERS = d.letters; deck = d.records; deckId = id; deckName = d.name; deckStamp = seenStamp;
  if (!flags.has('preview')) { try { localStorage.setItem('jukeboxDeck', id); } catch (e) { /* private mode: not remembered */ } }
  recent.length = 0; setPending(null);
  buildKeypad(); buildPages(); $('numbers').classList.toggle('no-arrows', pages.length <= 2); showPage(at ? Math.max(0, pageOfLetter(at)) : 0); syncQueuedMarks(); updateTicker();
  if (announce) toast(`Loaded: ${d.name}`);
}

/* ---------- 111: deck window ---------- */
let wanted = null;
function openAdmin() {
  $('adminList').innerHTML = deckIndex.map((d) => `<li><button class="deck-row${d.id === deckId ? ' on' : ''}" data-id="${d.id}">
    <span class="dn">${esc(d.name)}</span><span class="db">${esc(d.blurb)}</span>${d.id === deckId ? '<span class="dg">LOADED</span>' : ''}</button></li>`).join('');
  $('adminConfirm').hidden = true; wanted = null;
  $('admin').hidden = false; $('adminList').scrollTop = 0;
}
const closeAdmin = () => { $('admin').hidden = true; };
const LAMP_LABEL = { auto: 'SIDE LIGHTS: ON WIDE SCREENS (TAP TO SHOW ON ANY SCREEN)', on: 'SIDE LIGHTS: ON ANY SCREEN (TAP TO GO BACK)' };
const showLampMode = () => { $('lampsBtn').textContent = LAMP_LABEL[lampMode]; };
$('lampsBtn').addEventListener('click', () => {
  lampMode = lampMode === 'on' ? 'auto' : 'on';
  try { localStorage.setItem('jukeboxLights', lampMode); } catch (e) { /* not remembered */ }
  showLampMode(); fitStage();
});
showLampMode();
$('playServer').addEventListener('click', () => { if (snd.out !== 'server') chooseSound('server'); });
$('playDevice').addEventListener('click', () => { if (!iPlay()) chooseSound('device'); else { unlockSound(); tryPlay(); } });
$('soundNotice').addEventListener('click', () => { unlockSound(); if (iPlay()) tryPlay(); else chooseSound('device'); });
showSoundBtn();
$('adminList').addEventListener('click', (e) => {
  const row = e.target.closest('.deck-row'); if (!row) return;
  wanted = deckIndex.find((d) => d.id === row.dataset.id);
  $('adminAsk').textContent = row.dataset.id === deckId
    ? `Reload "${wanted.name}"?` : `Load "${wanted.name}"?`;
  $('adminNote').textContent = nowPlaying || queue.length ? 'The song playing and the queue finish first.' : '';
  $('adminConfirm').hidden = false;
});
$('adminNo').addEventListener('click', () => { $('adminConfirm').hidden = true; wanted = null; });
$('adminYes').addEventListener('click', () => {
  const id = wanted && wanted.id; closeAdmin(); if (!id) return;
  if (live) api('deck', { id }).then((r) => { if (r.ok) applyState(r.state); else toast(r.msg); }).catch(() => toast('The jukebox is not answering'));   // the service swaps the deck for every device
  else loadDeck(id, { announce: true });
});
$('adminClose').addEventListener('click', closeAdmin);
$('admin').addEventListener('click', (e) => { if (e.target === $('admin')) closeAdmin(); });
addEventListener('keydown', (e) => { if (e.key === 'Escape') closeAdmin(); });

/* ?preview=1 is for the deck builder page (builder.html): this page shows whatever deck the builder sends it, exactly as guests would see it. */
if (flags.has('preview')) {
  loadStyles().then(() => {
    addEventListener('message', (e) => { if (e.origin === location.origin && e.data && e.data.type === 'spin-preview') showDeck(e.data.deck, 'preview'); });
    parent.postMessage({ type: 'spin-preview-ready' }, location.origin);
  });
} else getJSON('decks/index.json').catch(() => null).then(async (idx) => {
  if (!idx) { location.replace('builder.html'); return; }          // no decks yet: first run, the builder page sets it up
  deckIndex = idx.decks.slice().sort((a, b) => a.order - b.order);
  let want = flags.get('deck'); try { want = want || localStorage.getItem('jukeboxDeck'); } catch (e) { /* ignore */ }
  let st = null;
  if (!flags.has('stub')) { try { st = await api('state'); live = true; seenStamp = st.stamp || ''; } catch (e) { /* no service: stub mode */ } }   // ?stub=1 forces the stub
  if (live) want = st.deck;      // one shared deck for every device
  const id = deckIndex.some((d) => d.id === want) ? want : idx.default;
  await loadStyles();            // strips need their artwork before the first page is drawn
  await loadDeck(id);
  if (flags.has('page')) showPage(Math.min(pages.length - 1, +flags.get('page')));
  if (live) { applyState(st); setInterval(pollState, 1500); }
  else if (flags.has('demo')) ['A1', 'A4', 'B3'].forEach((c) => { lastPickAt = 0; select(c); });   // ?demo=1 queues three songs (stub mode only)
  if (flags.has('admin')) openAdmin();
});

/* One resize handler: refit text, re-measure the ticker scroll, and tell the CSS how tall the ticker is (the vignette starts below it). */
let resizeTimer;
const syncTickerHeight = () => document.documentElement.style.setProperty('--tk', tickerEl.offsetHeight + 'px');
addEventListener('resize', () => { syncTickerHeight(); fitMarquee(); clearTimeout(resizeTimer); resizeTimer = setTimeout(() => fitAll(book), 120); });
addEventListener('load', syncTickerHeight);
syncTickerHeight();

/* ---------- full screen ---------- */
// Installed to the Home Screen (standalone) there is no browser chrome, so the button hides itself.
// In a Safari tab, the button asks for element full screen where the browser allows it.
(function () {
  const btn = $('fsBtn'), root = document.documentElement;
  const standalone = navigator.standalone || matchMedia('(display-mode: standalone), (display-mode: fullscreen)').matches;
  const req = root.requestFullscreen || root.webkitRequestFullscreen;
  const isFs = () => !!(document.fullscreenElement || document.webkitFullscreenElement);
  if (standalone || !req) return;
  btn.hidden = false;
  btn.addEventListener('click', () => {
    if (isFs()) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    else req.call(root);
  });
  ['fullscreenchange', 'webkitfullscreenchange'].forEach((ev) => document.addEventListener(ev, () => { btn.hidden = isFs() ? true : false; }));
})();
