"""Shared helpers for the deck tools: library filters, and cached MusicBrainz / ListenBrainz lookups.
Imported by the deck tools. Network calls go through curl (the python.org build has no CA bundle)."""
import csv, json, os, plistlib, re, sqlite3, subprocess, sys, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config
CACHE = os.path.join(HERE, '..', 'data', 'lookup_cache.json')
UA = 'SpinOMaticDeckBuilder/0.1 (+https://github.com/Proceeeed/spin-o-matic)'

# Alternate versions. Not excluded: the builder only prefers the plain version when the same song has several.
BAD = re.compile(r'\b(live|remix|mix|demo|skit|intro|outro|interlude|instrumental|karaoke|commentary|radio edit|medley|session|unplugged|acapella|a cappella|rehearsal|take \d+|alternate|alt\.)\b|\(live|\[live', re.I)
CHRISTMAS = re.compile(r'christmas|holiday', re.I)    # what counts as a Christmas song (red strips; the Holiday deck)
SKIPGENRE = re.compile(config.skip_genres() or r'(?!)', re.I)   # genres kept off decks that do not ask for them (settings: skip_genres; a recipe can allow them)
# Collections (and live albums): their release date says nothing about when a song first came out.
COLLECTION = re.compile(r'greatest|best of|anthology|collection|singles|essential|\bhits\b|retrospective|^remasters?$', re.I)

# genre family -> (regex on genre, number of cards wanted). 24 letters x 5 records = 120.
FAMILIES = [
    ('indie',      r'indie|alternative|shoegaze|dream pop|lo-?fi|post-?rock|new wave|britpop', 16),
    ('rock',       r'^rock|classic rock|hard rock|blues rock|southern rock|garage|stoner|grunge|psychedelic|progressive', 15),
    ('punk',       r'punk|hardcore|emo|ska|gothic|no-?wave|psychobilly', 12),
    ('metal',      r'metal|industrial|sludge', 9),
    ('hiphop',     r'hip|rap', 14),
    ('soul',       r'soul|r&b|funk|motown|disco|gospel', 10),
    ('electronic', r'electronic|dance|house|techno|ambient|dubstep|trip|idm|synth', 10),
    ('roots',      r'country|folk|bluegrass|americana|singer|roots|western|cajun|creole|blues', 12),
    ('jazz',       r'jazz|swing', 7),
    ('world',      r'reggae|dub|world|latin|afro|salsa|cumbia|rai', 8),
    ('pop',        r'^pop|pop$|top 40|oldies|easy|rock ?& ?roll|rockabilly', 7),
]

_own = config.personal('genres.json', {}).get('families', {})       # the owner's own genre names
FAMILIES = [(name, _own.get(name, pattern), quota) for name, pattern, quota in FAMILIES]

# MusicBrainz genre names that none of the patterns above catches. Exact names, tried only after them.
MORE = {
    'rock': 'art rock|krautrock|noise rock|experimental rock|space rock|math rock|glam|glam rock|mod|mod revival|zeuhl|arena rock|'
            'acid rock|desert rock|anatolian rock|instrumental rock|canterbury scene|heavy psych|neo-psychedelia',
    'indie': 'slowcore|c86|chillwave',
    'punk': 'no wave|ethereal wave',
    'metal': 'grindcore|crossover thrash',
    'electronic': 'downtempo|electro|psybient|big beat|breakbeat|breaks|drum and bass|trance|berlin school|deconstructed club',
    'hiphop': 'boom bap|dirty south',
    'jazz': 'big band|dixieland|hard bop|ragtime',
    'world': 'bossa nova|flamenco|fado|raï|choro|gamelan|qawwali|indian classical|chanson française',
    'pop': 'doo-wop',
}
MORE = {genre: name for name, genres in MORE.items() for genre in genres.split('|')}

GENRE_MODE = config.genre_mode()
NOT_MUSIC = re.compile(config.not_music_genres() or r'(?!)', re.I)

def family(genre):
    """The group a song's genre belongs to. In 'library' mode that is the genre itself (any genre that is music); in 'families' mode, one of the fixed eleven."""
    if GENRE_MODE == 'library':
        g = (genre or '').strip()
        return None if not g or NOT_MUSIC.search(g) else g.lower()
    for name, rx, _ in FAMILIES:
        if re.search(rx, genre or '', re.I): return name
    return MORE.get((genre or '').lower())

def genre_mix(T, ok):
    """{genre: songs} for the library's own genres (each song's first genre): what standard decks are shared out by."""
    import collections
    n = collections.Counter()
    for tid, t in T.items():
        if ok(tid, t):
            f = family(t.get('Genre'))
            if f: n[f] += 1
    return n

def genre_quotas(mix, total, share=0.15, floor=5):
    """Cards per genre out of `total`: the square root of each genre's size (so a small genre still has a place), no genre over `share`
    of the deck, genres under `floor` songs left to the top-up. Always adds up to `total`."""
    import math
    w = {g: math.sqrt(n) for g, n in mix.items() if n >= floor}
    if not w: return {}
    w = dict(sorted(w.items(), key=lambda x: -x[1])[:total])
    cap = max(share, 1 / len(w))
    for _ in range(8):                                             # shares, with the big genres held to the cap and the rest scaled up
        s = sum(w.values()); sh = {g: v / s for g, v in w.items()}
        over = {g for g, v in sh.items() if v > cap}
        if not over: break
        fixed = len(over) * cap; rest = sum(v for g, v in w.items() if g not in over)
        w = {g: (cap * rest / max(1e-9, 1 - fixed) if g in over else v) for g, v in w.items()}
    s = sum(w.values()); raw = {g: v / s * total for g, v in w.items()}
    q = {g: max(1, int(v)) for g, v in raw.items()}
    while sum(q.values()) > total: q[max(q, key=q.get)] -= 1
    left = sorted(raw, key=lambda g: raw[g] - int(raw[g]), reverse=True)
    i = 0
    while sum(q.values()) < total: q[left[i % len(left)]] += 1; i += 1
    return q

def artist_key(t):
    a = t.get('Album Artist') if t.get('Album Artist') and not t.get('Compilation') else t.get('Artist')
    return re.sub(r'^the ', '', FEATURING.sub('', a).strip().lower())      # "X feat. Y" is still X

def artist_names(T, ok):
    """{artist_key: most common spelling} for every playable track with a genre family, plus its track count."""
    import collections
    names = collections.defaultdict(collections.Counter)
    for tid, t in T.items():
        if ok(tid, t) and family(t.get('Genre')):
            names[artist_key(t)][(t.get('Album Artist') if t.get('Album Artist') and not t.get('Compilation') else t['Artist']).strip()] += 1
    return {k: (c.most_common(1)[0][0], sum(c.values())) for k, c in names.items()}

def sample_titles(T, ok):
    """{artist_key: song titles, most played first}."""
    import collections
    out = collections.defaultdict(list)
    for tid, t in sorted(T.items(), key=lambda x: -x[1].get('Play Count', 0)):
        if ok(tid, t) and family(t.get('Genre')): out[artist_key(t)].append(t['Name'])
    return out

def norm(s):
    """Title key for matching: lowercase, drop (parentheticals) and punctuation."""
    s = re.sub(r'\(.*?\)|\[.*?\]', '', s.lower())
    return re.sub(r'[^a-z0-9]', '', s.replace('&', 'and'))

NAVIDROME_DB = config.navidrome_db()
ITUNES_GENRES = os.path.join(HERE, '..', 'data', 'genres_before.csv')       # optional: path,genre rows from before a re-tagging
KINDS = {'MP3': 'MPEG audio file', 'MP2': 'MPEG audio file', 'ALAC': 'Apple Lossless audio file', 'AAC': 'AAC audio file'}

# ---------- tidying names as they are read (the files are never changed) ----------
FEATURING = re.compile(r'\s+[\(\[]?(feat\.?|featuring)\s+.*$', re.I)

def spaced(s):
    """Some_Song_Name -> Some Song Name; names that already have spaces are left alone."""
    return s.replace('_', ' ').strip() if s and ' ' not in s.strip() and re.search(r'[^\W_]_[^\W_]', s) else s

def tidy_title(title, track=None):
    """Drop a track number left in front of a title. "99 Red Balloons", "7 Seconds" and "10 - 8 = Not a Dime" keep theirs: the
    number must start with a zero and be set off ("03 - Title"), or be the song's own track number."""
    t = spaced(title or '')
    m = re.match(r'(\d{1,3})(\s+[-\u2013]\s+|\.\s+|\s+)(\S.*)$', t)
    if not m: return t
    number, mark, rest = m.group(1), m.group(2).strip(), m.group(3)
    listed = number.startswith('0') and bool(mark)
    own = bool(track) and int(number) == track and bool(mark or number.startswith('0'))
    return rest if listed or own else t

def tidy(T):
    """Tidy every title and artist name, and give an artist written in capitals the spelling used elsewhere in the library."""
    for t in T.values():
        t['Name'] = tidy_title(t.get('Name'), t.get('Track'))
        for k in ('Artist', 'Album Artist', 'Album'):
            if t.get(k): t[k] = spaced(t[k])
    seen = {}
    for t in T.values():
        for k in ('Artist', 'Album Artist'):
            a = t.get(k)
            if a and not a.isupper():
                best = seen.setdefault(a.casefold(), {}); best[a] = best.get(a, 0) + 1
    for t in T.values():
        for k in ('Artist', 'Album Artist'):
            a = t.get(k)
            if a and a.isupper() and a.casefold() in seen: t[k] = max(seen[a.casefold()], key=seen[a.casefold()].get)

NOTES = []            # plain-words notes from reading the library (shown by check_library.py)

def _connect(db):
    return sqlite3.connect(f'file:{os.path.abspath(db)}?mode=ro', uri=True)

def navidrome_users(db):
    """[(id, user name, display name)] for the Navidrome accounts."""
    con = _connect(db)
    try: return con.execute('select id, user_name, name from user order by created_at').fetchall()
    finally: con.close()

def navidrome_account(db):
    """(user id, user name) whose stars, ratings and play counts are read, or (None, '') with a note in NOTES.
    The account is settings.json 'navidrome_user' (matched on user name or display name, ignoring case); with no setting, the
    only account if there is just one."""
    users, want = navidrome_users(db), config.navidrome_user().strip().lower()
    if want:
        for uid, uname, name in users:
            if want in (uname.lower(), (name or '').lower()): return uid, uname
        NOTES.append(f'No Navidrome account called "{config.navidrome_user()}" (accounts: {", ".join(u[1] for u in users)}). Stars and ratings are not used.')
    elif len(users) == 1: return users[0][0], users[0][1]
    elif len(users) > 1:
        NOTES.append(f'Navidrome has {len(users)} accounts ({", ".join(u[1] for u in users)}). Set "navidrome_user" in personal/settings.json to say '
                     'whose stars, ratings and play counts to use. Until then they are not used.')
    return None, ''

def navidrome_playlists(db):
    """{playlist name: {'id', 'owner', 'songs': [song id, ...in playlist order]}} for songs Navidrome still has."""
    con = _connect(db)
    try:
        out = {}
        for pid, name, owner in con.execute('select p.id, p.name, u.user_name from playlist p left join user u on u.id = p.owner_id order by p.name'):
            songs = [r[0] for r in con.execute('select t.media_file_id from playlist_tracks t join media_file m on m.id = t.media_file_id '
                                               'where t.playlist_id = ? and m.missing = 0 order by t.id', (pid,))]
            out[name] = {'id': pid, 'owner': owner, 'songs': songs}
        return out
    finally: con.close()

def navidrome_tracks(db):
    """The library as Navidrome sees it, shaped like the iTunes track list the builder works on. Read in place, read-only.

    Genre is the song's FIRST genre (MusicBrainz lists the main one first), so a passing secondary tag does not put a song in a
    deck. `Holiday` is set if any genre says so, now or before the tagging: MusicBrainz rarely tags Christmas."""
    was_holiday = set()
    if os.path.exists(ITUNES_GENRES):
        with open(ITUNES_GENRES, encoding='utf-8', newline='') as f:
            was_holiday = {row[0] for row in csv.reader(f) if any(CHRISTMAS.search(x) for x in row[1:])}
    con = sqlite3.connect(f'file:{os.path.abspath(db)}?mode=ro', uri=True)
    try:
        rows = con.execute("select m.id, m.path, m.title, m.artist, m.album_artist, m.album, m.compilation, m.year, "
                           "m.original_year, m.bit_rate, m.suffix, m.codec, m.tags, m.mbz_recording_id, "
                           "case when m.compilation then a.mbz_artist_id else aa.mbz_artist_id end, m.track_number from media_file m "
                           "left join artist a on a.id = m.artist_id left join artist aa on aa.id = m.album_artist_id "
                           "where m.missing = 0 and m.path like ?", (config.library_prefix() + '%',)).fetchall()
    finally:
        con.close()
    T, paths = {}, {}
    for id_, path, title, artist, aa, album, comp, year, first, rate, suffix, codec, tags, recording, artist_mbid, track in rows:
        paths[id_] = path
        tags = json.loads(tags or '{}')
        genres = [g['value'] for g in tags.get('genre', [])]
        collection = comp or COLLECTION.search(album or '') or any(x['value'] in ('compilation', 'live') for x in tags.get('releasetype', []))
        years = [y for y in (first, year) if y]
        T[id_] = {'Name': title, 'Artist': artist, 'Album Artist': aa, 'Album': album, 'Compilation': bool(comp),
                  'Genre': genres[0] if genres else '', 'Genres': genres, 'Year': min(years) if years else None, 'Bit Rate': rate,
                  'Collection': bool(collection), 'Original': first or None, 'Released': year or None,     # the two tagged dates
                  'First': min(years) if first and not collection else None,     # the tagged first release, when it can be trusted
                  'Kind': KINDS.get(codec, f'{suffix.upper()} audio file'),
                  'Recording': recording or None, 'ArtistMbid': artist_mbid or None, 'Track': track or None,
                  'Holiday': path in was_holiday or any(CHRISTMAS.search(g) for g in genres)}
    uid, _ = navidrome_account(db)
    con = _connect(db)
    try:
        ann = {r[0]: r[1:] for r in con.execute("select item_id, play_count, rating, starred from annotation where item_type = 'media_file' and user_id = ?", (uid,))} if uid else {}
    finally: con.close()
    imported = config.personal('imported_ratings.json', {})        # {path: stars}: ratings brought in from elsewhere, for songs the account has not rated
    imported_plays = config.personal('imported_plays.json', {})   # {path: plays}: earlier listening (iTunes), added to the account's own
    for id_, t in T.items():
        plays, rating, starred = ann.get(id_, (0, 0, 0))
        t['PlaysImported'] = imported_plays.get(paths.get(id_), 0)
        t['Plays'], t['Rating'], t['Starred'] = (plays or 0) + t['PlaysImported'], rating or 0, bool(starred)       # this account's own signals; rating is 0 to 5
        t['RatingFrom'] = 'navidrome' if rating else ''
        if not rating and paths.get(id_) in imported: t['Rating'], t['RatingFrom'] = imported[paths[id_]], 'imported'
    tidy(T)
    return T

def load_library(path):
    """Returns (tracks, must, excluded, ok) from Navidrome's database (a .db path) or an iTunes XML export."""
    if path.endswith('.db'):
        lib = {'Tracks': navidrome_tracks(path), 'Playlists': []}
    else:
        with open(path, 'rb') as f: lib = plistlib.load(f)
    T = lib['Tracks']
    byname = {p['Name']: p for p in lib['Playlists']}
    ids = lambda n: {str(i['Track ID']) for i in byname[n].get('Playlist Items', [])} if n in byname else set()
    must, excl = set(), set()                                      # no playlist boosts or excludes songs
    def ok(tid, t, allow=None):
        """allow: optional compiled regex; a genre it matches is NOT skipped (e.g. Christmas for the holiday deck)."""
        if tid in excl: return False
        if t.get('Podcast') or t.get('Movie') or t.get('TV Show'): return False   # unchecked (Disabled) is ignored: it only meant 'keep off the iPod'
        k = t.get('Kind') or ''
        if 'video' in k or 'Audible' in k or 'stream' in k: return False
        if not t.get('Name') or not t.get('Artist'): return False
        g = t.get('Genre') or ''
        if t.get('Holiday') and not CHRISTMAS.search(g): g += '; holiday'
        return not (SKIPGENRE.search(g) and not (allow and allow.search(g)))
    return T, must, excl, ok

# ---------- cached lookups ----------
_cache = None
def cache():
    global _cache
    if _cache is None:
        _cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {'artists': {}, 'years': {}}
    return _cache
def save_cache():
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    mine = cache()
    try:                                     # another build may have saved lookups since this one read the file: keep both
        with open(CACHE, encoding='utf-8') as f: disk = json.load(f)
        for part, entries in disk.items():
            if isinstance(entries, dict) and isinstance(mine.get(part), dict):
                for k, v in entries.items(): mine[part].setdefault(k, v)
            else: mine.setdefault(part, entries)
    except (OSError, ValueError): pass
    tmp = f'{CACHE}.{os.getpid()}.tmp'       # one name per process, so two builds never move each other's file
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(mine, f, ensure_ascii=False)
    os.replace(tmp, CACHE)

def token():
    return config.env('LISTENBRAINZ_TOKEN')

_last = 0.0
def get_json(url, auth=False, gap=1.1, retries=5, post=None):
    """GET with a polite gap between calls and retries on 429/503. Returns parsed JSON or None."""
    global _last
    for attempt in range(retries):
        time.sleep(max(0, _last + gap - time.time())); _last = time.time()
        cmd = ['curl', '-s', '-m', '40', '-w', '\n%{http_code}', '-A', UA, url]
        if auth: cmd[1:1] = ['-H', 'Authorization: Token ' + token()]
        if post is not None: cmd[1:1] = ['-H', 'Content-Type: application/json', '--data-binary', json.dumps(post)]
        out = subprocess.run(cmd, capture_output=True, text=True).stdout
        body, _, code = out.rpartition('\n')
        if code in ('429', '503', '000', '502', '504'): time.sleep(4 * (attempt + 1)); continue
        try: return json.loads(body) if code == '200' else None
        except ValueError: return None
    return None

# ---------- popularity by MusicBrainz id (ListenBrainz: plays by everyone who uses it, never the owner's) ----------
LB = 'https://api.listenbrainz.org/1/popularity/'

def lookup_popularity(tracks, max_artists=None):
    """Fetch what is not cached yet for these library songs: a count for each recording id, and each artist id's top songs.
    Only successful answers are cached, so a failed call is tried again next time.
    max_artists: look up only the artists with the most songs in the library (a quick first look; the rest wait for a full run)."""
    by_rec, by_artist = cache().setdefault('by_recording', {}), cache().setdefault('by_artist', {})
    ids = sorted({t['Recording'] for t in tracks if t.get('Recording')} - set(by_rec))
    artists = sorted({t['ArtistMbid'] for t in tracks if t.get('ArtistMbid')} - set(by_artist))
    if max_artists:
        size = {}
        for t in tracks:
            if t.get('ArtistMbid'): size[t['ArtistMbid']] = size.get(t['ArtistMbid'], 0) + 1
        artists = sorted(artists, key=lambda a: -size[a])[:max_artists]
    print(f'  popularity: looking up {len(ids)} recordings and {len(artists)} artists...', flush=True)
    for n in range(0, len(ids), 1000):
        rows = get_json(LB + 'recording', auth=True, gap=0.4, post={'recording_mbids': ids[n:n + 1000]})
        for x in rows or []: by_rec[x['recording_mbid']] = x.get('total_listen_count') or 0
    for i, mbid in enumerate(artists):
        top = get_json(LB + 'top-recordings-for-artist/' + mbid, auth=True, gap=0.4)
        if top is not None:
            by_artist[mbid] = [[norm(r['recording_name']), r.get('total_listen_count') or 0] for r in top]
        if i % 100 == 99: save_cache(); print(f'    {i + 1} artists', flush=True)
    save_cache()

_titles = {}
def title_counts(mbid):
    """{normalised title: the highest count among that artist's recordings of it}."""
    if mbid not in _titles:
        best = {}
        for title, count in cache().get('by_artist', {}).get(mbid, []):
            best[title] = max(count, best.get(title, 0))
        _titles[mbid] = best
    return _titles[mbid]

def popularity(t):
    """The higher of two numbers: plays of this exact recording, and plays of this title by this artist. One song has many
    recording ids (album, remaster, compilation copy), and the plays may sit under another one than the library's."""
    return max(cache().get('by_recording', {}).get(t.get('Recording'), 0),
               title_counts(t['ArtistMbid']).get(norm(t['Name']), 0) if t.get('ArtistMbid') else 0)

def artist_popularity(name, titles):
    """{'mbid', 'name', 'recs': [[normalised title, listens, listeners], ...]} or None if not found. Cached.
    The artist id comes from ListenBrainz's metadata lookup (artist name + one of their song titles), which is
    much faster and more reliable than the busy MusicBrainz search. `titles` = a few of that artist's songs."""
    c = cache()['artists']
    if name in c: return c[name]
    res = None
    for title in titles[:3]:
        d = get_json('https://api.listenbrainz.org/1/metadata/lookup/?' +
                     urllib.parse.urlencode({'artist_name': name, 'recording_name': title}), auth=True, gap=0.4)
        mbids = (d or {}).get('artist_mbids') or []
        if mbids:
            top = get_json(f'https://api.listenbrainz.org/1/popularity/top-recordings-for-artist/{mbids[0]}', auth=True, gap=0.4) or []
            res = {'mbid': mbids[0], 'name': (d or {}).get('artist_credit_name') or name,
                   'recs': [[norm(r['recording_name']), r.get('total_listen_count', 0), r.get('total_user_count', 0)] for r in top]}
            break
    c[name] = res
    return res

def first_year(artist, album):
    """Year the album was first released, from MusicBrainz release-group search, or None. Cached.
    (Recording search is unreliable for this: it often returns compilations and reissues.)"""
    key = f'rg|{artist}|{album}'
    c = cache()['years']
    if key in c: return c[key]
    d = get_json('https://musicbrainz.org/ws/2/release-group/?fmt=json&limit=5&query=' +
                 urllib.parse.quote(f'releasegroup:"{album}" AND artist:"{artist}"'), retries=4)
    years = [int(r['first-release-date'][:4]) for r in (d or {}).get('release-groups', [])
             if r.get('score', 0) >= 90 and norm(r.get('title', '')) == norm(album) and r.get('first-release-date')]
    yr = min(years) if years else None
    if d is not None: c[key] = yr          # do not cache a failed request as "no year"
    return yr

def recording_year(artist, title, mbid=None):
    """Year a song was first released: the MusicBrainz first-release-date of its recording (the earliest of all
    releases, so compilations and reissues don't count). Needs the artist in the popularity cache. Cached."""
    key = f'rec|{artist}|{title}'
    c = cache()['years']
    if key in c: return c[key]
    mbid = mbid or (cache()['artists'].get(artist) or {}).get('mbid')
    if not mbid: return None
    top = get_json(LB + 'top-recordings-for-artist/' + mbid, auth=True, gap=0.4) or []
    hits = sorted((r for r in top if norm(r['recording_name']) == norm(title) and r.get('recording_mbid')),
                  key=lambda r: -r.get('total_listen_count', 0))
    yr, ok_call = None, bool(top)
    for r in hits[:2]:
        d = get_json(f"https://musicbrainz.org/ws/2/recording/{r['recording_mbid']}?fmt=json", retries=4)
        if d and d.get('first-release-date'):
            yr = int(d['first-release-date'][:4]); break
    if ok_call: c[key] = yr
    return yr
