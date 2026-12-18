"""Building a deck and 86, on a small made-up library. No network. Run from jukebox/:  python3 -I tests/test_build.py"""
import collections, contextlib, hashlib, io, json, os, sys, tempfile, unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.argv = sys.argv[:1]
import build_decks as B, eighty_six as E, recipe as R, similar, years
J = B.J


def track(artist, n, genre='Rock', year=1985, plays=0):
    return {'Name': f'{artist} tune {n}', 'Artist': artist, 'Album Artist': artist, 'Album': f'{artist} album', 'Genre': genre, 'Genres': [genre], 'Year': year, 'First': year,
            'Kind': 'MPEG audio file', 'Plays': plays, 'Path': f'{artist}/{n}.mp3', 'Duration': 100 + n, 'Holiday': bool(J.CHRISTMAS.search(genre))}


class Building(unittest.TestCase):
    def library(self, tracks, playlists=None):
        self.T = {f'id{i}': t for i, t in enumerate(tracks)}
        def ok(tid, t, allow=None): return not J.CHRISTMAS.search(t['Genre']) or bool(allow and allow.search(t['Genre']))
        lists = {n: {'songs': [i for i, t in self.T.items() if t['Artist'] in who]} for n, who in (playlists or {}).items()}
        for target, name, value in ((B, 'T', self.T), (B, 'ok', ok), (B, 'NEVER', set()), (B, 'BLOCKED_SONGS', set()), (B, 'BANNED', set()), (B, 'POP', {}), (B, 'FAM_NAMES', {}),
                                    (B, 'POP_MODE', 'none'), (B, 'load', lambda db: None), (B, 'banned_for', lambda i: set()), (B, 'LOOKUP', False),
                                    (J, 'save_cache', lambda: None), (J, 'navidrome_playlists', lambda db: lists), (similar, 'enabled', lambda: False)):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)
        B._depth.clear(); B._EARLIEST.clear(); B._best.clear()

    def build(self, **kw):
        r, problems, _ = R.normalize({'schema': 2, 'id': 'x', 'name': 'X', 'seed': 1, **kw})
        self.assertEqual(problems, [])
        with contextlib.redirect_stdout(io.StringIO()): return B.build(r)

    def test_every_code_plays_the_exact_song_on_its_strip(self):
        self.library([track(f'A{a}', n) for a in range(30) for n in range(2)])
        recs, tracks = self.build(cards=20)
        self.assertEqual((len(recs), len(tracks)), (20, 40))
        for i, rec in enumerate(recs):
            for side, code in zip('AB', B.codes(B.LETTERS, i)):
                t = self.T[tracks[code]['id']]
                self.assertEqual((t['Name'], t['Path']), (rec['title' + side], tracks[code]['path']))

    def test_no_decade_takes_over_when_there_is_a_choice(self):
        self.library([track(f'{y}-{a}', n, year=y, plays=90 if y == 1975 else 0) for y in (1965, 1975, 1985, 1995, 2005) for a in range(20) for n in range(2)])
        recs, _ = self.build(cards=20, decade_cap=0.2)
        self.assertEqual(set(collections.Counter(r['year'] // 10 for r in recs).values()), {4})

    def test_holiday_deck_holds_every_christmas_song_then_its_own_filler(self):
        xmas = [track('Ann', n, 'Christmas') for n in range(5)] + [track('Bob', 1, 'Christmas')] + [track('Cy', 1, 'Christmas')]
        self.library(xmas + [track('Cy', 2, 'Jazz')] + [track(f'Pop{a}', n, 'Pop') for a in range(20) for n in range(2)] + [track(f'Metal{a}', n, 'Metal', plays=99) for a in range(20) for n in range(2)])
        recs, tracks = self.build(cards=20, genre='christmas', allow_genre='christmas', max_per_artist=999, split_cards=True, short='filler', filler={'genre': 'pop'})
        on = {t['id'] for t in tracks.values()}
        self.assertEqual({i for i, t in self.T.items() if t['Genre'] == 'Christmas'} - on, set())
        self.assertEqual({r['genre'] for r in recs if r.get('filler')}, {'Pop'})

    def test_podcasts_stay_off_unless_chosen(self):
        self.library([track(f'A{a}', n) for a in range(20) for n in range(2)] + [track(f'P{a}', n, 'Podcast', plays=99) for a in range(20) for n in range(2)], {'Mix': {f'P{a}' for a in range(20)} | {f'A{a}' for a in range(20)}})
        for kw in ({}, {'source': {'type': 'playlists', 'playlists': ['Mix']}}):
            self.assertNotIn('Podcast', {r['genre'] for r in self.build(cards=20, **kw)[0]})
        self.assertEqual({r['genre'] for r in self.build(cards=20, genre='podcast')[0]}, {'Podcast'})

    def test_a_fill_keeps_to_the_recipes_years(self):
        self.library([track(f'A{a}', n, 'Goth') for a in range(5) for n in range(2)] + [track(f'B{a}', n, year=1995, plays=99) for a in range(30) for n in range(2)] + [track(f'C{a}', n) for a in range(30) for n in range(2)],
                     {'Mix': {f'A{a}' for a in range(5)}})
        recs, _ = self.build(cards=20, source={'type': 'playlists', 'playlists': ['Mix']}, years=[1980, 1989], short='similar')
        self.assertEqual({r['year'] for r in recs}, {1985})

    def test_a_short_source_asks_unless_the_recipe_says(self):
        self.library([track(f'A{a}', n) for a in range(25) for n in range(2)])
        with self.assertRaises(B.ShortSource) as e: self.build(cards=40)
        self.assertEqual((e.exception.have, e.exception.total), (25, 40))
        self.assertEqual(len(self.build(cards=40, short='round')[0]), 20)

    def test_deep_cuts_take_a_quarter_from_the_artists_on_the_deck(self):
        hits = [track(f'A{a}', n, plays=0) | {'L': 1000} for a in range(40) for n in range(2)]
        gems = [track(f'A{a}', n, plays=40) | {'L': 0} for a in range(40) for n in range(5, 7)]
        self.library(hits + gems)
        with mock.patch.object(B, 'listens', lambda t: t['L']), mock.patch.object(B, 'MIN_LISTENS', 500):
            recs, tracks = self.build(cards=20, max_per_artist=1, deep_cuts=True)
        deep = [t for t in tracks.values() if ' tune 5' in t['title'] or ' tune 6' in t['title']]
        self.assertEqual(len(deep), 10)
        on = {r['artistA'] for r in recs}
        self.assertTrue(all(t['artist'] in on for t in deep))
        self.assertEqual(len(recs), 20)

    # ---- 86
    def eighty_six(self, code, **kw):
        recipe = {'schema': 2, 'id': 'x', 'name': 'X', 'seed': 1, 'cards': 20, **kw}
        recs, tracks = self.build(**recipe)
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        B.put_deck(os.path.join(folder.name, 'data'), {'id': 'x', 'letters': B.LETTERS[:4], 'records': recs}, tracks)
        path = os.path.join(folder.name, 'x.json')
        with open(path, 'w') as f: json.dump(recipe, f)
        with mock.patch.object(J.config, 'recipes', return_value={'x': path}), mock.patch.object(E.L, 'OUT', path + '.none'), mock.patch.object(B, 'BANNED_FILE', ''):
            out = E.eighty_six(folder.name, 'x', code, None, None)
        with open(os.path.join(folder.name, 'data', 'decks', 'x.json'), 'rb') as f: raw = f.read()
        with open(os.path.join(folder.name, 'data', 'tracks', 'x.json')) as f: after = json.load(f)
        self.assertEqual(after['stamp'], hashlib.sha1(raw).hexdigest())
        return out, tracks, after['tracks'], json.loads(raw)['records']

    def test_86_takes_another_song_by_the_artist_and_leaves_the_other_side(self):
        self.library([track(f'A{a}', n) for a in range(20) for n in range(3)])
        out, was, now, recs = self.eighty_six('A2')
        self.assertEqual((out['ok'], out['changed']), (True, ['A2']))
        self.assertEqual(now['A1'], was['A1']); self.assertEqual(now['A2']['artist'], was['A2']['artist']); self.assertNotEqual(now['A2']['id'], was['A2']['id'])
        self.assertEqual(recs[0]['titleB'], now['A2']['title'])

    def test_86_stays_in_the_decks_playlist_while_it_has_songs(self):
        mix = {f'A{a}' for a in range(21)}
        self.library([track(f'A{a}', n) for a in range(21) for n in range(2)] + [track(f'Hit{a}', n, plays=999) for a in range(20) for n in range(2)], {'Mix': mix})
        out, _, now, _ = self.eighty_six('A1', source={'type': 'playlists', 'playlists': ['Mix']})
        self.assertTrue(out['ok']); self.assertEqual(out['changed'], ['A1', 'A2']); self.assertIn(now['A1']['artist'], mix)

    def test_86_goes_outside_the_playlist_only_when_it_is_used_up(self):
        mix = {f'A{a}' for a in range(20)}
        self.library([track(f'A{a}', n) for a in range(20) for n in range(2)] + [track('Hit', n, plays=999) for n in range(2)], {'Mix': mix})
        out, _, now, recs = self.eighty_six('A1', source={'type': 'playlists', 'playlists': ['Mix']})
        self.assertTrue(out['ok']); self.assertEqual(now['A1']['artist'], 'Hit'); self.assertTrue(recs[0]['filler'])

    def test_a_song_is_on_a_deck_once_whatever_copies_there_are(self):
        self.library([track(f'A{a}', n) for a in range(8) for n in range(6)] * 2 + [track(f'B{a}', n) for a in range(20) for n in range(2)], {'Mix': {f'A{a}' for a in range(4)}})
        _, tracks = self.build(cards=20, source={'type': 'playlists', 'playlists': ['Mix']}, short='similar')
        self.assertEqual(len({t['title'] for t in tracks.values()}), 40)

    # ---- years found in the background
    def corrected(self, found, **kw):
        """One song on the deck turns out to be from another year. Returns (codes changed, the deck, its first strip before)."""
        tracks = [track(f'A{a}', n, year=1975) for a in range(21) for n in range(2)]
        for t in tracks: t['First'] = None
        self.library(tracks)
        recipe = {'schema': 2, 'id': 'x', 'name': 'X', 'seed': 1, 'cards': 20, **kw}
        recs, on = self.build(**recipe)
        d = E.Deck.__new__(E.Deck)
        d.recipe, d.deck, d.tracks = R.normalize(recipe)[0], {'letters': B.LETTERS[:4], 'records': recs}, on
        before = dict(recs[0])
        self.assertTrue(B.year_unsettled(d.songs(0)[0]))
        with mock.patch.object(J, 'cache', return_value={'years': {B.year_keys(d.songs(0)[0])[0]: found}}):
            self.assertFalse(B.year_unsettled(d.songs(0)[0]))
            return *years.correct('x', d), d, before

    def test_a_found_year_goes_on_the_strip(self):
        changed, touched, d, before = self.corrected(1968)
        self.assertEqual((changed, touched, d.deck['records'][0]), ([], True, before | {'year': 1968}))

    def test_a_song_from_outside_the_decks_years_is_replaced(self):
        changed, _, d, before = self.corrected(1968, years=[1970, 1979])
        self.assertEqual(changed, ['A1', 'A2']); self.assertNotEqual(d.deck['records'][0]['artistA'], before['artistA'])
        self.assertEqual(d.deck['records'][0]['year'], 1975); self.assertEqual(d.tracks['A1']['title'], d.deck['records'][0]['titleA'])


if __name__ == '__main__': unittest.main()
