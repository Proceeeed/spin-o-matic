"""Can the library fill the decks? Counts what it offers, as JSON for the setup page and the Library tab.
Reads the library only: no network, nothing written. A deck needs 240 cards (two songs each, 480 songs)."""
import collections, sys, os, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jukelib as J
import similar
import build_decks as B

def main():
    real, sys.stdout = sys.stdout, sys.stderr        # the answer goes to stdout as one JSON object; any chatter goes to stderr
    db = J.NAVIDROME_DB
    if not J.sources.available(db): sys.exit(f'No library: no Navidrome database at {db}, and no music server set up.')
    B.load(db)
    T = B.T
    usable = dict(B.pool({}))
    artists = {}
    for i, t in usable.items(): artists.setdefault(J.artist_key(t), []).append(t)
    sizes = [len({J.norm(x['Name']) for x in v}) for v in artists.values()]      # different songs by each artist
    two = cards1 = sum(1 for k in sizes if k >= 2)
    cards3 = sum(min(3, k // 2) for k in sizes)
    ids = sum(1 for t in usable.values() if t.get('Recording') or t.get('ArtistMbid'))
    years = sum(1 for t in usable.values() if t.get('Year'))
    no_genre = sum(1 for t in usable.values() if not (t.get('Genre') or '').strip())
    xmas = sum(1 for t in T.values() if t.get('Holiday'))
    mix = J.genre_mix(usable, lambda i, t: True)
    odd = collections.Counter(g for t in T.values() if (g := (t.get('Genre') or '').strip()) and (J.NOT_MUSIC.search(g) or g.lower() in J.HIDDEN))      # kept off unless the host lets them on
    top_share = round(100 * max(mix.values()) / max(1, sum(mix.values()))) if mix else 0
    uname = J.navidrome_account(db)[1]
    starred = sum(1 for t in usable.values() if t.get('Starred'))
    rated = sum(1 for t in usable.values() if t.get('Rating'))
    played = sum(1 for t in usable.values() if t.get('Plays'))
    pls = J.navidrome_playlists(db)
    hints = genre_hints(usable) if similar.enabled() else []
    verdict = 'plenty' if cards1 >= 2 * B.TOTAL else 'enough' if cards1 >= B.TOTAL else 'tight' if cards3 >= B.TOTAL else 'small'
    real.write(json.dumps({'ok': True, 'songs': len(T), 'usable': len(usable), 'artists': len(artists), 'artists_two': two, 'no_genre': no_genre,
        'no_year': len(usable) - years, 'popularity': B.POP_INFO, 'genres_used': len(mix), 'genre_top': (max(mix, key=mix.get) if mix else ''), 'genre_top_share': top_share, 'genre_names': sorted({(t.get('Genre') or '').strip() for t in usable.values()} - {''}, key=str.lower), 'not_music': [{'name': g, 'songs': n, 'off': not J.genre_key(g)} for g, n in odd.most_common()], 'christmas': xmas, 'skip_genres': J.config.skip_genres(), 'no_id': len(usable) - ids, 'cards_one': cards1, 'cards_three': cards3, 'need': B.TOTAL, 'verdict': verdict,
        'account': uname, 'accounts': [u[1] for u in J.navidrome_users(db)], 'starred': starred, 'rated': rated, 'played': played,
        'playlists': {n: len(v['songs']) for n, v in pls.items()}, 'notes': list(dict.fromkeys(J.NOTES)), 'genre_hints': hints}))

def genre_hints(usable, path=None, most=20):
    """For artists with untagged songs: the genre most common among the artists their listeners also play. A suggestion to read,
    never written into any file."""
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
