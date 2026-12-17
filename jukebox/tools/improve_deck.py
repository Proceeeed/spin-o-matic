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


def takes_matches(recipe):
    """Does this deck's own recipe allow its filler to change? A recipe that says "random" or names playlists keeps what it asked for."""
    return recipe['short'] in ('similar', 'filler')


def improve(juke, deck_id, db, path=None):
    """Returns the codes that changed."""
    d = E.Deck(juke, deck_id)
    if not takes_matches(d.recipe): return []
    records = d.deck['records']
    before = swaps(deck_id, path)
    refused = {(s['old']['titleA'], s['old']['titleB']) for s in before if s['undone']}       # put back once: it stays
    targets = [i for i, r in enumerate(records) if r.get('filler') and not r.get('also') and (r['titleA'], r['titleB']) not in refused]
    if not targets: return []
    B.load(db)
    B.BANNED = B.banned_for(deck_id)
    near = B.similar_scores([t for i, r in enumerate(records) if not r.get('filler') for t in d.songs(i)], path)
    if not near: return []
    on_deck = {J.artist_key(t) for i in range(len(records)) for t in d.songs(i)}
    on_deck |= {J.artist_key(B.T[x['id']]) for s in before if s['undone'] for x in s['new']['tracks'] if x['id'] in B.T}
    cards = B.similar_cards(B.pool(B.fill_rules(d.recipe), on_deck), near, B.MIN_LISTENS, d.recipe.get('years'))

    changed, added, done = [], [], []
    for card in cards:
        if len(done) >= min(PER_DECK, len(targets)): break
        if not B.in_years(card, d.recipe): continue
        index = targets[-1 - len(done)]                              # the last filler first: it was the weakest
        codes = d.codes(index)
        old, old_tracks = records[index], [d.tracks.get(c) for c in codes]
        files = d.put(index, card, filler=True, also=True)
        changed += codes; added += files
        done.append((index, old, old_tracks, {'record': records[index], 'tracks': files}))
    if not done: return []
    d.save(added, measure=False)             # a card at a time would hold up 86: the leveling picks them up
    J.save_cache()
    con = sidedb.connect(path)
    try:
        with con:
            con.executemany('insert into swaps (ts, deck, idx, old, tracks, new, undone) values (?, ?, ?, ?, ?, ?, 0)',
                            [(int(time.time()), deck_id, i, json.dumps(o), json.dumps(t), json.dumps(n)) for i, o, t, n in done])
    finally: con.close()
    return changed


def undo(juke, swap_id, path=None):
    swap = next((s for s in swaps(path=path) if s['id'] == swap_id), None)
    if not swap or swap['undone']: return {'ok': False, 'msg': 'There is nothing to undo there.'}
    d = E.Deck(juke, swap['deck'])
    index = swap['index']
    record, codes = d.deck['records'][index], d.codes(index)
    new = swap['new']['record']
    if (record['titleA'], record['titleB']) != (new['titleA'], new['titleB']):
        return {'ok': False, 'msg': 'That card has changed since, so it stays as it is.'}
    d.deck['records'][index] = swap['old']
    for c, track in zip(codes, swap['tracks']):
        if track: d.tracks[c] = track
        else: d.tracks.pop(c, None)
    d.save([], measure=False)
    con = sidedb.connect(path)
    try:
        with con: con.execute('update swaps set undone = 1 where id = ?', (swap_id,))
    finally: con.close()
    return {'ok': True, 'changed': {swap['deck']: codes}, 'msg': f"Put back {swap['old']['titleA']}."}


def main():
    db = J.NAVIDROME_DB
    which = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--undo=')), None)
    if which: out = undo(JUKE, int(which)) if which.isdigit() else {'ok': False, 'msg': 'There is nothing to undo there.'}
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
