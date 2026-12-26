"""Where the jukebox finds things, and what belongs to its owner.

Shared defaults live in the code and in recipes/. Anything particular to one owner lives in personal/ (all of it optional):

  personal/settings.json    {"library_prefix": "Music/"}   only songs under this folder of the library count (default: all)
                            {"navidrome_user": "name"}     whose stars, ratings and play counts to read (default: the only account)
                            {"skip_genres": "christmas|holiday"}  genres kept off decks that do not ask for them; "" keeps none off
                            {"not_music_genres": "spoken|sound effect|..."}  genres that are not music, kept off the same way
                            {"hidden_genres": ["Talk"]}    more genres the host keeps off (the Library tab)
                            {"allowed_genres": ["Comedy"]}  genres of those two kinds the host let back on (the Library tab)
                            {"audiomuse": {"url", "user", "password"}}  an AudioMuse-AI server, for decks by sound (the Settings page)
                            {"host_pin": "1234"}           the PIN for the deck builder (host) page; with none set the builder stays off
  personal/year_fixes.json  [[artist, title, year], ...]   first-release years the lookups get wrong
  personal/recipes/*.json   your own decks; one with the same file name as a shared recipe replaces it

Paths and keys come from the environment or the repo's .env (JUKEBOX_ENV_FILE names another file). JUKEBOX_PERSONAL_DIR points somewhere else for personal/
(a folder that does not exist gives the plain shared defaults).
"""
import glob, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
JUKE = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(JUKE, '..'))


def env_file():
    """Where the keys and paths live: the repo's .env, or the file JUKEBOX_ENV_FILE names (a container keeps it in its saved settings folder)."""
    return os.environ.get('JUKEBOX_ENV_FILE') or os.path.join(REPO, '.env')


def env(key, default=''):
    if os.environ.get(key): return os.environ[key]
    try:
        with open(env_file(), encoding='utf-8') as f:
            for line in f:
                if line.startswith(key + '='): return line.split('=', 1)[1].strip().strip('"\'') or default
    except FileNotFoundError:
        pass
    return default


def personal_dir(juke=JUKE):
    return os.environ.get('JUKEBOX_PERSONAL_DIR') or os.path.join(juke, 'personal')


def personal(name, default):
    try:
        with open(os.path.join(personal_dir(), name), encoding='utf-8') as f: return json.load(f)
    except FileNotFoundError:
        return default


def navidrome_user():
    return personal('settings.json', {}).get('navidrome_user', '')


def host_pin():
    pin = personal('settings.json', {}).get('host_pin', '')
    return str(pin).strip() if isinstance(pin, (str, int)) and not isinstance(pin, bool) else ''


def not_music_genres():
    """A regex for genres that are not music (spoken word, sound effects, ring tones ...): kept off every deck that does not ask for them."""
    v = personal('settings.json', {}).get('not_music_genres', 'spoken|sound effect|ring ?tone|audiobook|podcast|comedy|speech|^radio|interview')
    return v if isinstance(v, str) else ''


def allowed_genres():
    """Genres that look like not music, but that the host let back on the decks (lower case)."""
    v = personal('settings.json', {}).get('allowed_genres', [])
    return {x.lower() for x in v if isinstance(x, str)} if isinstance(v, list) else set()


def hidden_genres():
    """Genres the host chose to keep off the decks as well (lower case)."""
    v = personal('settings.json', {}).get('hidden_genres', [])
    return {x.lower() for x in v if isinstance(x, str)} if isinstance(v, list) else set()


def skip_genres():
    """A regex for genres kept off every deck that does not ask for them. The default keeps Christmas and holiday songs off the
    regular decks (the Holiday deck asks for them); "" keeps nothing off."""
    v = personal('settings.json', {}).get('skip_genres', 'christmas|holiday')
    return v if isinstance(v, str) else 'christmas|holiday'


def library_prefix():
    return personal('settings.json', {}).get('library_prefix', '')


def navidrome_db():
    path = os.path.expanduser(env('NAVIDROME_DB') or os.path.join('navidrome', 'data', 'navidrome.db'))
    return path if os.path.isabs(path) else os.path.join(REPO, path)


def example_recipes(juke=JUKE):
    """{id: recipe file}: examples to start a deck from. They are never built by themselves."""
    return {os.path.basename(f)[:-5]: f for f in sorted(glob.glob(os.path.join(juke, 'recipes', 'examples', '*.json')))}


def recipes(juke=JUKE):
    """{deck id: recipe file}: the shared recipes, with the owner's added or laid over them."""
    out = {}
    for folder in (os.path.join(juke, 'recipes'), os.path.join(personal_dir(juke), 'recipes')):
        for f in sorted(glob.glob(os.path.join(folder, '*.json'))):
            out[os.path.basename(f)[:-5]] = f
    return out
