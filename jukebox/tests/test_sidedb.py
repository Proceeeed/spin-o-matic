"""Checks for Spin-O-Matic's own database. Run from jukebox/:  python3 -I tests/test_sidedb.py"""
import json, os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.argv = sys.argv[:1]
import sidedb, blocklist


class SideDatabase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(); self.db = os.path.join(self.dir, 'spinomatic.db')

    def test_it_takes_in_the_old_files_once_and_leaves_them(self):
        json.dump({'artists': {'a': {'mbid': 'x'}}, 'years': {'rec|a|s': 1971}}, open(os.path.join(self.dir, 'lookup_cache.json'), 'w'))
        json.dump({'artists': ['Gone'], 'songs': [['B', 'Bad']]}, open(os.path.join(self.dir, 'blocked.json'), 'w'))
        open(os.path.join(self.dir, 'playlog.jsonl'), 'w').write('{"ts": 1, "event": "play", "id": "s1"}\nnot json\n')
        cache, _ = sidedb.load_lookups(self.db)
        self.assertEqual((cache['artists']['a'], cache['years']['rec|a|s']), ({'mbid': 'x'}, 1971))
        self.assertEqual(blocklist.load(self.db), {'songs': [['B', 'Bad']], 'artists': ['Gone']})
        blocklist.remove('artist', 'gone', path=self.db)
        self.assertEqual(blocklist.load(self.db)['artists'], [])                    # not taken in a second time
        con = sidedb.connect(self.db)
        self.assertEqual(con.execute('select count(*) from plays').fetchone()[0], 1); con.close()
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'blocked.json')))

    def test_two_builds_saving_keep_both(self):
        a, sa = sidedb.load_lookups(self.db); b, sb = sidedb.load_lookups(self.db)
        a['years']['one'] = 1; b['years']['two'] = 2
        sidedb.save_lookups(a, sa, self.db); sidedb.save_lookups(b, sb, self.db)
        self.assertEqual(sidedb.load_lookups(self.db)[0]['years'], {'one': 1, 'two': 2})


if __name__ == '__main__':
    unittest.main()
