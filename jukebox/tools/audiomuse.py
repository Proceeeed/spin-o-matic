"""Decks by how music sounds, asked of AudioMuse-AI: a server of the host's own that has listened to the same library and knows its songs
by the music server's ids. Off unless its address is given (Settings page, or AUDIOMUSE_URL, AUDIOMUSE_USER, AUDIOMUSE_PASSWORD). It is only
ever asked questions: nothing here writes to it, starts a scan or makes a playlist. Standard library only.

    mood(words)      -> song ids, the closest match first
    like(song ids)   -> song ids, those nearest to all of the songs first
"""
import collections, hashlib, http.cookiejar, json, os, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
import config, sidedb

KEYS = ('AUDIOMUSE_URL', 'AUDIOMUSE_USER', 'AUDIOMUSE_PASSWORD')
EVERYTHING = 100000         # as many as it has: the recipe's filters come after, so a narrow deck needs the far end of the list too
PER_SEED = 3000             # neighbours asked for each song a deck should sound like
SEEDS = 12                  # songs of a playlist that speak for it
KEEP = 40                   # answers kept, the newest


class AudioMuseError(Exception):
    """AudioMuse could not answer; the message is for a person."""


def settings():
    """(address, user, password), or None when it is not set up. The user and password may be empty: its sign-in can be turned off."""
    if os.environ.get(KEYS[0]): return tuple(os.environ.get(k, '') for k in KEYS)
    s = config.personal('settings.json', {}).get('audiomuse') or {}
    return (str(s['url']), str(s.get('user', '')), str(s.get('password', ''))) if s.get('url') else None


class AudioMuse:
    def __init__(self, url, user='', password='', timeout=90):
        url = url.strip().rstrip('/')
        if not url.lower().startswith(('http://', 'https://')): raise AudioMuseError('The AudioMuse address starts with http:// or https://')
        self.url, self.user, self.password, self.timeout, self.signed_in = url, user, password, timeout, False
        self.web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def sign_in(self):
        if self.user and not self.signed_in:
            self.signed_in = True
            self.call('/auth', {'user': self.user, 'password': self.password})

    def call(self, path, body=None, **params):
        if path != '/auth': self.sign_in()
        address = self.url + path + ('?' + urllib.parse.urlencode(params) if params else '')
        req = urllib.request.Request(address, data=None if body is None else json.dumps(body).encode(), headers={
            'Content-Type': 'application/json', 'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest', 'User-Agent': 'spin-o-matic'})
        try:
            with self.web.open(req, timeout=self.timeout) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            if path == '/auth' and e.code == 404: return {}                    # its sign-in is turned off: none is needed
            if e.code in (401, 403): raise AudioMuseError('AudioMuse refused the user or password.')
            if e.code == 503: raise AudioMuseError('AudioMuse has not analysed the library yet. Let its scan finish, then try again.')
            raise AudioMuseError(f'AudioMuse could not answer (error {e.code}).')
        except (OSError, urllib.error.URLError): raise AudioMuseError('Could not reach AudioMuse. Check its address and that it is running.')
        except ValueError:                                                         # a web page instead of an answer: its sign-in page, or another program
            raise AudioMuseError('AudioMuse asks for a user and password.' if not self.user else 'That address answered, but not like AudioMuse.')

    def ids(self, answer):
        rows = answer.get('results') if isinstance(answer, dict) else answer
        if not isinstance(rows, list): raise AudioMuseError('That address answered, but not like AudioMuse.')
        return list(dict.fromkeys(r['item_id'] for r in rows if isinstance(r, dict) and r.get('item_id')))

    def check(self):
        """Is it there, signed in, and has it listened to anything?"""
        if not self.ids(self.call('/api/clap/search', {'query': 'music', 'limit': 5})):
            raise AudioMuseError('AudioMuse has not analysed any songs yet. Let its scan finish, then try again.')

    def mood(self, words):
        return self.ids(self.call('/api/clap/search', {'query': words, 'limit': EVERYTHING}))

    def like(self, songs):
        """Each song's list of neighbours counts, its nearest the most, and they are added up."""
        def ask(song):
            try: return self.ids(self.call('/api/similar_tracks', item_id=song, n=PER_SEED, eliminate_duplicates='false', mood_similarity='false', radius_similarity='false'))
            except AudioMuseError as e: return e                                    # one song it has not heard does not spoil the rest
        self.sign_in()
        near, failed = collections.Counter(), None
        with ThreadPoolExecutor(2) as two: answers = list(two.map(ask, songs))       # two at a time: it shares the computer with the music
        for found in answers:
            if isinstance(found, AudioMuseError): failed = found; continue
            for place, i in enumerate(found): near[i] += 1 / (60 + place)
        if failed and not near: raise failed
        return [i for i, _ in near.most_common()]

    def find(self, words):
        """[{id, title, artist, album}]: songs to choose one from, titles that begin with the words first."""
        rows = self.call('/api/search_tracks', search_query=words, start=0, end=100)
        self.ids(rows)
        low = words.strip().lower()
        rank = lambda r: 0 if (r.get('title') or '').lower() == low else 1 if (r.get('title') or '').lower().startswith(low) else 2
        rows = rows if isinstance(rows, list) else rows['results']
        return [{'id': r['item_id'], 'title': r.get('title') or '', 'artist': r.get('author') or '', 'album': r.get('album') or ''}
                for r in sorted(rows, key=rank) if r.get('item_id')]


def speak_for(songs):
    """A playlist's songs that stand for it: a fixed draw, so a rebuild asks about the same ones."""
    return sorted(songs, key=lambda i: hashlib.sha1(i.encode()).hexdigest())[:SEEDS]


# ---------- answers kept in Spin-O-Matic's own database, for 86 and for when AudioMuse is not running ----------
def key(source, songs=()):
    return json.dumps([source['type'], source.get('text') or sorted(songs)], ensure_ascii=False)


def saved(k, path=None):
    con = sidedb.connect(path)
    try: row = con.execute('select value from sounds where key = ?', (k,)).fetchone()
    finally: con.close()
    return json.loads(row[0]) if row else None


def save(k, ids, path=None):
    con = sidedb.connect(path)
    try:
        with con:
            con.execute('insert or replace into sounds values (?, ?, ?)', (k, time.time(), json.dumps(ids)))
            con.execute('delete from sounds where key not in (select key from sounds order by ts desc limit ?)', (KEEP,))
    finally: con.close()


def ranked(source, songs=(), keep=True, prefer_saved=False, path=None, say=print):
    """The library's songs for a "mood" or "like" source, best match first. A saved answer stands in when AudioMuse cannot be asked."""
    k = key(source, songs)
    old = saved(k, path) if prefer_saved else None
    if old: return old
    try:
        if not settings(): raise AudioMuseError('AudioMuse is not set up. Give its address on the Settings tab.')
        server = AudioMuse(*settings())
        got = server.mood(source['text']) if source['type'] == 'mood' else server.like(songs)
        if not got: raise AudioMuseError('AudioMuse found no songs for that.')
    except AudioMuseError as e:
        old = saved(k, path)
        if not old: raise
        say(f'note: {e} Its last answer for this deck was used.')
        return old
    if keep: save(k, got, path)
    return got
