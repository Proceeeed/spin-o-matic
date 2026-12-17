#!/usr/bin/env python3
"""Similar-artist matches: off unless turned on, and what they change when on. No network. Run: python3 tests/test_similar.py"""
import contextlib, io, os, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import build_decks as B, check_library, improve_deck, recipe as R, similar


def track(artist, n, genre='Rock', mbid=None):
    return {'Name': f'{artist} song {n}', 'Artist': artist, 'Genre': genre, 'Year': 1985, 'Album': f'{artist} album', 'Track': n, 'ArtistMbid': mbid or 'id-' + artist}


class Scores(unittest.TestCase):
    def test_each_seed_counts_its_best_match_as_one_and_seeds_add_up(self):
        table = {'s1': (0, [['a', 100], ['b', 50], ['s2', 80]]), 's2': (0, [['b', 10]])}
        self.assertEqual(similar.scores(['s1', 's2'], table), {'a': 1.0, 'b': 1.5})

    def test_nothing_is_asked_when_off(self):
        with mock.patch.object(similar, 'enabled', return_value=False), mock.patch.object(similar, 'fetch') as fetch:
            similar.main()
            fetch.assert_not_called()

    def test_known_artists_are_not_asked_again_for_a_month(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, 'side.db')
            with mock.patch.object(similar, 'fetch', return_value=[['x', 1]]) as fetch:
                self.assertEqual(similar.update(['a', 'b'], db, pause=0, say=lambda *a: None), 2)
                self.assertEqual(similar.update(['a', 'b'], db, pause=0, say=lambda *a: None), 0)
                self.assertEqual(fetch.call_count, 2)


class Rules(unittest.TestCase):
    def test_a_recipe_that_chose_its_own_fill_keeps_it(self):
        self.assertTrue(improve_deck.takes_matches({'short': 'filler'}))
        self.assertTrue(improve_deck.takes_matches({'short': 'similar'}))
        for short in ('ask', 'random', 'playlists', 'round'):
            self.assertFalse(improve_deck.takes_matches({'short': short}))

    def test_a_deck_has_at_most_240_cards(self):
        _, problems, _ = R.normalize({'schema': 2, 'id': 'x', 'name': 'X', 'cards': 250})
        self.assertTrue(any('at most 240' in p for p in problems))


class Filling(unittest.TestCase):
    """A short source filled with "similar": the same artists, then those their listeners also play, then genre and decade."""
    def setUp(self):
        tracks = [track('Seed', n) for n in range(1, 3)]
        tracks += [track('Near', n, 'Jazz') for n in range(1, 3)] + [track('Far', n) for n in range(1, 3)]
        self.T = {str(i): t for i, t in enumerate(tracks)}
        patches = [mock.patch.object(B, k, v) for k, v in {'T': self.T, 'ok': lambda *a: True, 'NEVER': set(), 'BLOCKED_SONGS': set(), 'BANNED': set(),
                   'MIN_LISTENS': 0, 'POP_MODE': 'none', 'POP': {}, 'QUICK': True}.items()]
        patches.append(mock.patch.object(similar, 'known', return_value={'id-Seed': (0, [['id-Near', 5]])}))
        for p in patches: p.start(); self.addCleanup(p.stop)
        B._depth.clear()

    def fill(self, on):
        sc = B.scorer('popularity', 1)
        main, _ = B.make_cards([x for x in self.T.items() if x[1]['Artist'] == 'Seed'], sc)
        r = {'name': 'T', 'short': 'similar', 'cards': 2}
        with mock.patch.object(similar, 'enabled', return_value=on), contextlib.redirect_stdout(io.StringIO()):
            deck, _ = B.fill_short(r, main, 2, 1, sc)
        return deck[1]

    def test_listeners_also_play_comes_before_genre_and_decade(self):
        card = self.fill(True)
        self.assertEqual((card['A']['Artist'], card['also'], card['kind']), ('Near', True, 'filler'))

    def test_off_leaves_the_fill_as_it_was(self):
        card = self.fill(False)
        self.assertEqual(card['A']['Artist'], 'Far')
        self.assertFalse(card.get('also'))


class Hints(unittest.TestCase):
    def test_a_genre_is_suggested_from_the_neighbors(self):
        usable = {'1': track('Untagged', 1, ''), '2': track('Friend', 1, 'Goth')}
        with mock.patch.object(similar, 'known', return_value={'id-Untagged': (0, [['id-Friend', 3]])}):
            self.assertEqual(check_library.genre_hints(usable), [{'artist': 'Untagged', 'songs': 1, 'genre': 'Goth'}])
        self.assertEqual(usable['1']['Genre'], '')


if __name__ == '__main__':
    unittest.main()
