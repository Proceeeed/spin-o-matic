"""Checks for the block list. Run from jukebox/:  python3 -I tests/test_blocklist.py"""
import os, sys, tempfile, collections, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.argv = sys.argv[:1]
import blocklist, build_decks as B


class Blocks(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), 'spinomatic.db')
    def test_add_remove_and_no_doubles(self):
        self.assertTrue(blocklist.add('artist', 'Some Band', path=self.path))
        self.assertFalse(blocklist.add('artist', 'some band', path=self.path))                     # the same artist, whatever the capitals
        self.assertTrue(blocklist.add('song', 'Some Band', 'Bad Song', path=self.path))
        d = blocklist.load(self.path); self.assertEqual((d['artists'], d['songs']), (['Some Band'], [['Some Band', 'Bad Song']]))
        self.assertTrue(blocklist.remove('song', 'SOME BAND', 'bad song', path=self.path)); self.assertEqual(blocklist.load(self.path)['songs'], [])
        self.assertFalse(blocklist.remove('artist', 'Nobody', path=self.path))
    def test_a_missing_or_broken_file_is_an_empty_list(self):
        self.assertEqual(blocklist.load(self.path), {'songs': [], 'artists': []})
        open(self.path, 'w').write('{nope'); self.assertEqual(blocklist.load(self.path), {'songs': [], 'artists': []})
    def test_builds_leave_blocked_songs_and_artists_out(self):
        old = (B.T, B.ok, B.NEVER, B.BLOCKED_SONGS, B.BANNED)
        try:
            B.T = {'1': {'Name': 'Keep', 'Artist': 'Good Band', 'Genre': 'Rock', 'Kind': 'MPEG audio file'},
                   '2': {'Name': 'Bad Song', 'Artist': 'Mixed Band', 'Genre': 'Rock', 'Kind': 'MPEG audio file'},
                   '3': {'Name': 'Fine Song', 'Artist': 'Mixed Band', 'Genre': 'Rock', 'Kind': 'MPEG audio file'},
                   '4': {'Name': 'Whatever', 'Artist': 'Blocked Band', 'Genre': 'Rock', 'Kind': 'MPEG audio file'}}
            B.ok = lambda tid, t, allow=None: True; B.BANNED = set()
            blocklist.add('artist', 'Blocked Band', path=self.path); blocklist.add('song', 'Mixed Band', 'Bad Song', path=self.path)
            B.BLOCK_FILE = self.path; B.load_blocks()
            why = collections.Counter(); got = B.pool({'any_genre': True, 'min_listens': 0}, why=why)
            self.assertEqual(sorted(t['Name'] for _, t in got), ['Fine Song', 'Keep'])
            self.assertEqual(dict(why), {'artist blocked from every deck': 1, 'song blocked from every deck': 1})
        finally: B.T, B.ok, B.NEVER, B.BLOCKED_SONGS, B.BANNED = old

if __name__ == '__main__': unittest.main()
