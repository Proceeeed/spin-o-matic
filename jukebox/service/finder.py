"""Helps first-run setup: finds Navidrome's database and the music folder on this computer, and lists folders for a Browse button.
Only names are read, plus the song list of a database found. Standard library only; nothing is written."""
import os, sqlite3, time, socket, urllib.request

HOME = os.path.expanduser('~')
ROOTS = [HOME, '/music', '/navidrome', '/mnt', '/media', '/srv', '/data', '/opt', '/var/lib']
DEPTH, SECONDS = 4, 8                       # how far down to look, and for how long at most
SKIP = {'node_modules', 'proc', 'sys', 'dev', 'lost+found', '__pycache__'}
COPIES = ('backup', 'snapshot', 'trash')    # copies of a library are not the library


def _folders(path):
    try:
        with os.scandir(path) as it:
            return sorted((e.path for e in it if e.is_dir(follow_symlinks=False) and (not e.name.startswith('.') or e.name == '.navidrome')
                           and e.name not in SKIP), key=str.lower)
    except OSError: return []


def _walk(roots, until):
    """Folders under the roots, the nearest ones first."""
    level, seen = [r for r in roots if os.path.isdir(r)], set()
    for depth in range(DEPTH + 1):
        below = []
        for folder in level:
            if folder in seen: continue
            seen.add(folder)
            if time.monotonic() > until: return
            yield folder
            if depth < DEPTH: below += [f for f in _folders(folder) if not any(w in os.path.basename(f).lower() for w in COPIES)]
        level = below


def _read(db):
    """(number of songs, a spread of their file paths, the music folders Navidrome names), or None if it is not a Navidrome database."""
    try:
        con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
        try:
            songs = con.execute('select count(*) from media_file where missing = 0').fetchone()[0]
            step = max(1, songs // 8)
            paths = [r[0] for r in con.execute('select path from media_file where missing = 0 and rowid % ? = 0 limit 8', (step,))]
            paths = paths or [r[0] for r in con.execute('select path from media_file where missing = 0 limit 8')]
            try: named = [r[0] for r in con.execute('select path from library')]
            except sqlite3.Error: named = []                       # an older Navidrome
        finally: con.close()
    except (sqlite3.Error, OSError): return None
    return songs, paths, named


def _holds(folder, paths):
    """Do most of these songs exist as files under this folder?"""
    there = lambda p: os.path.isfile(p if os.path.isabs(p) else os.path.join(folder, p))
    return bool(paths) and sum(map(there, paths)) * 4 >= len(paths) * 3


def _music_for(paths, named, roots, until):
    for folder in named:
        if os.path.isdir(folder) and _holds(folder, paths): return folder
    for folder in _walk(roots, until):
        if _holds(folder, paths): return folder
    return ''


def _changed(db):
    return max((os.path.getmtime(p) for p in (db, db + '-wal') if os.path.exists(p)), default=0)


def libraries(roots=ROOTS, seconds=SECONDS):
    """[{db, songs, music}] for the Navidrome databases found, the one changed most recently first. "music" is "" if not found."""
    until = time.monotonic() + seconds
    found = {os.path.realpath(os.path.join(f, 'navidrome.db')) for f in _walk(roots, until) if os.path.isfile(os.path.join(f, 'navidrome.db'))}
    out = []
    for db in sorted(found, key=_changed, reverse=True)[:5]:
        got = _read(db)
        if got and got[0]: out.append({'db': db, 'songs': got[0], 'music': _music_for(got[1], got[2], roots, time.monotonic() + seconds)})
    return out


def browse(path=''):
    """One folder's contents for the Browse button: the folders in it, and a Navidrome database if it holds one."""
    path = os.path.abspath(os.path.expanduser(str(path or '').strip() or HOME))
    while not os.path.isdir(path): path = os.path.dirname(path)       # a file, or a path typed half way: start at what exists
    db = os.path.join(path, 'navidrome.db')
    return {'path': path, 'parent': '' if path == os.path.dirname(path) else os.path.dirname(path),
            'folders': [os.path.basename(f) for f in _folders(path)][:500], 'db': db if os.path.isfile(db) else ''}


def lan_address():
    """This computer's address on the home network, or "" if it cannot be told (in a container it would be the container's own)."""
    if os.path.exists('/.dockerenv') or os.path.exists('/run/.containerenv'): return ''
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('10.255.255.255', 1))                # only picks the network card: nothing is sent
            ip = s.getsockname()[0]
    except OSError: return ''
    return '' if ip.startswith('127.') else ip


def server(url='http://localhost:4533'):
    """The address of a music server running on this computer, at Navidrome's usual port, or ""."""
    try:
        with urllib.request.urlopen(url + '/rest/ping.view?f=json&v=1.16.1&c=spin-o-matic', timeout=2) as r:
            return url if b'subsonic-response' in r.read(2000) else ''
    except (OSError, ValueError): return ''
