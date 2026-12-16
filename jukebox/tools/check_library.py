"""Check that the library can fill the decks, before the long build. Reads the library only: no network, nothing written.

  python3 -I tools/check_library.py [path to navidrome.db]

A deck needs 240 cards (two songs each, 480 songs). This counts what the library offers, in plain words, and says what to do
if it falls short."""
import sys, os, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jukelib as J
import similar
import build_decks as B

def main():
    as_json = '--json' in sys.argv
    real = sys.stdout
    if as_json: sys.stdout = sys.stderr              # --json: the answer goes to stdout as one JSON object, the text to stderr
    db = next((a for a in sys.argv[1:] if not a.startswith('--')), J.NAVIDROME_DB)
    if not J.sources.available(db): sys.exit(f'No library: no Navidrome database at {db}, and no music server set up.')
    B.load(db)
    T = B.T
    usable = {i: t for i, t in T.items() if B.ok(i, t)}
    artists = {}
    for i, t in usable.items(): artists.setdefault(J.artist_key(t), []).append(t)
    two = sum(1 for v in artists.values() if len({J.norm(x['Name']) for x in v}) >= 2)
    n = len(usable) or 1
    pct = lambda k: round(100 * k / n)
    ids = sum(1 for t in usable.values() if t.get('Recording') or t.get('ArtistMbid'))
    years = sum(1 for t in usable.values() if t.get('Year'))
    cards1 = len(B.make_cards(B.pool({'any_genre': True, 'min_listens': 0}), {'min_listens': 0, 'max_per_artist': 1}))
    cards3 = len(B.make_cards(B.pool({'any_genre': True, 'min_listens': 0}), {'min_listens': 0, 'max_per_artist': 3}))
    no_genre = sum(1 for t in usable.values() if not (t.get('Genre') or '').strip())
    xmas = sum(1 for t in T.values() if t.get('Holiday'))
    import collections
    mix = J.genre_mix(usable, lambda i, t: True)                                         # the library's own genres, as standard decks share the cards out
    off = collections.Counter((t.get('Genre') or '').strip() for t in usable.values() if (t.get('Genre') or '').strip() and not J.family(t.get('Genre')))
    top_share = round(100 * max(mix.values()) / max(1, sum(mix.values()))) if mix else 0
    print(f'Songs Navidrome knows:            {len(T):,}')
    print(f'Songs a deck can use:             {len(usable):,}  (podcasts and video are never used; genres in the "skip_genres" setting, Christmas by default, are kept off regular decks)')
    print(f'Artists:                          {len(artists):,}  ({two:,} with two or more songs)')
    print(f'Songs with MusicBrainz ids:       {pct(ids)}%  (lets the popularity lookup be fast and exact)')
    print(f'Songs with a year:                {pct(years)}%')
    print(f'Cards possible, one per artist:   {cards1:,}  (a deck needs {B.TOTAL})')
    print(f'Cards possible, up to 3 per artist: {cards3:,}')
    uid, uname = J.navidrome_account(db)
    J.NOTES[:] = list(dict.fromkeys(J.NOTES))
    starred = sum(1 for t in usable.values() if t.get('Starred'))
    rated = sum(1 for t in usable.values() if t.get('Rating'))
    imported = sum(1 for t in usable.values() if t.get('RatingFrom') == 'imported')
    played = sum(1 for t in usable.values() if t.get('Plays'))
    plays_in = sum(1 for t in usable.values() if t.get('PlaysImported'))
    print(f'Account read for stars and ratings: {uname or "none"}')
    print(f'  starred {starred:,}   rated {rated:,}' + (f' ({imported:,} of them imported from personal/imported_ratings.json)' if imported else '') + f'   ever played {played:,}' + (f' ({plays_in:,} counting imported play counts)' if plays_in else '') + f'  (of {len(usable):,} songs)')
    pls = J.navidrome_playlists(db)
    print(f'Playlists:                        {len(pls)}' + ''.join(f'\n  {n}: {len(v["songs"]):,} songs' for n, v in pls.items()))
    for note in dict.fromkeys(J.NOTES): print('NOTE:', note)
    print()
    hints = genre_hints(usable) if similar.enabled() else []
    verdict = 'plenty' if cards1 >= 2 * B.TOTAL else 'enough' if cards1 >= B.TOTAL else 'tight' if cards3 >= B.TOTAL else 'small'
    if as_json:
        real.write(json.dumps({'ok': True, 'songs': len(T), 'usable': len(usable), 'artists': len(artists), 'artists_two': two, 'no_genre': no_genre,
            'no_year': len(usable) - years, 'popularity': B.POP_INFO, 'genre_mode': J.GENRE_MODE, 'genres_used': len(mix), 'genre_top': (max(mix, key=mix.get) if mix else ''), 'genre_top_share': top_share, 'genres_not_music': dict(off.most_common(12)), 'christmas': xmas, 'skip_genres': J.config.skip_genres(), 'no_id': len(usable) - ids, 'cards_one': cards1, 'cards_three': cards3, 'need': B.TOTAL, 'verdict': verdict,
            'account': uname, 'accounts': [u[1] for u in J.navidrome_users(db)], 'starred': starred, 'rated': rated, 'played': played,
            'playlists': {n: len(v['songs']) for n, v in pls.items()}, 'notes': list(dict.fromkeys(J.NOTES)), 'genre_hints': hints}))
        return
    if cards1 >= 2 * B.TOTAL:
        print('Good. The library has plenty to choose from: every deck should fill.')
    elif cards1 >= B.TOTAL:
        print('Enough for a deck, but not much choice: decks will share many of the same songs. More music will help.')
    elif cards3 >= B.TOTAL:
        print(f'Just enough, with some artists on up to three cards. {B.TOTAL - cards1} more artists with two songs each would fix it.')
    else:
        print(f'Too small. A deck needs {B.TOTAL} cards and this library can make about {cards3}. Add songs (at least two each from')
        print(f'about {B.TOTAL - cards3} more artists) and run the Navidrome scan again. Until then the build will stop with "only N cards".')
    if ids < 0.5 * n:
        print('\nFew songs carry MusicBrainz ids, so the popularity lookup goes by artist and title: slower and less exact.')
        print('Tagging the library with MusicBrainz Picard or beets first gives much better decks.')
    if cards3 >= B.TOTAL: print('\nNext: build_decks.py --quick for a first deck in minutes, then build_decks.py --lookup for all of them.')

def genre_hints(usable, path=None, most=20):
    """For artists with untagged songs: the genre most common among the artists their listeners also play. A suggestion to read,
    never written into any file."""
    import collections
    table, genres, untagged = similar.known(path), collections.defaultdict(collections.Counter), collections.defaultdict(list)
    for t in usable.values():
        m, g = t.get('ArtistMbid'), (t.get('Genre') or '').strip()
        if m and g: genres[m][g] += 1
        elif m: untagged[m].append(t)
    out = []
    for m, songs in sorted(untagged.items(), key=lambda x: -len(x[1])):
        vote = collections.Counter()
        for other, s in similar.scores([m], table).items():
            if other in genres: vote[genres[other].most_common(1)[0][0]] += s
        if vote: out.append({'artist': songs[0]['Artist'], 'songs': len(songs), 'genre': vote.most_common(1)[0][0]})
        if len(out) >= most: break
    return out

if __name__ == '__main__': main()
