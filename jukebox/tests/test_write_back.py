#!/usr/bin/env python3
"""Nothing goes back to the music server unless the host turned it on, and a play is counted once. Run: python3 tests/test_write_back.py"""
import json, os, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import sidedb, sources, write_back


class WriteBack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items() if not k.startswith('SUBSONIC_')} | {'JUKEBOX_PERSONAL_DIR': self.tmp.name}
        patcher = mock.patch.dict(os.environ, env, clear=True); patcher.start(); self.addCleanup(patcher.stop); self.addCleanup(self.tmp.cleanup)

    def settings(self, **keys):
        with open(os.path.join(self.tmp.name, 'settings.json'), 'w') as f:
            json.dump({'server': {'url': 'http://music.invalid', 'user': 'u', 'password': 'p'}} | keys, f)

    def test_off_unless_turned_on(self):
        for keys in ({}, {'write_back': False}, {'write_back': 'no'}):
            self.settings(**keys)
            with mock.patch.object(sources.Subsonic, 'call') as call:
                self.assertFalse(write_back.scrobble('song', 1000.0))
                call.assert_not_called()

    def test_on_sends_one_scrobble(self):
        self.settings(write_back=True)
        with mock.patch.object(sources.Subsonic, 'call') as call:
            self.assertTrue(write_back.scrobble('song', 1000.0))
            call.assert_called_once_with('scrobble', id='song', time=1000000, submission='true')

    def test_server_away(self):
        self.settings(write_back=True)
        with mock.patch.object(sources.Subsonic, 'call', side_effect=sources.SourceError('away')):
            self.assertFalse(write_back.scrobble('song', 1000.0, log=lambda *a: None))

    def test_only_unsent_plays_are_counted_here(self):
        db = os.path.join(self.tmp.name, 'side.db')
        for event in ('pick', 'play', 'heard', 'sent', 'heard', 'skip'):
            sidedb.log_play({'ts': 1, 'event': event, 'id': 'song'}, db)
        self.assertEqual(sidedb.jukebox_plays(db), {'song': 2})


if __name__ == '__main__':
    unittest.main()
