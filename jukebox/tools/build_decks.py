"""Build one deck recipe into data/decks/<id>.json, or preview a recipe.

Every deck is built the same way: the songs of the recipe's source that pass its filters, paired into cards (an A-side and a B-side),
the best of them by the recipe's ranking, topped up the way the recipe says if they are too few, then spread over the pages. A deck is up
to 240 cards (48 letters x 5: A-Z without I and O, then AA-ZZ). recipes/README.md lists what a recipe can say.
A song's year is the original release date in its tags; for songs from collections, or with no original date, it is the earliest the library
or a past lookup gives (years.py asks MusicBrainz in the background). Next to the deck goes its track map, data/tracks/<id>.json: which file each code plays.

The service runs this:
  build_decks.py ID [--lookup | --quick]     build one deck, install it and put it on the deck list
  build_decks.py ID --lookup --if-installed  the same, in the background after a quick build: only if the deck is still installed
  build_decks.py --preview=FILE              try a recipe file: JSON on stdout, nothing written
--lookup fetches popularity for pool artists not cached yet (needs the token). --quick looks up only the 300 artists with the
most songs (minutes, not an hour), for a first deck. Nothing is written until the deck is complete, so a failed build leaves the old deck
working; the playback service notices the new files by itself.
"""
import sys, os, re, math, json, collections, hashlib, random
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jukelib as J
import sidedb
import similar
import audiomuse
import recipe as R

ROOT = os.path.join(HERE, '..')
args = [a for a in sys.argv[1:] if not a.startswith('--')]
QUICK = '--quick' in sys.argv
LOOKUP = '--lookup' in sys.argv or QUICK
PREVIEW = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--preview=')), None)   # a recipe file to try: nothing is written
DATA = os.path.join(ROOT, 'data')                              # decks/ and tracks/ go in here


def write(path, text):
    """Write a file in one step (temp file, then rename), so the playback service never reads half a deck."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f: f.write(text)
    os.replace(path + '.tmp', path)

def put_deck(folder, deck, tracks):
    """Save a deck and its track map. The map carries the fingerprint of the deck file it belongs to, and the playback service refuses
    a map for another version, so a rebuilt deck never plays songs from an old map. Map first, deck second."""
    text = json.dumps(deck, ensure_ascii=False, indent=1)
    write(os.path.join(folder, 'tracks', deck['id'] + '.json'),
          json.dumps({'deck': deck['id'], 'stamp': hashlib.sha1(text.encode()).hexdigest(), 'tracks': tracks}, ensure_ascii=False, indent=1))
    write(os.path.join(folder, 'decks', deck['id'] + '.json'), text)

BASE = list('ABCDEFGHJKLMNPQRSTUVWXYZ')                     # A-Z without I and O
LETTERS = BASE + [L + L for L in BASE]                    # then AA, BB ... ZZ: 48 columns of 5 cards = 480 songs
TOTAL, GAP = len(LETTERS) * 5, 8                                # cards, same-artist spacing
MIN_LISTENS, POP_MODE, POP_INFO = 0, 'none', {}                # how many listens count as well known; set by load() from the library itself
DB = None                                                    # the library file, set by load()
EXTRA = {}                                                   # what the last deck wants saved in its file (the seed)
NEVER, BLOCKED_SONGS = set(), set()                          # artist keys and songs blocked from every deck (see blocklist.py)
BLOCK_FILE = sidedb.PATH
# (artist, A-side) -> year, where the lookups get it wrong
YEAR_FIX = {(a, t): y for a, t, y in J.config.personal('year_fixes.json', [])}
T, ok, FAM_NAMES, POP = {}, None, {}, {}
def load(library):
    global T, ok, FAM_NAMES, POP, DB
    DB = library
    _best.clear()
    T, ok = J.load_library(library)
    FAM_NAMES = J.artist_names(T, ok)
    POP = J.cache()['artists']
    _depth.clear(); set_floor(); load_blocks()

# Songs 86'd on the iPad (tools/eighty_six.py): {deck id: [[artist, title], ...]}. They stay out of that deck through rebuilds.
BANNED_FILE = os.path.join(ROOT, 'data', '86.json')
BANNED = set()
def song_key(artist, title): return (J.norm(clean(artist)), J.norm(clean(title)))
def banned_for(deck_id):
    try: return {song_key(a, t) for a, t in json.load(open(BANNED_FILE, encoding='utf-8')).get(deck_id, [])}
    except FileNotFoundError: return set()

def aname(t): return FAM_NAMES.get(J.artist_key(t), (J.spelling(t),))[0]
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

def set_floor():
    """What counts as well known: the top 40% of the library's own songs that have popularity data. With under 5% of songs having data
    there is nothing to measure, so songs rank by the library's own signals."""
    global MIN_LISTENS, POP_MODE, POP_INFO
    music = [t for i, t in T.items() if ok(i, t)]
    vals = sorted(v for v in (listens(t) for t in music) if v > 0)
    if len(vals) < 0.05 * max(1, len(music)): MIN_LISTENS, POP_MODE = 0, 'none'
    else: MIN_LISTENS, POP_MODE = vals[int(.60 * (len(vals) - 1))], 'percentile'
    POP_INFO = {'mode': POP_MODE, 'songs': len(music), 'with_data': len(vals)}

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
    if L > 0: return 2.0 * math.log10(1 + L)
    return own_signal(t)

def below(t, floor):
    """Is this song less known than this? A song with no popularity data cannot be measured, so it passes."""
    L = listens(t)
    return 0 < L < floor

def clean(s):
    # drop version noise from titles: (Remastered 2002), (single version), (12" version) ...
    s = re.sub(r'\s*[\(\[][^)\]]*(remaster|single|version|mono|stereo|a-side|b-side|\bedit\b|\d{4} mix)[^)\]]*[\)\]]', '', s, flags=re.I)
    return re.sub(r'\s+', ' ', s).strip()
def fmt(t):
    k = t.get('Kind') or ''
    kind = 'ALAC' if 'Apple Lossless' in k else 'MP3' if 'MPEG' in k else 'AAC' if 'AAC' in k else 'AIFF' if 'AIFF' in k else 'WAV' if 'WAV' in k else k.split()[0]
    return f"{kind} {t['Bit Rate']}" if t.get('Bit Rate') else kind

def rx(s): return re.compile(s, re.I) if s else None

# A Christmas song: by genre. The holiday deck also goes by the title and album words its recipe
# looks for; elsewhere words alone would catch songs like Three Dog Night's Joy to the World.
_holiday = J.config.recipes().get('holiday-cheer')
XMAS = rx(json.load(open(_holiday)).get('text')) if _holiday else None
def is_xmas(t, recipe):
    if t.get('Holiday') or J.CHRISTMAS.search(t.get('Genre') or ''): return True
    return bool(recipe.get('allow_genre') and XMAS and XMAS.search(t['Name'] + ' ' + (t.get('Album') or '')))

# ---------- the pool of songs a recipe may draw from ----------
def pool(r, exclude_artists=frozenset(), only=None, why=None):
    """The songs a recipe may draw from. `why`, if given, is a Counter that gets the reason each song left out was left out."""
    gx, tx, ex = rx(r.get('genre')), rx(r.get('text')), rx(r.get('exclude_genre'))
    gax = rx(r.get('genre_any'))                                        # matched against every genre of a song, not only its first
    allow, bad_artists = rx(r.get('allow_genre')), {a.lower() for a in r.get('exclude_artist', [])}
    lo = (r.get('years') or [0])[0]
    out = []
    def no(reason):
        if why is not None: why[reason] += 1
    for tid, t in T.items():
        if only is not None and tid not in only: continue                # a source other than the whole library
        if not ok(tid, t, allow):
            no('a genre the settings keep off (Christmas and holiday by default)' if J.SKIPGENRE.search((t.get('Genre') or '') + ('; holiday' if t.get('Holiday') else '')) else 'no title or artist'); continue
        if J.artist_key(t) in NEVER: no('artist blocked from every deck'); continue
        if BLOCKED_SONGS and song_key(t['Artist'], t['Name']) in BLOCKED_SONGS: no('song blocked from every deck'); continue
        if J.artist_key(t) in exclude_artists: no('artist already on the deck'); continue
        g = t.get('Genre') or ''
        if t.get('Holiday') and not J.CHRISTMAS.search(g): g += '; holiday'     # so the holiday deck finds it
        if ex and ex.search(g): no('genre the recipe excludes'); continue
        if BANNED and song_key(t['Artist'], t['Name']) in BANNED: no("taken off with 86"); continue
        if J.spelling(t).lower() in bad_artists: no('artist the recipe excludes'); continue
        if gx or tx or gax:
            if not ((gx and gx.search(g)) or (gax and any(gax.search(x) for x in (t.get('Genres') or [g]) + (['holiday'] if t.get('Holiday') else []))) or (tx and tx.search(t['Name'] + ' ' + (t.get('Album') or '')))):
                no('no genre tag' if not g and (gx or gax) and not tx else "outside the recipe's genre or words"); continue
        elif g and not J.genre_key(g): no('a genre that is not music (podcast, spoken word, sound effects)'); continue      # unless the recipe asks for it by name
        if lo and t.get('Year') and t['Year'] < lo: no('before the first year'); continue            # a true year is never later than the tag year, so this is safe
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

def write_report(why, used, filler):
    """What this deck left out and why. Printed, and saved in the deck file."""
    h = health()
    rep = {'library': h, 'left_out': dict(why.most_common()), 'songs_considered': used, 'filler_cards': filler}
    EXTRA['report'] = rep
    pct = lambda k: f"{h[k]:,} ({h[k] * 100 // max(1, h['songs'])}%)"
    print(f"  report: {h['songs']:,} songs count as music; no genre {pct('no genre')}, no year {pct('no year')}, no MusicBrainz id {pct('no MusicBrainz id')}")
    print(f"          {used:,} songs could go on this deck" + (f"; {filler} cards were filler" if filler else ''))
    for k, n in why.most_common(): print(f"          left out: {n:,} {k}")

def lookup_missing(songs, split):
    """Fetch popularity for the pool's artists that are not cached. An artist with one song here can rarely fill a strip, so only with `split`."""
    by = collections.defaultdict(list)
    for tid, t in songs:
        if not t.get('ArtistMbid'): by[aname(t)].append(t['Name'])      # the rest are looked up by id, all at once
    todo = [(n, v) for n, v in by.items() if n not in POP and (len(v) >= 2 or split)]
    print(f'  looking up {len(todo)} artists...', flush=True)
    for i, (n, titles) in enumerate(todo):
        POP[n] = J.artist_popularity(n, titles)
        if i % 20 == 19: J.save_cache(); print(f'    {i + 1} of {len(todo)} artists', flush=True)
    J.save_cache()

# ---------- cards ----------
def card(x, y, sc, **extra):
    """A card from two (song id, song) pairs: x is the A-side, y the B-side."""
    (ta, A), (tb, B) = x, y
    return {'genre': J.genre_key(A.get('Genre')) or 'other', 'score': sc(ta, A) + sc(tb, B), 'artists': {J.artist_key(A), J.artist_key(B)},
            'A': A, 'B': B, 'tidA': ta, 'tidB': tb, **extra}

def rnd(seed, key):
    """A fixed pseudo-random number from 0 to 1 for this seed and key: the same seed always gives the same draw."""
    return int(hashlib.sha1(f'{seed}:{key}'.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF

def make_cards(songs, sc, split=True):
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
    return [card(x, y, sc, split=False) for x, y in pairs] + [card(x, y, sc, split=True) for x, y in mixed], spare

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


def settled_year(A):
    """The year when the song's own tags give an original date that can be trusted, else None."""
    return A.get('First') or (tagged_year(A) if A.get('Collection') else None)

def year_keys(A):
    """Where the saved answers about this song are kept: its recording's first release, and its album's."""
    return f"rec|{aname(A)}|{clean(A['Name'])}", f"rg|{clean(A.get('Album Artist') or A['Artist'])}|{A.get('Album') or ''}"

def song_year(A):
    """Earliest believable year from what is at hand (tags, the library, past lookups): reissues and compilations only ever push a year
    later, so take the minimum. Nothing is asked here: years.py looks years up in the background and corrects the decks."""
    fixed, seen, own = YEAR_FIX.get((clean(A['Artist']), clean(A['Name']))), earliest_in_library(A), settled_year(A)
    if fixed or own: return fixed or min(own, seen or own)
    saved = J.cache()['years']
    return min((y for y in (tagged_year(A), seen, *(saved.get(k) for k in year_keys(A))) if y and 1900 <= y <= 2026), default=None)

def year_unsettled(A):
    """Is this song's year worth looking up: no trusted date in its tags, and not asked about before?"""
    return not settled_year(A) and year_keys(A)[0] not in J.cache()['years']

def look_up_year(A):
    J.recording_year(aname(A), clean(A['Name']), A.get('ArtistMbid'))
    J.first_year(clean(A.get('Album Artist') or A['Artist']), A.get('Album') or '')

def year_of(c):
    if 'year' not in c: c['year'] = song_year(c['A'])
    return c['year']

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
    if years: mine = [x for x in mine if years[0] <= (song_year(x[1]) or 0) <= years[1]]
    cards, seen = [], set()
    for c in sorted(make_cards(mine, score, split=False)[0], key=lambda c: -c['score']):      # an artist's best card
        if not c['artists'] & seen and not below(c['A'], floor): cards.append(c); seen |= c['artists']
    closeness = lambda c: max(near.get(a, 0) for a in c['artists'])
    return sorted(cards, key=lambda c: (-closeness(c), -c['score']))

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
def record(c, r):
    """A card as the deck file holds it. Its songs' files go in the track map."""
    A, B = c['A'], c['B']
    a, b = clean(A['Artist']), clean(B['Artist'])
    return {'titleA': clean(A['Name']), 'titleB': clean(B['Name']), 'artistA': a, 'artistB': None if b.lower() == a.lower() else b,
            'genre': A.get('Genre') or '', 'year': year_of(c), 'fmtA': fmt(A), 'fmtB': fmt(B), 'hit': False,
            'xmas': is_xmas(A, r) or is_xmas(B, r), 'label': '', 'placeholder': False}

def track(tid):
    """What a code plays: the song's id and file in the library, with enough to recognize it by."""
    t = T[tid]
    return {'id': tid, 'path': t['Path'], 'duration': t['Duration'], 'title': clean(t['Name']), 'artist': clean(t['Artist']), 'recording': t.get('Recording')}

def codes(letters, index):
    """The two codes of the card at this place on the deck."""
    return [f'{letters[index // 5]}{index % 5 * 2 + side}' for side in (1, 2)]

def finish(deck, r):
    """The finished cards as (deck records, track map), with the report of what was picked."""
    for c in deck: year_of(c)
    J.save_cache()
    cut = sorted(c['score'] for c in deck)[int(len(deck) * 0.8)]
    recs = [record(c, r) | {'hit': c['score'] >= cut} | ({'filler': True} if c['kind'] == 'filler' else {}) | ({'also': True} if c.get('also') else {}) for c in deck]
    tracks = {code: track(tid) for i, c in enumerate(deck) for code, tid in zip(codes(LETTERS, i), (c['tidA'], c['tidB']))}
    print('  genres', dict(collections.Counter(c['genre'] for c in deck)))
    print('  decades', sorted(collections.Counter((x['year'] or 0) // 10 * 10 for x in recs).items()))
    print('  artists with 2+ cards:', {a: n for a, n in collections.Counter(x['artistA'] for x in recs).items() if n > 1})
    for i, (x, c) in enumerate(zip(recs, deck)):
        L, s = LETTERS[i // 5], i % 5
        print(f"  {L}{s*2+1}/{L}{s*2+2} [{c.get('kind','')[:1]}{c['genre'][:5]:5s}] {x['artistA']}: \"{x['titleA']}\" ({listens(c['A']):,}) / \"{x['titleB']}\" {x['year']}{' HIT' if x['hit'] else ''}")
    return recs, tracks

def scorer(mode, seed):
    """Song -> number, for a ranking. The popularity term is small: it only ever settles ties between equal songs."""
    pop = lambda t: min(0.9, math.log10(1 + listens(t)) / 10) * 0.1
    if mode == 'stars':
        return lambda tid, t: (10 if t.get('Starred') else 0) + t.get('Rating', 0) + min(0.4, math.log2(1 + t.get('Plays', 0)) / 25) + pop(t)
    if mode == 'plays': return lambda tid, t: math.log2(1 + t.get('Plays', 0)) + pop(t)
    if mode == 'random': return lambda tid, t: rnd(seed, tid)
    return score

def source_ids(r, prefer_saved=False):
    """The set of song ids a source allows, or None for the whole library. Stops with a plain message if the source is empty.
    A source that goes by sound gives {song id: its place, 0 the closest match} instead: see closest()."""
    s = r['source']
    if s['type'] in R.BY_SOUND: return sound_ids(r, prefer_saved)
    if s['type'] == 'playlists': return playlist_ids(s['playlists'], r)
    if s['type'] == 'starred': ids, what = {i for i, t in T.items() if t.get('Starred')}, 'starred songs'
    elif s['type'] == 'rating': ids, what = {i for i, t in T.items() if t.get('Rating', 0) >= s['min_rating']}, f"songs rated {s['min_rating']} stars or more"
    else: return None
    if not ids: sys.exit(f"{r['name']}: no {what} were found for this account. " + ' '.join(J.NOTES))
    return ids

def sound_ids(r, prefer_saved=False):
    """Every song AudioMuse gave for a mood, or for songs to sound like, with its place."""
    s, seeds = r['source'], []
    if s.get('song'):
        want = song_key(s['song']['artist'], s['song']['title'])
        now = s['song']['id'] if s['song']['id'] in T else next((i for i, t in T.items() if song_key(t['Artist'], t['Name']) == want), None)
        if not now: sys.exit(f"{r['name']}: \"{s['song']['title']}\" is no longer in the library.")
        seeds = [now]
    elif s['type'] == 'like': seeds = audiomuse.speak_for(playlist_ids(s['playlists'], r))
    if s['type'] == 'like' and not seeds: sys.exit(f"{r['name']}: there are no songs in {' or '.join(s['playlists'])} to go by.")
    try: got = audiomuse.ranked(s, seeds, keep=not PREVIEW, prefer_saved=prefer_saved)
    except audiomuse.AudioMuseError as e: sys.exit(f"{r['name']}: {e}")
    if s.get('song'): got = seeds + [i for i in got if i != seeds[0]]           # the song itself belongs on its deck
    return {i: place for place, i in enumerate(got)}

SOUND_FEWEST, SOUND_PER_CARD, SOUND_MOST = 400, 8, 0.25
def sound_reach(cards): return max(SOUND_FEWEST, cards * SOUND_PER_CARD)

def closest(songs, places, n):
    """The n of these songs that match the sound best. AudioMuse places nearly the whole library, so a deck takes only the near end,
    counted after the recipe's filters: a mood within one genre is the nearest songs of that genre."""
    return sorted(songs, key=lambda x: places[x[0]])[:n]

def playlist_ids(names, r):
    lists = J.navidrome_playlists(DB)
    folded = {n.casefold(): n for n in lists}
    ids, missing = [], []
    for n in names:
        real = n if n in lists else folded.get(n.casefold())
        if real: ids += lists[real]['songs']
        else: missing.append(n)
    if missing: sys.exit(f"{r['name']}: no playlist called {', '.join(repr(m) for m in missing)}. Navidrome has: {', '.join(sorted(lists)) or 'none'}.")
    return set(ids)

def in_years(c, r):
    span = r.get('years')
    return not span or bool(year_of(c) and span[0] <= year_of(c) <= span[1])

def take(cards, need, r, cap=None, avoid=frozenset(), decades=None):
    """The best `need` of these cards: the recipe's years only, an artist on at most `cap` of them, no decade on more than `decades`. Limits
    other than the years only matter when there is a choice: if they leave the deck short, the cards they held back come next. Artists in
    `avoid` come last too."""
    out, left, n, dec = [], list(cards), collections.Counter(), collections.Counter()
    def fits(c, strict):
        if strict and (c['artists'] & avoid or (decades and dec[(year_of(c) or 0) // 10] >= decades)): return False
        return not cap or all(n[a] < cap for a in c['artists'])
    for strict in (True, False):
        held = []
        for c in left:
            if len(out) >= need: break
            if not fits(c, strict): held.append(c)
            elif in_years(c, r): out.append(c); n.update(c['artists']); dec[(year_of(c) or 0) // 10 if decades else 0] += 1
        left = held
    return out, left

class ShortSource(SystemExit):
    """The source gave too few cards and the recipe does not say what to do. The deck-building screen turns this into a question."""
    def __init__(self, have, total, message):
        super().__init__(message); self.have, self.total = have, total

FILL = {1: 'by the same artists', 1.5: 'by artists the listeners also play', 2: 'same genre and decade', 3: 'same decade', 4: 'same genre', 5: 'anything left'}

def fill_rules(r):
    """The filters a fill follows: the recipe's own, or for "filler" the ones it names there (the Holiday deck fills with pop and soul)."""
    if r['short'] != 'filler': return r
    return {k: r[k] for k in ('years', 'exclude_artist', 'exclude_genre') if r.get(k)}

def fill_short(r, main, total, seed, sc):
    """The source gave too few cards for the deck: do what the recipe's "short" says. Returns (cards, deck size)."""
    short, have = r['short'], len(main)
    need = total - have
    what = f"{r['name']}: the source gives only {have} cards ({have * 2} songs) for a deck of {total}."
    if short == 'ask':
        raise ShortSource(have, total, f'{what} Say what to do about it: "short" can be "round" (a smaller deck), "random", "similar" or "playlists" (top up from others).')
    if short == 'round':
        size = have // 10 * 10
        if size < 20: sys.exit(f'{what} Rounded down to whole pages that is {size} cards, under the minimum of 20 (one spread, 40 songs): it needs filling, with "random", "similar" or "playlists".')
        print(f'  short source: {have} cards; rounded down to {size} cards ({size // 10} pages), leaving out the {have - size} lowest')
        return main[:size], size
    key = lambda t: song_key(t['Artist'], t['Name'])                 # another copy of a song on the deck is the same song
    used = {key(c[k]) for c in main for k in 'AB'}
    arts = set().union(*[c['artists'] for c in main]) if main else set()
    only = playlist_ids(r['short_playlists'], r) if short == 'playlists' else None
    songs = [x for x in pool(fill_rules(r), only=only) if key(x[1]) not in used]
    extra, counts = [], {}
    def add(songs, rank, cap, avoid, label):
        cards, _ = make_cards(songs, rank, split=r.get('split_cards') is not False)
        got, _ = take(sorted(cards, key=lambda c: -c['score']), need - len(extra), r, cap, avoid)
        if got: counts[label] = counts.get(label, 0) + len(got)
        extra.extend(got)
        return got
    if short == 'random': add(songs, scorer('random', seed), 1, arts, 'random')
    elif short == 'playlists': add(songs, sc, None, set(), 'from ' + ' and '.join(r['short_playlists']))
    else:                                                            # similar, or the recipe's own filler: nearest first
        src = [c[k] for c in main for k in ('A', 'B')]
        genres = {(t.get('Genre') or '').lower() for t in src} - {''}
        decs = {t['Year'] // 10 for t in src if t.get('Year')}
        near = similar_scores(src) if similar.enabled() else {}
        wanted = rx(r.get('filler', {}).get('genre'))
        def tier(t):
            g, new = (t.get('Genre') or '').lower(), J.artist_key(t) not in arts
            if short == 'filler' and wanted and not wanted.search(g): return 5
            if J.artist_key(t) in near and new: return 1.5
            if short == 'filler': return 4
            gm, dm = g in genres, bool(t.get('Year')) and t['Year'] // 10 in decs
            return 1 if not new else 2 if gm and dm else 3 if dm else 4 if gm else 5
        by = collections.defaultdict(list)
        for x in songs: by[tier(x[1])].append(x)
        # (tier, cards per artist), in order. Named filler gives its artists a second and third card before taking just anything
        for k, cap in ((1.5, 1), (4, 1), (4, 3), (5, 1)) if short == 'filler' else ((1, 3), (1.5, 1), (2, 1), (3, 1), (4, 1), (5, 1)):
            if len(extra) >= need: break
            rank = (lambda tid, t: near[J.artist_key(t)] + 0.001 * score(tid, t)) if k == 1.5 else (lambda tid, t: score(tid, t) + 0.001 * rnd(seed, tid))
            on = {key(c[k]) for c in extra for k in 'AB'}
            for c in add([x for x in by[k] if key(x[1]) not in on], rank, cap, set() if k == 1 else arts.union(*[c['artists'] for c in extra]), FILL[k]): c['also'] = k == 1.5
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

DEEP_SHARE = 0.25

def deep_cuts(main, songs, r, seed):
    """Give a quarter of the deck to less-known songs by artists already on it, chosen by the library's own signals (stars, ratings, plays,
    a high place on its album), in place of the lowest-ranked cards. An artist gets one deep cut."""
    used, arts = {song_key(c[k]['Artist'], c[k]['Name']) for c in main for k in 'AB'}, set().union(*[c['artists'] for c in main]) if main else set()
    less = [x for x in songs if J.artist_key(x[1]) in arts and song_key(x[1]['Artist'], x[1]['Name']) not in used and listens(x[1]) < max(MIN_LISTENS, 1)]
    cards, _ = make_cards(less, lambda tid, t: own_signal(t) + 0.001 * rnd(seed, tid), split=False)
    want = round(len(main) * DEEP_SHARE)
    deep, _ = take(sorted(cards, key=lambda c: -c['score']), want, r, cap=1)
    for c in deep: c['score'], c['deep'] = min(x['score'] for x in main) if main else 0, True       # placed among the deck, not ahead of it
    print(f'  deep cuts: {len(deep)} of {want} cards')
    return main[:len(main) - len(deep)] + deep

def limits(r):
    """How many cards an artist may have. A playlist keeps every song; elsewhere no artist takes over."""
    return r.get('max_per_artist') or (None if r['source']['type'] == 'playlists' else 3)

def build(r):
    """(deck records, track map) for one recipe."""
    global BANNED
    BANNED = banned_for(r['id'])
    EXTRA.clear()
    print(f"\n== {r['name']}", flush=True)
    total = r['cards']
    seed = EXTRA['seed'] = r['seed'] if r['seed'] is not None else random.randrange(1, 10 ** 6)
    sc, only, why = scorer(r['rank'], seed), source_ids(r), collections.Counter()
    songs = found = pool(r, only=only, why=why)
    by_sound = r['source']['type'] in R.BY_SOUND
    reach, most = sound_reach(total), max(sound_reach(total), int(len(T) * SOUND_MOST))
    if by_sound: songs = closest(found, only, reach)
    if only is not None:
        gone = len(only) - sum(1 for i in only if i in T)
        if gone: why['song no longer in the library'] += gone
    if LOOKUP and not QUICK and r['rank'] == 'popularity': lookup_missing(songs, r.get('split_cards') is True)     # popularity ranks the deck: look up the artists the cache does not know
    mode, cap = r.get('split_cards', 'auto'), limits(r)              # two-artist (split) cards: auto = only to fill a deck that would otherwise be short
    def choose(split, strict=False):
        cards, spare = make_cards(songs, sc, split)
        cards.sort(key=lambda c: (c['split'] and mode == 'auto', -c['score']))
        main, left = take(cards, total, r, cap, decades=r.get('decade_cap') and round(total * r['decade_cap']))
        if len(main) < total and not strict: main += [c for c in left if in_years(c, r)][:total - len(main)]      # the artist limit, too, only matters when there is a choice
        return main, spare
    while by_sound and len(songs) < min(len(found), most) and len(choose(mode is True, strict=True)[0]) < total:
        reach *= 2                                                   # too few to choose from: listen a little further out
        songs = closest(found, only, min(reach, most))
    if len(songs) < len(found): why['not close enough to the sound'] += len(found) - len(songs)
    main, spare = choose(mode is True)
    if mode == 'auto' and len(main) < total: main, spare = choose(True)
    if spare and len(main) < total:                                  # an odd song out still gets on, beside another song by its artist
        tid, t = spare
        others = [x for x in pool({'allow_genre': r.get('allow_genre')}) if J.artist_key(x[1]) == J.artist_key(t) and J.norm(x[1]['Name']) != J.norm(t['Name'])]
        c = others and card(spare, max(others, key=lambda x: sc(*x)), sc, split=False)
        if c and in_years(c, r): main.append(c)
    if r.get('deep_cuts') and r['rank'] == 'popularity': main = deep_cuts(main, songs, r, seed)
    for c in main: c['kind'] = 'main'
    print(f"  source: {len(songs)} songs usable of {len(T if only is None else only)}; {len(main)} cards ({sum(c['split'] for c in main)} two-artist)")
    if len(main) < total: main, total = fill_short(r, main, total, seed, sc)
    if r['source']['type'] == 'playlists': deck = spread(sorted(main, key=lambda c: rnd(seed, c['tidA'])))
    else: deck = arrange(main, (lambda c: (year_of(c) or 0) // 10) if r.get('decade_cap') else (lambda c: c['kind']))
    write_report(why, len(songs), sum(c['kind'] == 'filler' for c in deck))
    return finish(deck, r)

def preview(path):
    """Build one recipe file in memory and print the answer as JSON on stdout (the chatter goes to stderr). Nothing is written."""
    real, sys.stdout = sys.stdout, sys.stderr
    J.save_cache = lambda: None                                   # a preview leaves the look-up cache as it was
    def answer(obj): real.write(json.dumps(obj, ensure_ascii=False)); real.flush()
    r, problems, notes = R.load(path)
    if problems: return answer({'ok': False, 'problems': problems})
    try:
        load(J.NAVIDROME_DB)
        recs, _ = build(r)
    except ShortSource as e: return answer({'ok': False, 'problems': [str(e.code)], 'short': {'have': e.have, 'total': e.total}})
    except SystemExit as e: return answer({'ok': False, 'problems': [str(e.code)]})
    answer({'ok': True, 'id': r['id'], 'name': r['name'], 'about': R.describe(r), 'cards': len(recs), 'letters': LETTERS[:len(recs) // 5],
            'records': recs, 'warnings': notes, **EXTRA})

def list_deck(deck):
    """Put an installed deck on the list the screens and the service read, in its recipe's order."""
    path = os.path.join(DATA, 'decks', 'index.json')
    try:
        with open(path, encoding='utf-8') as f: index = json.load(f)
    except FileNotFoundError: index = {'default': deck['id'], 'decks': []}
    index['decks'] = sorted([d for d in index['decks'] if d['id'] != deck['id']] + [deck], key=lambda d: d['order'])
    write(path, json.dumps(index, indent=1))

def main():
    if PREVIEW: return preview(PREVIEW)
    global LOOKUP
    path = J.config.recipes().get(args[0] if args else '')
    if not path: sys.exit(f'No such recipe: {" ".join(args)}')
    r, problems, notes = R.load(path)
    for n in notes: print('note:', n)
    if problems: sys.exit('This recipe cannot be built:\n  ' + '\n  '.join(problems))
    if not J.sources.available(J.NAVIDROME_DB): sys.exit(f'No library: no Navidrome database at {J.NAVIDROME_DB}, and no music server set up.')
    if LOOKUP and not J.token():
        print('note: no ListenBrainz token, so no new popularity lookups; songs rank by popularity already looked up, then by your own plays, ratings and what you own.')
        LOOKUP = False
    load(J.NAVIDROME_DB)
    if LOOKUP: J.lookup_popularity(list(T.values()), 300 if QUICK else None); _best.clear()
    recs, tracks = build(r)
    if '--if-installed' in sys.argv and not os.path.exists(os.path.join(DATA, 'decks', r['id'] + '.json')): sys.exit('The deck was deleted meanwhile.')
    about = {'id': r['id'], 'name': r['name'], 'blurb': r.get('blurb', '')}
    put_deck(DATA, about | {'letters': LETTERS[:len(recs) // 5], 'records': recs, **EXTRA}, tracks)
    list_deck(about | {'order': r.get('order', 99)})
    print('done. The deck is ready; the volume is evened out in the background.')


if __name__ == '__main__':
    main()
