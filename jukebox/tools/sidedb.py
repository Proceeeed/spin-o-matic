"""Spin-O-Matic's own database (data/spinomatic.db). Everything the jukebox learns or records goes here, never into the music
server: the songs it played, what it looked up (popularity, years, similar artists) and what was blocked. Standard library only.

The first time it is opened it takes in the files that held these before (lookup_cache.json, blocked.json, playlog.jsonl in the
same folder) and leaves them where they are.
"""
import json, os, sqlite3
import config

# Beside the jukebox's state: data/, unless JUKEBOX_STATE_DIR says otherwise (a second, test instance keeps its counts apart).
PATH = os.path.join(config.env('JUKEBOX_STATE_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data'), 'spinomatic.db')
SCHEMA = """
create table if not exists meta (key text primary key, value text);
create table if not exists lookups (part text, key text, value text, primary key (part, key));
create table if not exists blocked (kind text, artist text, title text);
create table if not exists plays (ts integer, event text, deck text, code text, song_id text, artist text, title text, random integer);
create index if not exists plays_song on plays (song_id);
create table if not exists similar (mbid text primary key, ts integer, value text);
create table if not exists swaps (id integer primary key, ts integer, deck text, idx integer, old text, tracks text, new text, undone integer);
"""


def connect(path=None):
    path = path or PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path, timeout=30)          # several builds and the service share it: wait for a writer, never fail
    con.executescript(SCHEMA)
    if not con.execute("select 1 from meta where key = 'imported'").fetchone(): _take_in(con, os.path.dirname(os.path.abspath(path)))
    return con


def _read(path):
    try:
        with open(path, encoding='utf-8') as f: return json.load(f)
    except (OSError, ValueError): return None


def _take_in(con, folder):
    with con:
        con.execute('begin immediate')
        if con.execute("select 1 from meta where key = 'imported'").fetchone(): return          # another process just did it
        for part, entries in (_read(os.path.join(folder, 'lookup_cache.json')) or {}).items():
            if isinstance(entries, dict):
                con.executemany('insert or ignore into lookups values (?,?,?)', ((part, k, json.dumps(v, ensure_ascii=False)) for k, v in entries.items()))
        old = _read(os.path.join(folder, 'blocked.json')) or {}
        con.executemany('insert into blocked values (?,?,?)', [('artist', a, '') for a in old.get('artists', [])] + [('song', a, t) for a, t in old.get('songs', [])])
        try:
            with open(os.path.join(folder, 'playlog.jsonl'), encoding='utf-8') as f:
                for line in f:
                    try: add_play(con, json.loads(line))
                    except (ValueError, AttributeError): pass
        except OSError: pass
        con.execute("insert into meta values ('imported', '1')")


def add_play(con, rec):
    con.execute('insert into plays values (?,?,?,?,?,?,?,?)', (rec.get('ts'), rec.get('event'), rec.get('deck'), rec.get('code'), rec.get('id'),
                                                              rec.get('artist'), rec.get('title'), int(bool(rec.get('random')))))


def log_play(rec, path=None):
    con = connect(path)
    try:
        with con: add_play(con, rec)
    finally: con.close()


def jukebox_plays(path=None):
    """{song id: times heard on this jukebox}, leaving out plays already sent to the music server (it counts those itself)."""
    try:
        con = connect(path)
        try: return dict(con.execute("select song_id, count(*) from plays where event = 'heard' group by song_id").fetchall())
        finally: con.close()
    except (OSError, sqlite3.Error): return {}


def load_lookups(path=None):
    """{part: {key: value}} and the same as stored text, to tell later what changed."""
    con = connect(path)
    try: rows = con.execute('select part, key, value from lookups').fetchall()
    finally: con.close()
    out, seen = {'artists': {}, 'years': {}}, {}
    for part, key, value in rows:
        out.setdefault(part, {})[key] = json.loads(value); seen[part, key] = value
    return out, seen


def save_lookups(cache, seen, path=None):
    """Write what is new or changed since it was loaded. What other processes saved in the meantime stays."""
    new = []
    for part, entries in cache.items():
        for key, value in entries.items():
            text = json.dumps(value, ensure_ascii=False)
            if seen.get((part, key)) != text: new.append((part, key, text))
    if not new: return
    con = connect(path)
    try:
        with con: con.executemany('insert or replace into lookups values (?,?,?)', new)
    finally: con.close()
    seen.update({(p, k): v for p, k, v in new})
