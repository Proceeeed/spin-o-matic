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
import sys, os, re, math, json, collections, hashlib, random
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import itertools
import jukelib as J
import sidedb
import similar
import recipe as R

ROOT = os.path.join(HERE, '..')
args = [a for a in sys.argv[1:] if not a.startswith('--')]
QUICK = '--quick' in sys.argv
REPORT, LOOKUP = '--report' in sys.argv, '--lookup' in sys.argv or QUICK
ONLY = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--only=')), None)
PREVIEW = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--preview=')), None)   # a recipe file to try: nothing is written
OUT_DIR = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--out=')), os.path.join(ROOT, 'data', 'decks'))


def put_json(path, obj, **kw):
    """Write a file in one step (temp file, then rename), so the playback service never reads half a deck."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(obj, f, **kw)
    os.replace(tmp, path)
BASE = list('ABCDEFGHJKLMNPQRSTUVWXYZ')                     # A-Z without I and O
LETTERS = BASE + [L + L for L in BASE]                    # then AA, BB ... ZZ: 48 columns of 5 cards = 480 songs
TOTAL, GAP = len(LETTERS) * 5, 8                                # cards, same-artist spacing
MIN_LISTENS, EXTRA_MIN, POP_MODE, POP_INFO = 25_000, 150_000, 'fixed', {}      # A-side floor, floor for a 2nd/3rd card by one artist; set by load() from the library itself
DB = None                                                    # the library file, set by load()
EXTRA = {}                                                   # what the last deck wants saved in its file (the seed)
NEVER, BLOCKED_SONGS = set(), set()                          # artist keys and songs blocked from every deck (see blocklist.py)
BLOCK_FILE = sidedb.PATH
# (artist, A-side) -> year, where the lookups get it wrong
YEAR_FIX = {(a, t): y for a, t, y in J.config.personal('year_fixes.json', [])}
FAM_TOTAL = sum(q for *_, q in J.FAMILIES)                 # the family quotas are written for 120 cards and scaled up
assert FAM_TOTAL == 120

T, ok, FAM_NAMES, POP = {}, None, {}, {}
def load(library):
    global T, ok, FAM_NAMES, POP, DB
    DB = library
    _best.clear()
    T, _, _, ok = J.load_library(library)
    FAM_NAMES = J.artist_names(T, ok)
    POP = J.cache()['artists']
    _depth.clear(); set_floors(); load_blocks()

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

def load_blocks():
    global NEVER, BLOCKED_SONGS
    import blocklist
    b = blocklist.load(BLOCK_FILE)
    NEVER = {J.artist_key({'Artist': a}) for a in b['artists']}
    BLOCKED_SONGS = {song_key(a, t) for a, t in b['songs']}

def set_floors():
    """The popularity floors. By default they are percentiles of the library's own songs that have popularity data: an A-side must be in the
    top 40%, a second or third card by one artist in the top 15%. With under 5% of songs having data there is nothing to measure, so no
    floor applies and songs rank by the library's own signals. A "popularity_floors" setting fixes the two numbers instead."""
    global MIN_LISTENS, EXTRA_MIN, POP_MODE, POP_INFO
    music = [t for i, t in T.items() if ok(i, t)]
    vals = sorted(v for v in (listens(t) for t in music) if v > 0)
    fixed = J.config.popularity_floors()
    if fixed: MIN_LISTENS, EXTRA_MIN, POP_MODE = fixed[0], fixed[1], 'fixed'
    elif len(vals) < 0.05 * max(1, len(music)): MIN_LISTENS = EXTRA_MIN = 0; POP_MODE = 'none'
    else: MIN_LISTENS, EXTRA_MIN, POP_MODE = vals[int(.60 * (len(vals) - 1))], vals[int(.85 * (len(vals) - 1))], 'percentile'
    POP_INFO = {'mode': POP_MODE, 'songs': len(music), 'with_data': len(vals), 'a_side': MIN_LISTENS, 'second_card': EXTRA_MIN,
                'median': vals[len(vals) // 2] if vals else 0}

_depth = {}
def own_signal(t):
    """A song's standing from what the library itself knows: stars, ratings, plays, how much of the artist is owned, a high place on its album."""
    if not _depth:
        for i, x in T.items():
            if ok(i, x): _depth[J.artist_key(x)] = _depth.get(J.artist_key(x), 0) + 1
    s = (3.0 if t.get('Starred') else 0) + 0.6 * t.get('Rating', 0) + min(2.5, 0.5 * math.log2(1 + t.get('Plays', 0)))
    s += min(1.5, 0.25 * math.log2(1 + _depth.get(J.artist_key(t), 0))) + (0.4 if t.get('Track') and t['Track'] <= 3 else 0)
    return s if POP_MODE == 'none' else min(s, 4.0)               # beside real popularity data a guess never outranks a known hit

def score(tid, t):
    L = listens(t)
    if L > 0 or POP_MODE == 'fixed': return 2.0 * math.log10(1 + L)
    return own_signal(t)

def below(t, floor):
    """Is this song under a popularity floor? A song with no popularity data cannot be measured, so it passes (unless the floors are fixed numbers)."""
    L = listens(t)
    return L < floor if POP_MODE == 'fixed' else 0 < L < floor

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
    if t.get('Holiday') or J.CHRISTMAS.search(t.get('Genre') or ''): return True
    if song_key(t['Artist'], t['Name']) in {song_key(a, n) for a, n in recipe.get('also', [])}: return True
    return bool(recipe.get('allow_genre') and XMAS and XMAS.search(t['Name'] + ' ' + (t.get('Album') or '')))

# ---------- the pool of songs a recipe may draw from ----------
def pool(r, exclude_artists=frozenset(), only=None, why=None):
    """The songs a recipe may draw from. `why`, if given, is a Counter that gets the reason each song left out was left out."""
    gx, tx, ex = rx(r.get('genre')), rx(r.get('text')), rx(r.get('exclude_genre'))
    gax = rx(r.get('genre_any'))                                        # matched against every genre of a song, not only its first
    allow, bad_artists = rx(r.get('allow_genre')), {a.lower() for a in r.get('exclude_artist', [])}
    lo = (r.get('years') or [0])[0]
    also = {song_key(a, t) for a, t in r.get('also', [])}              # songs named outright, whatever their words or genre
    out = []
    def no(reason):
        if why is not None: why[reason] += 1
    for tid, t in T.items():
        if only is not None and tid not in only: continue                # a source other than the whole library
        if not ok(tid, t, allow):
            no('a genre the settings keep off (Christmas and holiday by default)' if J.SKIPGENRE.search((t.get('Genre') or '') + ('; holiday' if t.get('Holiday') else '')) else 'not music (podcast, video, no title or artist)'); continue
        if J.artist_key(t) in NEVER: no('artist blocked from every deck'); continue
        if BLOCKED_SONGS and song_key(t['Artist'], t['Name']) in BLOCKED_SONGS: no('song blocked from every deck'); continue
        if J.artist_key(t) in exclude_artists: no('artist already on the deck'); continue
        g = t.get('Genre') or ''
        if t.get('Holiday') and not J.CHRISTMAS.search(g): g += '; holiday'     # so the holiday deck finds it
        if ex and ex.search(g): no('genre the recipe excludes'); continue
        if BANNED and song_key(t['Artist'], t['Name']) in BANNED: no("taken off with 86"); continue
        if spelling(t).lower() in bad_artists: no('artist the recipe excludes'); continue
        if gx or tx or gax:
            if not ((gx and gx.search(g)) or (gax and any(gax.search(x) for x in (t.get('Genres') or [g]) + (['holiday'] if t.get('Holiday') else []))) or (tx and tx.search(t['Name'] + ' ' + (t.get('Album') or ''))) or (also and song_key(t['Artist'], t['Name']) in also)):
                no('no genre tag' if not g and (gx or gax) and not tx else "outside the recipe's genre or words"); continue
        elif not (r.get('any_genre') or J.family(g)): no('no genre tag' if not g else 'a genre that is not music (spoken word, sound effects)' if J.GENRE_MODE == 'library' else 'genre in no family'); continue
        if lo and t.get('Year') and t['Year'] < lo: no('before the first year'); continue            # a true year is never later than the tag year, so this is safe
        if r.get('min_listens', MIN_LISTENS) > 0 and POP_MODE == 'fixed' and not listens(t) > 0:
            no('no popularity found (no MusicBrainz id)' if not (t.get('ArtistMbid') or t.get('Recording')) else 'no popularity found'); continue
        out.append((tid, t))
    return out

def health():
    """How complete the library's tags are, over the songs that count as music."""
    h = collections.Counter()
    for tid, t in T.items():
        if not ok(tid, t): continue
        h['songs'] += 1
        h['no genre'] += not (t.get('Genre') or '').strip()
        h['no year'] += not t.get('Year')
        h['no MusicBrainz id'] += not (t.get('ArtistMbid') or t.get('Recording'))
    return dict(h)

def write_report(r, why, used, filler=0, fill_note=''):
    """What this deck left out and why. Printed, and saved in the deck file."""
    h = health()
    rep = {'library': h, 'left_out': dict(why.most_common()), 'songs_considered': used, 'filler_cards': filler}
    if fill_note: rep['filler_note'] = fill_note
    EXTRA['report'] = rep
    pct = lambda k: f"{h[k]:,} ({h[k] * 100 // max(1, h['songs'])}%)"
    print(f"  report: {h['songs']:,} songs count as music; no genre {pct('no genre')}, no year {pct('no year')}, no MusicBrainz id {pct('no MusicBrainz id')}")
    print(f"          {used:,} songs could go on this deck" + (f"; {filler} cards were filler" if filler else ''))
    for k, n in why.most_common(): print(f"          left out: {n:,} {k}")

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
            if below(A, EXTRA_MIN if made and floor else floor): break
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

_EARLIEST = {}


def tagged_year(A):
    """The year the tags give a song. On a compilation, the release year dates the compilation, not the song, so the original date counts
    only when it says something else (earlier than the release year); an original date that just repeats the release year was never recorded."""
    if not A.get('Collection'): return A.get('Year')
    o, r = A.get('Original'), A.get('Released')
    return o if o and (not r or o < r) else None


def earliest_in_library(A):
    """The earliest year the library itself gives this artist's song. A song often sits on a compilation or reissue whose tags say that
    release's year (Led Zeppelin's Remasters says 1990 for songs from the 1970s) while the original album is in the library too."""
    if not _EARLIEST:
        for t in T.values():
            y = t.get('First') or tagged_year(t)
            if y and 1900 <= y <= 2026:
                k = (clean(aname(t)), clean(t['Name']))
                if y < _EARLIEST.get(k, 9999): _EARLIEST[k] = y
    return _EARLIEST.get((clean(aname(A)), clean(A['Name'])))


def year_of(c):
    """Earliest believable year: reissues and compilations only ever push a year later, so take the minimum."""
    if 'year' not in c:
        A = c['A']
        seen = earliest_in_library(A)
        own = A.get('First') or (tagged_year(A) if A.get('Collection') else None)
        if own:                                              # an original date in the song's tags is the source: nothing to look up
            c['year'] = YEAR_FIX.get((clean(A['Artist']), clean(A['Name']))) or min(own, seen or own)
            return c['year']
        cand = [tagged_year(A), seen, J.cache()['years'].get(f"rec|{aname(A)}|{clean(A['Name'])}")] if QUICK or PREVIEW else [J.recording_year(aname(A), clean(A['Name']), A.get('ArtistMbid')), J.first_year(clean(A.get('Album Artist') or A['Artist']), A.get('Album') or ''), A.get('Year'), seen]      # a quick look trusts the tag year
        c['year'] = YEAR_FIX.get((clean(A['Artist']), clean(A['Name']))) or min((y for y in cand if y and 1900 <= y <= 2026), default=None)
    return c['year']

def known_year(A):
    """The year from what is already at hand (tags, the library, past lookups): no asking anyone. For sifting many songs."""
    found = (A.get('First') or tagged_year(A), earliest_in_library(A), J.cache()['years'].get(f"rec|{aname(A)}|{clean(A['Name'])}"))
    return min((y for y in found if y and 1900 <= y <= 2026), default=None)

def similar_scores(seed_songs, path=None):
    """{artist: how much the listeners of these songs' artists also play them}, for artists in the library. Empty until looked up."""
    seeds = {t['ArtistMbid'] for t in seed_songs if t.get('ArtistMbid')}
    if not (QUICK or PREVIEW): similar.update(sorted(seeds), path)         # a build asks about its own artists; a preview uses what is known
    got = similar.scores(seeds, similar.known(path))
    out = {}
    for t in T.values():
        m = t.get('ArtistMbid')
        if m in got: out[J.artist_key(t)] = got[m]
    return out

def similar_cards(songs, near, floor, years=None):
    """One card for each similar artist among these songs, the closest match first. A deck of one period takes only songs of it."""
    mine = [x for x in songs if J.artist_key(x[1]) in near]
    if years: mine = [x for x in mine if years[0] <= (known_year(x[1]) or 0) <= years[1]]
    cards = make_cards(mine, {'min_listens': floor, 'max_per_artist': 1})
    closeness = lambda c: max(near.get(a, 0) for a in c['artists'])
    return sorted(cards, key=lambda c: (-closeness(c), -c['score']))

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
    if J.GENRE_MODE == 'library':
        quota = J.genre_quotas(J.genre_mix(T, ok), total)                # the library's own genres, in proportion
    else:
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
    EXTRA.clear()
    print(f"\n== {r['name']}", flush=True)
    if r.get('schema') == 2: return build_sources(r)                 # a version 2 recipe: every source, ranking and short-source choice is honoured
    TOTAL = r['cards']                                                  # version 1 recipes: 240
    # look up first, among songs with or without listens: the pool itself only holds songs whose artist has been looked up
    if LOOKUP and not QUICK: lookup_missing(pool({**r, 'min_listens': 0}), r.get('split_cards'))
    why = collections.Counter()
    songs = pool(r, why=why)
    cards = every_card(songs) if r.get('include_all') else make_cards(songs, r)
    main = cards[:TOTAL] if r.get('include_all') else pick_decades(cards, TOTAL, r['decade_cap']) if r.get('decade_cap') else pick_families(cards, TOTAL) if r.get('quotas') == 'families' else pick_top(cards, min(r.get('main_max', TOTAL), TOTAL), r)
    for c in main: c['kind'] = 'main'
    need = TOTAL - len(main)
    if need:
        f = r.get('filler', {})
        span = {'years': r['years']} if r.get('years') else {}      # a deck of one period never takes songs from another, filler included
        fr = {'genre': f.get('genre'), 'min_listens': f.get('min_listens', MIN_LISTENS), **span}
        used = set().union(*[c['artists'] for c in main]) if main else set()
        if LOOKUP and not QUICK: lookup_missing(pool({**fr, 'min_listens': 0}, used), False)
        fsongs = pool(fr, used)
        choose = (lambda cards, n: pick_top(cards, n, r)) if span else pick_families      # pick_top holds to the recipe's years
        in_span = lambda c: not span or bool(year_of(c) and span['years'][0] <= year_of(c) <= span['years'][1])
        also = []
        if similar.enabled() and main:                    # listeners also play: ahead of the genre and decade fill
            near = similar_scores([c[s] for c in main for s in 'AB'])
            also = [c for c in similar_cards(pool({'any_genre': True, **span}, used), near, fr['min_listens'], span.get('years')) if in_span(c)][:need]
            for c in also: c['also'] = True
            used |= set().union(*[c['artists'] for c in also]) if also else set()
            fsongs = pool(fr, used)
        extra = also + (choose(make_cards(fsongs, fr), need - len(also)) if need > len(also) else [])
        if len(extra) < need and f.get('genre'):          # the filler genre ran dry: finish with the all-purpose mix
            used |= set().union(*[c['artists'] for c in extra]) if extra else set()
            fr2 = {'min_listens': MIN_LISTENS, **span}
            extra += choose(make_cards(pool(fr2, used), fr2), need - len(extra))
        if len(extra) < need:        # still short: less-known songs fill the rest, so a small or obscure library still gets a deck
            before = len(extra)
            used |= set().union(*[c['artists'] for c in extra]) if extra else set()
            for per in (1, 3):           # first one card per artist, then up to three
                fr3 = {'min_listens': 0, 'any_genre': True, 'max_per_artist': per, **span}
                taken = {x for c in main + extra for x in (c['tidA'], c.get('tidB'))}
                songs3 = pool(fr3, used if per == 1 else frozenset())
                size = collections.Counter(J.artist_key(t) for _, t in songs3)      # an artist with many songs here is likely a favorite
                more = sorted(make_cards(songs3, fr3), key=lambda c: (-c['score'], -size[J.artist_key(c['A'])],
                                                                      hash_order(J.artist_key(c['A']))))
                extra += list(itertools.islice((c for c in more if c['tidA'] not in taken and c.get('tidB') not in taken and in_span(c)), need - len(extra)))
                if len(extra) >= need: break
            print(f'  short on well-known songs: {len(extra) - before} cards filled with less-known ones')
        for c in extra: c['kind'] = 'filler'
        main += extra
        print(f'  pool gave {len(main) - len(extra)} cards; {len(extra)} filler')
    write_report(r, why, len(songs), sum(c.get('kind') == 'filler' for c in main))
    key = (lambda c: c['kind']) if r.get('filler') else (lambda c: (year_of(c) or 0) // 10) if r.get('any_genre') else (lambda c: c['fam'])
    deck = arrange(main, key)[:TOTAL]
    return finish(deck, r)

def finish(deck, r):
    """The finished cards as deck records, with the report of what was picked."""
    for c in deck: year_of(c)
    J.save_cache()
    cut = sorted(c['score'] for c in deck)[int(len(deck) * 0.8)]
    recs = [{'titleA': clean(c['A']['Name']), 'titleB': clean(c['B']['Name']), 'artistA': clean(c['A']['Artist']),
             'artistB': None if clean(c['B']['Artist']).lower() == clean(c['A']['Artist']).lower() else clean(c['B']['Artist']),
             'genre': c['A'].get('Genre') or '', 'year': c['year'], 'fmtA': fmt(c['A']), 'fmtB': fmt(c['B']),
             'hit': c['score'] >= cut, 'xmas': is_xmas(c['A'], r) or is_xmas(c['B'], r), 'label': '', 'placeholder': False}
            | ({'filler': True} if c.get('kind') == 'filler' else {}) | ({'also': True} if c.get('also') else {}) for c in deck]
    print('  families', dict(collections.Counter(c['fam'] for c in deck)))
    print('  decades', sorted(collections.Counter((x['year'] or 0) // 10 * 10 for x in recs).items()))
    print('  artists with 2+ cards:', {a: n for a, n in collections.Counter(x['artistA'] for x in recs).items() if n > 1})
    for i, (x, c) in enumerate(zip(recs, deck)):
        L, s = LETTERS[i // 5], i % 5
        print(f"  {L}{s*2+1}/{L}{s*2+2} [{c.get('kind','')[:1]}{c['fam'][:5]:5s}] {x['artistA']}: \"{x['titleA']}\" ({listens(c['A']):,}) / \"{x['titleB']}\" {x['year']}{' HIT' if x['hit'] else ''}")
    return recs

# ---------- version 2 recipes: a source other than the whole library, or a ranking other than popularity ----------
def rnd(seed, key):
    """A fixed pseudo-random number from 0 to 1 for this seed and key: the same seed always gives the same draw."""
    return int(hashlib.sha1(f'{seed}:{key}'.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF

def scorer(mode, seed):
    """Song -> number, for a ranking. The popularity term is small: it only ever settles ties between equal songs."""
    pop = lambda t: min(0.9, math.log10(1 + listens(t)) / 10) * 0.1
    if mode == 'stars':
        return lambda tid, t: (10 if t.get('Starred') else 0) + t.get('Rating', 0) + min(0.4, math.log2(1 + t.get('Plays', 0)) / 25) + pop(t)
    if mode == 'plays': return lambda tid, t: math.log2(1 + t.get('Plays', 0)) + pop(t)
    if mode == 'random': return lambda tid, t: rnd(seed, tid)
    return score

def source_ids(r):
    """The set of song ids a source allows, or None for the whole library. Stops with a plain message if the source is empty."""
    s = r['source']
    if s['type'] == 'playlists': return playlist_ids(s['playlists'], r)
    if s['type'] == 'starred': ids, what = {i for i, t in T.items() if t.get('Starred')}, 'starred songs'
    elif s['type'] == 'rating': ids, what = {i for i, t in T.items() if t.get('Rating', 0) >= s['min_rating']}, f"songs rated {s['min_rating']} stars or more"
    else: return None
    if not ids: sys.exit(f"{r['name']}: no {what} were found for this account. " + ' '.join(J.NOTES))
    return ids

def playlist_ids(names, r):
    if (DB or '').lower().endswith('.xml'): sys.exit(f"{r['name']}: playlists are read from Navidrome, and this library is not a Navidrome database.")
    lists = J.navidrome_playlists(DB)
    folded = {n.casefold(): n for n in lists}
    ids, missing = [], []
    for n in names:
        real = n if n in lists else folded.get(n.casefold())
        if real: ids += lists[real]['songs']
        else: missing.append(n)
    if missing: sys.exit(f"{r['name']}: no playlist called {', '.join(repr(m) for m in missing)}. Navidrome has: {', '.join(sorted(lists)) or 'none'}.")
    return set(ids)

def v2_cards(songs, sc, split=True):
    """Cards from songs. An artist's songs pair up, best first; with `split`, the odd ones left over share a strip with another artist's
    (a split card, marked 'split'). Returns (cards, a song left over or None)."""
    byart = collections.defaultdict(list)
    for tid, t in songs: byart[J.artist_key(t)].append((tid, t))
    pairs, singles = [], []
    for items in byart.values():
        seen, uniq = set(), []
        for x in sorted(items, key=lambda x: (sc(*x), not J.BAD.search(x[1]['Name']), rnd('tie', x[0])), reverse=True):
            n = J.norm(x[1]['Name'])
            if n not in seen: seen.add(n); uniq.append(x)
        pairs += zip(uniq[0::2], uniq[1::2])
        if len(uniq) % 2: singles.append(uniq[-1])
    singles.sort(key=lambda x: (sc(*x), rnd('tie', x[0])), reverse=True)
    mixed = list(zip(singles[0::2], singles[1::2])) if split else []
    spare = singles[-1] if split and len(singles) % 2 else None
    mk = lambda ps, sp: [{'fam': J.family(A.get('Genre')) or 'other', 'score': sc(ta, A) + sc(tb, B), 'artists': {J.artist_key(A), J.artist_key(B)},
                          'A': A, 'B': B, 'tidA': ta, 'tidB': tb, 'split': sp} for (ta, A), (tb, B) in ps]
    return mk(pairs, False) + mk(mixed, True), spare

def fill_cards(songs, need, sc, per_artist, avoid):
    """The best `need` cards from these songs, an artist on at most `per_artist` of them, new artists (not in `avoid`) first."""
    cards, _ = v2_cards(songs, sc, split=SPLIT_FILL)
    cards.sort(key=lambda c: -c['score'])
    out, taken, n = [], set(), collections.Counter()
    for stay_clear in (True, False):
        for c in cards:
            if len(out) >= need: break
            if id(c) in taken or any(n[a] >= per_artist for a in c['artists']) or (stay_clear and c['artists'] & avoid): continue
            out.append(c); taken.add(id(c)); n.update(c['artists'])
    return out

SPLIT_FILL = True                                           # may a fill use two-artist cards? (the recipe's split_cards is not false)

class ShortSource(SystemExit):
    """The source gave too few cards and the recipe does not say what to do. The deck-building screen turns this into a question."""
    def __init__(self, have, total, message):
        super().__init__(message); self.have, self.total = have, total

SIMILAR = {1: 'by the same artists', 1.5: 'by artists the listeners also play', 2: 'same genre and decade', 3: 'same decade', 4: 'same genre', 5: 'anything left'}

def fill_short(r, main, total, seed, sc):
    """The source gave too few cards for the deck: do what the recipe's "short" says. Returns (cards, deck size)."""
    short, have = r['short'], len(main)
    need = total - have
    what = f"{r['name']}: the source gives only {have} cards ({have * 2} songs) for a deck of {total}."
    if short in ('filler', 'ask'):
        raise ShortSource(have, total, f'{what} Say what to do about it: "short" can be "round" (a smaller deck), "random", "similar" or "playlists" (top up from others).')
    if short == 'round':
        size = have // 10 * 10
        if size < 20: sys.exit(f'{what} Rounded down to whole pages that is {size} cards, under the minimum of 20 (one spread, 40 songs): it needs filling, with "random", "similar" or "playlists".')
        print(f'  short source: {have} cards; rounded down to {size} cards ({size // 10} pages), leaving out the {have - size} lowest')
        return main[:size], size
    used = {x for c in main for x in (c['tidA'], c['tidB'])}
    arts = set().union(*[c['artists'] for c in main]) if main else set()
    fr = {**r, 'min_listens': 0, 'any_genre': True}                  # the recipe's own filters still apply to the fill
    counts = {}
    if short == 'random':
        songs = [x for x in pool(fr) if x[0] not in used]
        extra = fill_cards(songs, need, scorer('random', seed), 1, arts)
        counts['random'] = len(extra)
    elif short == 'playlists':
        ids = playlist_ids(r['short_playlists'], r)
        songs = [x for x in pool(fr, only=ids) if x[0] not in used]
        extra = fill_cards(songs, need, sc, 99, set())
        counts['from ' + ' and '.join(r['short_playlists'])] = len(extra)
    else:                                                            # similar, nearest first
        src = [c[k] for c in main for k in ('A', 'B')]
        genres = {(t.get('Genre') or '').lower() for t in src} - {''}
        decs = {t['Year'] // 10 for t in src if t.get('Year')}
        near = similar_scores(src) if similar.enabled() else {}
        def tier(t):
            if J.artist_key(t) in near and J.artist_key(t) not in arts: return 1.5
            g, d = (t.get('Genre') or '').lower(), (t['Year'] // 10 if t.get('Year') else None)
            gm, dm = g in genres, d in decs
            return 1 if J.artist_key(t) in arts else 2 if gm and dm else 3 if dm else 4 if gm else 5
        by = collections.defaultdict(list)
        for x in pool(fr):
            if x[0] not in used: by[tier(x[1])].append(x)
        sim = lambda tid, t: score(tid, t) + 0.001 * rnd(seed, tid)
        extra = []
        for k in sorted(by):
            if len(extra) >= need: break
            rank = (lambda tid, t: near[J.artist_key(t)] + 0.001 * score(tid, t)) if k == 1.5 else sim
            got = fill_cards(by[k], need - len(extra), rank, 3 if k == 1 else 1, set() if k == 1 else arts | set().union(*[c['artists'] for c in extra]) if extra else arts)
            for c in got: c['tier'], c['also'] = SIMILAR[k], k == 1.5
            if got: counts[SIMILAR[k]] = len(got)
            extra += got
    if len(extra) < need:
        sys.exit(f'{what} Filling it with "{short}" found only {len(extra)} of the {need} cards missing.')
    for c in extra: c['kind'] = 'filler'
    print(f'  short source: {have} cards of {total}; filled {need} ({short}): ' + ', '.join(f'{n} {k}' for k, n in counts.items()))
    return main + extra, total

def spread(cards):
    """In the order given, but an artist is never within GAP cards of themself."""
    left, out = list(cards), []
    while left:
        near = set().union(*[c['artists'] for c in out[-GAP:]]) if out else set()
        out.append(left.pop(next((i for i, c in enumerate(left) if not c['artists'] & near), 0)))
    return out

def build_sources(r):
    total, src = r['cards'], r['source']
    seed = r['seed'] if r['seed'] is not None else random.randrange(1, 10 ** 6)
    EXTRA['seed'] = seed
    sc = scorer(r['rank'], seed)
    only = source_ids(r)
    why = collections.Counter()
    songs = pool({**r, 'min_listens': 0, 'any_genre': True}, only=only, why=why)
    if only is not None:
        gone = len(only) - sum(1 for i in only if i in T)
        if gone: why['song no longer in the library'] += gone
    mode = r.get('split_cards', 'auto')                              # two-artist (split) cards: auto = only to fill a deck that would otherwise be short
    global SPLIT_FILL
    SPLIT_FILL = mode is not False
    def make(split):
        cs, sp = v2_cards(songs, sc, split=split)
        if r.get('years'):
            lo, hi = r['years']
            cs = [c for c in cs if year_of(c) and lo <= year_of(c) <= hi]
        return cs, sp
    if LOOKUP and not QUICK and r['rank'] == 'popularity': lookup_missing(songs, True)     # popularity ranks the deck: look up the artists the cache does not know
    cards, spare = make(mode is True)
    if mode == 'auto' and len(cards) < total:
        cards, spare = make(True)
    nsplit = sum(1 for c in cards if c.get('split'))
    print(f"  source: {len(songs)} songs usable of {len(only) if only is not None else len(T)}; {len(cards)} cards" + (f" ({nsplit} two-artist)" if nsplit else '') + (' (1 song left over)' if spare else ''))
    cap = r.get('max_per_artist') or (None if src['type'] == 'playlists' else 3)      # a playlist keeps every song; elsewhere no artist takes over
    ranked = sorted(cards, key=lambda c: (c.get('split', False) and mode == 'auto', -c['score']))      # in auto mode two-artist cards come last: only when needed
    main, n = [], collections.Counter()
    for c in ranked:
        if len(main) >= total: break
        if cap and any(n[a] >= cap for a in c['artists']): continue
        main.append(c); n.update(c['artists'])
    if len(main) < total:                                           # the cap only matters when there is a choice
        have = {id(c) for c in main}
        main += [c for c in ranked if id(c) not in have][:total - len(main)]
    for c in main: c['kind'] = 'main'
    if len(main) < total: main, total = fill_short(r, main, total, seed, sc)
    deck = spread(sorted(main, key=lambda c: rnd(seed, c['tidA']))) if src['type'] == 'playlists' else arrange(main, lambda c: c['kind'])
    write_report(r, why, len(songs), sum(c.get('kind') == 'filler' for c in deck[:total]))
    return finish(deck[:total], r)

def preview(path):
    """Build one recipe file in memory and print the answer as JSON on stdout (the chatter goes to stderr). Nothing is written."""
    real, sys.stdout = sys.stdout, sys.stderr
    J.save_cache = lambda: None                                   # a preview leaves the look-up cache as it was
    def answer(obj): real.write(json.dumps(obj, ensure_ascii=False)); real.flush()
    r, problems, notes = R.load(path)
    if problems: return answer({'ok': False, 'problems': problems})
    try:
        load(args[0] if args else J.NAVIDROME_DB)
        recs = build(r)
    except ShortSource as e: return answer({'ok': False, 'problems': [str(e.code)], 'short': {'have': e.have, 'total': e.total}})
    except SystemExit as e: return answer({'ok': False, 'problems': [str(e.code)]})
    answer({'ok': True, 'id': r['id'], 'name': r['name'], 'about': R.describe(r), 'cards': len(recs), 'letters': LETTERS[:len(recs) // 5],
            'records': recs, 'warnings': notes, **EXTRA})

def main():
    if PREVIEW: return preview(PREVIEW)
    global LOOKUP
    if LOOKUP and not J.token():
        print('note: no ListenBrainz token, so no new popularity lookups; songs rank by popularity already looked up, then by your own plays, ratings and what you own.')
        LOOKUP = False
    load(args[0] if args else J.NAVIDROME_DB)
    if LOOKUP: J.lookup_popularity(list(T.values()), 300 if QUICK else None); _best.clear()
    recipes, trouble = [], []
    for rid, f in J.config.recipes().items():
        r, problems, notes = R.load(f)
        if ONLY and ONLY not in (rid, r.get('id')): continue             # only the recipe asked for is checked and built
        for n in notes: print('note:', n)
        trouble += problems
        recipes.append(r)
    if trouble: sys.exit('These recipes cannot be built:\n  ' + '\n  '.join(trouble))
    recipes.sort(key=lambda r: r.get('order', 99))
    index = []
    if QUICK: recipes = recipes[:1]
    for r in recipes:
        if ONLY and r['id'] != ONLY: continue
        recs = build(r)
        if len(recs) != r['cards'] and not (r['short'] == 'round' and len(recs) % 10 == 0 and len(recs) >= 20):
            sys.exit(f"{r['id']}: only {len(recs)} cards of the {r['cards']} a deck needs. The library is too small or too thin for it: "
                     "run  python3 -I jukebox/tools/check_library.py  to see what is missing.")
        index.append({'id': r['id'], 'name': r['name'], 'blurb': r.get('blurb', ''), 'order': r.get('order', 99)})
        if not REPORT:
            put_json(os.path.join(OUT_DIR, r['id'] + '.json'),
                     {'id': r['id'], 'name': r['name'], 'blurb': r.get('blurb', ''), 'letters': LETTERS[:len(recs) // 5], 'records': recs, **EXTRA}, ensure_ascii=False, indent=1)
    if not REPORT and not ONLY:
        if QUICK: print('\nA first deck only. Run the full build (build_decks.py --lookup) for the rest.')
        put_json(os.path.join(OUT_DIR, 'index.json'), {'default': recipes[0]['id'], 'decks': index}, indent=1)
        print('\nwrote', len(index), 'decks and decks/index.json')


if __name__ == '__main__':
    main()
