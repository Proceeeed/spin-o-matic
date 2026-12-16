#!/usr/bin/env python3 -I
"""What the deck builder page needs to know about the library, printed as JSON. Read-only: nothing is written.

  python3 -I tools/builder_api.py sources | accounts

Gives the Navidrome accounts and which one is read, the playlists with their sizes, how many songs are starred, rated and played,
and how complete the library's genre, year and MusicBrainz tags are. The playback service runs this, so it stays small.
"""
import json, os, sys, collections
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
cmd = sys.argv[1] if len(sys.argv) > 1 else ''
sys.argv = sys.argv[:1]                       # build_decks reads its options from the command line
import jukelib as J
import build_decks as B


def sources():
    db = J.config.navidrome_db()
    if not J.sources.available(db): return {'ok': False, 'problems': [f'No library: no Navidrome database at {db}, and no music server set up.']}
    B.load(db)
    uid, uname = J.navidrome_account(db)
    T = B.T
    rated = collections.Counter(t['Rating'] for t in T.values() if t.get('Rating'))
    # the library's own genres: each song's FIRST genre (what a deck's genre filter reads), with how many songs have it
    firsts = collections.Counter((t.get('Genre') or '').strip() for t in T.values() if not (t.get('Podcast') or t.get('Movie') or t.get('TV Show')))
    firsts.pop('', None)
    every = collections.Counter(x.strip() for t in T.values() if not (t.get('Podcast') or t.get('Movie') or t.get('TV Show')) for x in set(t.get('Genres') or []))
    every.pop('', None)
    genres_all = [{'name': g, 'songs': n, 'hidden': bool(J.SKIPGENRE.search(g)), 'first': g in firsts} for g, n in sorted(every.items(), key=lambda x: (-x[1], x[0].lower()))]
    holiday = sum(1 for t in T.values() if t.get('Holiday') and not (t.get('Podcast') or t.get('Movie') or t.get('TV Show')))     # songs tagged Christmas or holiday in any genre, or before a re-tagging
    genres = [{'name': g, 'songs': n, 'hidden': bool(J.SKIPGENRE.search(g))} for g, n in sorted(firsts.items(), key=lambda x: (-x[1], x[0].lower()))]
    return {'ok': True, 'songs': len(T), 'accounts': [u[1] for u in J.navidrome_users(db)], 'account': uname, 'notes': list(dict.fromkeys(J.NOTES)),
            'playlists': [{'name': n, 'owner': p['owner'], 'songs': len(p['songs'])} for n, p in sorted(J.navidrome_playlists(db).items())],
            'starred': sum(1 for t in T.values() if t.get('Starred')),
            'rated': {str(k): rated.get(k, 0) for k in range(1, 6)},
            'imported_ratings': sum(1 for t in T.values() if t.get('RatingFrom') == 'imported'),
            'played': sum(1 for t in T.values() if t.get('Plays')),
            'genres': genres, 'genres_all': genres_all, 'holiday': holiday, 'skip_pattern': J.config.skip_genres() or '',
            'health': B.health()}


def accounts():
    db = J.config.navidrome_db()
    if not J.sources.available(db): return {'ok': False, 'problems': [f'No library: no Navidrome database at {db}, and no music server set up.']}
    return {'ok': True, 'accounts': [u[1] for u in J.navidrome_users(db)]}


if __name__ == '__main__':
    if cmd == 'accounts': print(json.dumps(accounts()))
    elif cmd == 'sources': print(json.dumps(sources(), ensure_ascii=False))
    else: sys.exit(__doc__)
