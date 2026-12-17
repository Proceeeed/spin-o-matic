#!/usr/bin/env python3 -I
"""86 one song: take it off a deck and put a fresh one in its place, picked by the deck's own recipe.

    python3 -I tools/eighty_six.py <deck-id> <code> [--title=TITLE] [--db=PATH] [--target=DIR]

The next best song by the same artist takes the slot, so the other side of the strip stays. If that artist has no other
song that fits, the whole strip is replaced by a new artist. The removed song goes in data/86.json and stays out of this
deck through rebuilds (delete its line there, then rebuild, to bring it back). Prints one line of JSON.
The playback service runs this when someone presses 8, 6 and taps a title. Standard library only.
"""
import hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_decks as B
import map_tracks as M
import measure_loudness as L

J = B.J
PER_COL = 5


class Deck:
    def __init__(self, juke, deck_id, db):
        self.recipe = json.load(open(J.config.recipes(juke)[deck_id], encoding='utf-8'))
        self.deck_file = os.path.join(juke, 'data', 'decks', deck_id + '.json')
        self.map_file = os.path.join(juke, 'data', 'tracks', deck_id + '.json')
        self.deck = json.load(open(self.deck_file, encoding='utf-8'))
        self.map = json.load(open(self.map_file, encoding='utf-8'))
        self.by_title, self.by_artist, self.by_id = M.load_library(db)

    def file_for(self, song, year=None):
        """The Navidrome file for a library song, or None: only songs that can be played may go on the deck."""
        track, how = M.find(self.by_title, self.by_artist, B.clean(song['Artist']), B.clean(song['Name']), B.fmt(song), year)
        return track and {'id': track['id'], 'path': track['path'], 'duration': track['duration'],
                          'title': B.clean(song['Name']), 'artist': B.clean(song['Artist']), 'how': how}


def fits_years(recipe, year):
    span = recipe.get('years')
    return not span or bool(year and span[0] <= year <= span[1])


def rules(recipe):
    """The deck's own rules first, then what it uses to top itself up."""
    yield recipe
    filler = recipe.get('filler', {})
    if recipe.get('main_max') or recipe.get('filler'):
        yield {'genre': filler.get('genre'), 'min_listens': filler.get('min_listens', B.MIN_LISTENS)}
        yield {'min_listens': B.MIN_LISTENS}


def put_card(record, card, a, b, year):
    """Write a new card into a strip's record; a and b are the files its two songs play from."""
    record.update(titleA=a['title'], titleB=b['title'], artistA=a['artist'],
                  artistB=None if b['artist'].lower() == a['artist'].lower() else b['artist'],
                  genre=card['A'].get('Genre') or '', year=year, fmtA=B.fmt(card['A']), fmtB=B.fmt(card['B']), hit=False)


def same_artist(d, record, side, on_deck):
    """Another song by the removed song's artist, for the same side."""
    artist = J.norm(record['artistA'] if side == 'A' else record['artistB'] or record['artistA'])
    keys = {J.artist_key(t) for t in B.T.values() if t.get('Artist') and J.norm(B.clean(t['Artist'])) == artist}
    for r in rules(d.recipe):
        songs = [x for x in B.pool(r) if J.artist_key(x[1]) in keys and B.song_key(x[1]['Artist'], x[1]['Name']) not in on_deck]
        for tid, t in sorted(songs, key=lambda x: (B.score(*x), not J.BAD.search(x[1]['Name'])), reverse=True):
            year = None
            if side == 'A':                                  # an A-side has the listening floor and sets the strip's year
                if B.below(t, r.get('min_listens', B.MIN_LISTENS)):
                    continue
                year = B.year_of({'A': t})
                if not fits_years(r, year):
                    continue
            found = d.file_for(t, year)
            if found:
                return t, found, year
    return None


def new_strip(d, record, artists_on_deck, on_deck):
    """A card by an artist who is not on the deck, in the removed card's genre family if one is available."""
    family = J.family(record.get('genre'))
    for r in rules(d.recipe):
        cards = B.make_cards(B.pool(r, artists_on_deck), r)
        cards.sort(key=lambda c: (c['fam'] == family, c['score']), reverse=True)
        for card in cards:
            if any(B.song_key(card[s]['Artist'], card[s]['Name']) in on_deck for s in 'AB'):
                continue
            year = B.year_of(card)
            if not fits_years(r, year):
                continue
            a, b = d.file_for(card['A'], year), d.file_for(card['B'])
            if a and b:
                return card, a, b, year
    return None


def write(path, text):
    with open(path + '.tmp', 'w', encoding='utf-8') as fh:
        fh.write(text)
    os.replace(path + '.tmp', path)


def install(juke, d, added, measure=True):
    """Put a changed deck in place: loudness for the newcomers (unless left to the background leveling), then the map, then the deck the map is stamped for."""
    root = L.music_path()
    levels = json.load(open(L.OUT)) if measure and os.path.exists(L.OUT) and juke == os.path.abspath(L.JUKE) else None
    if levels is not None:
        for track in added:
            measured = L.measure(os.path.join(root, track['path']))
            if measured:
                levels[track['path']] = measured
        write(L.OUT, json.dumps(levels, indent=0))
    text = json.dumps(d.deck, ensure_ascii=False, indent=1)
    d.map['stamp'] = hashlib.sha1(text.encode('utf-8')).hexdigest()
    write(d.map_file, json.dumps(d.map, ensure_ascii=False, indent=1))
    write(d.deck_file, text)


def eighty_six(juke, deck_id, code, expect, db):
    B.BANNED_FILE = os.path.join(juke, 'data', '86.json')
    B.BLOCK_FILE = B.sidedb.PATH if os.path.realpath(juke) == os.path.realpath(B.ROOT) else os.path.join(juke, 'data', 'spinomatic.db')
    d = Deck(juke, deck_id, db)
    letter = code.rstrip('0123456789')
    number = int(code[len(letter):])
    if not 1 <= number <= PER_COL * 2:
        return {'ok': False, 'msg': 'No such selection'}
    index = d.deck['letters'].index(letter) * PER_COL + (number - 1) // 2
    record, side = d.deck['records'][index], 'A' if number % 2 else 'B'
    title = record['title' + side]
    artist = record['artistA'] if side == 'A' else record['artistB'] or record['artistA']
    if expect is not None and expect != title:
        return {'ok': False, 'msg': 'That strip has changed. Try again.'}

    B.load(db)
    B.BANNED = B.banned_for(deck_id) | {B.song_key(artist, title)}
    on_deck = {B.song_key(r['artist' + s] or r['artistA'], r['title' + s]) for r in d.deck['records'] for s in 'AB'}
    codes = {s: f'{letter}{(number - 1) // 2 * 2 + i}' for i, s in enumerate('AB', 1)}

    found = same_artist(d, record, side, on_deck)
    if found:
        song, track, year = found
        record['title' + side], record['fmt' + side] = track['title'], B.fmt(song)
        if side == 'A':
            record['genre'], record['year'] = song.get('Genre') or '', year
        d.map['tracks'][code] = track
        d.map.get('missing', {}).pop(code, None)
        changed, added = [code], [track]
    else:
        used = {J.artist_key(t) for t in B.T.values() if t.get('Artist') and J.norm(B.clean(t['Artist'])) in
                {J.norm(r['artist' + s] or r['artistA']) for r in d.deck['records'] for s in 'AB'}}
        found = new_strip(d, record, used, on_deck)
        if not found:
            return {'ok': False, 'msg': 'Nothing else fits this deck, so the song stays'}
        card, a, b, year = found
        put_card(record, card, a, b, year)
        d.map['tracks'][codes['A']], d.map['tracks'][codes['B']] = a, b
        changed, added = [codes['A'], codes['B']], [a, b]

    record['xmas'] = any(B.is_xmas(B.T[t['id']], d.recipe) for t in (d.map['tracks'].get(c) for c in codes.values())
                         if t and t['id'] in B.T)                      # red and green follows the songs on the strip

    try:
        banned = json.load(open(B.BANNED_FILE, encoding='utf-8'))
    except FileNotFoundError:
        banned = {}
    banned.setdefault(deck_id, []).append([artist, title])
    write(B.BANNED_FILE, json.dumps(banned, ensure_ascii=False, indent=1))
    install(juke, d, added)
    J.save_cache()
    new = ' and '.join(f"{t['title']}" for t in added)
    return {'ok': True, 'changed': changed, 'removed': {'artist': artist, 'title': title}, 'msg': f"86'd {title}. Now on: {new}" + ('' if len(added) == 1 else f" ({added[0]['artist']})")}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    juke = os.path.abspath(opts.get('target') or os.path.join(HERE, '..'))
    db = opts.get('db') or J.NAVIDROME_DB
    print(json.dumps(eighty_six(juke, args[0], args[1].upper(), opts.get('title'), db)))


if __name__ == '__main__':
    main()
