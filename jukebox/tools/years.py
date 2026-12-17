#!/usr/bin/env python3 -I
"""First-release years, looked up in the background so that building a deck never waits for them. The service runs this:

  years.py           ask MusicBrainz about songs whose tags do not settle the year: the installed decks' songs first, then the rest of
                     the library, for up to 20 minutes at a time. Each answer is saved, so a song is asked about once.
  years.py --apply   put what was learned on the installed decks: a corrected year, or, where a deck keeps to certain years and the song
                     turns out not to be from them, another card. The last line is JSON: {"changed": {deck id: [codes]}}.
"""
import fcntl, json, os, random, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_decks as B, eighty_six as E
J = B.J
JUKE = os.path.abspath(os.path.join(HERE, '..'))
MINUTES = 20


def installed():
    """The installed decks, opened."""
    try:
        with open(os.path.join(JUKE, 'data', 'decks', 'index.json'), encoding='utf-8') as f: ids = [d['id'] for d in json.load(f)['decks']]
    except (OSError, ValueError, KeyError): return
    for i in ids:
        try: yield i, E.Deck(JUKE, i)
        except (OSError, KeyError, ValueError) as e: print(f'{i}: {e}', file=sys.stderr)


def look_up():
    with open(B.sidedb.PATH + '.years.lock', 'w') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: return                                     # another run is at it
        B.load(J.NAVIDROME_DB)
        on_decks = [B.T[t['id']] for _, d in installed() for t in d.tracks.values() if t['id'] in B.T]
        rest = [t for i, t in B.T.items() if B.ok(i, t)]
        random.shuffle(rest)                                       # so a few songs that never get an answer cannot hold up the others
        end, n = time.time() + MINUTES * 60, 0
        for t in on_decks + rest:
            if time.time() > end: break
            if B.year_unsettled(t):
                B.look_up_year(t); n += 1
                if n % 10 == 0: J.save_cache()
        J.save_cache()
        print(f'looked up {n} songs')


def correct(deck_id, d):
    """Put the years on one deck right. Returns (codes that now play another song, did anything change)."""
    B.BANNED = B.banned_for(deck_id)
    records = d.deck['records']
    on_deck = {B.song_key(r['artist' + s] or r['artistA'], r['title' + s]) for r in records for s in 'AB'}
    changed, touched = [], False
    for i, old in enumerate(records):
        songs = d.songs(i)
        year = B.song_year(songs[0]) if len(songs) == 2 else None
        if not year or year == old['year']: continue
        if B.in_years({'year': year}, d.recipe): old['year'] = year; touched = True; continue
        card, filler = E.replacement(d, i, None, on_deck)
        if not card: continue
        d.put(i, card, **({'filler': True} if filler or old.get('filler') else {}))
        on_deck |= {B.song_key(card[s]['Artist'], card[s]['Name']) for s in 'AB'}
        changed += d.codes(i); touched = True
    return changed, touched


def main():
    if '--apply' not in sys.argv: return look_up()
    B.load(J.NAVIDROME_DB)
    out = {}
    for deck_id, d in installed():
        changed, touched = correct(deck_id, d)
        if touched: d.save([], measure=False)
        if changed: out[deck_id] = changed
    print(json.dumps({'changed': out}))


if __name__ == '__main__': main()
