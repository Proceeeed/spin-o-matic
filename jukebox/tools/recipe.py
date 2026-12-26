"""Reading a deck recipe, checked in plain words. A recipe is a small JSON file; recipes/README.md lists what it can say.

load(path) -> (recipe, problems, warnings): the recipe with every default filled in, a list of reasons it cannot be used (empty if it
can), and a list of things that are ignored. describe(recipe) says in a sentence what the deck will be.
"""
import json, re

SCHEMA = 2
SOURCES = ('library', 'playlists', 'starred', 'rating', 'mood', 'like')
BY_SOUND = ('mood', 'like')                            # these are asked of AudioMuse (audiomuse.py)
RANKS = {
    'popularity': 'ListenBrainz popularity (falls back to artist and title where a song has no MusicBrainz id)',
    'stars': 'your own stars, then ratings, then plays',
    'plays': 'how often you have played them',
    'random': 'a random draw',
}
SHORT = {
    'ask': 'ask when the deck is built (the deck-building screen)',
    'filler': 'top up with the genre the recipe names in "filler"',
    'playlists': 'top up from other playlists',
    'random': 'top up with random songs',
    'similar': 'top up with similar songs',
    'round': 'make the deck smaller, to whole pages',
}
PAGE_CARDS, MIN_CARDS, DEFAULT_CARDS = 10, 20, 240     # a page is 10 cards (2 letters of 5 strips); a spread is 2 pages

KEYS = {'schema', 'id', 'name', 'blurb', 'order', 'source', 'rank', 'cards', 'short', 'short_playlists', 'filler', 'seed', 'genre', 'genre_any', 'text',
        'allow_genre', 'exclude_genre', 'exclude_artist', 'years', 'max_per_artist', 'split_cards', 'decade_cap', 'deep_cuts'}


def _names(v):
    return isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v)


def normalize(raw, label='recipe'):
    """(recipe with defaults, problems, warnings) for one recipe read from JSON."""
    problems, warnings = [], []
    if not isinstance(raw, dict): return {}, [f'{label}: a recipe must be a JSON object'], []
    r = dict(raw)
    r['schema'] = r.get('schema', SCHEMA)
    if r['schema'] != SCHEMA: problems.append(f'schema is {r["schema"]!r}: this version understands {SCHEMA}. The recipe may be for another version of Spin-O-Matic.')

    for k in ('id', 'name'):
        if not isinstance(r.get(k), str) or not r[k].strip(): problems.append(f'"{k}" is missing')
    if isinstance(r.get('id'), str) and not re.fullmatch(r'[a-z0-9][a-z0-9-]*', r['id']):
        problems.append(f'id "{r["id"]}" may only use lower-case letters, digits and hyphens')
    for k in sorted(set(r) - KEYS): warnings.append(f'"{k}" is not a recipe setting and is ignored')

    src = r.get('source', {'type': 'library'})
    if not isinstance(src, dict): problems.append('"source" must look like {"type": "library"}'); src = {'type': 'library'}
    stype = src.get('type', 'library')
    text, song = src.get('text'), src.get('song')
    src = {'type': stype, 'playlists': src.get('playlists', []), 'min_rating': src.get('min_rating', 0)}
    if stype == 'mood':
        src['text'] = ' '.join(text.split()) if isinstance(text, str) else ''
        if not 0 < len(src['text']) <= 200: problems.append('a mood source needs "text": a few words about the sound, at most 200 letters')
    if stype == 'like':
        src['song'] = song
        if song is not None and not (isinstance(song, dict) and all(isinstance(song.get(k), str) and song[k] for k in ('id', 'title', 'artist'))):
            problems.append('"song" must look like {"id": "...", "title": "...", "artist": "..."}')
        if bool(song) == bool(src['playlists']) or (src['playlists'] and not _names(src['playlists'])):
            problems.append('a like source needs either "song": {...} or "playlists": ["Name", ...]')
    if stype not in SOURCES: problems.append(f'source type "{stype}" is not one of: {", ".join(SOURCES)}')
    if stype == 'playlists' and not _names(src['playlists']): problems.append('a playlists source needs "playlists": ["Name", ...]')
    if stype not in ('playlists', 'like') and src['playlists']: warnings.append(f'"playlists" is ignored for a {stype} source')
    if stype == 'rating':
        if not isinstance(src['min_rating'], int) or isinstance(src['min_rating'], bool) or not 1 <= src['min_rating'] <= 5:
            problems.append('a rating source needs "min_rating" from 1 to 5')
    elif src['min_rating']: warnings.append(f'"min_rating" is ignored for a {stype} source')
    r['source'] = src

    r['rank'] = r.get('rank', 'popularity')
    if r['rank'] not in RANKS: problems.append(f'rank "{r["rank"]}" is not one of: {", ".join(RANKS)}')
    r['short'] = r.get('short', 'ask')
    if r['short'] not in SHORT: problems.append(f'short "{r["short"]}" is not one of: {", ".join(SHORT)}')
    r['short_playlists'] = r.get('short_playlists', [])
    if r['short'] == 'playlists' and not _names(r['short_playlists']): problems.append('short "playlists" needs "short_playlists": ["Name", ...]')

    cards = r['cards'] = r.get('cards', DEFAULT_CARDS)
    if not isinstance(cards, int) or isinstance(cards, bool) or cards < MIN_CARDS or cards % PAGE_CARDS:
        problems.append(f'"cards" must be a multiple of {PAGE_CARDS} and at least {MIN_CARDS} (one spread of two pages, 40 songs); it is {cards!r}')
    elif cards > DEFAULT_CARDS:
        problems.append(f'"cards" can be at most {DEFAULT_CARDS}: that fills every letter on the jukebox; it is {cards}')
    seed = r['seed'] = r.get('seed')
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)): problems.append('"seed" must be a whole number')

    yrs = r.get('years')
    if yrs is not None and not (isinstance(yrs, list) and len(yrs) == 2 and all(isinstance(y, int) for y in yrs) and yrs[0] <= yrs[1]):
        problems.append('"years" must be [from, to], such as [1970, 1979]')
    cap = r.get('decade_cap')
    if cap is not None and not (isinstance(cap, (int, float)) and 0 < cap <= 1): problems.append('"decade_cap" must be above 0 and at most 1')
    if r.get('deep_cuts') not in (None, True, False): problems.append('"deep_cuts" must be true or false')
    if r.get('deep_cuts') and r['rank'] != 'popularity': warnings.append('"deep_cuts" only works with the popularity ranking and is ignored')
    mpa = r.get('max_per_artist')
    if mpa is not None and not (isinstance(mpa, int) and mpa >= 1): problems.append('"max_per_artist" must be a whole number from 1')
    fill = r.get('filler')
    if fill is not None and not (isinstance(fill, dict) and isinstance(fill.get('genre'), str)): problems.append('"filler" must look like {"genre": "pop|soul"}')
    if r['short'] == 'filler' and not fill: problems.append('short "filler" needs "filler": {"genre": "pop|soul"}')
    return r, [f'{label}: {p}' for p in problems], [f'{label}: {w}' for w in warnings]


def load(path):
    label = path.replace('\\', '/').rsplit('/', 1)[-1]
    try:
        with open(path, encoding='utf-8') as f: raw = json.load(f)
    except (OSError, ValueError) as e:
        return {}, [f'{label}: cannot be read ({e})'], []
    return normalize(raw, label)


def describe(r):
    """One plain sentence about the deck this recipe makes."""
    s = r['source']
    lists = 'the playlist' + ('s ' if len(s['playlists']) != 1 else ' ') + ' and '.join(f'"{p}"' for p in s['playlists'])
    where = {'library': 'the whole library', 'starred': 'your starred songs',
             'rating': f'songs rated {s["min_rating"]} stars or more',
             'playlists': lists, 'mood': f'songs that sound like "{s.get("text")}"',
             'like': 'songs that sound like ' + (f'"{s["song"]["title"]}" by {s["song"]["artist"]}' if s.get('song') else lists)}.get(s['type'], s['type'])
    n = r['cards']
    return f'{n} cards ({n * 2} songs, {n // PAGE_CARDS} pages) from {where}, chosen by {RANKS.get(r["rank"], r["rank"])}' + (', with a quarter deep cuts' if r.get('deep_cuts') and r['rank'] == 'popularity' else '')
