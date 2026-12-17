"""Checks for what first-run setup finds on the computer (service/finder.py).  Run from jukebox/:  python3 -I tests/test_finder.py"""
import os, sqlite3, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'service'))
import finder


def library(root, where, songs, named=None):
    os.makedirs(os.path.join(root, where), exist_ok=True)
    con = sqlite3.connect(os.path.join(root, where, 'navidrome.db'))
    with con:
        con.execute('create table media_file (path text, missing bool)'); con.execute('create table library (path text)')
        con.executemany('insert into media_file values (?, 0)', [(s,) for s in songs])
        if named: con.execute('insert into library values (?)', (named,))
    con.close()


class Finder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = os.path.realpath(self.tmp.name)
        self.songs = [f'Artist {i}/Album/{i}.mp3' for i in range(20)]
        for s in self.songs:
            p = os.path.join(self.root, 'drive', 'Music', s); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w').close()
    def tearDown(self): self.tmp.cleanup()

    def test_finds_the_database_and_the_music_it_points_at(self):
        library(self.root, 'apps/navidrome/data', self.songs, named='/music-inside-a-container')
        got = finder.libraries([self.root])
        self.assertEqual(got, [{'db': f'{self.root}/apps/navidrome/data/navidrome.db', 'songs': 20, 'music': f'{self.root}/drive/Music'}])

    def test_backups_and_other_files_are_left_alone(self):
        library(self.root, 'backup/snapshots/data', self.songs)
        os.makedirs(os.path.join(self.root, 'other')); open(os.path.join(self.root, 'other', 'navidrome.db'), 'w').write('not a database')
        self.assertEqual(finder.libraries([self.root]), [])

    def test_browse_lists_folders_and_marks_a_database(self):
        library(self.root, 'data', self.songs)
        self.assertEqual(finder.browse(self.root)['folders'], ['data', 'drive'])
        self.assertEqual(finder.browse(os.path.join(self.root, 'data'))['db'], f'{self.root}/data/navidrome.db')
        self.assertEqual(finder.browse(os.path.join(self.root, 'data', 'nope'))['path'], f'{self.root}/data')
        self.assertEqual(finder.browse('/')['parent'], '')


if __name__ == '__main__': unittest.main()
