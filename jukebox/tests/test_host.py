"""Checks for the deck builder's host side (service/host_api.py): PIN, tokens, the lockout. Run from jukebox/:  python3 -I tests/test_host.py"""
import re
import os, sys, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'service'))
import host_api as H

class Login(unittest.TestCase):
    def setUp(self):
        self.pin, self.real = '4321', H.config.host_pin
        H.config.host_pin = lambda: self.pin
        self.h = H.Host(lambda: 'x', lambda: None)
    def tearDown(self): H.config.host_pin = self.real
    def test_off_without_a_pin(self):
        self.pin = ''
        self.assertEqual(self.h.login('')[0], 403); self.assertEqual(self.h.login('1234')[0], 403)
    def test_right_pin_gives_a_working_token(self):
        code, out = self.h.login('4321')
        self.assertEqual(code, 200); self.assertTrue(self.h.allowed(out['token']))
        self.assertFalse(self.h.allowed('nope')); self.assertFalse(self.h.allowed(''))
    def test_wrong_pin_gets_nothing_and_five_wrong_pause_the_login(self):
        for _ in range(4): self.assertEqual(self.h.login('0000')[0], 403)
        self.assertEqual(self.h.login('0000')[0], 403)
        code, out = self.h.login('4321')                         # even the right PIN waits while paused
        self.assertEqual(code, 429); self.assertNotIn('token', out)
    def test_each_further_round_of_wrong_pins_pauses_longer_up_to_an_hour(self):
        waits = []
        for _ in range(9):
            for _ in range(5): self.h.login('0000')
            waits.append(round(self.h.locked_until - time.time())); self.h.locked_until = 0
        self.assertEqual(waits, [60, 120, 240, 480, 960, 1920, 3600, 3600, 3600])
        self.assertEqual(self.h.login('4321')[0], 200)                  # signing in starts over
        for _ in range(5): self.h.login('0000')
        self.assertEqual(round(self.h.locked_until - time.time()), 60)
    def test_a_token_runs_out(self):
        token = self.h.login('4321')[1]['token']
        self.h.tokens[token] = time.time() - 1
        self.assertFalse(self.h.allowed(token))

class Recipes(unittest.TestCase):
    def test_a_bad_recipe_is_refused_before_anything_runs(self):
        h = H.Host(lambda: 'x', lambda: None)
        for bad in (None, [], {'id': 'x', 'name': 'X', 'rank': 'loudness'}):
            self.assertEqual(h.preview(bad)[0], 400); self.assertEqual(h.build(bad)[0], 400)
    def test_a_built_in_id_cannot_be_overwritten(self):
        h = H.Host(lambda: 'x', lambda: None)
        code, out = h.build({'id': 'something-for-everyone', 'name': 'Mine'})
        self.assertEqual(code, 400); self.assertIn('built-in', out['problems'][0])
    def test_delete_refuses_odd_ids_and_the_loaded_deck(self):
        h = H.Host(lambda: 'loaded', lambda: None)
        self.assertEqual(h.delete('../../etc')[0], 400); self.assertEqual(h.delete(None)[0], 400)
        self.assertEqual(h.delete('loaded')[0], 409)

class PageCalls(unittest.TestCase):
    def test_every_page_call_to_a_post_route_sends_a_body(self):
        """host(path) with no body is a GET: a button that forgets the body gets "not found" instead of doing its job."""
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
        service = open(os.path.join(root, 'service', 'jukebox_service.py'), encoding='utf-8').read()
        posts = set(re.findall(r'^\s+POST /api/host/([a-z-]+)', service, re.M))
        self.assertIn('first-deck', posts)
        page = open(os.path.join(root, 'prototype', 'builder.js'), encoding='utf-8').read()
        bare = [p for p in re.findall(r"host\('([a-z-]+)'\)", page) if p in posts]
        self.assertEqual(bare, [], 'called without a body: ' + ', '.join(bare))


if __name__ == '__main__': unittest.main()
