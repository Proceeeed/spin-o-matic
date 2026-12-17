"""Checks for Spin-O-Matic's own database. Run from jukebox/:  python3 -I tests/test_sidedb.py"""
import os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
sys.argv = sys.argv[:1]
import sidedb


class SideDatabase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(); self.db = os.path.join(self.dir, 'spinomatic.db')

    def test_two_builds_saving_keep_both(self):
        a, sa = sidedb.load_lookups(self.db); b, sb = sidedb.load_lookups(self.db)
        a['years']['one'] = 1; b['years']['two'] = 2
        sidedb.save_lookups(a, sa, self.db); sidedb.save_lookups(b, sb, self.db)
        self.assertEqual(sidedb.load_lookups(self.db)[0]['years'], {'one': 1, 'two': 2})


if __name__ == '__main__':
    unittest.main()
