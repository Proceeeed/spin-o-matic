"""The block list: songs and artists kept off every deck, whichever recipe builds it. Standard library only.

    data/blocked.json   {"songs": [[artist, title], ...], "artists": [name, ...]}

Someone who 86s a song is asked whether to keep that song, or the artist, off every deck. A block takes effect the next time a deck is built.
The Library tab of the builder page lists what is blocked and lets it back in.
"""
import json, os

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'blocked.json')


def load(path=None):
    try:
        d = json.load(open(path or FILE, encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    return {'songs': [list(x) for x in d.get('songs', []) if len(x) == 2], 'artists': [a for a in d.get('artists', []) if isinstance(a, str)]}


def save(d, path=None):
    path = path or FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(path + '.tmp', path)


def _same(a, b): return a.strip().lower() == b.strip().lower()


def add(kind, artist, title=None, path=None):
    """kind: 'song' (artist and title) or 'artist'. Returns True if it was not blocked already."""
    d = load(path)
    if kind == 'artist':
        if any(_same(a, artist) for a in d['artists']): return False
        d['artists'].append(artist)
    elif kind == 'song' and title:
        if any(_same(a, artist) and _same(t, title) for a, t in d['songs']): return False
        d['songs'].append([artist, title])
    else: raise ValueError('kind must be "song" (with a title) or "artist"')
    save(d, path); return True


def remove(kind, artist, title=None, path=None):
    d = load(path); n = len(d['songs']) + len(d['artists'])
    if kind == 'artist': d['artists'] = [a for a in d['artists'] if not _same(a, artist)]
    else: d['songs'] = [x for x in d['songs'] if not (_same(x[0], artist) and _same(x[1], title or ''))]
    save(d, path); return len(d['songs']) + len(d['artists']) < n
