"""Checks for the build report (what a deck left out and why). Run from jukebox/:  python3 -I tests/test_report.py"""
import os, sys, collections, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.argv = sys.argv[:1]                      # build_decks reads its options from the command line
import build_decks as B
import jukelib as J

def song(n, artist, genre='Rock', year=1980, mbid='m'):
    return {'Name': f'Song {n}', 'Artist': artist, 'Album': 'A', 'Genre': genre, 'Year': year, 'ArtistMbid': mbid, 'Kind': 'MPEG audio file'}

class Report(unittest.TestCase):
    def setUp(self):
        self.old = (B.T, B.ok, B.FAM_NAMES, B.POP, B.NEVER, B.BANNED)
        B.T = {str(i): s for i, s in enumerate([
            song(1, 'Ann'), song(2, 'Ann'), song(3, 'Bob', genre=''), song(4, 'Bob', genre=''), song(5, 'Cy', year=0),
            song(6, 'Cy', mbid=''), song(7, 'Di', genre='Polka'), song(8, 'Ed', year=0, mbid=''), song(9, 'Fay', genre='')])}
        B.T['8']['Podcast'] = True
        B.ok = lambda tid, t, allow=None: not t.get('Podcast')
        B.FAM_NAMES, B.POP, B.NEVER, B.BANNED = {}, {}, set(), set()
    def tearDown(self): B.T, B.ok, B.FAM_NAMES, B.POP, B.NEVER, B.BANNED = self.old
    def test_library_health_counts_gaps_in_music_only(self):
        self.assertEqual(B.health(), {'songs': 8, 'no genre': 2, 'no year': 2, 'no MusicBrainz id': 2})
    def test_every_song_left_out_has_one_reason(self):
        why = collections.Counter()
        got = B.pool({'any_genre': True, 'min_listens': 0}, why=why)
        self.assertEqual((len(got), dict(why)), (8, {'not music (podcast, video, no title or artist)': 1}))
    def test_genre_needed_and_missing(self):
        old, J.GENRE_MODE = J.GENRE_MODE, 'families'
        try:
            why = collections.Counter()
            got = B.pool({'min_listens': 0}, why=why)             # families mode, no any_genre: a song needs a genre in one of the families
            self.assertEqual(len(got) + sum(why.values()), 9)
            self.assertEqual(why['no genre tag'], 2); self.assertEqual(why['genre in no family'], 1)
        finally: J.GENRE_MODE = old
    def test_library_mode_uses_the_librarys_own_genres(self):
        old, J.GENRE_MODE = J.GENRE_MODE, 'library'
        try:
            B.T['7']['Genre'] = 'Spoken Word'                       # Polka is music in its own right; spoken word is not
            why = collections.Counter()
            got = B.pool({'min_listens': 0}, why=why)
            self.assertEqual(why['no genre tag'], 2)
            self.assertEqual(why['a genre that is not music (spoken word, sound effects)'], 1)
            self.assertEqual(J.family('Polka'), 'polka'); self.assertIsNone(J.family('Sound Effects'))
        finally: J.GENRE_MODE = old
    def test_genre_quotas_add_up_and_cap_the_big_genre(self):
        q = J.genre_quotas({'indie': 5000, 'jazz': 300, 'polka': 40, 'tiny': 2}, 100)
        self.assertEqual(sum(q.values()), 100); self.assertNotIn('tiny', q); self.assertLessEqual(max(q.values()), 60)
        self.assertGreaterEqual(q['polka'], 1)
        self.assertEqual(sum(J.genre_quotas({f'g{i}': 50 for i in range(300)}, 40).values()), 40)
    def test_no_popularity_is_split_by_musicbrainz_id(self):
        why = collections.Counter()
        B.pool({'any_genre': True}, why=why)                  # the default floor wants a popularity count, and nothing here has one
        self.assertEqual(why['no popularity found (no MusicBrainz id)'], 2)
        self.assertEqual(why['no popularity found'], 6)

if __name__ == '__main__': unittest.main()
