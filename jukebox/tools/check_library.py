"""Check that the library can fill the decks, before the long build. Reads the library only: no network, nothing written.

  python3 -I tools/check_library.py [path to navidrome.db]

A deck needs 240 cards (two songs each, 480 songs). This counts what the library offers, in plain words, and says what to do
if it falls short."""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jukelib as J
import build_decks as B

def main():
    db = next((a for a in sys.argv[1:] if not a.startswith('--')), J.NAVIDROME_DB)
    if not os.path.exists(db): sys.exit(f'No Navidrome database at {db}. Set NAVIDROME_DB in .env.')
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
    print(f'Songs Navidrome knows:            {len(T):,}')
    print(f'Songs a deck can use:             {len(usable):,}  (podcasts, video and Christmas songs are kept out)')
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

if __name__ == '__main__': main()
