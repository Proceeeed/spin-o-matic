#!/usr/bin/env python3
"""Jukebox playback service (runs on the computer that plays the music).

One process, standard library only:
  * keeps the shared queue, random mode, pause and skip rules (the same rules the iPad prototype stubs used),
  * plays files with mpv (driven over its JSON IPC socket) straight from the music folder,
  * serves the iPad page (jukebox/prototype) and a small JSON API under /api.

Deck songs are resolved with data/tracks/<deck>.json, written by tools/build_decks.py (Navidrome track id + file path).

API (all JSON; picking songs needs no login). Requests are only taken from the jukebox's own pages (see Handler): another website
open in someone's browser is refused.
  GET  /api/state            -> deck, queue, now playing, paused, party (random on)
  POST /api/select {code}    -> add a song by code, e.g. "B7"       -> {ok, msg, state}
  POST /api/skip             -> host skip (hidden 9-9-9)
  POST /api/pause            -> play/pause toggle (starts random play when idle)
  GET  /api/unlocked         -> may this screen use 86? (send the host token as X-Host-Token)
  POST /api/86 {code, deck, title} -> host (token needed): take a song off the deck and load a fresh one (hidden 8-6, then tap a title)
  POST /api/block {kind}     -> host (token needed): keep the song just 86'd, or its artist, off every deck
  POST /api/tip              -> the one-time "how to get to the settings" note has been read
  POST /api/deck {id}        -> load a deck for everyone (hidden 1-1-1); queue and song playing carry on

The deck builder (host only, see host_api.py): off until personal/settings.json has "host_pin".
  POST /api/host/login {pin}       -> {token}; send it as the X-Host-Token header on everything below
  GET  /api/setup/status           -> what is still missing for a working jukebox (public: only yes/no)
  POST /api/setup/pin {pin}        -> first run only, while no PIN is set: choose the host PIN
  GET  /api/host/health            -> the library check in plain numbers
  POST /api/host/settings {navidrome_user}, {keep_christmas_off} or {genre, keep_off}  -> whose stars and plays to read; what decks leave off
  POST /api/host/setup {music_path, navidrome_db, listenbrainz_token}  -> check them, keep them in .env
  GET  /api/host/find              -> Navidrome libraries found on this computer
  GET  /api/host/browse?path=      -> the folders in a folder, for the Browse button
  POST /api/host/output {output}   -> first run: the music plays on the "server" or on a "device"
  POST /api/host/first-deck        -> build one quick deck
  POST /api/host/finish            -> start again with the music and decks
  GET  /api/host/config            -> what the Settings page shows (never the token itself)
  POST /api/host/token {token}     -> save the ListenBrainz token ("" removes it); token-test asks ListenBrainz about one
  POST /api/host/paths {music_path, navidrome_db} -> use another library, then restart
  POST /api/host/pin {current, new} -> change the host PIN
  POST /api/host/server {url, user, password, test} -> check or save a Subsonic music server (address "" removes it)
  GET  /api/host/swaps             -> the filler cards swapped for similar artists
  POST /api/host/undo-swap {id}    -> put one back
  POST /api/host/similar {on}      -> improve filler with similar-artist matches (off unless turned on)
  POST /api/host/write-back {on}    -> send plays to that server (off unless turned on)
  GET  /api/host/sources           -> accounts, playlists with sizes, starred / rated / played counts, tag health
  POST /api/host/preview {recipe}  -> the cards a recipe would give and what it left out; writes nothing
  POST /api/host/build {recipe, lookup}  -> saves the recipe as the host's own and builds it in the background (one build at a time)
  GET  /api/host/status            -> the build's progress and result
  GET  /api/host/decks             -> the installed decks (and the host's own recipes, to edit)
  POST /api/host/rebuild {id, lookup}    -> build an installed deck again
  POST /api/host/delete {id}       -> remove a deck (not the one loaded)

Settings (environment or the repo's .env): MUSIC_PATH, JUKEBOX_PORT (8877), JUKEBOX_AUDIO_DEVICE ("auto", or an mpv
device such as pipewire/bluez_output.00_17_53_59_DB_CC.1; list them with `mpv --audio-device=help`),
JUKEBOX_VOLUME (0-100, default 100), JUKEBOX_TARGET_LUFS (loudness every song is levelled toward, default -16; needs
data/loudness.json from tools/measure_loudness.py; a song with no measurement plays unchanged), JUKEBOX_LEAD_IN_MS (silence before a song that starts after an idle spell, default
2000; wakes Bluetooth speakers so the first notes are not clipped. 0 turns it off), JUKEBOX_HOSTS (extra names, separated by
commas, that screens use to reach the jukebox, such as a domain of your own; IP addresses and home network names need none).
"""
import hashlib, ipaddress, json, math, os, random, re, shutil, socket, subprocess, sys, threading, time, urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import host_api, config, blocklist, sidedb, sqlite3, write_back, similar, convert
JUKE = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(JUKE, '..'))
WEB = os.path.join(JUKE, 'prototype')
DECKS = os.path.join(JUKE, 'data', 'decks')            # built from one library, so kept with its data; served as /decks/
TRACKS = os.path.join(JUKE, 'data', 'tracks')
LOUDNESS = os.path.join(JUKE, 'data', 'loudness.json')
STREAM = os.path.join(JUKE, 'data', 'stream')             # temporary FLAC copies for browsers without Apple Lossless (convert.py)

# Rules (kept identical to the prototype's stub in prototype/app.js)
PER_COL, MAX_WAIT, COOLDOWN, REPEAT_GAP, RECENT_KEEP, PAUSE_STOP = 5, 100, 1.5, 15, 40, 5 * 60   # MAX_WAIT is only a safety cap: the queue is effectively unlimited
QUIET = 300          # seconds without a guest's pick before cards may be swapped
IDLE_GAP = 20          # seconds of quiet after which the next song gets the lead-in


def load_env():
    env = {}
    try:
        for line in open(os.environ.get('JUKEBOX_ENV_FILE') or os.path.join(REPO, '.env'), encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                if k.startswith('JUKEBOX_') or k == 'MUSIC_PATH':          # never read the secrets
                    env[k] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    env.update({k: v for k, v in os.environ.items() if k.startswith('JUKEBOX_') or k == 'MUSIC_PATH'})
    return env


CFG = load_env()
MUSIC = CFG.get('MUSIC_PATH', '')
PORT = int(CFG.get('JUKEBOX_PORT', 8877))
DEVICE = CFG.get('JUKEBOX_AUDIO_DEVICE', 'auto')
VOLUME = int(CFG.get('JUKEBOX_VOLUME', 100))
LEAD_IN_MS = int(CFG.get('JUKEBOX_LEAD_IN_MS', 2000))
TARGET_LUFS = float(CFG.get('JUKEBOX_TARGET_LUFS', -16))
PEAK_CEIL, MAX_BOOST, MAX_CUT = -1.0, 12.0, -24.0     # dBFS ceiling a boosted song may reach; gain limits in dB
OUTPUT = CFG.get('JUKEBOX_OUTPUT', '').lower()           # "device": a screen's browser plays the sound; default "server": this computer's player (mpv)
AO = CFG.get('JUKEBOX_AO', 'pipewire')                  # mpv audio output; "null" for a silent test instance
STATE_DIR = CFG.get('JUKEBOX_STATE_DIR', os.path.join(JUKE, 'data'))
STATE_FILE, PLAYS_DB = os.path.join(STATE_DIR, 'state.json'), sidedb.PATH
# one socket per port, so a test instance never touches the live player's socket
SOCK = os.path.join(os.environ.get('XDG_RUNTIME_DIR', '/tmp'), 'jukebox-mpv.sock' if PORT == 8877 else f'jukebox-mpv-{PORT}.sock')


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def mpv_version():
    """(major, minor) of the installed mpv, or None. mpv 0.38 added an index argument to loadfile that older versions reject."""
    try:
        m = re.search(r'mpv\D*(\d+)\.(\d+)', subprocess.run(['mpv', '--version'], capture_output=True, text=True, timeout=10).stdout)
        return (int(m.group(1)), int(m.group(2))) if m else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


MPV_VERSION = mpv_version()
LOADFILE_INDEX = MPV_VERSION is None or MPV_VERSION >= (0, 38)      # unknown: assume a current mpv


class Mpv:
    """mpv in idle mode, controlled over its JSON IPC socket. Calls back on_end(reason) when a song stops by itself."""

    def __init__(self, on_end):
        self.on_end, self.proc, self.sock, self.f = on_end, None, None, None
        self.elapsed, self.duration, self.lock = 0.0, 0.0, threading.Lock()
        self.start()

    def start(self):
        try: os.unlink(SOCK)
        except OSError: pass
        cmd = ['mpv', '--idle=yes', '--no-video', '--no-terminal', '--audio-display=no', f'--volume={VOLUME}',
               f'--ao={AO}', '--gapless-audio=yes', '--prefetch-playlist=yes', f'--input-ipc-server={SOCK}']
        if DEVICE != 'auto':
            cmd.append(f'--audio-device={DEVICE}')
        self.proc = subprocess.Popen(cmd)
        for _ in range(100):
            if os.path.exists(SOCK): break
            time.sleep(0.1)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(SOCK)
        self.f = self.sock.makefile('rw', encoding='utf-8')
        self.cmd('observe_property', 1, 'time-pos'); self.cmd('observe_property', 2, 'duration')
        threading.Thread(target=self.read, daemon=True).start()
        log('mpv started, device =', DEVICE, 'lead-in', LEAD_IN_MS, 'ms')

    def cmd(self, *args):
        with self.lock:
            self.f.write(json.dumps({'command': list(args)}) + '\n'); self.f.flush()

    def read(self):
        for line in self.f:
            try: m = json.loads(line)
            except ValueError: continue
            ev = m.get('event')
            if ev == 'property-change':
                if m.get('name') == 'time-pos' and m.get('data') is not None: self.elapsed = m['data']
                if m.get('name') == 'duration' and m.get('data') is not None: self.duration = m['data']
            elif ev == 'end-file':
                self.on_end(m.get('reason'), m.get('file_error'))
            elif m.get('error') not in (None, 'success'):
                log('mpv error:', m)
        log('mpv socket closed; restarting mpv')
        time.sleep(1)
        try: self.proc.kill()
        except Exception: pass
        self.start()
        self.on_end('restart', None)

    @staticmethod
    def _opts(lead_in_ms, gain_db):
        chain = ([f'adelay={lead_in_ms}:all=1'] if lead_in_ms else []) + ([f'volume={gain_db:.2f}dB'] if abs(gain_db) >= 0.1 else [])
        return {'af': 'lavfi=[' + ','.join(chain) + ']'} if chain else {}

    def loadfile(self, path, flag, opts):
        if LOADFILE_INDEX: self.cmd('loadfile', path, flag, -1, opts)
        else: self.cmd('loadfile', path, flag, opts)       # mpv before 0.38: no index argument

    def play(self, path, lead_in_ms=0, gain_db=0.0, song=None, start=0.0):
        self.elapsed = start
        opts = self._opts(lead_in_ms, gain_db)
        if start > 0.5: opts['start'] = f'{start:.2f}'                # a hand-over in the middle of a song
        self.loadfile(path, 'replace', opts)
        self.cmd('set_property', 'pause', False)

    def queue_next(self, path, gain_db=0.0, song=None):
        """Keep exactly one song waiting behind the current one, so mpv moves on to it with no gap."""
        self.cmd('playlist-clear')                       # clears everything except the song now playing
        self.loadfile(path, 'append', self._opts(0, gain_db))

    def clear_next(self): self.cmd('playlist-clear')

    def pause(self, on): self.cmd('set_property', 'pause', bool(on))
    def stop(self): self.cmd('stop')


class DevicePlayer:
    """Stands in for Mpv when a screen's browser makes the sound. The page plays the file; the server keeps the clock, the queue and what is
    playing. Each song gets a new `gen`, so a page can tell a new song from the same one, and an "ended" report that is late is ignored."""

    def __init__(self):
        self.gen, self.cur, self.next, self.paused, self.duration = 0, None, None, False, 0.0
        self._base, self._t0 = 0.0, time.monotonic()

    @property
    def elapsed(self):
        return self._base if self.paused or self.cur is None else self._base + (time.monotonic() - self._t0)

    @elapsed.setter
    def elapsed(self, v): self._base, self._t0 = v, time.monotonic()

    def play(self, path, lead_in_ms=0, gain_db=0.0, song=None, start=0.0):
        self.gen += 1
        sid = song.get('id') if song else None
        self.cur = {'id': sid, 'gain_db': gain_db, 'lead_ms': lead_in_ms, 'start': start}
        self.duration = ((song or {}).get('duration') or 0.0) + lead_in_ms / 1000
        self.paused = False; self.elapsed = start

    def reissue(self):
        """Another screen took over the sound: the song carries on from where it is."""
        if self.cur: self.cur = {**self.cur, 'start': self.elapsed, 'lead_ms': 0}; self.gen += 1

    def queue_next(self, path, gain_db=0.0, song=None): self.next = {'id': song.get('id') if song else None, 'gain_db': gain_db}
    def clear_next(self): self.next = None

    def pause(self, on):
        if on and not self.paused: self._base, self.paused = self.elapsed, True
        elif not on and self.paused: self.paused, self._t0 = False, time.monotonic()

    def stop(self): self.gen += 1; self.cur = self.next = None; self.paused = False; self._base = 0.0


class Jukebox:
    def __init__(self):
        self.lock = threading.RLock()
        self.index = json.load(open(os.path.join(DECKS, 'index.json')))
        self.deck_id = self.index['default']
        self.queue, self.now, self.paused, self.party = [], None, False, False
        self.preload = None                               # the song waiting in mpv behind the current one
        self.eighty = threading.Lock()                    # one 86 at a time
        self.last86 = None                                # the song just 86'd: the only one the block question may be about
        self.tip_seen = False                             # the note about reaching the settings, shown once
        self.recent, self.last_pick, self.last_end, self.pause_timer = [], 0.0, 0.0, None
        self._saved_output = None
        self._load_deck(self.deck_id)
        self._restore()
        self._mpv, self.device = None, DevicePlayer()
        self.player_id, self.player_seen = None, 0.0     # the screen that plays the sound, when the output is "device"
        want = self._saved_output or OUTPUT or 'server'
        if want == 'server' and not shutil.which('mpv'): want = 'device'; log('no mpv on this computer: the sound is made by a screen')
        self.output = want if want in ('server', 'device') else 'server'
        if self.output == 'server': self._server()
        threading.Thread(target=self._watch, daemon=True).start()

    @property
    def mpv(self): return self.device if self.output == 'device' else self._server()

    def _server(self):
        if self._mpv is None: self._mpv = Mpv(self.on_end)
        return self._mpv

    # ---- saved state and play log ------------------------------------------------------------------------------------
    def _persist(self):
        """Remember the deck, the queue and what played lately, so a restart does not lose them."""
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            tmp = STATE_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f: json.dump({'deck': self.deck_id, 'queue': self.queue, 'recent': self.recent, 'output': self.output, 'tipSeen': self.tip_seen}, f)
            os.replace(tmp, STATE_FILE)
        except OSError as e: log('could not save state:', e)

    def _restore(self):
        """After a restart: same deck, same queue, same replay memory. Nothing starts until someone presses play."""
        try: st = json.load(open(STATE_FILE, encoding='utf-8'))
        except (OSError, ValueError): return
        if any(d['id'] == st.get('deck') for d in self.index['decks']): self._load_deck(st['deck'])
        self.queue = [q for q in st.get('queue', []) if isinstance(q, dict) and q.get('path')][:MAX_WAIT]
        self.recent = [tuple(r) for r in st.get('recent', [])][-RECENT_KEEP:]
        self._saved_output, self.tip_seen = st.get('output'), bool(st.get('tipSeen'))
        log('restored: deck', self.deck_id, '| queue', len(self.queue), '| recent', len(self.recent))

    def _log(self, event, song):
        """One row per pick / play / skip in Spin-O-Matic's own database. The Rebuild feature reads it to find least-played cards."""
        try:
            rec = {'ts': int(time.time()), 'event': event, 'deck': song.get('deck'), 'code': song.get('code'), 'id': song.get('id'),
                   'artist': song.get('artist'), 'title': song.get('title'), 'random': bool(song.get('random'))}
            sidedb.log_play(rec, PLAYS_DB)
        except (OSError, sqlite3.Error) as e: log('could not write play log:', e)

    def heard(self, song, seconds, duration):
        """A song that played to its end, or past half (or four minutes) before a skip, counts as a play. It goes to Spin-O-Matic's
        own database. Only if the host turned on "send plays to the music server" does the server hear of it too."""
        if not song or not song.get('id') or (duration and seconds < min(duration / 2, 240)): return
        def record(song=dict(song), when=time.time()):
            sent = write_back.scrobble(song['id'], when, log)
            self._log('sent' if sent else 'heard', song)
        threading.Thread(target=record, daemon=True).start()

    # ---- gapless: one song kept waiting in mpv ------------------------------------------------------------------------
    def refresh_preload(self, force=False):
        """Make sure mpv holds the song that should follow the current one: the head of the queue, else a random song while
        the jukebox is on, else nothing. A guest's pick replaces a waiting random song."""
        with self.lock:
            if not self.now: self.preload = None; return
            right = (self.preload is self.queue[0]) if self.queue else ((bool(self.preload) and bool(self.preload.get('random'))) if self.party else self.preload is None)
            if right and not force: return
            nxt = None
            for _ in range(5):
                nxt = self.queue[0] if self.queue else (self.random_song() if self.party else None)
                if nxt is None or os.path.exists(nxt['path']): break
                log('file missing, dropped:', nxt['path'])
                if self.queue and self.queue[0] is nxt: self.queue.pop(0)
                nxt = None
            self.preload = nxt
            if nxt: self.mpv.queue_next(nxt['path'], self.gain_for(nxt.get('rel', '')), song=nxt)
            else: self.mpv.clear_next()

    def advance(self):
        """mpv has already started the waiting song by itself (no gap): catch our bookkeeping up."""
        nxt, self.preload = self.preload, None
        self.heard(self.now, 1, 0)                        # it played to its end
        if self.queue and self.queue[0] is nxt: self.queue.pop(0)
        self.now, self.mpv.elapsed, self.last_end = nxt, 0.0, time.monotonic()
        self.recent.append((nxt['deck'], nxt['code'])); self.recent = self.recent[-RECENT_KEEP:]
        log('playing', nxt['code'], 'RANDOM' if nxt.get('random') else '', nxt['artist'], '-', nxt['title'], '(gapless)')
        self._log('play', nxt)
        self.refresh_preload(); self._persist()
        threading.Timer(6.0, self._verify, args=(nxt,)).start()

    def _verify(self, song):
        """If the waiting song did not really start (a failed load), play it the ordinary way."""
        with self.lock:
            if self.now is song and not self.paused and self.mpv.elapsed < 0.5:
                log('gapless hand-over did not start; playing', song['code'], 'directly')
                self.mpv.play(song['path'], 0, self.gain_for(song.get('rel', '')), song=song)
                self.refresh_preload(force=True)

    # ---- loudness leveling -------------------------------------------------------------------------------------------
    def gain_for(self, rel):
        """dB to add so this song sits near TARGET_LUFS. Cuts are always safe; a boost stops short of PEAK_CEIL."""
        try:
            m = os.path.getmtime(LOUDNESS)
            if m != getattr(self, '_loud_mtime', None):
                self._loud, self._loud_mtime = json.load(open(LOUDNESS)), m
                log('loudness table loaded:', len(self._loud), 'songs')
        except (OSError, ValueError):
            return 0.0
        e = self._loud.get(rel)
        if not e or e['lufs'] < -70: return 0.0
        g = TARGET_LUFS - e['lufs']
        if g > 0: g = min(g, MAX_BOOST, PEAK_CEIL - e['peak'])
        return max(MAX_CUT, min(g, MAX_BOOST))

    # ---- decks -------------------------------------------------------------------------------------------------------
    def _mtimes(self, deck_id):
        return tuple(os.path.getmtime(p) if os.path.exists(p) else 0 for p in (os.path.join(DECKS, deck_id + '.json'), os.path.join(TRACKS, deck_id + '.json')))

    def _read_deck(self, deck_id):
        """(deck, tracks, stamp, ok, mtimes). The song map carries the fingerprint of the deck file it was made for; a map for a
        different version is refused (tracks = {}, ok = False), so a rebuilt deck never plays songs from an old map."""
        raw = open(os.path.join(DECKS, deck_id + '.json'), 'rb').read()
        d, stamp, ok = json.loads(raw.decode('utf-8')), hashlib.sha1(raw).hexdigest(), True
        try: m = json.load(open(os.path.join(TRACKS, deck_id + '.json'), encoding='utf-8'))
        except OSError: m, ok = {'tracks': {}}, False; log('no track map for', deck_id, '- rebuild it')
        if m.get('stamp') and m['stamp'] != stamp:
            m, ok = {'tracks': {}}, False; log('the track map for', deck_id, 'is for a different version of the deck; not using it')
        return d, m.get('tracks', {}), stamp, ok, self._mtimes(deck_id)

    def _load_deck(self, deck_id):
        d, tracks, stamp, _, mt = self._read_deck(deck_id)
        self.deck_id, self.deck, self.tracks, self.stamp, self._mt = deck_id, d, tracks, stamp, mt
        self.recent = []

    def maybe_reload(self):
        """A rebuild (tools/build_decks.py) replaced the deck files: start using them. The queue and replay memory stay."""
        mt = self._mtimes(self.deck_id)
        if mt == self._mt: return
        try: d, tracks, stamp, ok, mt = self._read_deck(self.deck_id)
        except (OSError, ValueError): return                  # caught mid-write: look again next time
        self._mt = mt
        if not ok: return                                     # deck and map do not match (yet): keep using what we have
        self.deck, self.tracks, self.stamp = d, tracks, stamp
        log('deck files changed on disk: reloaded', self.deck_id)
        self.refresh_preload(force=True)

    def lookup(self, code, deck=None):
        d = self.deck
        L = code.rstrip('0123456789')
        rest = code[len(L):]
        if not rest.isdigit() or L not in d['letters']: return None
        n = int(rest)
        if not 1 <= n <= PER_COL * 2: return None
        rec = d['records'][d['letters'].index(L) * PER_COL + math.ceil(n / 2) - 1]
        a = n % 2 == 1
        t = self.tracks.get(code)
        if not t or rec.get('placeholder'): return None
        return {'code': code, 'deck': self.deck_id, 'title': rec['titleA'] if a else rec['titleB'],
                'artist': rec['artistA'] if a else (rec['artistB'] or rec['artistA']),
                'path': os.path.join(MUSIC, t['path']), 'rel': t['path'], 'duration': t.get('duration'), 'id': t.get('id')}

    def all_codes(self):
        return [c for c in self.tracks if self.lookup(c)]

    def is_live(self, code):
        return any(q and q['code'] == code and q['deck'] == self.deck_id for q in [*self.queue, self.now])

    # ---- actions -----------------------------------------------------------------------------------------------------
    def select(self, code):
        with self.lock:
            self.maybe_reload()
            song = self.lookup(code)
            if not song: return False, 'No such selection'
            if self.is_live(code): return False, 'Already in the queue'
            if (self.deck_id, code) in self.recent[-REPEAT_GAP:]: return False, 'Played a moment ago. Try again later.'
            if len(self.queue) >= MAX_WAIT: return False, 'Queue is full. Try again in a minute.'
            if time.monotonic() < self.last_pick + COOLDOWN: return False, 'One moment...'
            self.last_pick = time.monotonic()
            self.queue.append(song)
            self.party = True
            log('queued', code, song['artist'], '-', song['title'])
            self._log('pick', song)
            if not self.now: self.play_next()
            else: self.refresh_preload(); self._persist()
            return True, f"{code} added: {song['title']}"

    def random_song(self):
        codes = self.all_codes()
        last = self.now['artist'] if self.now else None
        pool = [c for c in codes if (self.deck_id, c) not in self.recent and not self.is_live(c)]
        fresh = [c for c in pool if self.lookup(c)['artist'] != last]
        pool = fresh or pool or codes
        if not pool: return None
        s = self.lookup(random.choice(pool)); s['random'] = True
        return s

    def play_next(self):
        with self.lock:
            self.maybe_reload()
            self.cancel_pause_timer()
            if self.now and not self.paused:
                self.last_end = time.monotonic()      # a skip is not an idle spell: the speakers are awake, no lead-in
            self.paused = False
            while True:
                nxt = self.queue.pop(0) if self.queue else (self.random_song() if self.party else None)
                self.now = nxt
                if not nxt: self.preload = None; self.mpv.stop(); self._persist(); return
                if not os.path.exists(nxt['path']):
                    log('file missing, skipping:', nxt['path']); continue
                break
            self.recent.append((nxt['deck'], nxt['code'])); self.recent = self.recent[-RECENT_KEEP:]
            idle = time.monotonic() - self.last_end > IDLE_GAP
            self.lead = LEAD_IN_MS if idle and LEAD_IN_MS else 0
            gain = self.gain_for(nxt.get('rel', ''))
            log('playing', nxt['code'], 'RANDOM' if nxt.get('random') else '', nxt['artist'], '-', nxt['title'],
                f'(lead-in {self.lead} ms)' if self.lead else '', f'(gain {gain:+.1f} dB)' if abs(gain) >= 0.1 else '')
            self.mpv.play(nxt['path'], self.lead, gain, song=nxt)
            self._log('play', nxt)
            self.refresh_preload(force=True); self._persist()

    def on_end(self, reason, err):
        """mpv says a file stopped. Only a natural end (or a broken file) moves to the next song; our own replace/stop do not."""
        if reason in ('eof', 'error'):
            if reason == 'error': log('mpv could not play it:', err)
            with self.lock:
                self.last_end = time.monotonic()
                if reason == 'eof' and self.now and self.preload is not None and self.output == 'server': self.advance()    # mpv moved on by itself
                else:
                    if reason == 'eof': self.heard(self.now, 1, 0); self.now = None
                    self.play_next()
        elif reason == 'restart':
            with self.lock:
                if self.now and not self.paused: self.play_next()

    def skip(self):
        with self.lock:
            if not self.now: return False, 'Nothing is playing'
            log('host skip')
            self._log('skip', self.now)
            self.heard(self.now, self.mpv.elapsed, self.mpv.duration); self.now = None
            self.play_next()
            return True, 'Skipped'

    def eighty_six(self, code, deck_id, title):
        """Replace one song on the deck (tools/eighty_six.py). Takes several seconds, so the player lock is not held meanwhile."""
        if deck_id != self.deck_id or not (code.isalnum() and title): return False, 'That strip has changed. Try again.'
        if not self.eighty.acquire(blocking=False): return False, 'Still working on the last one'
        try:
            r = subprocess.run([sys.executable, '-I', os.path.join(JUKE, 'tools', 'eighty_six.py'), deck_id, code, f'--title={title}'],
                               capture_output=True, text=True, timeout=180)
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
            log('86 failed:', e, locals().get('r') and r.stderr[-800:])
            return False, 'That did not work. The song is still on.'
        finally:
            self.eighty.release()
        if not res['ok']: return False, res['msg']
        with self.lock:
            self.maybe_reload()
            changed = set(res['changed'])
            # The 86'd song leaves the queue. Anything else waiting or playing from a changed slot keeps playing, but lets go of
            # its code, which now belongs to another song.
            self.queue = [q for q in self.queue if not (q['deck'] == deck_id and q['code'] == code)]
            for q in [*self.queue, self.now]:
                if q and q['deck'] == deck_id and q['code'] in changed: q['deck'] = None
            self.recent = [x for x in self.recent if not (x[0] == deck_id and x[1] in changed)]
            self.refresh_preload(force=True); self._persist()
            log('86', deck_id, code, res['msg'])
            self.last86 = {**res.get('removed', {}), 'at': time.time()}
        return True, res['msg']

    # ---- similar-artist matches (off unless the host turns it on) -------------------------------------------------------
    def tool(self, args, timeout):
        """Run one of the tools apart from the player; its last line is the answer."""
        cmd = [sys.executable, '-I', os.path.join(JUKE, 'tools', args[0]), *args[1:]]
        if shutil.which('nice'): cmd = ['nice', '-n', '10'] + cmd
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''
        except (OSError, subprocess.TimeoutExpired) as e:
            log(args[0], 'failed:', e); return ''

    def quiet(self):
        """No guest's song is waiting and nobody has picked for a while."""
        with self.lock: return not self.queue and time.monotonic() - self.last_pick > QUIET

    def released(self, changed):
        """Cards changed under the player: take the new deck in, and let go of codes that now mean another song. What is queued or
        playing is a song, not a code, so it plays on."""
        with self.lock:
            self.maybe_reload()
            for q in [*self.queue, self.now]:
                if q and q['code'] in changed.get(q['deck'], ()): q['deck'] = None
            self.recent = [x for x in self.recent if x[1] not in changed.get(x[0], ())]
            self.refresh_preload(force=True); self._persist()

    def improve_round(self, busy):
        """Look up what is missing, then, at a quiet moment, put it to use on the decks: first-release years, and, if the host turned it on,
        similar artists for the filler. `busy` says whether a deck build is running."""
        for name, look, use in (('years', ['years.py'], ['years.py', '--apply']), ('similar-artist matches', ['similar.py'], ['improve_deck.py'])):
            if busy(): return
            if look[0] == 'similar.py' and not similar.enabled(): continue
            self.tool(look, 3600)
            if not self.quiet() or busy() or not self.eighty.acquire(blocking=False): return
            try: out = self.tool(use, 900)
            finally: self.eighty.release()
            try: changed = json.loads(out)['changed']
            except (ValueError, KeyError): continue
            with self.lock: self.maybe_reload()                  # corrected years alone change no codes
            if changed:
                self.released(changed); host_api.start_leveling()
                log(name + ': swapped', {d: len(c) // 2 for d, c in changed.items()}, 'cards')

    def undo_swap(self, swap_id):
        if not self.eighty.acquire(blocking=False): return False, 'Busy changing a card. Try again in a moment.'
        try: res = json.loads(self.tool(['improve_deck.py', f'--undo={int(swap_id)}'], 300))
        except (ValueError, TypeError): return False, 'That did not work.'
        finally: self.eighty.release()
        if res['ok']: self.released(res['changed']); host_api.start_leveling()
        return res['ok'], res['msg']

    def block(self, kind):
        """After an 86, the host may keep that song, or its artist, off every deck from now on (from the next build). Only for the song just 86'd."""
        last = self.last86
        if not last or time.time() - last['at'] > 300 or kind not in ('song', 'artist'): return False, 'Nothing to block'
        new = blocklist.add(kind, last['artist'], last['title'] if kind == 'song' else None)
        what = last['title'] if kind == 'song' else last['artist']
        log('block', kind, what)
        return True, f"{what} is kept off every deck from the next build" if new else f"{what} was already blocked"

    def toggle_pause(self):
        with self.lock:
            if not self.now:
                self.party = True; self.play_next(); return True, ''
            self.paused = not self.paused
            self.mpv.pause(self.paused)
            self.cancel_pause_timer()
            if self.paused:
                self.pause_timer = threading.Timer(PAUSE_STOP, self.stop_random_after_pause); self.pause_timer.start()
            return True, ''

    def cancel_pause_timer(self):
        if self.pause_timer: self.pause_timer.cancel(); self.pause_timer = None

    def stop_random_after_pause(self):
        """Paused over 5 minutes = the party wandered off. A paused random song is dropped; a guest's song stays paused."""
        with self.lock:
            self.party = False
            if self.now and self.now.get('random'):
                self.now, self.paused = None, False; self.mpv.stop()
            self.refresh_preload()
            log('random play stopped after a long pause')

    def reload_index(self):
        """Read the deck list again: a deck was added or removed by the builder."""
        with self.lock:
            try:
                with open(os.path.join(DECKS, 'index.json'), encoding='utf-8') as f: self.index = json.load(f)
            except (OSError, ValueError): pass

    def set_deck(self, deck_id):
        with self.lock:
            try:                                              # read again: a deck may have been added since the start
                with open(os.path.join(DECKS, 'index.json')) as f: self.index = json.load(f)
            except (OSError, ValueError): pass
            if not any(d['id'] == deck_id for d in self.index['decks']): return False, 'No such deck'
            self._load_deck(deck_id)
            self.refresh_preload(force=True); self._persist()
            log('deck ->', deck_id)
            return True, f"Loaded: {self.deck['name']}"

    # ---- sound from a screen ------------------------------------------------------------------------------------------
    def set_output(self, mode, pid=''):
        """Choose where the sound comes out: "server" (this computer's player) or "device" (the screen with this id). A song playing is handed
        over at the same place."""
        with self.lock:
            if mode not in ('server', 'device'): return False, 'No such output'
            if mode == 'server' and not shutil.which('mpv'): return False, 'This computer has no player (mpv) installed.'
            if mode == 'device':
                if not (pid and re.fullmatch(r'[A-Za-z0-9]{6,40}', pid)): return False, 'Which screen should play?'
                took_over = self.output == 'device' and self.player_id != pid
                self.player_id, self.player_seen = pid, time.monotonic()
                if self.output == 'device':
                    if took_over and self.now: self.device.reissue()
                    return True, 'Playing on this device'
            elif self.output == 'server': return True, 'Playing on the server'
            old, pos = self.mpv, self.mpv.elapsed
            old.stop()
            self.output = mode
            if self.now:
                song, new = self.now, self.mpv
                new.play(song['path'], 0, self.gain_for(song.get('rel', '')), song=song, start=pos)
                if self.paused: new.pause(True)
            self.refresh_preload(force=True); self._persist()
            log('sound output ->', mode, '(screen ' + self.player_id + ')' if mode == 'device' else '')
            return True, 'Playing on this device' if mode == 'device' else 'Playing on the server'

    def seen(self, pid):
        """The playing screen asks for the state about every second and a half: that is how we know it is still there."""
        if pid and pid == self.player_id: self.player_seen = time.monotonic()

    def _watch(self):
        while True:
            time.sleep(5)
            with self.lock:
                if self.output == 'device' and self.now and not self.paused and time.monotonic() - self.player_seen > 25:
                    log('no screen is playing the sound: paused')
                    self.paused = True; self.device.pause(True)

    def device_ended(self, gen, failed=False):
        """The playing screen says its song ended (or could not be played). Only the current song counts."""
        with self.lock:
            if self.output != 'device' or gen != self.device.gen or not self.now: return False, 'Not the song now playing'
            if failed: log('the screen could not play it:', self.now.get('artist'), '-', self.now.get('title'))
            self.last_end = time.monotonic()
            if not failed: self.heard(self.now, 1, 0)
            self.now = None
            self.play_next()
            return True, ''

    def audio_path(self, sid):
        """The file of a song that is playing, waiting or queued, by its id; nothing else can be fetched."""
        with self.lock:
            for sg in (self.now, self.preload, *self.queue):
                if sg and sg.get('id') is not None and str(sg['id']) == sid and os.path.isfile(sg['path']): return sg['path']
        return None

    def state(self):
        with self.lock:
            self.maybe_reload()
            pub = lambda s: {k: s[k] for k in ('code', 'deck', 'title', 'artist') if k in s} | ({'random': True} if s.get('random') else {})
            return {'deck': self.deck_id, 'stamp': self.stamp[:8], 'deckName': self.deck['name'], 'queue': [pub(q) for q in self.queue],
                    'now': pub(self.now) if self.now else None, 'paused': self.paused, 'party': self.party,
                    'elapsed': round(self.mpv.elapsed, 1), 'duration': round(self.mpv.duration, 1), 'maxWait': MAX_WAIT,
                    'output': self.output, 'canServer': bool(shutil.which('mpv')), 'leveling': host_api.leveling()} | self._device_state() | self._tip()

    def _tip(self):
        return {} if self.tip_seen else {'tip': {'pin': bool(config.host_pin())}}

    def saw_tip(self):
        with self.lock: self.tip_seen = True; self._persist()
        return True, ''

    def _device_state(self):
        if self.output != 'device': return {}
        here = self.player_id if time.monotonic() - self.player_seen <= 25 else None      # gone quiet: every screen offers to take over
        out, c = {'player': here}, self.device.cur
        if self.now and c:
            out['play'] = {'gen': self.device.gen, 'id': c['id'], 'gainDb': round(c['gain_db'], 2), 'leadMs': c['lead_ms'], 'startAt': round(c['start'], 2),
                           'next': self.device.next and self.device.next['id']}
        return out


JB = None
HOST = None
MAX_BODY = 1 << 20
MAX_OPEN, MAX_PER_CLIENT = 128, 32        # connections at once: in all, and from one address
IDLE_TIMEOUT, AUDIO_TIMEOUT = 20, 600     # seconds of silence before a connection is dropped; a paused song may wait longer
EXTRA_HOSTS = {h.strip().lower() for h in CFG.get('JUKEBOX_HOSTS', '').split(',') if h.strip()}
HOME_NAMES = ('.local', '.lan', '.home', '.home.arpa', '.internal', '.localdomain', '.fritz.box', '.ts.net')


def known_host(header):
    """Is this a name the jukebox is reached by at home? An outside website can point its own name at this computer to get round the
    browser's protection, so a public name is refused unless it is listed in JUKEBOX_HOSTS."""
    try: name = (urllib.parse.urlsplit('//' + header).hostname or '').rstrip('.')
    except ValueError: return False
    if not name: return not header                        # no Host line at all: not a browser
    try: ipaddress.ip_address(name); return True
    except ValueError: pass
    return '.' not in name or name.endswith(HOME_NAMES) or name in EXTRA_HOSTS or name == socket.gethostname().lower()


def own_page(origin, host):
    """A browser says which page sent a request. No Origin means it is not another website (a script, a home automation)."""
    if origin is None: return True
    try: u = urllib.parse.urlsplit(origin)
    except ValueError: return False
    return bool(u.netloc) and (u.netloc.lower() == host.lower() or u.hostname in EXTRA_HOSTS)


class Server(ThreadingHTTPServer):
    """A limit on open connections, so one device cannot tie up the jukebox."""
    daemon_threads = True

    def __init__(self, *a):
        self.open, self.open_lock = {}, threading.Lock()
        super().__init__(*a)

    def process_request(self, request, client_address):
        ip = client_address[0]
        with self.open_lock:
            full = sum(self.open.values()) >= MAX_OPEN or self.open.get(ip, 0) >= MAX_PER_CLIENT
            if not full: self.open[ip] = self.open.get(ip, 0) + 1
        if full: return self.shutdown_request(request)
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try: super().process_request_thread(request, client_address)
        finally:
            ip = client_address[0]
            with self.open_lock:
                self.open[ip] -= 1
                if not self.open[ip]: del self.open[ip]


class Handler(SimpleHTTPRequestHandler):
    timeout = IDLE_TIMEOUT
    def __init__(self, *a, **kw): super().__init__(*a, directory=WEB, **kw)
    def parse_request(self):
        if not super().parse_request(): return False
        host = self.headers.get('Host', '')
        if not known_host(host):
            self.send_error(403, 'Unknown name for this jukebox', 'Use its IP address, or add the name to JUKEBOX_HOSTS in .env.')
            return False
        if self.command == 'POST' and not own_page(self.headers.get('Origin'), host):
            self.send_error(403, 'Request from another website refused')
            return False
        return True
    def log_message(self, fmt, *args):
        if '/api/state' not in str(args[0] if args else ''): log(self.address_string(), fmt % args)
    def end_headers(self):
        if not getattr(self, 'own_cache', False): self.send_header('Cache-Control', 'no-cache')
        super().end_headers()
    def list_directory(self, path): self.send_error(404)
    def translate_path(self, path):
        clean = path.split('?')[0].split('#')[0]
        if clean.startswith('/decks/'): return os.path.join(DECKS, os.path.basename(clean))
        return super().translate_path(path)

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)

    AUDIO_TYPES = {'.m4a': 'audio/mp4', '.mp4': 'audio/mp4', '.mp3': 'audio/mpeg', '.flac': 'audio/flac', '.wav': 'audio/wav', '.aif': 'audio/aiff',
                   '.aiff': 'audio/aiff', '.ogg': 'audio/ogg', '.opus': 'audio/ogg'}

    def send_audio(self, sid, as_flac=False, only_prepare=False):
        """A song's file for a screen that plays the sound, with byte ranges so it can start part way. Only songs that are playing, next or
        queued can be fetched."""
        path = JB.audio_path(sid) if JB else None
        if not path: return self.send_error(404)
        if as_flac: path = convert.flac(path, STREAM) or path       # the screen said its browser cannot play Apple Lossless
        if only_prepare:                                           # the next song, converted ahead of time
            self.send_response(204); return self.end_headers()
        size = os.path.getsize(path); start, end, code = 0, size - 1, 200
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', (self.headers.get('Range') or '').strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1): start, end = int(m.group(1)), (int(m.group(2)) if m.group(2) else size - 1)
            else: start = max(0, size - int(m.group(2)))
            if start >= size or end < start:
                self.send_response(416); self.send_header('Content-Range', f'bytes */{size}'); self.send_header('Content-Length', '0'); return self.end_headers()
            end, code = min(end, size - 1), 206
        self.own_cache = True
        self.send_response(code)
        self.send_header('Content-Type', self.AUDIO_TYPES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream'))
        self.send_header('Accept-Ranges', 'bytes'); self.send_header('Content-Length', str(end - start + 1))
        self.send_header('Cache-Control', 'private, max-age=3600')
        if code == 206: self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        self.connection.settimeout(AUDIO_TIMEOUT)                  # a browser stops reading while it is paused
        try:
            with open(path, 'rb') as f:
                f.seek(start); left = end - start + 1
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, TimeoutError): pass      # the browser stopped asking: it seeked or moved on

    def host_ok(self):
        if HOST.allowed(self.headers.get('X-Host-Token', '')): return True
        self.send_json({'ok': False, 'msg': 'Host sign-in needed.'}, 401)
        return False

    def unlocked(self):
        """Changing decks for good (86, block) is for the host. With no PIN set there is nothing to ask for."""
        return not config.host_pin() or HOST.allowed(self.headers.get('X-Host-Token', ''))

    def do_GET(self):
        p = self.path.split('?')[0]
        if p.startswith('/api/audio/'):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return self.send_audio(p[len('/api/audio/'):], 'flac' in q, 'prepare' in q)
        if p == '/api/state':
            if JB: JB.seen(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('pid', [''])[0])
            return self.send_json(JB.state() if JB else {'setup': True})      # no music or decks yet: the page goes to the setup
        if p == '/api/unlocked': return self.send_json({'ok': self.unlocked()})
        if p == '/api/setup/status': return self.send_json(HOST.setup_status()[1])
        if p == '/api/leveling': return self.send_json({'leveling': host_api.leveling()})      # how far the volume measuring is; nothing private
        if p.startswith('/api/host/'):
            if not self.host_ok(): return
            if p == '/api/host/health': code, obj = HOST.health()
            elif p == '/api/host/sources': code, obj = HOST.sources()
            elif p == '/api/host/status': code, obj = HOST.status()
            elif p == '/api/host/decks': code, obj = HOST.decks()
            elif p == '/api/host/blocked': code, obj = HOST.blocked()
            elif p == '/api/host/config': code, obj = HOST.settings_view()
            elif p == '/api/host/swaps': code, obj = HOST.swaps()
            elif p == '/api/host/find': code, obj = HOST.find()
            elif p == '/api/host/songs': code, obj = HOST.find_songs(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('q', [''])[0])
            elif p == '/api/host/browse': code, obj = HOST.browse(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('path', [''])[0])
            else: return self.send_error(404)
            return self.send_json(obj, code)
        if self.path.startswith('/api/'): return self.send_error(404)
        super().do_GET()

    def do_POST(self):
        bad = lambda: self.send_json({'ok': False, 'msg': 'Bad request'}, 400)
        try: n = int(self.headers.get('Content-Length') or 0)
        except ValueError: return bad()
        if n < 0: return bad()                                    # read(-1) would take in data without end
        if n > MAX_BODY: return self.send_json({'ok': False, 'msg': 'Too large'}, 413)
        try: body = json.loads(self.rfile.read(n) or b'{}')
        except (ValueError, RecursionError): return bad()
        except TimeoutError: self.close_connection = True; return
        if not isinstance(body, dict): return bad()
        p = self.path.split('?')[0]
        if p == '/api/setup/pin': code, obj = HOST.setup_pin(body.get('pin', '')); return self.send_json(obj, code)
        if p.startswith('/api/host/'):
            if p == '/api/host/login': code, obj = HOST.login(body.get('pin', ''))
            elif not self.host_ok(): return
            elif p == '/api/host/settings': code, obj = HOST.set_skip(bool(body['keep_christmas_off'])) if 'keep_christmas_off' in body else HOST.set_genre(body['genre'], bool(body.get('keep_off'))) if 'genre' in body else HOST.set_account(body.get('navidrome_user', ''))
            elif p == '/api/host/server': code, obj = HOST.set_server(body.get('url', ''), body.get('user', ''), body.get('password', ''), save=not body.get('test'), music_path=body.get('music_path', ''))
            elif p == '/api/host/audiomuse': code, obj = HOST.set_audiomuse(body.get('url', ''), body.get('user', ''), body.get('password', ''), save=not body.get('test'))
            elif p == '/api/host/similar': code, obj = HOST.set_similar(bool(body.get('on')))
            elif p == '/api/host/undo-swap':
                ok, msg = JB.undo_swap(body.get('id')) if JB else (False, 'The jukebox is not playing yet.')
                code, obj = (200 if ok else 409), {'ok': ok, 'msg': msg}
            elif p == '/api/host/write-back': code, obj = HOST.set_write_back(bool(body.get('on')))
            elif p == '/api/host/token': code, obj = HOST.set_token(body.get('token', ''))
            elif p == '/api/host/token-test': code, obj = HOST.test_token(body.get('token', ''))
            elif p == '/api/host/paths': code, obj = HOST.set_paths(body.get('music_path', ''), body.get('navidrome_db', ''))
            elif p == '/api/host/pin': code, obj = HOST.set_pin(body.get('current', ''), body.get('new', ''))
            elif p == '/api/host/setup': code, obj = HOST.setup_save(body.get('music_path'), body.get('navidrome_db'), body.get('listenbrainz_token'))
            elif p == '/api/host/output': code, obj = HOST.set_output(body.get('output'))
            elif p == '/api/host/first-deck': code, obj = HOST.first_deck()
            elif p == '/api/host/finish': code, obj = HOST.finish_setup()
            elif p == '/api/host/preview': code, obj = HOST.preview(body.get('recipe'))
            elif p == '/api/host/build': code, obj = HOST.build(body.get('recipe'), bool(body.get('lookup')))
            elif p == '/api/host/rebuild': code, obj = HOST.rebuild(body.get('id'), bool(body.get('lookup')))
            elif p == '/api/host/delete': code, obj = HOST.delete(body.get('id'))
            elif p == '/api/host/unblock': code, obj = HOST.unblock(body.get('kind'), body.get('artist'), body.get('title'))
            else: return self.send_error(404)
            return self.send_json(obj, code)
        if JB is None: return self.send_json({'ok': False, 'msg': 'The jukebox is not set up yet.'}, 503)
        if p in ('/api/86', '/api/block') and not self.unlocked():
            return self.send_json({'ok': False, 'msg': 'Host sign-in needed.'}, 401)
        if p == '/api/select': ok, msg = JB.select(str(body.get('code', '')).upper())
        elif p == '/api/skip': ok, msg = JB.skip()
        elif p == '/api/pause': ok, msg = JB.toggle_pause()
        elif p == '/api/86': ok, msg = JB.eighty_six(str(body.get('code', '')).upper(), str(body.get('deck', '')), str(body.get('title', '')))
        elif p == '/api/block': ok, msg = JB.block(str(body.get('kind', '')))
        elif p == '/api/tip': ok, msg = JB.saw_tip()
        elif p == '/api/deck': ok, msg = JB.set_deck(str(body.get('id', '')))
        elif p == '/api/output': ok, msg = JB.set_output(str(body.get('mode', '')), str(body.get('pid', '')))
        elif p in ('/api/device/ended', '/api/device/error'):
            try: ok, msg = JB.device_ended(int(body.get('gen')), failed=p.endswith('error'))
            except (TypeError, ValueError): ok, msg = False, 'Bad request'
        else: return self.send_error(404)
        self.send_json({'ok': ok, 'msg': msg, 'state': JB.state()})


def main():
    global JB, HOST
    # A set-up jukebox whose drive is not there yet stops, to be started again. With no deck yet there is nothing to protect: show setup.
    if MUSIC and not os.path.isdir(MUSIC) and os.path.exists(os.path.join(DECKS, 'index.json')): sys.exit(f'MUSIC_PATH is not a folder: {MUSIC!r} (the drive may not be mounted yet: this is retried)')
    if MUSIC and os.path.exists(os.path.join(DECKS, 'index.json')): JB = Jukebox()
    else: log('first run: no music folder or no decks yet. Open the builder page (builder.html) to set up.')
    HOST = host_api.Host(lambda: JB.deck_id if JB else '', JB.reload_index if JB else (lambda: None))
    if JB:
        def improver():
            wait = 60                                     # soon after a start, then hourly, and when something changes
            while True:
                HOST.improve_wake.wait(wait); HOST.improve_wake.clear(); wait = 3600
                time.sleep(10)
                try: JB.improve_round(lambda: HOST.job.get('state') == 'running')
                except Exception as e: log('similar-artist matches:', e)
        threading.Thread(target=improver, daemon=True).start()
    convert.clear(STREAM)
    if JB: host_api.start_leveling()            # finish any volume measuring a restart interrupted
    srv = Server(('0.0.0.0', PORT), Handler)
    log(f'jukebox on http://0.0.0.0:{PORT}  music={MUSIC}')
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == '__main__':
    main()
