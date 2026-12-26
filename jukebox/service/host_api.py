"""The deck builder's host side: PIN login, the library's sources, a preview, builds and deleting a deck.

Used by jukebox_service.py under /api/host/. Standard library only. The heavy work (reading the library, building cards) runs in
separate processes (tools/builder_api.py, tools/build_decks.py) so the service that plays the music stays small
and a failure in the builder never touches the music.

The builder is for the host, not the guests. It stays OFF until personal/settings.json has {"host_pin": "..."}. Logging in gives a token
that lasts 8 hours (kept in memory: a restart logs everyone out). After 5 wrong PINs the login pauses for a minute, and each
further 5 doubles the pause, up to an hour; signing in (or restarting the jukebox) starts over.
There is no encryption on a home network's plain http: keep the jukebox off the internet.
"""
import hmac, json, os, re, secrets, shutil, sqlite3, subprocess, sys, tempfile, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
JUKE = os.path.abspath(os.path.join(HERE, '..'))
TOOLS = os.path.join(JUKE, 'tools')
sys.path.insert(0, TOOLS)
import config
import finder, measure_loudness, recipe as R, blocklist, sources, write_back, similar, sidedb, audiomuse

TOKEN_LIFE, MAX_TRIES, LOCK_SECONDS, LOCK_MOST = 8 * 3600, 5, 60, 3600
ID_OK = re.compile(r'[a-z0-9][a-z0-9-]*')
DECKS, TRACKS = os.path.join(JUKE, 'data', 'decks'), os.path.join(JUKE, 'data', 'tracks')
ENV_FILE = config.env_file()
PIN_MIN = 4


def write_env(updates):
    """Set KEY=value lines in the repo's .env (kept private: mode 600), leaving every other line as it was."""
    try:
        with open(ENV_FILE, encoding='utf-8') as f: lines = f.read().splitlines()
    except FileNotFoundError: lines = []
    for key, value in updates.items():
        new = f'{key}={value}'
        for i, line in enumerate(lines):
            if line.startswith(key + '='): lines[i] = new; break
        else: lines.append(new)
    with open(ENV_FILE + '.tmp', 'w', encoding='utf-8') as f: f.write('\n'.join(lines) + '\n')
    os.chmod(ENV_FILE + '.tmp', 0o600)
    os.replace(ENV_FILE + '.tmp', ENV_FILE)


def write_settings(patch):
    """Merge keys into personal/settings.json (the owner's own settings, not in git)."""
    folder = config.personal_dir(); path = os.path.join(folder, 'settings.json')
    os.makedirs(folder, exist_ok=True)
    cur = config.personal('settings.json', {})
    cur.update(patch)
    with open(path + '.tmp', 'w', encoding='utf-8') as f: json.dump(cur, f, indent=1)
    os.chmod(path + '.tmp', 0o600)
    os.replace(path + '.tmp', path)


def run_tool(args, stdin=None, timeout=600):
    """Run one of the tools in its own isolated process; its last stdout line is JSON. Returns (object or None, stderr tail)."""
    p = subprocess.run([sys.executable, '-I', *args], cwd=JUKE, input=stdin, capture_output=True, text=True, timeout=timeout)
    out = p.stdout.strip()
    try: return json.loads(out), p.stderr[-400:]
    except ValueError: return None, (p.stderr or out)[-400:]


def check_token(token):
    """True or False as ListenBrainz says; None if it could not be asked."""
    try:
        req = urllib.request.Request('https://api.listenbrainz.org/1/validate-token', headers={'Authorization': 'Token ' + token, 'User-Agent': 'SpinOMatic/0.1'})
        with urllib.request.urlopen(req, timeout=15) as r: return bool(json.load(r).get('valid'))
    except Exception: return None


TOKEN_SHAPE = re.compile(r'[A-Za-z0-9-]{20,64}')
BAD_TOKEN = 'ListenBrainz says that token is not valid. Copy it again from listenbrainz.org, Settings.'


SERVER_KEYS = ('SUBSONIC_URL', 'SUBSONIC_USER', 'SUBSONIC_PASSWORD')


def fixed_outside():
    """Settings given as environment variables (a container's compose file, a service unit) win over the saved file, so the page cannot change them."""
    return [k for k in ('MUSIC_PATH', 'NAVIDROME_DB', 'LISTENBRAINZ_TOKEN', *SERVER_KEYS, *audiomuse.KEYS) if os.environ.get(k)]


def leveling():
    """How far the background volume leveling has got, or None when it is not running."""
    return measure_loudness.progress()


def start_leveling():
    """Measure whatever the decks use and has no measurement yet, quietly, at low priority. Safe to call often: it takes a moment when
    there is nothing to do, and only one runs at a time."""
    cmd = [sys.executable, '-I', os.path.join(TOOLS, 'measure_loudness.py'), '--jobs=2']
    if shutil.which('nice'): cmd = ['nice', '-n', '10'] + cmd
    if not config.env('MUSIC_PATH'): return
    proc = subprocess.Popen(cmd, cwd=JUKE, stdout=subprocess.DEVNULL)
    threading.Thread(target=proc.wait, daemon=True).start()


class Host:
    def __init__(self, current_deck, reload_index):
        self.current_deck, self.reload_index = current_deck, reload_index        # callbacks into the jukebox
        self.lock = threading.Lock()
        self.tokens, self.fails, self.locked_until, self.rounds = {}, 0, 0.0, 0
        self.job = {'state': 'idle', 'lines': []}
        self.later = {}                                 # deck id -> the background build that brings in popularity
        self.improve_wake = threading.Event()          # something changed that the similar-artist round should look at

    # ---- who may use it -----------------------------------------------------------------------------------------------
    def login(self, pin):
        pin_set = config.host_pin()
        if not pin_set: return 403, {'ok': False, 'msg': 'The deck builder is off. Set "host_pin" in personal/settings.json to turn it on.'}
        now = time.time()
        with self.lock:
            if now < self.locked_until:
                wait = int(self.locked_until - now) + 1
                return 429, {'ok': False, 'msg': 'Too many wrong PINs. Try again in ' + (f'{wait} seconds.' if wait <= 120 else f'{-(-wait // 60)} minutes.')}
            if not hmac.compare_digest(str(pin).encode(), pin_set.encode()):
                self.fails += 1                              # not forgotten with time, or slow guessing would never pause
                if self.fails >= MAX_TRIES:
                    self.locked_until, self.fails = now + min(LOCK_SECONDS * 2 ** self.rounds, LOCK_MOST), 0
                    self.rounds = min(self.rounds + 1, 10)
                return 403, {'ok': False, 'msg': 'Wrong PIN.'}
            self.fails = self.rounds = 0
            self.tokens = {t: e for t, e in self.tokens.items() if e > now}
            token = secrets.token_urlsafe(24)
            self.tokens[token] = now + TOKEN_LIFE
            return 200, {'ok': True, 'token': token}

    def allowed(self, token):
        with self.lock:
            return bool(token) and self.tokens.get(token, 0) > time.time()

    # ---- first run: the setup steps ---------------------------------------------------------------------------------
    def setup_status(self):
        """What is still missing for a working jukebox. Public: it only says yes or no, never a path or a key."""
        music = os.path.expanduser(config.env('MUSIC_PATH'))
        out = {'pin_set': bool(config.host_pin()), 'music_ok': bool(music) and os.path.isdir(music), 'db_ok': sources.available(config.navidrome_db()), 'server_set': bool(sources.server_settings()),
               'token_set': bool(config.env('LISTENBRAINZ_TOKEN')), 'decks': os.path.exists(os.path.join(DECKS, 'index.json')),
               'mpv': bool(shutil.which('mpv')), 'ffmpeg': bool(shutil.which('ffmpeg')),
               'address': finder.lan_address()}
        out['ready'] = out['pin_set'] and out['music_ok'] and out['db_ok'] and out['decks']
        return 200, {'ok': True, **out}

    def setup_pin(self, pin):
        """The very first step: choose the host PIN. Only possible while none is set; after that the PIN protects everything."""
        if config.host_pin(): return 403, {'ok': False, 'msg': 'A host PIN is already set. Sign in with it.'}
        pin = str(pin or '').strip()
        if len(pin) < PIN_MIN or len(pin) > 32: return 400, {'ok': False, 'msg': f'The PIN needs at least {PIN_MIN} characters.'}
        write_settings({'host_pin': pin})
        return self.login(pin)

    def setup_save(self, music_path, db_path, lb_token):
        """Check the music folder, the Navidrome database and the ListenBrainz token, then keep them in .env."""
        problems, notes = [], []
        music = os.path.abspath(os.path.expanduser(str(music_path or '').strip()))
        if not str(music_path or '').strip() or not os.path.isdir(music): problems.append('The music folder was not found on the computer that runs the jukebox. Give its full path.')
        db = os.path.abspath(os.path.expanduser(str(db_path or '').strip()))
        songs = None
        by_server = not str(db_path or '').strip() and bool(sources.server_settings())     # signed in to a music server: no database needed
        try:
            if by_server: songs = self._server_check(music, sources.server_settings()) if not problems else 0
            elif not os.path.isfile(db): raise OSError
        except sources.SourceError as e: problems.append(str(e))
        except OSError: problems.append('That is not a Navidrome database. It is a file called navidrome.db inside Navidrome\'s data folder.')
        try:
            if by_server or not os.path.isfile(db): raise LookupError
            con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
            try: songs = con.execute('select count(*) from media_file where missing = 0').fetchone()[0]
            finally: con.close()
            if not songs: problems.append('That Navidrome database has no songs yet. Let Navidrome finish scanning the music, then try again.')
        except LookupError: pass
        except (OSError, sqlite3.Error): problems.append('That is not a Navidrome database. It is a file called navidrome.db inside Navidrome\'s data folder.')
        token = str(lb_token or '').strip()
        if token and not TOKEN_SHAPE.fullmatch(token): problems.append('That does not look like a ListenBrainz token (letters, digits and dashes).')
        if problems: return 400, {'ok': False, 'problems': problems}
        updates = {'MUSIC_PATH': music} if by_server else {'MUSIC_PATH': music, 'NAVIDROME_DB': db}
        checked = None
        if token:
            checked = check_token(token)
            if checked is None: notes.append('Could not reach ListenBrainz to check the token, so it was saved unchecked.')
            if checked is False: return 400, {'ok': False, 'problems': [BAD_TOKEN]}
            updates['LISTENBRAINZ_TOKEN'] = token
        write_env(updates)
        return 200, {'ok': True, 'songs': songs, 'token_checked': checked, 'notes': notes}

    def first_deck(self):
        """Build one deck fast so there is something to see; the rest can be built later from the deck list."""
        recipes = config.recipes(JUKE)
        if not recipes: return 500, {'ok': False, 'msg': 'No deck recipes were found.'}
        rid = 'something-for-everyone' if 'something-for-everyone' in recipes else sorted(recipes)[0]
        quick = bool(config.env('LISTENBRAINZ_TOKEN'))
        with self.lock:
            if self.job['state'] == 'running': return 409, {'ok': False, 'msg': f"A build is already running ({self.job['id']})."}
            self._start(rid, False, None, quick=quick)
            self.job['expect'] = ('A few minutes: it looks up the most listened-to artists first. The other decks can be built later.' if quick else
                                  'Usually under a minute. Without a ListenBrainz token the songs are ranked by your library\'s own plays, ratings and what you own. Add a token later and rebuild it to bring in what the world listens to.')
        return 200, {'ok': True, 'job': self.status()[1]}

    def finish_setup(self):
        """Setup is done: start again, so the playback service comes up with the music and decks."""
        if not os.path.exists(os.path.join(DECKS, 'index.json')): return 409, {'ok': False, 'msg': 'There is no deck yet. Build the first deck first.'}
        if not shutil.which('mpv') and config.env('JUKEBOX_OUTPUT') != 'device':
            return 409, {'ok': False, 'msg': 'The music player mpv is not installed on this computer. Install it, or choose "This device" for the sound.'}
        self.restart()
        return 200, {'ok': True, 'msg': 'Starting the jukebox.'}

    def find(self):
        """Look for Navidrome and the music on this computer, so the host need not know where they are."""
        return 200, {'ok': True, 'found': finder.libraries(), 'server': finder.server()}

    def browse(self, path):
        return 200, {'ok': True, **finder.browse(path)}

    def set_output(self, output):
        """First run: where the music plays. Afterwards it is changed in the 111 window."""
        if output not in ('server', 'device'): return 400, {'ok': False, 'msg': 'No such output.'}
        if output == 'server' and not shutil.which('mpv'): return 409, {'ok': False, 'msg': 'This computer has no player (mpv) installed.'}
        write_env({'JUKEBOX_OUTPUT': output})
        return 200, {'ok': True}

    # ---- the library's health and the account ---------------------------------------------------------------------------
    def health(self):
        out, err = run_tool([os.path.join(TOOLS, 'check_library.py')], timeout=300)
        return (200, out) if out else (500, {'ok': False, 'problems': ['Could not read the library.', err]})

    def blocked(self):
        return 200, {'ok': True, **blocklist.load()}

    def unblock(self, kind, artist, title=None):
        """Let a blocked song or artist back in: it can go on decks again the next time they are built."""
        if kind not in ('song', 'artist') or not isinstance(artist, str) or (kind == 'song' and not isinstance(title, str)):
            return 400, {'ok': False, 'msg': 'Nothing to let back in.'}
        done = blocklist.remove(kind, artist, title)
        return 200, {'ok': True, 'msg': 'Let back in. It can go on decks the next time they are built.' if done else 'That was not blocked.', **blocklist.load()}

    def set_skip(self, keep_off):
        """Keep Christmas and holiday songs off the regular decks (the default), or let them on every deck."""
        write_settings({'skip_genres': 'christmas|holiday' if keep_off else ''})
        return 200, {'ok': True, 'keep_christmas_off': bool(keep_off)}

    def set_genre(self, name, keep_off):
        """Keep a genre off the decks, or let it on. A not-music genre is off unless let on; any other genre is on unless hidden."""
        if not isinstance(name, str) or not name.strip(): return 400, {'ok': False, 'msg': 'No such genre.'}
        g = name.strip().lower()
        if re.search(config.not_music_genres() or r'(?!)', g, re.I):
            allowed = config.allowed_genres() - {g}
            write_settings({'allowed_genres': sorted(allowed if keep_off else allowed | {g})})
        else:
            hidden = config.hidden_genres() - {g}
            write_settings({'hidden_genres': sorted(hidden | {g} if keep_off else hidden)})
        return 200, {'ok': True}

    def set_account(self, name):
        """Choose whose stars, ratings and play counts are read ("" for none)."""
        name = str(name or '').strip()
        if name:
            out, err = run_tool([os.path.join(TOOLS, 'builder_api.py'), 'accounts'], timeout=60)
            names = {a.lower(): a for a in (out or {}).get('accounts', [])}
            if name.lower() not in names: return 400, {'ok': False, 'msg': 'Navidrome has no account by that name.'}
            name = names[name.lower()]
        write_settings({'navidrome_user': name})
        return 200, {'ok': True, 'account': name}

    # ---- the Settings page ---------------------------------------------------------------------------------------------
    def settings_view(self):
        """What the Settings page shows. The token is never sent back, only whether there is one."""
        out, _ = run_tool([os.path.join(TOOLS, 'builder_api.py'), 'accounts'], timeout=60)
        return 200, {'ok': True, 'token_set': bool(config.env('LISTENBRAINZ_TOKEN')), 'music_path': config.env('MUSIC_PATH'), 'navidrome_db': config.navidrome_db(),
                     'accounts': (out or {}).get('accounts', []), 'account': config.navidrome_user() or '',
                     'fixed': fixed_outside(), 'server': self._server_view(),
                     'write_back': write_back.enabled(), 'similar': similar.enabled(), 'audiomuse': self._audiomuse_view()}

    # ---- similar-artist matches -----------------------------------------------------------------------------------------
    def set_similar(self, on):
        write_settings({'similar_filler': bool(on)})
        if on: self.improve_wake.set()
        return 200, {'ok': True, 'msg': 'On. It looks up your decks\' artists in the background, and swaps filler cards at a quiet moment.' if on
                     else 'Off. Nothing more is looked up or swapped; earlier swaps stay until you undo them.'}

    def swaps(self):
        """What was swapped, newest first, in plain words."""
        con = sidedb.connect()
        try: rows = con.execute('select id, ts, deck, old, new, undone from swaps order by id desc limit 100').fetchall()
        finally: con.close()
        out = []
        for i, ts, deck, old, new, undone in rows:
            o, n = json.loads(old), json.loads(new)['record']
            out.append({'id': i, 'ts': ts, 'deck': deck, 'was': f"{o['artistA']}: {o['titleA']}", 'now': f"{n['artistA']}: {n['titleA']}", 'undone': bool(undone)})
        return 200, {'ok': True, 'swaps': out}

    # ---- AudioMuse: decks by sound ---------------------------------------------------------------------------------------
    def _audiomuse_view(self):
        """The address and user, never the password."""
        got = audiomuse.settings()
        return {'url': got[0], 'user': got[1]} if got else None

    def set_audiomuse(self, url, user, password, save=True):
        """Use an AudioMuse server, or with an empty address stop using it. An empty password means the saved one, for the same address and user."""
        if set(audiomuse.KEYS) & set(fixed_outside()): return 409, {'ok': False, 'msg': 'AudioMuse is set outside the jukebox (environment variables), so change it there.'}
        url, user, password = str(url or '').strip().rstrip('/'), str(user or '').strip(), str(password or '')
        if not url:
            write_settings({'audiomuse': {}})
            return 200, {'ok': True, 'msg': 'Removed. Decks already built by sound stay as they are.'}
        saved = audiomuse.settings()
        if not password and saved and saved[:2] == (url, user): password = saved[2]
        try: audiomuse.AudioMuse(url, user, password, timeout=30).check()
        except audiomuse.AudioMuseError as e: return 400, {'ok': False, 'msg': str(e)}
        if not save: return 200, {'ok': True, 'msg': 'AudioMuse answers.'}
        write_settings({'audiomuse': {'url': url, 'user': user, 'password': password}})
        return 200, {'ok': True, 'msg': 'Saved. A new deck can now start from a mood, or from a song or playlist to sound like.'}

    def find_songs(self, words):
        """Songs to choose one from, for "Sounds like"."""
        got = audiomuse.settings()
        if not got: return 409, {'ok': False, 'msg': 'AudioMuse is not set up.'}
        if len(words.strip()) < 3: return 200, {'ok': True, 'songs': []}
        try: return 200, {'ok': True, 'songs': audiomuse.AudioMuse(*got, timeout=20).find(words.strip()[:200])[:12]}
        except audiomuse.AudioMuseError as e: return 502, {'ok': False, 'msg': str(e)}

    # ---- the music server (Subsonic API) ------------------------------------------------------------------------------
    def _server_view(self):
        """The address and account, never the password."""
        got = sources.server_settings()
        return {'url': got[0], 'user': got[1]} if got else None

    def _server_check(self, music, server):
        url, user, password = server
        sources.Subsonic(url, user, password, timeout=30, music=music).check()
        return None

    def set_server(self, url, user, password, save=True, music_path=''):
        """Sign in to a music server, or with an empty address sign out. An empty password means the saved one, for the same address
        and account."""
        if set(SERVER_KEYS) & set(fixed_outside()):
            return 409, {'ok': False, 'msg': 'The music server is set outside the jukebox (environment variables), so change it there.'}
        url, user, password = str(url or '').strip().rstrip('/'), str(user or '').strip(), str(password or '')
        if not url:
            if not os.path.isfile(config.navidrome_db()): return 409, {'ok': False, 'msg': 'Without the server there is nowhere to read the library from: give a Navidrome database first.'}
            write_settings({'server': {}, 'write_back': False})
            return 200, {'ok': True, 'msg': 'Removed. The library is read from the Navidrome database, and nothing is sent back.'}
        saved = sources.server_settings()
        if not password and saved and saved[:2] == (url, user): password = saved[2]
        if not user or not password: return 400, {'ok': False, 'msg': 'Give the account name and its password.'}
        music = os.path.expanduser(str(music_path or '').strip() or config.env('MUSIC_PATH'))
        if music and not os.path.isdir(music): music = ''                  # first run: the folder is checked in the step that saves it
        try:
            server = sources.Subsonic(url, user, password, timeout=30, music=music)
            server.ping()
            if music: server.check()
        except sources.SourceError as e: return 400, {'ok': False, 'msg': str(e)}
        if not save: return 200, {'ok': True, 'msg': 'The server accepts it.'}
        changed = not saved or saved[:2] != (url, user)
        write_settings({'server': {'url': url, 'user': user, 'password': password}} | ({'write_back': False} if changed else {}))
        return 200, {'ok': True, 'msg': 'Saved. Decks are read through the server from the next build.'}

    def set_write_back(self, on):
        """Whether plays on the jukebox are also told to the music server. Off unless the host turns it on."""
        if on and not sources.server_settings(): return 409, {'ok': False, 'msg': 'Sign in to the music server first: plays are sent through it.'}
        write_settings({'write_back': bool(on)})
        return 200, {'ok': True, 'msg': 'Plays are now sent to the music server.' if on else 'Nothing is sent to the music server.'}

    def set_token(self, token):
        """Save a ListenBrainz token, or remove it ("")."""
        if 'LISTENBRAINZ_TOKEN' in fixed_outside(): return 409, {'ok': False, 'msg': 'The token is set outside the jukebox (an environment variable), so change it there.'}
        token = str(token or '').strip()
        if not token:
            write_env({'LISTENBRAINZ_TOKEN': ''})
            return 200, {'ok': True, 'msg': 'Removed. Decks rank by your own plays and ratings.'}
        if not TOKEN_SHAPE.fullmatch(token): return 400, {'ok': False, 'msg': 'That does not look like a ListenBrainz token (letters, digits and dashes).'}
        checked = check_token(token)
        if checked is False: return 400, {'ok': False, 'msg': BAD_TOKEN}
        write_env({'LISTENBRAINZ_TOKEN': token})
        return 200, {'ok': True, 'msg': 'Saved. Rebuild a deck to use it.' if checked else 'Saved, but ListenBrainz could not be reached to check it.'}

    def test_token(self, token):
        """Ask ListenBrainz about the token typed in, or about the saved one."""
        token = str(token or '').strip() or config.env('LISTENBRAINZ_TOKEN')
        if not token: return 400, {'ok': False, 'msg': 'There is no token to test.'}
        if not TOKEN_SHAPE.fullmatch(token): return 400, {'ok': False, 'msg': 'That does not look like a ListenBrainz token.'}
        checked = check_token(token)
        msg = 'ListenBrainz accepts it.' if checked else BAD_TOKEN if checked is False else 'Could not reach ListenBrainz. Check the internet connection.'
        return 200, {'ok': bool(checked), 'msg': msg}

    def set_paths(self, music_path, db_path):
        """Point at another music folder or database. The player reads them when it starts, so the jukebox restarts."""
        if {'MUSIC_PATH', 'NAVIDROME_DB'} & set(fixed_outside()):
            return 409, {'ok': False, 'msg': 'These are set outside the jukebox (in Docker, by the compose file), so change them there.'}
        if any(c in str(music_path) + str(db_path) for c in '\r\n'): return 400, {'ok': False, 'msg': 'A path cannot hold a line break.'}
        with self.lock:
            if self.job['state'] == 'running': return 409, {'ok': False, 'msg': 'A build is running. Wait for it to finish.'}
        code, out = self.setup_save(music_path, db_path, '')
        if code != 200: return code, {'ok': False, 'msg': ' '.join(out['problems'])}
        self.restart()
        return 200, {'ok': True, 'msg': 'Saved. The jukebox is restarting.'}

    def set_pin(self, current, new):
        """Change the host PIN. Needs the present one, and signs every other session out."""
        code, out = self.login(str(current or ''))                  # counts wrong tries and locks, as signing in does
        if code != 200: return code, {'ok': False, 'msg': 'The present PIN is wrong.' if code == 403 else out['msg']}
        new = str(new or '').strip()
        if len(new) < PIN_MIN or len(new) > 32: return 400, {'ok': False, 'msg': f'The new PIN needs at least {PIN_MIN} characters.'}
        write_settings({'host_pin': new})
        with self.lock: self.tokens = {}
        return 200, {'ok': True, 'msg': 'The PIN is changed.', 'token': self.login(new)[1]['token']}

    def restart(self):
        threading.Timer(1.0, lambda: os.execv(sys.executable, [sys.executable, '-I', os.path.abspath(sys.argv[0])] + sys.argv[1:])).start()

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
            entry = {'id': d['id'], 'name': d['name'], 'blurb': d.get('blurb', ''), 'loaded': d['id'] == self.current_deck(), 'updating': d['id'] in self.later,
                     'built_in': os.path.exists(os.path.join(JUKE, 'recipes', d['id'] + '.json')), 'own': os.path.exists(own)}
            try:
                with open(os.path.join(DECKS, d['id'] + '.json'), encoding='utf-8') as f: deck = json.load(f)
                entry['cards'] = len(deck['records']); entry['seed'] = deck.get('seed')
            except (OSError, ValueError): pass
            if entry['own'] and not entry['built_in']:
                try:
                    with open(own, encoding='utf-8') as f: entry['recipe'] = json.load(f)
                except (OSError, ValueError): pass
            out.append(entry)
        have = {d['id'] for d in index['decks']}
        for rid, path in sorted(config.recipes(JUKE).items(), key=lambda x: x[0]):        # recipes with no deck built yet: they can be built from here
            if rid in have: continue
            try:
                with open(path, encoding='utf-8') as f: r = json.load(f)
            except (OSError, ValueError): continue
            out.append({'id': rid, 'name': r.get('name', rid), 'blurb': r.get('blurb', ''), 'loaded': False, 'built': False,
                        'built_in': os.path.exists(os.path.join(JUKE, 'recipes', rid + '.json')), 'own': os.path.exists(os.path.join(config.personal_dir(), 'recipes', rid + '.json'))})
        examples = []
        for rid, path in config.example_recipes(JUKE).items():
            try:
                with open(path, encoding='utf-8') as f: r = json.load(f)
            except (OSError, ValueError): continue
            examples.append({'id': rid, 'name': r.get('name', rid), 'blurb': r.get('blurb', ''), 'recipe': r})
        return 200, {'ok': True, 'decks': out, 'examples': examples}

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

    def _start(self, rid, lookup, recipe_file, quick=False):
        """Start build_decks.py in the background. The caller holds the lock. With `lookup`, the deck is built at once from what is known,
        and built again in the background once popularity for its new artists has been looked up (which can take an hour)."""
        self._stop_later(rid)                                          # a newer build of this deck wins
        cmd = [sys.executable, '-I', os.path.join(TOOLS, 'build_decks.py'), rid] + (['--quick'] if quick else [])
        proc = subprocess.Popen(cmd, cwd=JUKE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.job = {'state': 'running', 'id': rid, 'started': time.time(), 'lines': [], 'lookup': bool(lookup), 'recipe_file': recipe_file,
                    'expect': 'Usually under a minute.' + (' Then popularity is looked up in the background, and the deck is updated when that is done.' if lookup else '')}
        threading.Thread(target=self._watch, args=(proc,), daemon=True).start()

    def _stop_later(self, rid):
        p = self.later.pop(rid, None)
        if p and p.poll() is None: p.terminate()

    def _later(self, rid):
        """Look up popularity for the deck's new artists, then build it again. Runs beside the jukebox; one per deck."""
        cmd = [sys.executable, '-I', os.path.join(TOOLS, 'build_decks.py'), rid, '--lookup', '--if-installed']
        if shutil.which('nice'): cmd = ['nice', '-n', '10'] + cmd
        proc = self.later[rid] = subprocess.Popen(cmd, cwd=JUKE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def wait():
            if proc.wait() == 0:
                try: self.reload_index()
                except Exception: pass
                start_leveling(); self.improve_wake.set()
            with self.lock:
                if self.later.get(rid) is proc: del self.later[rid]
        threading.Thread(target=wait, daemon=True).start()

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
        if code == 0:
            start_leveling(); self.improve_wake.set()
            if self.job['lookup']:
                with self.lock: self._later(self.job['id'])

    def status(self):
        with self.lock:
            j = {k: v for k, v in self.job.items() if k != 'recipe_file'}
            j['lines'] = j['lines'][-30:]
            if 'started' in j: j['seconds'] = int(j.get('ended', time.time()) - j['started'])
            return 200, {'ok': True, **j, 'leveling': leveling(), 'updating': sorted(self.later)}

    # ---- deleting -----------------------------------------------------------------------------------------------------
    def delete(self, deck_id):
        if not isinstance(deck_id, str) or not ID_OK.fullmatch(deck_id): return 400, {'ok': False, 'msg': 'No such deck.'}
        with self.lock:
            if self.job['state'] == 'running': return 409, {'ok': False, 'msg': 'A build is running. Wait for it to finish.'}
            self._stop_later(deck_id)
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
