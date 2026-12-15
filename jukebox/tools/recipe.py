"""Reading a deck recipe: version 1 (the original) and version 2 (sources, ranking, size), checked in plain words.

A recipe is a small JSON file (see recipes/README.md). Version 1 recipes have no "schema" field and keep working unchanged: they
draw on the whole library, rank by ListenBrainz popularity and hold 240 cards. Version 2 adds:

  schema: 2
  source        {"type": "library"}                                     every song (default)
                {"type": "playlists", "playlists": ["Name", ...]}       the songs of one or more Navidrome playlists
                {"type": "starred"}                                     the account's starred songs
                {"type": "rating", "min_rating": 4}                     songs rated at least this many stars (1 to 5)
  rank          popularity | stars | plays | random                     how the best songs are chosen (see RANKS)
  short         what happens when the source has too few songs for the deck (see SHORT)
  short_playlists   ["Name", ...]                                       the playlists to top up from when short is "playlists"
  cards         240                                                     cards in the deck: a multiple of 10 (a page), at least 20 (a spread)
  seed          any whole number                                        makes "random" and playlist shuffles repeatable

Everything version 1 has (genre, years, max_per_artist ...) stays valid as filters.

load(path) -> (recipe, problems, warnings): the recipe with every default filled in, a list of reasons it cannot be used (empty if it
can), and a list of things that are ignored. describe(recipe) says in a sentence what the deck will be.
"""
import json, re

SCHEMA = 2
SOURCES = ('library', 'playlists', 'starred', 'rating')
RANKS = {
    'popularity': 'ListenBrainz popularity (falls back to artist and title where a song has no MusicBrainz id)',
    'stars': 'your own stars, then ratings, then plays',
    'plays': 'how often you have played them',
    'random': 'a random draw',
}
SHORT = {
    'filler': 'fill from the all-purpose mix (what decks have always done)',
    'ask': 'ask when the deck is built (the deck-building screen)',
    'playlists': 'top up from other playlists',
    'random': 'top up with random songs',
    'similar': 'top up with similar songs',
    'round': 'make the deck smaller, to whole pages',
}
PAGE_CARDS, MIN_CARDS, DEFAULT_CARDS = 10, 20, 240     # a page is 10 cards (2 letters of 5 strips); a spread is 2 pages

V1_KEYS = {'id', 'name', 'blurb', 'order', 'quotas', 'any_genre', 'decade_cap', 'include_all', 'also', 'genre', 'text', 'allow_genre',
           'exclude_genre', 'exclude_artist', 'years', 'max_per_artist', 'min_listens', 'split_cards', 'main_max', 'filler'}
V2_KEYS = {'schema', 'source', 'rank', 'short', 'short_playlists', 'cards', 'seed'}


def _names(v):
    return isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v)


def normalize(raw, label='recipe'):
    """(recipe with defaults, problems, warnings) for one recipe read from JSON."""
    problems, warnings = [], []
    if not isinstance(raw, dict): return {}, [f'{label}: a recipe must be a JSON object'], []
    r = dict(raw)
    schema = r.get('schema', 1)
    if schema not in (1, 2):
        problems.append(f'schema is {schema!r}: this version understands 1 and 2. The recipe may be for a newer Spin-O-Matic.')
    used = sorted(k for k in r if k in V2_KEYS - {'schema'})
    if 'schema' not in raw and used:
        problems.append(f'{", ".join(used)} {"is" if len(used) == 1 else "are"} only understood by version 2 recipes. Add "schema": 2.')

    for k in ('id', 'name'):
        if not isinstance(r.get(k), str) or not r[k].strip(): problems.append(f'"{k}" is missing')
    if isinstance(r.get('id'), str) and not re.fullmatch(r'[a-z0-9][a-z0-9-]*', r['id']):
        problems.append(f'id "{r["id"]}" may only use lower-case letters, digits and hyphens')
    for k in sorted(set(r) - V1_KEYS - V2_KEYS): warnings.append(f'"{k}" is not a recipe setting and is ignored')

    src = r.get('source', {'type': 'library'})
    if not isinstance(src, dict): problems.append('"source" must look like {"type": "library"}'); src = {'type': 'library'}
    stype = src.get('type', 'library')
    src = {'type': stype, 'playlists': src.get('playlists', []), 'min_rating': src.get('min_rating', 0)}
    if stype not in SOURCES: problems.append(f'source type "{stype}" is not one of: {", ".join(SOURCES)}')
    if stype == 'playlists' and not _names(src['playlists']): problems.append('a playlists source needs "playlists": ["Name", ...]')
    if stype != 'playlists' and src['playlists']: warnings.append(f'"playlists" is ignored for a {stype} source')
    if stype == 'rating':
        if not isinstance(src['min_rating'], int) or isinstance(src['min_rating'], bool) or not 1 <= src['min_rating'] <= 5:
            problems.append('a rating source needs "min_rating" from 1 to 5')
    elif src['min_rating']: warnings.append(f'"min_rating" is ignored for a {stype} source')
    r['source'] = src

    r['rank'] = r.get('rank', 'popularity')
    if r['rank'] not in RANKS: problems.append(f'rank "{r["rank"]}" is not one of: {", ".join(RANKS)}')
    r['short'] = r.get('short', 'filler')
    if r['short'] not in SHORT: problems.append(f'short "{r["short"]}" is not one of: {", ".join(SHORT)}')
    r['short_playlists'] = r.get('short_playlists', [])
    if r['short'] == 'playlists' and not _names(r['short_playlists']): problems.append('short "playlists" needs "short_playlists": ["Name", ...]')

    cards = r['cards'] = r.get('cards', DEFAULT_CARDS)
    if not isinstance(cards, int) or isinstance(cards, bool) or cards < MIN_CARDS or cards % PAGE_CARDS:
        problems.append(f'"cards" must be a multiple of {PAGE_CARDS} and at least {MIN_CARDS} (one spread of two pages, 40 songs); it is {cards!r}')
    seed = r['seed'] = r.get('seed')
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)): problems.append('"seed" must be a whole number')

    yrs = r.get('years')
    if yrs is not None and not (isinstance(yrs, list) and len(yrs) == 2 and all(isinstance(y, int) for y in yrs) and yrs[0] <= yrs[1]):
        problems.append('"years" must be [from, to], such as [1970, 1979]')
    cap = r.get('decade_cap')
    if cap is not None and not (isinstance(cap, (int, float)) and 0 < cap <= 1): problems.append('"decade_cap" must be above 0 and at most 1')
    mpa = r.get('max_per_artist')
    if mpa is not None and not (isinstance(mpa, int) and mpa >= 1): problems.append('"max_per_artist" must be a whole number from 1')
    ml = r.get('min_listens')
    if ml is not None and not (isinstance(ml, int) and ml >= 0): problems.append('"min_listens" must be 0 or more')
    also = r.get('also', [])
    if not (isinstance(also, list) and all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x) for x in also)):
        problems.append('"also" must be a list of [artist, title] pairs')
    r['schema'] = schema if schema in (1, 2) else 1
    return r, [f'{label}: {p}' for p in problems], [f'{label}: {w}' for w in warnings]


def load(path):
    label = path.replace('\\', '/').rsplit('/', 1)[-1]
    try:
        with open(path, encoding='utf-8') as f: raw = json.load(f)
    except (OSError, ValueError) as e:
        return {}, [f'{label}: cannot be read ({e})'], []
    return normalize(raw, label)


def not_built_yet(r):
    """What this recipe asks for that the builder does not do yet (until phase 3 of the deck builder plan)."""
    out = []
    if r['source']['type'] != 'library': out.append(f'a {r["source"]["type"]} source')
    if r['rank'] != 'popularity': out.append(f'ranking by {r["rank"]}')
    if r['short'] not in ('filler', 'ask'): out.append(f'short "{r["short"]}"')
    if r['cards'] != DEFAULT_CARDS: out.append(f'a deck of {r["cards"]} cards')
    return out


def describe(r):
    """One plain sentence about the deck this recipe makes."""
    s = r['source']
    where = {'library': 'the whole library', 'starred': 'your starred songs',
             'rating': f'songs rated {s["min_rating"]} stars or more',
             'playlists': 'the playlist' + ('s ' if len(s['playlists']) != 1 else ' ') + ' and '.join(f'"{p}"' for p in s['playlists'])}.get(s['type'], s['type'])
    n = r['cards']
    return f'{n} cards ({n * 2} songs, {n // PAGE_CARDS} pages) from {where}, chosen by {RANKS.get(r["rank"], r["rank"])}'
