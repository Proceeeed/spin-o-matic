"""Where the library comes from. The builder asks one small interface for songs, accounts, playlists and listening; a music server
plugs in by providing it. Read only, always: nothing here writes to a server or its database. Standard library only.

    users()                -> [(id, user name, display name)]
    playlists()            -> {name: {'id', 'owner', 'songs': [song id, ...in order]}}
    songs(prefix='')       -> [dict]: id path title artist album_artist album compilation year original_year bit_rate suffix codec
                              genres release_types recording artist_mbid track duration
    annotations(user id)   -> {song id: (play count, rating 0-5, starred)}

NavidromeDB reads Navidrome's database file, on the same computer. Subsonic asks a server over its API (Navidrome and others that
speak Subsonic), so the jukebox can run elsewhere.
"""
import hashlib, json, os, secrets, sqlite3, urllib.error, urllib.parse, urllib.request
import config


class SourceError(Exception):
    """The library could not be read; the message is for a person."""


class NavidromeDB:
    kind = 'navidrome-db'

    def __init__(self, path):
        self.path = path

    def _rows(self, sql, args=()):
        con = sqlite3.connect(f'file:{os.path.abspath(self.path)}?mode=ro', uri=True)
        try: return con.execute(sql, args).fetchall()
        finally: con.close()

    def users(self):
        return self._rows('select id, user_name, name from user order by created_at')

    def playlists(self):
        out = {}
        for pid, name, owner in self._rows('select p.id, p.name, u.user_name from playlist p left join user u on u.id = p.owner_id order by p.name'):
            songs = [r[0] for r in self._rows('select t.media_file_id from playlist_tracks t join media_file m on m.id = t.media_file_id '
                                              'where t.playlist_id = ? and m.missing = 0 order by t.id', (pid,))]
            out[name] = {'id': pid, 'owner': owner, 'songs': songs}
        return out

    def songs(self, prefix=''):
        rows = self._rows("select m.id, m.path, m.title, m.artist, m.album_artist, m.album, m.compilation, m.year, "
                          "m.original_year, m.bit_rate, m.suffix, m.codec, m.tags, m.mbz_recording_id, "
                          "case when m.compilation then a.mbz_artist_id else aa.mbz_artist_id end, m.track_number, m.duration from media_file m "
                          "left join artist a on a.id = m.artist_id left join artist aa on aa.id = m.album_artist_id "
                          "where m.missing = 0 and m.path like ?", (prefix + '%',))
        out = []
        for id_, path, title, artist, aa, album, comp, year, first, rate, suffix, codec, tags, recording, mbid, track, duration in rows:
            tags = json.loads(tags or '{}')
            out.append({'id': id_, 'path': path, 'title': title, 'artist': artist, 'album_artist': aa, 'album': album, 'compilation': bool(comp),
                        'year': year, 'original_year': first, 'bit_rate': rate, 'suffix': suffix, 'codec': codec,
                        'genres': [g['value'] for g in tags.get('genre', [])], 'release_types': [x['value'] for x in tags.get('releasetype', [])],
                        'recording': recording or None, 'artist_mbid': mbid or None, 'track': track or None, 'duration': duration})
        return out

    def annotations(self, user_id):
        if not user_id: return {}
        return {r[0]: r[1:] for r in self._rows("select item_id, play_count, rating, starred from annotation where item_type = 'media_file' and user_id = ?", (user_id,))}


class Subsonic:
    """A server that speaks the Subsonic API, with the OpenSubsonic extras where it has them. It sees what one account sees, so that
    account is the only one listed, and the stars, ratings and plays are its own.

    Paths: Navidrome reports made-up paths unless the "Report Real Path" switch is on for this player (in Navidrome: Settings, Players).
    Playing files from disk needs real ones."""
    kind = 'subsonic'
    PAGE = 500

    def __init__(self, url, user, password, timeout=60, music='', database=None):
        """music: the folder the jukebox reads files from, to match the server's paths to it. database: Navidrome's file, when it is at
        hand too, to fill what the API does not say."""
        self.music, self.database = music, database
        url = url.strip().rstrip('/')
        if not url.lower().startswith(('http://', 'https://')): raise SourceError('The server address starts with http:// or https://')
        self.url, self.user, self.password, self.timeout, self._songs = url, user, password, timeout, None

    def call(self, method, **params):
        salt = secrets.token_hex(8)
        params |= {'u': self.user, 't': hashlib.md5((self.password + salt).encode()).hexdigest(), 's': salt, 'v': '1.16.1', 'c': 'spin-o-matic', 'f': 'json'}
        req = urllib.request.Request(f'{self.url}/rest/{method}', data=urllib.parse.urlencode(params, doseq=True).encode())     # in the body, not the address
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r: out = json.load(r)['subsonic-response']
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            raise SourceError('Could not reach the music server. Check its address and that it is running.')
        except (ValueError, KeyError):
            raise SourceError('That address answered, but not like a music server with the Subsonic API.')
        if out.get('status') != 'ok':
            err = out.get('error', {})
            raise SourceError('The server refused the account or password.' if err.get('code') in (40, 41) else f"The server said: {err.get('message', 'error')}")
        return out

    def ping(self):
        self.call('ping'); return True

    def check(self):
        """Is the library usable from here? Looks at a first handful of songs: there must be some, and their paths must match files
        under the music folder."""
        some = self.call('search3', query='', artistCount=0, albumCount=0, songCount=200).get('searchResult3', {}).get('song', [])
        if not some: raise SourceError('That music server has no songs yet. Let it finish scanning, then try again.')
        self._relative([dict(s) for s in some])

    def users(self):
        return [(self.user, self.user, self.user)]

    def _pages(self, method, outer, inner, size_key, offset_key, **params):
        offset = 0
        while True:
            got = self.call(method, **params, **{size_key: self.PAGE, offset_key: offset}).get(outer, {}).get(inner, [])
            yield from got
            if len(got) < self.PAGE: return
            offset += len(got)

    def _raw_songs(self):
        if self._songs is None:
            self._songs = list(self._pages('search3', 'searchResult3', 'song', 'songCount', 'songOffset', query='', artistCount=0, albumCount=0))
        return self._songs

    def songs(self, prefix=''):
        albums = {a['id']: a for a in self._pages('getAlbumList2', 'albumList2', 'album', 'size', 'offset', type='alphabeticalByName')}
        artists = {a['id']: a.get('musicBrainzId') for ix in self.call('getArtists').get('artists', {}).get('index', []) for a in ix.get('artist', [])}
        out = []
        for s in self._raw_songs():
            al = albums.get(s.get('albumId'), {})
            aa_id = (s.get('albumArtists') or [{}])[0].get('id') or al.get('artistId')
            comp = bool(al.get('isCompilation'))
            genres = [g['name'] for g in s.get('genres', [])] or ([s['genre']] if s.get('genre') else [])
            path = s.get('path') or ''
            out.append({'id': s['id'], 'path': path, 'title': s.get('title', ''), 'artist': s.get('displayArtist') or s.get('artist', ''),
                        'album_artist': s.get('displayAlbumArtist') or al.get('artist', ''), 'album': s.get('album', ''), 'compilation': comp,
                        'year': s.get('year') or 0, 'original_year': (al.get('originalReleaseDate') or {}).get('year') or 0, 'bit_rate': s.get('bitRate'),
                        'suffix': s.get('suffix', ''), 'codec': {'mp3': 'MP3', 'm4a': 'ALAC' if (s.get('bitRate') or 0) > 450 else 'AAC'}.get(s.get('suffix', ''), ''),
                        'genres': genres, 'release_types': [x.lower() for x in al.get('releaseTypes', [])],
                        'recording': s.get('musicBrainzId') or None, 'artist_mbid': artists.get(s.get('artistId') if comp else aa_id) or None,
                        'track': s.get('track') or None, 'duration': s.get('duration') or 0})
        self._relative(out)
        if self.database and os.path.isfile(self.database): self._fill(out, NavidromeDB(self.database))
        return [s for s in out if s['path'].startswith(prefix)] if prefix else out

    def _relative(self, songs):
        """A server's real path starts at its own music folder ("/music/Artist/x.mp3"). Find how much to cut off so the rest is a
        file under the jukebox's music folder, which may be mounted somewhere else."""
        if not self.music: return
        for s in songs[:200]:
            parts = s['path'].split('/')
            for i in range(1, len(parts)):
                if os.path.isfile(os.path.join(self.music, *parts[i:])):
                    root = '/'.join(parts[:i]) + '/'
                    for t in songs:
                        if t['path'].startswith(root): t['path'] = t['path'][len(root):]
                    return
            if os.path.isfile(os.path.join(self.music, s['path'])): return          # already relative to it
        raise SourceError('The server\'s file paths do not match the music folder. In Navidrome, turn on "Report Real Path" for this player '
                          '(Settings, Players, spin-o-matic), and check the music folder.')

    def _fill(self, songs, db):
        """The API gives the original release year per album only, and no codec. Take both from the database where it is at hand."""
        try: more = {s['id']: s for s in db.songs()}
        except sqlite3.Error: return
        for s in songs:
            d = more.get(s['id'])
            if d: s['original_year'], s['codec'] = s['original_year'] or d['original_year'], d['codec'] or s['codec']

    def annotations(self, user_id):
        out = {}
        for s in self._raw_songs():
            if s.get('playCount') or s.get('userRating') or s.get('starred'):
                out[s['id']] = (s.get('playCount', 0), s.get('userRating', 0), bool(s.get('starred')))
        return out

    def playlists(self):
        have = {s['id'] for s in self._raw_songs()}
        out = {}
        for p in sorted(self.call('getPlaylists').get('playlists', {}).get('playlist', []), key=lambda p: p.get('name', '')):
            entries = self.call('getPlaylist', id=p['id']).get('playlist', {}).get('entry', [])
            out[p['name']] = {'id': p['id'], 'owner': p.get('owner'), 'songs': [e['id'] for e in entries if e['id'] in have]}
        return out


def server_settings():
    """(address, account, password) of the configured Subsonic server, or None. Environment variables (SUBSONIC_URL, SUBSONIC_USER,
    SUBSONIC_PASSWORD: a container's compose file) win over what the Settings page saved."""
    got = tuple(os.environ.get(k, '') for k in ('SUBSONIC_URL', 'SUBSONIC_USER', 'SUBSONIC_PASSWORD'))
    if all(got): return got
    saved = config.personal('settings.json', {}).get('server') or {}
    got = tuple(str(saved.get(k, '')) for k in ('url', 'user', 'password'))
    return got if all(got) else None


def available(db):
    """Is there anywhere to read the library from?"""
    return bool(server_settings()) or os.path.isfile(db)


def choose(db):
    """API first: a Subsonic server named in the settings (SUBSONIC_URL, SUBSONIC_USER, SUBSONIC_PASSWORD), else the database file.
    When the server cannot be reached and the database is there, the database is used."""
    if server_settings():
        url, user, password = server_settings()
        try:
            server = Subsonic(url, user, password, music=os.path.expanduser(config.env('MUSIC_PATH')), database=db); server.ping(); return server
        except SourceError:
            if not os.path.isfile(db): raise
    return NavidromeDB(db)
