"""The block list: songs and artists kept off every deck, whichever recipe builds it. Kept in Spin-O-Matic's own database
(see sidedb.py). Standard library only.

Someone who 86s a song is asked whether to keep that song, or the artist, off every deck. A block takes effect the next time a deck is built.
The Library tab of the builder page lists what is blocked and lets it back in.
"""
import sqlite3
import sidedb


def load(path=None):
    try:
        con = sidedb.connect(path)
        try: rows = con.execute('select kind, artist, title from blocked order by rowid').fetchall()
        finally: con.close()
    except (OSError, sqlite3.Error): rows = []
    return {'songs': [[a, t] for k, a, t in rows if k == 'song'], 'artists': [a for k, a, _ in rows if k == 'artist']}


def _same(a, b): return a.strip().lower() == b.strip().lower()


def add(kind, artist, title=None, path=None):
    """kind: 'song' (artist and title) or 'artist'. Returns True if it was not blocked already."""
    d = load(path)
    if kind == 'artist':
        if any(_same(a, artist) for a in d['artists']): return False
        title = ''
    elif kind == 'song' and title:
        if any(_same(a, artist) and _same(t, title) for a, t in d['songs']): return False
    else: raise ValueError('kind must be "song" (with a title) or "artist"')
    con = sidedb.connect(path)
    try:
        with con: con.execute('insert into blocked values (?,?,?)', (kind, artist, title))
    finally: con.close()
    return True


def remove(kind, artist, title=None, path=None):
    con = sidedb.connect(path)
    try:
        with con:
            gone = [r for r, a, t in con.execute('select rowid, artist, title from blocked where kind = ?', (kind,))
                    if _same(a, artist) and (kind == 'artist' or _same(t, title or ''))]
            con.executemany('delete from blocked where rowid = ?', [(r,) for r in gone])
    finally: con.close()
    return bool(gone)
