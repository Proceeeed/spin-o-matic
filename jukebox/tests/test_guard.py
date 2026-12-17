"""Checks for who the service listens to: other websites, unknown names, oversized or malformed requests, too many connections, and
the PIN on 86. Uses a stand-in for the player, so nothing plays.  Run from jukebox/:  python3 -I tests/test_guard.py"""
import http.client, json, os, socket, sys, threading, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'service'))
import jukebox_service as S


class Player:
    def __init__(self): self.did = []
    def state(self): return {}
    def seen(self, pid): pass
    def skip(self): self.did.append('skip'); return True, ''
    def eighty_six(self, *a): self.did.append('86'); return True, ''
    def block(self, kind): self.did.append('block'); return True, ''


class Guard(unittest.TestCase):
    def setUp(self):
        self.pin, self.real = '4321', S.config.host_pin
        S.config.host_pin = lambda: self.pin
        S.log = lambda *a: None
        S.JB, S.HOST = Player(), S.host_api.Host(lambda: 'x', lambda: None)
        self.srv = S.Server(('127.0.0.1', 0), S.Handler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, args=(0.05,), daemon=True).start()
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); S.config.host_pin = self.real

    def req(self, method, path, body=None, headers={}):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            c.request(method, path, body, headers); r = c.getresponse(); return r.status, r.read()
        finally: c.close()

    def test_the_jukebox_page_and_scripts_are_listened_to(self):
        own = f'http://127.0.0.1:{self.port}'
        self.assertEqual(self.req('POST', '/api/skip', '{}', {'Origin': own})[0], 200)
        self.assertEqual(self.req('POST', '/api/skip', '{}')[0], 200)                 # no Origin: not a browser
        self.assertEqual(S.JB.did, ['skip', 'skip'])

    def test_another_website_is_refused(self):
        for origin in ('http://evil.example', 'null', 'http://127.0.0.1:1'):
            self.assertEqual(self.req('POST', '/api/skip', '{}', {'Origin': origin, 'Content-Type': 'text/plain'})[0], 403, origin)
        self.pin = ''
        self.assertEqual(self.req('POST', '/api/setup/pin', '{"pin":"999999"}', {'Origin': 'http://evil.example'})[0], 403)
        self.assertEqual(S.JB.did, [])

    def test_home_names_are_known_and_public_names_are_not(self):
        for ok in ('192.168.1.20:8877', '[fe80::1]:8877', 'localhost:8877', 'minipc', 'minipc.local:8877', 'box.tail1234.ts.net', ''):
            self.assertTrue(S.known_host(ok), ok)
        for bad in ('evil.example', 'evil.example:8877', 'local.evil.com', '192.168.1.20.evil.com', '[oops'):
            self.assertFalse(S.known_host(bad), bad)
        self.assertEqual(self.req('GET', '/api/setup/status', headers={'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.req('GET', '/', headers={'Host': 'evil.example'})[0], 403)

    def test_86_and_block_need_the_host_pin(self):
        for path in ('/api/86', '/api/block'): self.assertEqual(self.req('POST', path, '{}')[0], 401)
        self.assertEqual(S.JB.did, [])
        self.assertFalse(json.loads(self.req('GET', '/api/unlocked')[1])['ok'])
        token = {'X-Host-Token': S.HOST.login('4321')[1]['token']}
        self.assertTrue(json.loads(self.req('GET', '/api/unlocked', headers=token)[1])['ok'])
        for path in ('/api/86', '/api/block'): self.assertEqual(self.req('POST', path, '{}', token)[0], 200)
        self.assertEqual(S.JB.did, ['86', 'block'])
        self.pin = ''                                                                 # no PIN set: nothing to ask for
        self.assertEqual(self.req('POST', '/api/86', '{}')[0], 200)

    def test_bad_requests_are_turned_away(self):
        for length, want in (('-1', b'400'), ('lots', b'400'), (str(S.MAX_BODY + 1), b'413')):
            with socket.create_connection(('127.0.0.1', self.port), timeout=5) as s:
                s.sendall(f'POST /api/skip HTTP/1.1\r\nHost: localhost\r\nContent-Length: {length}\r\n\r\n'.encode())
                self.assertIn(want, s.recv(200), length)
        for body in ('[]', '"x"', 'nonsense', '[' * 100000):
            self.assertEqual(self.req('POST', '/api/skip', body)[0], 400)
        self.assertEqual(S.JB.did, [])

    def test_one_address_cannot_hold_every_connection(self):
        idle = [socket.create_connection(('127.0.0.1', self.port), timeout=5) for _ in range(S.MAX_PER_CLIENT + 10)]
        try:
            time.sleep(0.5)
            self.assertEqual(self.srv.open.get('127.0.0.1'), S.MAX_PER_CLIENT)
            self.assertEqual(idle[-1].recv(1), b'')                                   # one too many: closed at once
        finally:
            for s in idle: s.close()
        for _ in range(100):
            if not self.srv.open: break
            time.sleep(0.05)
        self.assertEqual(self.req('GET', '/api/state')[0], 200)

    def test_a_silent_connection_is_dropped(self):
        old, S.Handler.timeout = S.Handler.timeout, 0.3
        try:
            with socket.create_connection(('127.0.0.1', self.port), timeout=5) as s: self.assertEqual(s.recv(1), b'')
        finally: S.Handler.timeout = old


if __name__ == '__main__': unittest.main()
