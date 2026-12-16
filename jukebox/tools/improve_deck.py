#!/usr/bin/env python3
"""Swap a deck's filler cards for songs by artists its listeners also play. Only filler cards, only when the host turned it on,
each swap recorded so it can be undone. The last line printed is JSON: {"changed": {deck id: [codes]}, ...}.

  python3 -I tools/improve_deck.py            every installed deck
  python3 -I tools/improve_deck.py --undo=N   put back what swap N replaced
"""
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jukelib as J
import build_decks as B
import eighty_six as E
import sidedb, similar

JUKE = os.path.abspath(os.path.join(HERE, '..'))
PER_DECK = 20                       # cards swapped in one deck in one run, so a deck changes gently


def swaps(deck_id=None, path=None):
    con = sidedb.connect(path)
    try:
        rows = con.execute('select id, ts, deck, idx, old, tracks, new, undone from swaps order by id desc').fetchall()
    finally: con.close()
    out = [{'id': i, 'ts': ts, 'deck': d, 'index': n, 'old': json.loads(o), 'tracks': json.loads(t), 'new': json.loads(w), 'undone': bool(u)}
           for i, ts, d, n, o, t, w, u in rows]
    return [s for s in out if deck_id in (None, s['deck'])]


def codes_of(deck, index):
    letter = deck['letters'][index // E.PER_COL]
    return [f'{letter}{index % E.PER_COL * 2 + i}' for i in (1, 2)]


def takes_matches(recipe):
    """Does this deck's own recipe allow its filler to change? A recipe that says "random" or names playlists keeps what it asked for."""
    return recipe.get('schema') != 2 or recipe.get('short') == 'similar'


def improve(juke, deck_id, db, path=None):
    """Returns the codes that changed."""
    d = E.Deck(juke, deck_id, db)
    if not takes_matches(d.recipe): return []
    records = d.deck['records']
    before = swaps(deck_id, path)
    refused = {(s['old']['titleA'], s['old']['titleB']) for s in before if s['undone']}       # put back once: it stays
    targets = [i for i, r in enumerate(records) if r.get('filler') and not r.get('also') and (r['titleA'], r['titleB']) not in refused]
    if not targets: return []
    B.load(db)
    B.BANNED = B.banned_for(deck_id)
    ids = lambda i: [d.map['tracks'][c]['id'] for c in codes_of(d.deck, i) if c in d.map['tracks']]
    near = B.similar_scores([B.T[x] for i, r in enumerate(records) if not r.get('filler') for x in ids(i) if x in B.T], path)
    if not near: return []
    on_deck = {J.artist_key(B.T[x]) for i in range(len(records)) for x in ids(i) if x in B.T}
    on_deck |= {J.artist_key(B.T[x['id']]) for s in before if s['undone'] for x in s['new']['tracks'] if x['id'] in B.T}
    rules = {'years': d.recipe['years']} if d.recipe.get('years') else {}
    if d.recipe.get('schema') == 2: rules = d.recipe
    cards = B.similar_cards(B.pool({**rules, 'min_listens': 0, 'any_genre': True}, on_deck), near, B.MIN_LISTENS, d.recipe.get('years'))

    changed, added, done = [], [], []
    for card in cards:
        if len(done) >= min(PER_DECK, len(targets)): break
        year = B.year_of(card)
        if not E.fits_years(d.recipe, year): continue
        a, b = d.file_for(card['A'], year), d.file_for(card['B'])
        if not (a and b): continue
        index = targets[-1 - len(done)]                              # the last filler first: it was the weakest
        record, codes = records[index], codes_of(d.deck, index)
        old, old_tracks = dict(record), [d.map['tracks'].get(c) for c in codes]
        record.update(titleA=a['title'], titleB=b['title'], artistA=a['artist'],
                      artistB=None if b['artist'].lower() == a['artist'].lower() else b['artist'],
                      genre=card['A'].get('Genre') or '', year=year, fmtA=B.fmt(card['A']), fmtB=B.fmt(card['B']), hit=False,
                      xmas=B.is_xmas(card['A'], d.recipe) or B.is_xmas(card['B'], d.recipe), filler=True, also=True)
        d.map['tracks'][codes[0]], d.map['tracks'][codes[1]] = a, b
        for c in codes: d.map.get('missing', {}).pop(c, None)
        changed += codes; added += [a, b]
        done.append((index, old, old_tracks, {'record': dict(record), 'tracks': [a, b]}))
    if not done: return []
    E.install(juke, d, added, measure=False)             # a card at a time would hold up 86: the leveling picks them up
    J.save_cache()
    con = sidedb.connect(path)
    try:
        with con:
            con.executemany('insert into swaps (ts, deck, idx, old, tracks, new, undone) values (?, ?, ?, ?, ?, ?, 0)',
                            [(int(time.time()), deck_id, i, json.dumps(o), json.dumps(t), json.dumps(n)) for i, o, t, n in done])
    finally: con.close()
    return changed


def undo(juke, swap_id, db, path=None):
    swap = next((s for s in swaps(path=path) if s['id'] == swap_id), None)
    if not swap or swap['undone']: return {'ok': False, 'msg': 'There is nothing to undo there.'}
    d = E.Deck(juke, swap['deck'], db)
    index = swap['index']
    record, codes = d.deck['records'][index], codes_of(d.deck, index)
    new = swap['new']['record']
    if (record['titleA'], record['titleB']) != (new['titleA'], new['titleB']):
        return {'ok': False, 'msg': 'That card has changed since, so it stays as it is.'}
    d.deck['records'][index] = swap['old']
    added = []
    for c, track in zip(codes, swap['tracks']):
        if track: d.map['tracks'][c] = track; added.append(track)
        else: d.map['tracks'].pop(c, None)
    B.load(db)
    E.install(juke, d, added, measure=False)
    con = sidedb.connect(path)
    try:
        with con: con.execute('update swaps set undone = 1 where id = ?', (swap_id,))
    finally: con.close()
    return {'ok': True, 'changed': {swap['deck']: codes}, 'msg': f"Put back {swap['old']['titleA']}."}


def main():
    db = next((a for a in sys.argv[1:] if not a.startswith('--')), J.NAVIDROME_DB)
    which = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--undo=')), None)
    if which: out = undo(JUKE, int(which), db) if which.isdigit() else {'ok': False, 'msg': 'There is nothing to undo there.'}
    else:
        out = {'ok': True, 'changed': {}}
        if similar.enabled():
            try:
                with open(os.path.join(JUKE, 'data', 'decks', 'index.json'), encoding='utf-8') as f: decks = json.load(f)['decks']
            except (OSError, ValueError, KeyError): decks = []
            for deck in decks:
                try: changed = improve(JUKE, deck['id'], db)
                except (OSError, KeyError, ValueError, SystemExit) as e: print(f"{deck['id']}: {e}", file=sys.stderr); continue
                if changed: out['changed'][deck['id']] = changed
    print(json.dumps(out))


if __name__ == '__main__': main()
