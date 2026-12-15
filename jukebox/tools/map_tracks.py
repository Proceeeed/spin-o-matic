#!/usr/bin/env python3 -I
"""Map every deck song to a Navidrome track (id + file path).

Run after Navidrome has scanned the library (and again after a deck rebuild):

  python3 -I tools/map_tracks.py [--db ~/HomeAssistant/navidrome/data/navidrome.db] [--only=deck-id] [--report]
                                 [--decks=DIR] [--out=DIR] [--prior=DIR]    (default: the live deck and track folders)

Reads Navidrome's SQLite database read-only,
matches each deck side on normalised artist + title, breaks ties with the format line
(e.g. "ALAC 811" = bit rate 811) and the record's year, and falls back to a close fuzzy
title match for the same artist. Writes data/tracks/<deck>.json:

  { "deck": "the-70s", "tracks": { "A1": {"id","path","duration","title","artist","how"} },
    "missing": { "B7": "Artist - Title" } }

`path` is relative to Navidrome's music folder (MUSIC_PATH in .env); the playback service
joins the two. Standard library only.
"""
import difflib, glob, hashlib, json, os, re, shutil, sqlite3, sys, tempfile, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config
import jukelib as J
ROOT = os.path.join(HERE, '..')
DECKS = os.path.join(ROOT, 'data', 'decks')
OUT = os.path.join(ROOT, 'data', 'tracks')
PER_COL = 5


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = s.replace('&', ' and ')
    s = re.sub(r'\b(feat|featuring|ft)\b\.?.*$', '', s)                  # drop "feat. X" tails
    s = re.sub(r'[\(\[][^\)\]]*(remaster|mix|version|edit|mono|stereo|live|bonus|single)[^\)\]]*[\)\]]', ' ', s)
    s = re.sub(r"[^a-z0-9 ]+", ' ', s)
    s = re.sub(r'^(the|a|an) ', '', s.strip())
    return re.sub(r'\s+', ' ', s).strip()


def load_library(db, live=False):
    """live: read the database in place (read-only) instead of from a copy. Quick, for looking up a song or two."""
    if live:
        c = sqlite3.connect(f'file:{os.path.abspath(db)}?mode=ro', uri=True)
        try:
            return index(c)
        finally:
            c.close()
    # Copy to the real disk, not /tmp (an in-memory folder with a quota): Navidrome's write-ahead log can be gigabytes.
    scratch = os.path.join(ROOT, 'data')
    tmp = tempfile.mkdtemp(prefix='nd-', dir=scratch if os.path.isdir(scratch) else None)
    try:
        for f in glob.glob(db + '*'):
            shutil.copy(f, tmp)
        c = sqlite3.connect(os.path.join(tmp, os.path.basename(db)))
        found = index(c)
        c.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return found


def index(c):
    rows = c.execute("select id, path, title, artist, album_artist, year, duration, bit_rate, suffix, track_number "
                     "from media_file where missing = 0").fetchall()
    by_title = {}                                  # normalised title -> [track, ...]
    by_artist = {}                                 # normalised artist -> [track, ...]
    for id_, path, title, artist, aa, year, dur, br, suf, track in rows:
        title, artist, aa = J.tidy_title(title, track), J.spaced(artist), J.spaced(aa)     # as the deck builder reads them
        t = {'id': id_, 'path': path, 'title': title, 'artist': artist, 'year': year, 'duration': dur, 'br': br, 'suffix': suf,
             'artists': {norm(artist), norm(aa)} - {''}, 'nt': norm(title)}
        by_title.setdefault(t['nt'], []).append(t)
        for a in t['artists']:
            by_artist.setdefault(a, []).append(t)
    return by_title, by_artist, {t['id']: t for ts in by_title.values() for t in ts}


def pick(cands, fmt, year):
    """Best of several files for the same song: matching bit rate, then year, then highest bit rate."""
    want = int(re.search(r'(\d+)\s*$', fmt).group(1)) if fmt and re.search(r'(\d+)\s*$', fmt) else None
    def score(t):
        return ((want is not None and t['br'] == want) * 4 + (bool(year) and t['year'] == year) * 2, t['br'] or 0)
    return max(cands, key=score)


def find(by_title, by_artist, artist, title, fmt, year):
    na, nt = norm(artist), norm(title)
    exact = [t for t in by_title.get(nt, []) if na in t['artists']]
    if exact:
        return pick(exact, fmt, year), 'exact'
    pool = by_artist.get(na, [])
    if pool:
        titles = sorted({t['nt'] for t in pool})
        close = difflib.get_close_matches(nt, titles, n=1, cutoff=0.88)
        if close:
            return pick([t for t in pool if t['nt'] == close[0]], fmt, year), 'fuzzy'
    # Artist spelled differently (e.g. "Artist & Friends"): accept a unique title match whose artist shares a word.
    loose = [t for t in by_title.get(nt, []) if set(na.split()) & set(' '.join(t['artists']).split())]
    if loose:
        return pick(loose, fmt, year), 'loose'
    return None, None


def main():
    global DECKS, OUT
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in sys.argv[1:] if a.startswith('--'))
    DECKS, OUT = opts.get('decks') or DECKS, opts.get('out') or OUT        # refresh_deck.py maps a staging copy first
    db = os.path.expanduser(opts.get('db') or config.navidrome_db())
    by_title, by_artist, by_id = load_library(db, live=True)
    # Keep each song on the file it was mapped to before, as long as Navidrome still has it. Without this, adding another
    # version of a song to the library (a live cut, a remix, a remaster) could silently swap the recording behind a card
    # the next time a deck is built.
    prior = {}
    for pf in glob.glob(os.path.join(opts.get('prior') or OUT, '*.json')):
        try:
            for tr in json.load(open(pf)).get('tracks', {}).values():
                prior[(norm(tr['artist']), norm(tr['title']))] = tr['id']
        except (OSError, ValueError, KeyError):
            pass
    os.makedirs(OUT, exist_ok=True)
    total = hit = 0
    for f in sorted(glob.glob(os.path.join(DECKS, '*.json'))):
        if os.path.basename(f) == 'index.json':
            continue
        raw = open(f, 'rb').read()
        d = json.loads(raw)
        if opts.get('only') and d['id'] != opts['only']:
            continue
        tracks, missing, how = {}, {}, {'kept': 0, 'exact': 0, 'fuzzy': 0, 'loose': 0}
        for ci, L in enumerate(d['letters']):
            for slot, rec in enumerate(d['records'][ci * PER_COL:ci * PER_COL + PER_COL]):
                if rec.get('placeholder'):
                    continue
                for side in (0, 1):
                    code = L + str(slot * 2 + side + 1)
                    title = rec['titleA'] if side == 0 else rec['titleB']
                    artist = rec['artistA'] if side == 0 else (rec['artistB'] or rec['artistA'])
                    fmt = rec['fmtA'] if side == 0 else rec['fmtB']
                    if not title:
                        continue
                    total += 1
                    t, h = by_id.get(prior.get((norm(artist), norm(title)))), 'kept'
                    if not t:
                        t, h = find(by_title, by_artist, artist, title, fmt, rec.get('year'))
                    if t:
                        hit += 1; how[h] += 1
                        tracks[code] = {'id': t['id'], 'path': t['path'], 'duration': t['duration'],
                                        'title': title, 'artist': artist, 'how': h}
                    else:
                        missing[code] = f'{artist} - {title}'
        # `stamp` identifies the exact deck file this map was made for; the playback service refuses a map whose stamp does not match,
        # so a rebuilt deck can never play songs from an old map.
        dest = os.path.join(OUT, d['id'] + '.json')
        with open(dest + '.tmp', 'w', encoding='utf-8') as out:
            json.dump({'deck': d['id'], 'stamp': hashlib.sha1(raw).hexdigest(), 'tracks': tracks, 'missing': missing}, out, ensure_ascii=False, indent=1)
        os.replace(dest + '.tmp', dest)
        print(f"{d['id']:26s} {len(tracks):3d}/{len(tracks) + len(missing):3d} mapped  {how}")
        if opts.get('report'):
            for code, name in missing.items():
                print(f'    missing {code}: {name}')
    print(f'total {hit}/{total}')


if __name__ == '__main__':
    main()
