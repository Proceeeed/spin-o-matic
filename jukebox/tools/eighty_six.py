#!/usr/bin/env python3 -I
"""86 one song: take it off a deck and put a fresh one in its place, picked by the deck's own recipe.

    python3 -I tools/eighty_six.py <deck-id> <code> [--title=TITLE]

The replacement comes from the deck's own source first: the next best song by the same artist, so the other side of the strip stays, or
else a whole new strip. Only when the source has nothing left does it come from what the deck would be filled with. The removed song goes in data/86.json and stays out of this
deck through rebuilds (delete its line there, then rebuild, to bring it back). Prints one line of JSON.
The playback service runs this when someone presses 8, 6 and taps a title. Standard library only.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_decks as B
import measure_loudness as L

J = B.J


class Deck:
    def __init__(self, juke, deck_id):
        self.recipe, problems, _ = B.R.load(J.config.recipes(juke)[deck_id])
        if problems: raise ValueError(' '.join(problems))
        self.data = os.path.join(juke, 'data')
        with open(os.path.join(self.data, 'decks', deck_id + '.json'), encoding='utf-8') as f: self.deck = json.load(f)
        with open(os.path.join(self.data, 'tracks', deck_id + '.json'), encoding='utf-8') as f: self.tracks = json.load(f)['tracks']

    def codes(self, index): return B.codes(self.deck['letters'], index)

    def songs(self, index):
        """The library's songs on a strip."""
        return [B.T[self.tracks[c]['id']] for c in self.codes(index) if c in self.tracks and self.tracks[c]['id'] in B.T]

    def put(self, index, card, **marks):
        """Write a new card into a strip. Returns the files its two songs play from."""
        self.deck['records'][index] = B.record(card, self.recipe) | marks
        files = [B.track(card['tidA']), B.track(card['tidB'])]
        self.tracks.update(zip(self.codes(index), files))
        return files

    def save(self, added, measure=True):
        """Put the changed deck in place: loudness for the newcomers (unless left to the background leveling), then the deck and its map."""
        if measure and os.path.exists(L.OUT):
            with open(L.OUT) as f: levels = json.load(f)
            for t in added:
                m = L.measure(os.path.join(L.music_path(), t['path']))
                if m: levels[t['path']] = m
            B.write(L.OUT, json.dumps(levels, indent=0))
        B.put_deck(self.data, self.deck, self.tracks)


def replacement(d, index, side, on_deck):
    """(card, is it filler) to put on this strip instead of its song on `side`, or of both with no side. `on_deck`: the songs on the deck, which are not used again."""
    r, strip = d.recipe, d.songs(index)
    gone, stays = (d.tracks.get(c, {}).get('id') for c in (d.codes(index) if side == 'A' else reversed(d.codes(index))))
    seed = d.deck.get('seed') or 0
    sc = B.scorer(r['rank'], seed)
    artist = J.artist_key(B.T[gone]) if gone in B.T else None
    busy = {J.artist_key(t) for i in range(len(d.deck['records'])) for t in d.songs(i)}
    genre = J.genre_key(d.deck['records'][index].get('genre'))
    try: source = B.source_ids(r, prefer_saved=True)            # a deck by sound: the answer it was built from
    except SystemExit: source = set()                        # the playlist is gone: go on with the fill
    for rules, only, rank, filler in ((r, source, sc, False),
                                      (B.fill_rules(r) | r.get('filler', {}), None, B.score, True)):
        songs = [x for x in B.pool(rules, only=only) if B.song_key(x[1]['Artist'], x[1]['Name']) not in on_deck]
        if only and r['source']['type'] in B.R.BY_SOUND: songs = B.closest(songs, only, B.sound_reach(r['cards']))
        if side and artist and stays in B.T:
            for tid, t in sorted((x for x in songs if J.artist_key(x[1]) == artist), key=lambda x: (rank(*x), not J.BAD.search(x[1]['Name'])), reverse=True):
                pair = ((tid, t), (stays, B.T[stays]))
                card = B.card(*(pair if side == 'A' else pair[::-1]), rank)
                if B.in_years(card, r): return card, filler
        cards = B.make_cards(songs, rank, split=r.get('split_cards') is not False)[0]
        cards.sort(key=lambda c: (bool(c['artists'] & busy), c['split'], c['genre'] != genre, -c['score']))     # someone new, in the same genre, if it can be
        found, _ = B.take(cards, 1, r)
        if found: return found[0], filler
    return None, False


def eighty_six(juke, deck_id, code, expect, db):
    B.BANNED_FILE = os.path.join(juke, 'data', '86.json')
    d = Deck(juke, deck_id)
    spot = next(((i, 'AB'[k]) for i in range(len(d.deck['records'])) for k, c in enumerate(d.codes(i)) if c == code), None)
    if not spot: return {'ok': False, 'msg': 'No such selection'}
    index, side = spot
    old = d.deck['records'][index]
    title, artist = old['title' + side], old['artist' + side] or old['artistA']
    if expect is not None and expect != title: return {'ok': False, 'msg': 'That strip has changed. Try again.'}

    B.load(db)
    B.BANNED = B.banned_for(deck_id) | {B.song_key(artist, title)}
    on_deck = {B.song_key(r['artist' + s] or r['artistA'], r['title' + s]) for r in d.deck['records'] for s in 'AB'}
    card, filler = replacement(d, index, side, on_deck)
    if not card: return {'ok': False, 'msg': 'Nothing else fits this deck, so the song stays'}
    before = [d.tracks.get(c, {}).get('id') for c in d.codes(index)]
    files = d.put(index, card, **({'filler': True} if filler or old.get('filler') else {}))
    changed = [c for c, was, now in zip(d.codes(index), before, files) if was != now['id']]
    added = [f for was, f in zip(before, files) if was != f['id']]

    try:
        with open(B.BANNED_FILE, encoding='utf-8') as f: banned = json.load(f)
    except FileNotFoundError: banned = {}
    banned.setdefault(deck_id, []).append([artist, title])
    B.write(B.BANNED_FILE, json.dumps(banned, ensure_ascii=False, indent=1))
    d.save(added)
    J.save_cache()
    new = ' and '.join(t['title'] for t in added)
    return {'ok': True, 'changed': changed, 'removed': {'artist': artist, 'title': title}, 'msg': f"86'd {title}. Now on: {new}" + ('' if len(added) == 1 else f" ({added[0]['artist']})")}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    juke = os.path.abspath(os.path.join(HERE, '..'))
    print(json.dumps(eighty_six(juke, args[0], args[1].upper(), opts.get('title'), J.NAVIDROME_DB)))


if __name__ == '__main__':
    main()
