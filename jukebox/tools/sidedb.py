"""Spin-O-Matic's own database (data/spinomatic.db). Everything the jukebox learns or records goes here, never into the music
server: the songs it played, what it looked up (popularity, years, similar artists) and what was blocked. Standard library only.
"""
import json, os, sqlite3
import config

# Beside the jukebox's state: data/, unless JUKEBOX_STATE_DIR says otherwise (a second, test instance keeps its counts apart).
PATH = os.path.join(config.env('JUKEBOX_STATE_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data'), 'spinomatic.db')
SCHEMA = """
create table if not exists lookups (part text, key text, value text, primary key (part, key));
create table if not exists blocked (kind text, artist text, title text);
create table if not exists plays (ts integer, event text, deck text, code text, song_id text, artist text, title text, random integer);
create index if not exists plays_song on plays (song_id);
create table if not exists similar (mbid text primary key, ts integer, value text);
create table if not exists swaps (id integer primary key, ts integer, deck text, idx integer, old text, tracks text, new text, undone integer);
create table if not exists sounds (key text primary key, ts real, value text);
"""


def connect(path=None):
    path = path or PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path, timeout=30)          # several builds and the service share it: wait for a writer, never fail
    con.executescript(SCHEMA)
    return con


def log_play(rec, path=None):
    con = connect(path)
    try:
        with con:
            con.execute('insert into plays values (?,?,?,?,?,?,?,?)', (rec.get('ts'), rec.get('event'), rec.get('deck'), rec.get('code'), rec.get('id'),
                                                                      rec.get('artist'), rec.get('title'), int(bool(rec.get('random')))))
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
