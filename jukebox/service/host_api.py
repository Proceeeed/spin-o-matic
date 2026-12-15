"""The deck builder's host side: PIN login, the library's sources, a preview, builds and deleting a deck.

Used by jukebox_service.py under /api/host/. Standard library only. The heavy work (reading the library, building cards) runs in
separate processes (tools/builder_api.py, tools/build_decks.py, tools/refresh_deck.py) so the service that plays the music stays small
and a failure in the builder never touches the music.

The builder is for the host, not the guests. It stays OFF until personal/settings.json has {"host_pin": "..."}. Logging in gives a token
that lasts 8 hours (kept in memory: a restart logs everyone out). After 5 wrong PINs the login pauses for a minute.
There is no encryption on a home network's plain http: keep the jukebox off the internet.
"""
import collections, hmac, json, os, re, secrets, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
JUKE = os.path.abspath(os.path.join(HERE, '..'))
TOOLS = os.path.join(JUKE, 'tools')
sys.path.insert(0, TOOLS)
import config, recipe as R

TOKEN_LIFE, MAX_TRIES, LOCK_SECONDS = 8 * 3600, 5, 60
ID_OK = re.compile(r'[a-z0-9][a-z0-9-]*')
DECKS, TRACKS = os.path.join(JUKE, 'data', 'decks'), os.path.join(JUKE, 'data', 'tracks')


def run_tool(args, stdin=None, timeout=600):
    """Run one of the tools in its own isolated process; its last stdout line is JSON. Returns (object or None, stderr tail)."""
    p = subprocess.run([sys.executable, '-I', *args], cwd=JUKE, input=stdin, capture_output=True, text=True, timeout=timeout)
    out = p.stdout.strip()
    try: return json.loads(out), p.stderr[-400:]
    except ValueError: return None, (p.stderr or out)[-400:]


class Host:
    def __init__(self, current_deck, reload_index):
        self.current_deck, self.reload_index = current_deck, reload_index        # callbacks into the jukebox
        self.lock = threading.Lock()
        self.tokens, self.fails, self.locked_until = {}, [], 0.0
        self.job = {'state': 'idle', 'lines': []}

    # ---- who may use it -----------------------------------------------------------------------------------------------
    def login(self, pin):
        pin_set = config.host_pin()
        if not pin_set: return 403, {'ok': False, 'msg': 'The deck builder is off. Set "host_pin" in personal/settings.json to turn it on.'}
        now = time.time()
        with self.lock:
            if now < self.locked_until: return 429, {'ok': False, 'msg': f'Too many wrong PINs. Try again in {int(self.locked_until - now) + 1} seconds.'}
            if not hmac.compare_digest(str(pin).encode(), pin_set.encode()):
                self.fails = [t for t in self.fails if now - t < 600] + [now]
                if len(self.fails) >= MAX_TRIES: self.locked_until, self.fails = now + LOCK_SECONDS, []
                return 403, {'ok': False, 'msg': 'Wrong PIN.'}
            self.fails = []
            self.tokens = {t: e for t, e in self.tokens.items() if e > now}
            token = secrets.token_urlsafe(24)
            self.tokens[token] = now + TOKEN_LIFE
            return 200, {'ok': True, 'token': token}

    def allowed(self, token):
        with self.lock:
            return bool(token) and self.tokens.get(token, 0) > time.time()

    # ---- the library and a preview ------------------------------------------------------------------------------------
    def sources(self):
        out, err = run_tool([os.path.join(TOOLS, 'builder_api.py'), 'sources'], timeout=120)
        return (200, out) if out else (500, {'ok': False, 'problems': ['Could not read the library.', err]})

    def check(self, recipe):
        """(clean recipe, problems) for a recipe from the page."""
        if not isinstance(recipe, dict): return None, ['The recipe must be a JSON object.']
        r, problems, _ = R.normalize(recipe, 'recipe')
        return (recipe, []) if not problems else (None, problems)

    def preview(self, recipe):
        recipe, problems = self.check(recipe)
        if problems: return 400, {'ok': False, 'problems': problems}
        with tempfile.TemporaryDirectory() as d:                # a preview writes nothing to the jukebox
            path = os.path.join(d, 'preview.json')
            with open(path, 'w', encoding='utf-8') as f: json.dump(recipe, f)
            out, err = run_tool([os.path.join(TOOLS, 'build_decks.py'), f'--preview={path}'], timeout=600)
        if out is None: return 500, {'ok': False, 'problems': ['The preview failed.', err]}
        return (200 if out.get('ok') else 400), out

    # ---- the installed decks --------------------------------------------------------------------------------------------
    def decks(self):
        """The installed decks, and for the host's own decks the recipe, so the screen can edit it."""
        try:
            with open(os.path.join(DECKS, 'index.json'), encoding='utf-8') as f: index = json.load(f)
        except (OSError, ValueError): return 500, {'ok': False, 'msg': 'No decks are installed.'}
        out = []
        for d in index['decks']:
            own = os.path.join(config.personal_dir(), 'recipes', d['id'] + '.json')
            entry = {'id': d['id'], 'name': d['name'], 'blurb': d.get('blurb', ''), 'loaded': d['id'] == self.current_deck(),
                     'built_in': os.path.exists(os.path.join(JUKE, 'recipes', d['id'] + '.json')), 'own': os.path.exists(own)}
            try:
                with open(os.path.join(DECKS, d['id'] + '.json'), encoding='utf-8') as f: deck = json.load(f)
                entry['cards'] = len(deck['records']); entry['seed'] = deck.get('seed')
            except (OSError, ValueError): pass
            if entry['own'] and not entry['built_in']:
                try:
                    with open(own, encoding='utf-8') as f: recipe = json.load(f)
                    if recipe.get('schema') == 2: entry['recipe'] = recipe          # older recipes are rebuilt, not edited here
                except (OSError, ValueError): pass
            out.append(entry)
        return 200, {'ok': True, 'decks': out}

    # ---- building -----------------------------------------------------------------------------------------------------
    def build(self, recipe, lookup=False):
        recipe, problems = self.check(recipe)
        if problems: return 400, {'ok': False, 'problems': problems}
        rid = recipe['id']
        if not ID_OK.fullmatch(rid): return 400, {'ok': False, 'problems': [f'id "{rid}" may only use lower-case letters, digits and hyphens']}
        if os.path.exists(os.path.join(JUKE, 'recipes', rid + '.json')):
            return 400, {'ok': False, 'problems': [f'"{rid}" is one of the built-in decks. Choose another id.']}
        with self.lock:
            if self.job['state'] == 'running': return 409, {'ok': False, 'msg': f"A build is already running ({self.job['id']}). Wait for it to finish."}
            folder = os.path.join(config.personal_dir(), 'recipes')
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, rid + '.json')
            try:
                with open(path, encoding='utf-8') as f: before = f.read()
            except FileNotFoundError: before = None                    # so a failed build can put things back as they were
            with open(path + '.tmp', 'w', encoding='utf-8') as f: json.dump(recipe, f, indent=1, ensure_ascii=False)
            os.replace(path + '.tmp', path)
            self._start(rid, lookup, (path, before))
        return 200, {'ok': True, 'job': self.status()[1]}

    def rebuild(self, deck_id, lookup=False):
        """Build an installed deck again from its recipe (the host's own, or a built-in one)."""
        if not isinstance(deck_id, str) or not ID_OK.fullmatch(deck_id): return 400, {'ok': False, 'msg': 'No such deck.'}
        if deck_id not in config.recipes(JUKE): return 404, {'ok': False, 'msg': 'That deck has no recipe to build from.'}
        with self.lock:
            if self.job['state'] == 'running': return 409, {'ok': False, 'msg': f"A build is already running ({self.job['id']}). Wait for it to finish."}
            self._start(deck_id, lookup, None)
        return 200, {'ok': True, 'job': self.status()[1]}

    def _start(self, rid, lookup, recipe_file):
        """Start refresh_deck.py in the background. The caller holds the lock."""
        cmd = [sys.executable, '-I', os.path.join(TOOLS, 'refresh_deck.py'), rid] + (['--lookup'] if lookup else [])
        proc = subprocess.Popen(cmd, cwd=JUKE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.job = {'state': 'running', 'id': rid, 'started': time.time(), 'lines': [], 'lookup': bool(lookup), 'recipe_file': recipe_file,
                    'expect': ('Looking up new artists can take up to an hour on a big library; only artists not seen before are looked up.' if lookup
                               else 'A minute or two: it builds the deck, finds each song\'s file and measures loudness.')}
        threading.Thread(target=self._watch, args=(proc,), daemon=True).start()

    def _watch(self, proc):
        for line in proc.stdout:
            with self.lock: self.job['lines'] = (self.job['lines'] + [line.rstrip()])[-60:]
        code = proc.wait()
        with self.lock:
            self.job.update(state='done' if code == 0 else 'failed', code=code, ended=time.time())
            if code and self.job['recipe_file']:                       # nothing was installed: the recipe goes back to how it was
                path, before = self.job['recipe_file']
                try:
                    if before is None: os.remove(path)
                    else:
                        with open(path, 'w', encoding='utf-8') as f: f.write(before)
                except OSError: pass
        try: self.reload_index()
        except Exception: pass

    def status(self):
        with self.lock:
            j = {k: v for k, v in self.job.items() if k != 'recipe_file'}
            j['lines'] = j['lines'][-30:]
            if 'started' in j: j['seconds'] = int(j.get('ended', time.time()) - j['started'])
            return 200, {'ok': True, **j}

    # ---- deleting -----------------------------------------------------------------------------------------------------
    def delete(self, deck_id):
        if not isinstance(deck_id, str) or not ID_OK.fullmatch(deck_id): return 400, {'ok': False, 'msg': 'No such deck.'}
        with self.lock:
            if self.job['state'] == 'running': return 409, {'ok': False, 'msg': 'A build is running. Wait for it to finish.'}
        if deck_id == self.current_deck(): return 409, {'ok': False, 'msg': 'That deck is loaded right now. Switch to another deck first.'}
        index_path = os.path.join(DECKS, 'index.json')
        with open(index_path, encoding='utf-8') as f: index = json.load(f)
        if not any(d['id'] == deck_id for d in index['decks']): return 404, {'ok': False, 'msg': 'No such deck.'}
        if len(index['decks']) < 2: return 409, {'ok': False, 'msg': 'The jukebox needs at least one deck.'}
        index['decks'] = [d for d in index['decks'] if d['id'] != deck_id]
        if index.get('default') == deck_id: index['default'] = index['decks'][0]['id']
        with open(index_path + '.tmp', 'w', encoding='utf-8') as f: json.dump(index, f, indent=1)
        os.replace(index_path + '.tmp', index_path)                       # the deck leaves the list first
        for path in (os.path.join(DECKS, deck_id + '.json'), os.path.join(TRACKS, deck_id + '.json'),
                     os.path.join(config.personal_dir(), 'recipes', deck_id + '.json')):
            try: os.remove(path)
            except FileNotFoundError: pass
        self.reload_index()
        built_in = os.path.exists(os.path.join(JUKE, 'recipes', deck_id + '.json'))
        return 200, {'ok': True, 'msg': 'Deck deleted.' + (' It is a built-in deck, so rebuilding all decks would bring it back.' if built_in else '')}
