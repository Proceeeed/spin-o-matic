"""Checks for tools/recipe.py. Run from jukebox/:  python3 -I tests/test_recipe.py"""
import os, sys, unittest, glob
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools'))
import recipe as R

BASE = {'id': 'x-deck', 'name': 'X'}
def check(**kw): return R.normalize({**BASE, **kw}, 'x.json')

class Version1(unittest.TestCase):
    def test_plain_recipe_gets_defaults(self):
        r, problems, warnings = check()
        self.assertEqual((problems, warnings), ([], []))
        self.assertEqual((r['schema'], r['rank'], r['short'], r['cards']), (1, 'popularity', 'filler', 240))
        self.assertEqual(r['source']['type'], 'library')
        self.assertEqual(R.not_built_yet(r), [])
    def test_v1_filters_pass_through(self):
        r, problems, _ = check(any_genre=True, decade_cap=0.2, years=[1970, 1979], max_per_artist=2, min_listens=0, also=[['A', 'B']])
        self.assertEqual(problems, []); self.assertEqual(r['decade_cap'], 0.2)
    def test_shipped_recipes_are_valid(self):
        for f in glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'recipes', '*.json')):
            r, problems, warnings = R.load(f)
            self.assertEqual((problems, warnings, R.not_built_yet(r)), ([], [], []), f)
    def test_v2_fields_need_schema_2(self):
        _, problems, _ = check(rank='stars')
        self.assertTrue(any('schema' in p for p in problems))
    def test_unknown_key_is_a_warning_not_an_error(self):
        _, problems, warnings = check(colour='red')
        self.assertEqual(problems, []); self.assertEqual(len(warnings), 1)
    def test_missing_name_and_bad_id(self):
        _, problems, _ = R.normalize({'id': 'Bad Id'}, 'y.json')
        self.assertEqual(len(problems), 2)

class Version2(unittest.TestCase):
    def test_playlist_deck(self):
        r, problems, _ = check(schema=2, source={'type': 'playlists', 'playlists': ['A', 'B']}, rank='random', seed=7, cards=40, short='round')
        self.assertEqual(problems, [])
        self.assertEqual(len(R.not_built_yet(r)), 4)
        self.assertIn('"A" and "B"', R.describe(r))
    def test_playlists_source_needs_names(self):
        for src in ({'type': 'playlists'}, {'type': 'playlists', 'playlists': []}, {'type': 'playlists', 'playlists': [1]}):
            self.assertTrue(check(schema=2, source=src)[1], src)
    def test_rating_source_needs_1_to_5(self):
        for bad in (0, 6, 'x', True, None): self.assertTrue(check(schema=2, source={'type': 'rating', 'min_rating': bad})[1], bad)
        self.assertEqual(check(schema=2, source={'type': 'rating', 'min_rating': 5})[1], [])
    def test_unknown_source_rank_short(self):
        self.assertTrue(check(schema=2, source={'type': 'moon'})[1])
        self.assertTrue(check(schema=2, rank='loudness')[1])
        self.assertTrue(check(schema=2, short='cry')[1])
    def test_short_playlists_needs_names(self):
        self.assertTrue(check(schema=2, short='playlists')[1])
        self.assertEqual(check(schema=2, short='playlists', short_playlists=['P'])[1], [])
    def test_deck_size_is_whole_pages_and_at_least_a_spread(self):
        for ok in (20, 30, 240): self.assertEqual(check(schema=2, cards=ok)[1], [], ok)
        for bad in (0, 10, 25, 245, '240', True): self.assertTrue(check(schema=2, cards=bad)[1], bad)
    def test_newer_schema_is_refused(self):
        self.assertTrue(any('newer' in p for p in check(schema=3)[1]))
    def test_ignored_fields_warn(self):
        _, problems, warnings = check(schema=2, source={'type': 'starred', 'playlists': ['A'], 'min_rating': 3})
        self.assertEqual(problems, []); self.assertEqual(len(warnings), 2)
    def test_bad_filters(self):
        for kw in ({'years': [1980, 1970]}, {'years': 'x'}, {'decade_cap': 0}, {'decade_cap': 2}, {'max_per_artist': 0}, {'min_listens': -1}, {'also': ['x']}):
            self.assertTrue(check(**kw)[1], kw)

if __name__ == '__main__': unittest.main()
