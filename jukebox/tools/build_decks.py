"""Build every deck recipe in recipes/*.json into data/decks/<id>.json, plus data/decks/index.json.

A deck is 240 cards (48 letters x 5: A-Z without I and O, then AA-ZZ), each card = an A-side and a B-side. The songs come from Navidrome's library. Cards are ranked by POPULARITY (ListenBrainz
plays by everyone, found by MusicBrainz id: see jukelib.popularity); no playlist boosts or excludes a song.
A song's year is the original release date in its tags; only songs from collections, or with no original date, are
looked up on MusicBrainz (cached).

A recipe is a small JSON file (see recipes/README.md):
  name, blurb, order            what the 111 window shows
  quotas: "families"            pick by genre-family quota (jukelib.FAMILIES) instead of by best score
  genre, text                   a card pool: genre regex (the song's first genre), and/or a title/album regex
  years: [from, to]             first-release year range
  max_per_artist                repeat artists allowed (extra cards must be well known); they are spread >= 8 cards apart
  min_listens                   the A-side must have this many listens
  filler: {genre, min_listens}  what tops the deck up when the pool is short (default: the all-purpose mix)
  main_max                      cap on cards taken from the pool (the rest is filler)
  split_cards                   let songs by artists with only one song share a card (two-artist split)

Run from jukebox/:
  python3 -I tools/build_decks.py [--only=id] [--report] [--lookup]        (songs come from Navidrome)
--out=DIR writes the decks somewhere else (refresh_deck.py builds into a staging folder first).
--report prints the picks without writing.  --lookup fetches popularity for pool artists not cached yet (needs the token).
--quick builds only the first deck, from a quick look-up of the 300 artists with the most songs (minutes, not an hour): a first look
while the full run is still to come.  Run check_library.py first to see whether the library can fill the decks.
"""
import sys, os, re, math, json, collections, hashlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jukelib as J
import recipe as R

ROOT = os.path.join(HERE, '..')
args = [a for a in sys.argv[1:] if not a.startswith('--')]
QUICK = '--quick' in sys.argv
REPORT, LOOKUP = '--report' in sys.argv, '--lookup' in sys.argv or QUICK
ONLY = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--only=')), None)
OUT_DIR = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--out=')), os.path.join(ROOT, 'data', 'decks'))


def put_json(path, obj, **kw):
    """Write a file in one step (temp file, then rename), so the playback service never reads half a deck."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(obj, f, **kw)
    os.replace(tmp, path)
BASE = list('ABCDEFGHJKLMNPQRSTUVWXYZ')                     # A-Z without I and O
LETTERS = BASE + [L + L for L in BASE]                    # then AA, BB ... ZZ: 48 columns of 5 cards = 480 songs
TOTAL, MIN_LISTENS, EXTRA_MIN, GAP = len(LETTERS) * 5, 25_000, 150_000, 8     # cards, A-side floor, floor for a 2nd/3rd card by one artist, same-artist spacing
NEVER = set()                                                # artist keys to block from every deck
# (artist, A-side) -> year, where the lookups get it wrong
YEAR_FIX = {(a, t): y for a, t, y in J.config.personal('year_fixes.json', [])}
FAM_TOTAL = sum(q for *_, q in J.FAMILIES)                 # the family quotas are written for 120 cards and scaled up
assert FAM_TOTAL == 120

T, ok, FAM_NAMES, POP = {}, None, {}, {}
def load(library):
    global T, ok, FAM_NAMES, POP
    _best.clear()
    T, _, _, ok = J.load_library(library)
    FAM_NAMES = J.artist_names(T, ok)
    POP = J.cache()['artists']

# Songs 86'd on the iPad (tools/eighty_six.py): {deck id: [[artist, title], ...]}. They stay out of that deck through rebuilds.
BANNED_FILE = os.path.join(ROOT, 'data', '86.json')
BANNED = set()
def song_key(artist, title): return (J.norm(clean(artist)), J.norm(clean(title)))
def banned_for(deck_id):
    try: return {song_key(a, t) for a, t in json.load(open(BANNED_FILE, encoding='utf-8')).get(deck_id, [])}
    except FileNotFoundError: return set()

def spelling(t): return (t.get('Album Artist') if t.get('Album Artist') and not t.get('Compilation') else t['Artist']).strip()
def aname(t): return FAM_NAMES.get(J.artist_key(t), (spelling(t),))[0]
_best = {}
def listens(t):
    if t.get('ArtistMbid'):                                    # by MusicBrainz id wherever the library has one
        if not _best:                                          # every copy of a song gets the best count any copy has
            for x in T.values():
                if x.get('ArtistMbid'):
                    k = (x['ArtistMbid'], J.norm(x['Name'])); _best[k] = max(_best.get(k, 0), J.popularity(x))
        return _best.get((t['ArtistMbid'], J.norm(t['Name'])), 0)
    if t.get('Recording') and J.popularity(t): return J.popularity(t)
    info = POP.get(aname(t))
    if not info: return 0
    n = J.norm(t['Name'])
    return max((l for title, l, _ in info['recs'] if title == n), default=0)
def score(tid, t): return 2.0 * math.log10(1 + listens(t))

def clean(s):
    # drop version noise from titles: (Remastered 2002), (single version), (12" version) ...
    s = re.sub(r'\s*[\(\[][^)\]]*(remaster|single|version|mono|stereo|a-side|b-side|\bedit\b|\d{4} mix)[^)\]]*[\)\]]', '', s, flags=re.I)
    return re.sub(r'\s+', ' ', s).strip()
def fmt(t):
    k = t.get('Kind') or ''
    kind = 'ALAC' if 'Apple Lossless' in k else 'MP3' if 'MPEG' in k else 'AAC' if 'AAC' in k else 'AIFF' if 'AIFF' in k else 'WAV' if 'WAV' in k else k.split()[0]
    return f"{kind} {t['Bit Rate']}" if t.get('Bit Rate') else kind

def rx(s): return re.compile(s, re.I) if s else None

# A Christmas song: by genre (now or before the tagging). The holiday deck also goes by the title and album words its recipe
# looks for; elsewhere words alone would catch songs like Three Dog Night's Joy to the World.
_holiday = J.config.recipes().get('holiday-cheer')
XMAS = rx(json.load(open(_holiday)).get('text')) if _holiday else None
def is_xmas(t, recipe):
    if t.get('Holiday') or J.SKIPGENRE.search(t.get('Genre') or ''): return True
    if song_key(t['Artist'], t['Name']) in {song_key(a, n) for a, n in recipe.get('also', [])}: return True
    return bool(recipe.get('allow_genre') and XMAS and XMAS.search(t['Name'] + ' ' + (t.get('Album') or '')))

# ---------- the pool of songs a recipe may draw from ----------
def pool(r, exclude_artists=frozenset()):
    gx, tx, ex = rx(r.get('genre')), rx(r.get('text')), rx(r.get('exclude_genre'))
    allow, bad_artists = rx(r.get('allow_genre')), {a.lower() for a in r.get('exclude_artist', [])}
    lo = (r.get('years') or [0])[0]
    also = {song_key(a, t) for a, t in r.get('also', [])}              # songs named outright, whatever their words or genre
    out = []
    for tid, t in T.items():
        if not ok(tid, t, allow) or J.artist_key(t) in NEVER or J.artist_key(t) in exclude_artists: continue
        g = t.get('Genre') or ''
        if t.get('Holiday') and not J.SKIPGENRE.search(g): g += '; holiday'     # so the holiday deck finds it
        if ex and ex.search(g): continue
        if BANNED and song_key(t['Artist'], t['Name']) in BANNED: continue
        if spelling(t).lower() in bad_artists: continue
        if gx or tx:
            if not ((gx and gx.search(g)) or (tx and tx.search(t['Name'] + ' ' + (t.get('Album') or ''))) or (also and song_key(t['Artist'], t['Name']) in also)): continue
        elif not (r.get('any_genre') or J.family(g)): continue
        if lo and t.get('Year') and t['Year'] < lo: continue            # a true year is never later than the tag year, so this is safe
        if r.get('min_listens', MIN_LISTENS) > 0 and not listens(t) > 0: continue
        out.append((tid, t))
    return out

def lookup_missing(songs, split):
    """Fetch popularity for the pool's artists that are not cached (only artists that can make a card)."""
    by = collections.defaultdict(list)
    for tid, t in songs:
        if not t.get('ArtistMbid'): by[aname(t)].append(t['Name'])      # the rest are looked up by id, all at once
    todo = [(n, v) for n, v in by.items() if n not in POP and (len(v) >= 2 or split)]
    print(f'  looking up {len(todo)} artists...', flush=True)
    for i, (n, titles) in enumerate(todo):
        POP[n] = J.artist_popularity(n, titles)
        if i % 20 == 0: J.save_cache()
    J.save_cache()

# ---------- cards ----------
def make_cards(songs, r):
    floor, max_cards, split = r.get('min_listens', MIN_LISTENS), r.get('max_per_artist', 1), r.get('split_cards')
    byart = collections.defaultdict(list)
    for tid, t in songs: byart[J.artist_key(t)].append((tid, t))
    cards, singles = [], []
    for a, items in byart.items():
        seen, uniq = set(), []
        for x in sorted(items, key=lambda x: (score(*x), not J.BAD.search(x[1]['Name'])), reverse=True):
            n = J.norm(x[1]['Name'])
            if n in seen: continue
            seen.add(n); uniq.append(x)
        made = 0
        while made < max_cards and len(uniq) >= 2:
            (ta, A) = uniq[0]
            if listens(A) < (EXTRA_MIN if made and floor else floor): break
            rest = [x for x in uniq[1:] if x[1].get('Album') != A.get('Album')] or uniq[1:]
            (tb, B) = rest[0]
            uniq = [x for x in uniq if x[0] not in (ta, tb)]
            cards.append({'fam': J.family(A.get('Genre')) or 'other', 'score': score(ta, A) + score(tb, B),
                          'artists': {a}, 'A': A, 'B': B, 'tidA': ta, 'tidB': tb})
            made += 1
        if split and not made and len(uniq) == 1: singles.append(uniq[0])
    singles.sort(key=lambda x: score(*x), reverse=True)           # two one-song artists share a card: a two-artist split
    for (ta, A), (tb, B) in zip(singles[0::2], singles[1::2]):
        cards.append({'fam': J.family(A.get('Genre')) or 'other', 'score': score(ta, A) + score(tb, B),
                      'artists': {J.artist_key(A), J.artist_key(B)}, 'A': A, 'B': B, 'tidA': ta})
    return cards

def every_card(songs):
    """Cards that hold every song in the pool: an artist's songs pair up, whatever the number; the songs left over share a strip
    with another left-over one. A last single takes the artist's best-known other song as its B-side."""
    byart = collections.defaultdict(list)
    for tid, t in songs: byart[J.artist_key(t)].append((tid, t))
    pairs, singles = [], []
    for items in byart.values():
        seen, uniq = set(), []
        for x in sorted(items, key=lambda x: (score(*x), not J.BAD.search(x[1]['Name'])), reverse=True):
            if J.norm(x[1]['Name']) not in seen: seen.add(J.norm(x[1]['Name'])); uniq.append(x)
        pairs += zip(uniq[0::2], uniq[1::2])
        if len(uniq) % 2: singles.append(uniq[-1])
    singles.sort(key=lambda x: score(*x), reverse=True)
    if len(singles) % 2:           # the odd one out must be an artist who has another song to put beside it
        for i in range(len(singles) - 1, -1, -1):
            tid, t = singles[i]
            others = [(n, x) for n, x in T.items() if n != tid and ok(n, x) and J.artist_key(x) == J.artist_key(t)
                      and J.norm(x['Name']) != J.norm(t['Name'])]
            if others:
                pairs.append((singles.pop(i), max(others, key=lambda x: score(*x))))
                break
    pairs += zip(singles[0::2], singles[1::2])
    return [{'fam': J.family(A.get('Genre')) or 'other', 'score': score(ta, A) + score(tb, B),
             'artists': {J.artist_key(A), J.artist_key(B)}, 'A': A, 'B': B, 'tidA': ta} for (ta, A), (tb, B) in pairs]

def year_of(c):
    """Earliest believable year: reissues and compilations only ever push a year later, so take the minimum."""
    if 'year' not in c:
        A = c['A']
        if A.get('First'):                                   # already in the song's tags: nothing to look up
            c['year'] = YEAR_FIX.get((clean(A['Artist']), clean(A['Name']))) or A['First']
            return c['year']
        cand = [A.get('Year')] if QUICK else [J.recording_year(aname(A), clean(A['Name']), A.get('ArtistMbid')), J.first_year(clean(A.get('Album Artist') or A['Artist']), A.get('Album') or ''), A.get('Year')]      # a quick look trusts the tag year
        c['year'] = YEAR_FIX.get((clean(A['Artist']), clean(A['Name']))) or min((y for y in cand if y and 1900 <= y <= 2026), default=None)
    return c['year']

def hash_order(key):
    """A fixed, even-handed shuffle for ties, so a tie never means 'first in the alphabet'."""
    return hashlib.sha1(str(key).encode()).hexdigest()

def pick_top(cards, need, r):
    yrs = r.get('years')
    out = []
    for c in sorted(cards, key=lambda c: c['score'], reverse=True):
        if len(out) >= need: break
        if yrs and not (year_of(c) and yrs[0] <= year_of(c) <= yrs[1]): continue
        out.append(c)
    J.save_cache()
    return out

def pick_families(cards, total):
    """By genre-family quota (scaled to `total`), best first, no decade dominating a family; then top up."""
    quota = {n: max(1, round(q * total / FAM_TOTAL)) for n, _, q in J.FAMILIES}
    while sum(quota.values()) > total: quota[max(quota, key=quota.get)] -= 1
    while sum(quota.values()) < total: quota[max(quota, key=quota.get)] += 1
    byfam, picked = collections.defaultdict(list), []
    for c in sorted(cards, key=lambda c: c['score'], reverse=True): byfam[c['fam']].append(c)
    for fam, lst in byfam.items():
        chosen, dec = [], collections.Counter()
        for c in lst:
            d = (c['A'].get('Year') or 0) // 10
            if dec[d] >= max(2, math.ceil(quota.get(fam, 1) / 2)): continue
            chosen.append(c); dec[d] += 1
            if len(chosen) == quota.get(fam, 1): break
        picked += chosen
    have, n = {id(c) for c in picked}, collections.Counter(c['fam'] for c in picked)
    for cap in (2, 99):                                            # top up: first at most 2 past a quota, then anything
        for c in sorted(cards, key=lambda c: c['score'], reverse=True):
            if len(picked) >= total: break
            if id(c) not in have and n[c['fam']] < quota.get(c['fam'], 1) + cap:
                picked.append(c); have.add(id(c)); n[c['fam']] += 1
    return picked[:total]

def pick_decades(cards, total, share):
    """Best first, with no decade given more than `share` of the deck; topped up if that leaves it short."""
    cap, picked, n = round(total * share), [], collections.Counter()
    for c in sorted(cards, key=lambda c: c['score'], reverse=True):
        if len(picked) >= total: break
        d = (year_of(c) or 0) // 10
        if n[d] < cap: picked.append(c); n[d] += 1
    have = {id(c) for c in picked}
    picked += [c for c in sorted(cards, key=lambda c: c['score'], reverse=True) if id(c) not in have][:total - len(picked)]
    J.save_cache()
    return picked

def arrange(cards, key):
    """Spread the deck: neighbouring cards differ in genre (or main/filler), and an artist is never within GAP cards of themself."""
    by = collections.defaultdict(list)
    for c in sorted(cards, key=lambda c: -c['score']): by[key(c)].append(c)
    initial, out = {k: len(v) for k, v in by.items()}, []
    while any(by.values()):
        choices = [k for k in by if by[k]]
        if len(by) >= 5:
            recent = [key(c) for c in out[-4:]]
            k = max([f for f in choices if f not in recent] or choices, key=lambda f: len(by[f]))
        else:
            k = max(choices, key=lambda f: len(by[f]) / initial[f])
        near = set().union(*[c['artists'] for c in out[-GAP:]]) if out else set()
        lst = by[k]
        out.append(lst.pop(next((i for i, c in enumerate(lst) if not c['artists'] & near), 0)))
    return out

# ---------- one recipe -> one deck ----------
def build(r):
    global BANNED
    BANNED = banned_for(r['id'])
    print(f"\n== {r['name']}", flush=True)
    # look up first, among songs with or without listens: the pool itself only holds songs whose artist has been looked up
    if LOOKUP and not QUICK: lookup_missing(pool({**r, 'min_listens': 0}), r.get('split_cards'))
    songs = pool(r)
    cards = every_card(songs) if r.get('include_all') else make_cards(songs, r)
    main = cards[:TOTAL] if r.get('include_all') else pick_decades(cards, TOTAL, r['decade_cap']) if r.get('decade_cap') else pick_families(cards, TOTAL) if r.get('quotas') == 'families' else pick_top(cards, min(r.get('main_max', TOTAL), TOTAL), r)
    for c in main: c['kind'] = 'main'
    need = TOTAL - len(main)
    if need:
        f = r.get('filler', {})
        fr = {'genre': f.get('genre'), 'min_listens': f.get('min_listens', MIN_LISTENS)}
        used = set().union(*[c['artists'] for c in main]) if main else set()
        if LOOKUP and not QUICK: lookup_missing(pool({**fr, 'min_listens': 0}, used), False)
        fsongs = pool(fr, used)
        extra = pick_families(make_cards(fsongs, fr), need)
        if len(extra) < need and f.get('genre'):          # the filler genre ran dry: finish with the all-purpose mix
            used |= set().union(*[c['artists'] for c in extra]) if extra else set()
            fr2 = {'min_listens': MIN_LISTENS}
            extra += pick_families(make_cards(pool(fr2, used), fr2), need - len(extra))
        if len(extra) < need:        # still short: less-known songs fill the rest, so a small or obscure library still gets a deck
            before = len(extra)
            used |= set().union(*[c['artists'] for c in extra]) if extra else set()
            for per in (1, 3):           # first one card per artist, then up to three
                fr3 = {'min_listens': 0, 'any_genre': True, 'max_per_artist': per}
                taken = {x for c in main + extra for x in (c['tidA'], c.get('tidB'))}
                songs3 = pool(fr3, used if per == 1 else frozenset())
                size = collections.Counter(J.artist_key(t) for _, t in songs3)      # an artist with many songs here is likely a favorite
                more = sorted(make_cards(songs3, fr3), key=lambda c: (-c['score'], -size[J.artist_key(c['A'])],
                                                                      hash_order(J.artist_key(c['A']))))
                extra += [c for c in more if c['tidA'] not in taken and c.get('tidB') not in taken][:need - len(extra)]
                if len(extra) >= need: break
            print(f'  short on well-known songs: {len(extra) - before} cards filled with less-known ones')
        for c in extra: c['kind'] = 'filler'
        main += extra
        print(f'  pool gave {len(main) - len(extra)} cards; {len(extra)} filler')
    key = (lambda c: c['kind']) if r.get('filler') else (lambda c: (year_of(c) or 0) // 10) if r.get('any_genre') else (lambda c: c['fam'])
    deck = arrange(main, key)[:TOTAL]
    for c in deck: year_of(c)
    J.save_cache()
    cut = sorted(c['score'] for c in deck)[int(len(deck) * 0.8)]
    recs = [{'titleA': clean(c['A']['Name']), 'titleB': clean(c['B']['Name']), 'artistA': clean(c['A']['Artist']),
             'artistB': None if clean(c['B']['Artist']).lower() == clean(c['A']['Artist']).lower() else clean(c['B']['Artist']),
             'genre': c['A'].get('Genre') or '', 'year': c['year'], 'fmtA': fmt(c['A']), 'fmtB': fmt(c['B']),
             'hit': c['score'] >= cut, 'xmas': is_xmas(c['A'], r) or is_xmas(c['B'], r), 'label': '', 'placeholder': False} for c in deck]
    print('  families', dict(collections.Counter(c['fam'] for c in deck)))
    print('  decades', sorted(collections.Counter((x['year'] or 0) // 10 * 10 for x in recs).items()))
    print('  artists with 2+ cards:', {a: n for a, n in collections.Counter(x['artistA'] for x in recs).items() if n > 1})
    for i, (x, c) in enumerate(zip(recs, deck)):
        L, s = LETTERS[i // 5], i % 5
        print(f"  {L}{s*2+1}/{L}{s*2+2} [{c.get('kind','')[:1]}{c['fam'][:5]:5s}] {x['artistA']}: \"{x['titleA']}\" ({listens(c['A']):,}) / \"{x['titleB']}\" {x['year']}{' HIT' if x['hit'] else ''}")
    return recs

def main():
    if LOOKUP and not J.token():
        sys.exit('LISTENBRAINZ_TOKEN is not set in .env. Popularity lookups need it (free: listenbrainz.org, Settings).')
    load(args[0] if args else J.NAVIDROME_DB)
    if LOOKUP: J.lookup_popularity(list(T.values()), 300 if QUICK else None); _best.clear()
    recipes, trouble = [], []
    for rid, f in J.config.recipes().items():
        r, problems, notes = R.load(f)
        if ONLY and ONLY not in (rid, r.get('id')): continue             # only the recipe asked for is checked and built
        for n in notes: print('note:', n)
        trouble += problems
        if not problems: trouble += [f'{rid}.json asks for {x}, which the builder cannot do yet' for x in R.not_built_yet(r)]
        recipes.append(r)
    if trouble: sys.exit('These recipes cannot be built:\n  ' + '\n  '.join(trouble))
    recipes.sort(key=lambda r: r.get('order', 99))
    index = []
    if QUICK: recipes = recipes[:1]
    for r in recipes:
        if ONLY and r['id'] != ONLY: continue
        recs = build(r)
        if len(recs) != TOTAL:
            sys.exit(f"{r['id']}: only {len(recs)} cards of the {TOTAL} a deck needs. The library is too small or too thin for it: "
                     "run  python3 -I jukebox/tools/check_library.py  to see what is missing.")
        index.append({'id': r['id'], 'name': r['name'], 'blurb': r.get('blurb', ''), 'order': r.get('order', 99)})
        if not REPORT:
            put_json(os.path.join(OUT_DIR, r['id'] + '.json'),
                     {'id': r['id'], 'name': r['name'], 'blurb': r.get('blurb', ''), 'letters': LETTERS, 'records': recs}, ensure_ascii=False, indent=1)
    if not REPORT and not ONLY:
        if QUICK: print('\nA first deck only. Run the full build (build_decks.py --lookup) for the rest.')
        put_json(os.path.join(OUT_DIR, 'index.json'), {'default': recipes[0]['id'], 'decks': index}, indent=1)
        print('\nwrote', len(index), 'decks and decks/index.json')


if __name__ == '__main__':
    main()
