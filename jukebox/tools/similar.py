#!/usr/bin/env python3
"""Who else do an artist's listeners play? ListenBrainz's similar-artists lists, kept in Spin-O-Matic's own database and refreshed
monthly. Nothing is looked up unless the host turned on "similar-artist matches"; only public MusicBrainz artist ids are sent.

Run directly to fetch what the installed decks need: python3 -I tools/similar.py [library]"""
import collections, fcntl, json, os, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config, sidedb

URL = 'https://labs.api.listenbrainz.org/similar-artists/json'
ALGORITHM = 'session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30'
FRESH = 30 * 86400
UNTAGGED = 200          # artists with songs that have no genre, looked up too so the Library tab can suggest one


def enabled():
    return config.personal('settings.json', {}).get('similar_filler') is True


def known(path=None):
    """{artist id: (looked up at, [[similar artist id, score], ...])}"""
    con = sidedb.connect(path)
    try: return {m: (ts, json.loads(v)) for m, ts, v in con.execute('select mbid, ts, value from similar')}
    finally: con.close()


def keep(mbid, rows, path=None):
    con = sidedb.connect(path)
    try:
        with con: con.execute('insert or replace into similar values (?, ?, ?)', (mbid, int(time.time()), json.dumps(rows)))
    finally: con.close()


def fetch(mbid):
    """[[artist id, score], ...], or None when ListenBrainz could not be asked."""
    q = urllib.parse.urlencode({'artist_mbids': mbid, 'algorithm': ALGORITHM})
    req = urllib.request.Request(f'{URL}?{q}', headers={'User-Agent': 'spin-o-matic'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: rows = json.load(r)
        return [[x['artist_mbid'], x['score']] for x in rows if x.get('artist_mbid') != mbid]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def update(mbids, path=None, pause=1.0, say=print):
    """Look up the artists not yet known, or known for over a month. Gives up after five failures in a row. Returns how many were fetched."""
    have, got, failed = known(path), 0, 0
    todo = [m for m in mbids if m not in have or time.time() - have[m][0] > FRESH]
    if todo: say(f'looking up similar artists for {len(todo)} artists...')
    for m in todo:
        rows = fetch(m)
        if rows is None:
            failed += 1
            if failed >= 5: say('ListenBrainz is not answering: the rest wait until next time.'); break
        else: keep(m, rows, path); got += 1; failed = 0
        time.sleep(pause)
    return got


def scores(seeds, table):
    """{artist id: how strongly it goes with these artists}. Each seed's list counts its best match as 1; the seeds are added up."""
    out = collections.Counter()
    for seed in seeds:
        rows = table.get(seed, (0, []))[1]
        top = max((s for _, s in rows), default=0)
        for mbid, s in rows:
            if top: out[mbid] += s / top
    for seed in seeds: out.pop(seed, None)
    return dict(out)


def wanted(tracks, deck_ids):
    """The artists to look up: those of the songs on the decks, then those of songs with no genre (most songs first)."""
    ids = {tracks[i]['ArtistMbid'] for i in deck_ids if i in tracks and tracks[i].get('ArtistMbid')}
    untagged = collections.Counter(t['ArtistMbid'] for t in tracks.values() if t.get('ArtistMbid') and not (t.get('Genre') or '').strip())
    return sorted(ids) + [m for m, _ in untagged.most_common(UNTAGGED) if m not in ids]


def deck_song_ids(juke):
    out = set()
    folder = os.path.join(juke, 'data', 'tracks')
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if not name.endswith('.json'): continue
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as f: out |= {t['id'] for t in json.load(f)['tracks'].values()}
        except (OSError, ValueError, KeyError): pass
    return out


def main():
    if not enabled(): return
    import jukelib as J
    juke = os.path.abspath(os.path.join(HERE, '..'))
    os.makedirs(os.path.dirname(os.path.abspath(sidedb.PATH)), exist_ok=True)
    with open(sidedb.PATH + '.similar.lock', 'w') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: return                                     # another run is at it
        T = J.load_library(next((a for a in sys.argv[1:] if not a.startswith('--')), J.NAVIDROME_DB))[0]
        update(wanted(T, deck_song_ids(juke)))


if __name__ == '__main__': main()
