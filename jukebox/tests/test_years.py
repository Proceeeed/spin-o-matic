"""Checks that a compilation's year does not date a song. Run from jukebox/:  python3 -I tests/test_years.py"""
import os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.argv = sys.argv[:1]
import build_decks as B
import jukelib as J


def song(title, album, year, first=None, collection=False):
    return {'Name': title, 'Artist': 'Band', 'Album Artist': 'Band', 'Album': album, 'Year': year, 'First': first, 'Collection': collection,
            'Genre': 'Rock', 'ArtistMbid': 'm'}


class Years(unittest.TestCase):
    def setUp(self):
        self.old = (B.T, B.FAM_NAMES, B.PREVIEW)
        B.FAM_NAMES, B.PREVIEW = {}, 'x'            # preview: nothing is looked up
        B._EARLIEST.clear()

    def tearDown(self):
        B.T, B.FAM_NAMES, B.PREVIEW = self.old
        B._EARLIEST.clear()

    def year(self, t): return B.year_of({'A': t})

    def test_the_original_album_in_the_library_dates_the_song(self):
        a, b = song('Black Dog', 'IV', 1971, 1971), song('Black Dog', 'Remasters', 1990, None, True)
        B.T = {'1': a, '2': b}
        self.assertEqual(self.year(b), 1971)

    def test_a_compilation_alone_gives_no_year_when_nothing_is_looked_up(self):
        b = song('In the Evening', 'Remasters', 1990, None, True)
        B.T = {'1': b}
        self.assertIsNone(self.year(b))

    def test_an_ordinary_album_keeps_its_tagged_year(self):
        a = song('One', 'Album', 1994, 1994)
        B.T = {'1': a}
        self.assertEqual(self.year(a), 1994)

    def test_remasters_is_a_compilation_but_a_remastered_album_is_not(self):
        self.assertTrue(J.COLLECTION.search('Remasters'))
        self.assertFalse(J.COLLECTION.search('Odelay (Remastered)'))


if __name__ == '__main__':
    unittest.main()
