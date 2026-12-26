"""Decks by sound (tools/audiomuse.py), against a made-up AudioMuse on this computer. Run from jukebox/:  python3 -I tests/test_audiomuse.py"""
import contextlib, http.server, io, json, os, sys, tempfile, threading, unittest, urllib.parse
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'tools'), os.path.join(HERE, '..', 'service')]
sys.argv = sys.argv[:1]
import audiomuse as A, build_decks as B, eighty_six as E, host_api as H, recipe as R, similar
J = B.J


class Muse(http.server.BaseHTTPRequestHandler):
    """Asks for a sign-in, ranks the songs as the test says, and remembers what it was asked."""
    mood, like, asked = [], {}, []
    def log_message(self, *a): pass
    def answer(self, obj, code=200, cookie=None):
        self.send_response(code)
        if cookie: self.send_header('Set-Cookie', cookie)
        self.end_headers(); self.wfile.write(json.dumps(obj).encode())
    def body(self): return json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
    def handle_it(self):
        path, body = urllib.parse.urlsplit(self.path), self.body()
        if path.path == '/auth': return self.answer({}, 200, 'audiomuse_jwt=yes') if body == {'user': 'me', 'password': 'right'} else self.answer({}, 401)
        if 'audiomuse_jwt=yes' not in (self.headers.get('Cookie') or ''): return self.answer({}, 401)
        q = dict(urllib.parse.parse_qsl(path.query)); self.asked.append((path.path, body or q))
        if path.path == '/api/clap/search': return self.answer({'results': [{'item_id': i} for i in self.mood]})
        if path.path == '/api/search_tracks': return self.answer([{'item_id': '1', 'title': 'Not Blue', 'author': 'X'}, {'item_id': '2', 'title': 'Blue', 'author': 'Y'}])
        found = self.like.get(q['item_id'])
        return self.answer([{'item_id': i} for i in found]) if found else self.answer({}, 404)
    do_GET = do_POST = handle_it


def track(artist, n, genre='Rock', plays=0):
    return {'Name': f'{artist} tune {n}', 'Artist': artist, 'Album Artist': artist, 'Album': f'{artist} album', 'Genre': genre, 'Genres': [genre], 'Year': 1985, 'First': 1985,
            'Kind': 'MPEG audio file', 'Plays': plays, 'Path': f'{artist}/{n}.mp3', 'Duration': 100, 'Holiday': False}


class Base(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Muse)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        self.url = f'http://127.0.0.1:{self.srv.server_port}'
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        Muse.mood, Muse.like, Muse.asked = [], {}, []
        self.on = (self.url, 'me', 'right')
        for target, name, value in ((A.sidedb, 'PATH', os.path.join(self.dir.name, 'side.db')), (A, 'settings', lambda: self.on)):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)


class Asking(Base):
    def test_a_wrong_password_and_a_dead_address_are_said_plainly(self):
        with self.assertRaisesRegex(A.AudioMuseError, 'refused'): A.AudioMuse(self.url, 'me', 'wrong').mood('x')
        with self.assertRaisesRegex(A.AudioMuseError, 'reach'): A.AudioMuse('http://127.0.0.1:9').mood('x')
        with self.assertRaisesRegex(A.AudioMuseError, 'http'): A.AudioMuse('file:///etc/passwd')

    def test_songs_near_several_seeds_come_first_and_an_unknown_seed_is_passed_over(self):
        Muse.like = {'a': ['x', 'both'], 'b': ['y', 'both']}
        self.assertEqual(A.AudioMuse(*self.on).like(['a', 'gone', 'b'])[0], 'both')

    def test_a_saved_answer_stands_in_when_it_is_down(self):
        Muse.mood = ['p', 'q']; src = {'type': 'mood', 'text': 'calm'}
        self.assertEqual(A.ranked(src), ['p', 'q'])
        self.on = ('http://127.0.0.1:9', '', '')
        said = []
        self.assertEqual(A.ranked(src, say=said.append), ['p', 'q']); self.assertIn('last answer', said[0])
        with self.assertRaises(A.AudioMuseError): A.ranked({'type': 'mood', 'text': 'loud'})

    def test_a_preview_keeps_nothing(self):
        Muse.mood = ['p']; src = {'type': 'mood', 'text': 'calm'}
        A.ranked(src, keep=False)
        self.assertIsNone(A.saved(A.key(src)))

    def test_titles_that_match_come_first(self):
        self.assertEqual([s['title'] for s in A.AudioMuse(*self.on).find('blue')], ['Blue', 'Not Blue'])


class Decks(Base):
    def library(self, tracks, lists=None):
        self.T = {f'id{i}': t for i, t in enumerate(tracks)}
        for target, name, value in ((B, 'T', self.T), (B, 'ok', lambda *a: True), (B, 'NEVER', set()), (B, 'BLOCKED_SONGS', set()), (B, 'BANNED', set()), (B, 'POP', {}), (B, 'FAM_NAMES', {}),
                                    (B, 'POP_MODE', 'none'), (B, 'load', lambda db: None), (B, 'banned_for', lambda i: set()), (B, 'LOOKUP', False), (B, 'SOUND_FEWEST', 40), (B, 'SOUND_PER_CARD', 2),
                                    (J, 'save_cache', lambda: None), (J, 'navidrome_playlists', lambda db: lists or {}), (similar, 'enabled', lambda: False)):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)
        B._depth.clear(); B._EARLIEST.clear(); B._best.clear()

    def build(self, **kw):
        r, problems, _ = R.normalize({'schema': 2, 'id': 'x', 'name': 'X', 'seed': 1, 'cards': 20, **kw})
        self.assertEqual(problems, [])
        with contextlib.redirect_stdout(io.StringIO()): return B.build(r)

    def test_the_near_end_goes_on_the_deck_not_the_best_known(self):
        self.library([track(f'Near{a}', n) for a in range(20) for n in range(2)] + [track(f'Far{a}', n, plays=99) for a in range(40) for n in range(2)])
        Muse.mood = list(self.T)
        self.assertTrue(all(r['artistA'].startswith('Near') for r in self.build(source={'type': 'mood', 'text': 'calm'})[0]))

    def test_filters_are_applied_before_the_near_end_is_taken(self):
        self.library([track(f'R{a}', n) for a in range(60) for n in range(2)] + [track(f'J{a}', n, 'Jazz') for a in range(20) for n in range(2)])
        Muse.mood = list(self.T)                                    # every rock song is nearer than any jazz song
        self.assertEqual({r['genre'] for r in self.build(source={'type': 'mood', 'text': 'smoky'}, genre='jazz')[0]}, {'Jazz'})

    def test_it_listens_further_out_before_one_artist_takes_over(self):
        self.library([track('Loud', n) for n in range(40)] + [track(f'A{a}', n) for a in range(40) for n in range(2)] + [track(f'Z{a}', n) for a in range(200) for n in range(2)])
        Muse.mood = list(self.T)
        recs, _ = self.build(source={'type': 'mood', 'text': 'x'})
        self.assertLessEqual(sum(r['artistA'] == 'Loud' for r in recs), 3)

    def test_sounds_like_a_song_and_a_playlist(self):
        self.library([track(f'A{a}', n) for a in range(40) for n in range(2)], {'Mix': {'songs': ['id0', 'id1']}})
        Muse.like = {'id0': [i for i in self.T if i != 'id0'], 'id1': list(self.T)}
        song = {'id': 'old-id', 'title': 'A0 tune 0', 'artist': 'A0'}               # the server gave it a new id since: found by name
        recs, tracks = self.build(source={'type': 'like', 'song': song})
        self.assertIn('id0', {t['id'] for t in tracks.values()})
        Muse.asked.clear()
        self.build(source={'type': 'like', 'playlists': ['Mix']})
        self.assertEqual({q['item_id'] for p, q in Muse.asked if p == '/api/similar_tracks'}, {'id0', 'id1'})

    def test_86_uses_the_saved_answer_and_stays_near_the_sound(self):
        self.library([track(f'Near{a}', n) for a in range(50) for n in range(2)] + [track(f'Far{a}', n, plays=99) for a in range(80) for n in range(2)])
        Muse.mood = list(self.T); src = {'type': 'mood', 'text': 'calm'}
        recs, tracks = self.build(source=src)
        self.on = None
        d = E.Deck.__new__(E.Deck)
        d.recipe = R.normalize({'schema': 2, 'id': 'x', 'name': 'X', 'cards': 20, 'source': src})[0]
        d.deck, d.tracks = {'letters': B.LETTERS[:4], 'records': recs, 'seed': 1}, tracks
        on = {B.song_key(r['artist' + s] or r['artistA'], r['title' + s]) for r in recs for s in 'AB'}
        card, filler = E.replacement(d, 0, None, on)
        self.assertFalse(filler); self.assertTrue(card['A']['Artist'].startswith('Near'))

    def test_a_down_server_stops_a_new_deck_with_a_reason(self):
        self.library([track(f'A{a}', n) for a in range(20) for n in range(2)]); self.on = None
        with self.assertRaisesRegex(SystemExit, 'not set up'): self.build(source={'type': 'mood', 'text': 'calm'})


class Recipes(unittest.TestCase):
    def test_what_a_recipe_must_say(self):
        song = {'id': '1', 'title': 'T', 'artist': 'A'}
        def problems(**s): return R.normalize({'schema': 2, 'id': 'x', 'name': 'X', 'source': s})[1]
        for good in ({'type': 'mood', 'text': 'calm'}, {'type': 'like', 'song': song}, {'type': 'like', 'playlists': ['Mix']}): self.assertEqual(problems(**good), [])
        for bad in ({'type': 'mood'}, {'type': 'mood', 'text': 'x' * 201}, {'type': 'mood', 'text': 5}, {'type': 'like'}, {'type': 'like', 'song': 'T'}, {'type': 'like', 'song': song, 'playlists': ['Mix']},
                    {'type': 'like', 'playlists': 'Mix'}): self.assertTrue(problems(**bad), bad)


class Settings(Base):
    def test_it_is_checked_before_it_is_saved_and_the_password_is_not_shown(self):
        Muse.mood = ['a']; h = H.Host(lambda: 'x', lambda: None); self.on = None
        with mock.patch.object(H, 'write_settings') as write:
            self.assertEqual(h.set_audiomuse(self.url, 'me', 'wrong')[0], 400)
            self.assertEqual(h.set_audiomuse(self.url, 'me', 'right', save=False)[0], 200); write.assert_not_called()
            self.assertEqual(h.set_audiomuse(self.url, 'me', 'right')[0], 200); write.assert_called_once()
        self.on = (self.url, 'me', 'right')
        self.assertNotIn('right', json.dumps(h._audiomuse_view()))
        self.assertEqual(h.find_songs('bl')[1]['songs'], [])


if __name__ == '__main__': unittest.main()
