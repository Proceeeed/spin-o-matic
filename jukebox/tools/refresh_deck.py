#!/usr/bin/env python3 -I
"""Rebuild decks and make them playable, in one safe step.

  python3 -I tools/refresh_deck.py <deck-id> [<deck-id> ...] | --all   [--library=PATH] [--lookup] [--allow-missing]

For each deck: build it from its recipe into a staging folder, map every song to a Navidrome file (tools/map_tracks.py),
check that nothing is unmapped, and only then install the pair (track map first, deck second) with atomic renames. The playback service
notices the new files by itself and starts using them; the song playing and the queue carry on. Finally it measures the
loudness of any song it has not measured yet.

Nothing in the live folders changes until the staged deck and its map are complete, so a failed build leaves the old deck working.

  --library=PATH   where the songs come from (default: Navidrome's database)
  --quick          a first look: look up only the 300 artists with the most songs (minutes, not an hour); see build_decks.py --quick
  --lookup         fetch popularity for artists not cached yet (needs LISTENBRAINZ_TOKEN)
  --allow-missing  install even when some songs cannot be mapped (those codes will say "No such selection")
  --db=PATH        Navidrome's navidrome.db (default: the one next to this repository)
  --target=DIR     the jukebox folder to install into (default: this one); used for testing a copy
Standard library only.
"""
import json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config, sources
args = [a for a in sys.argv[1:] if not a.startswith('--')]
opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in sys.argv[1:] if a.startswith('--'))
JUKE = os.path.abspath(opts.get('target') or os.path.join(HERE, '..'))
TOOLS = os.path.join(JUKE, 'tools')
DECKS, TRACKS = os.path.join(JUKE, 'data', 'decks'), os.path.join(JUKE, 'data', 'tracks')


def library():
    return opts.get('library') or opts.get('db') or config.navidrome_db()


def run(*cmd):
    print('  $', ' '.join(os.path.basename(c) if os.sep in c and not c.startswith('--') else c for c in cmd), flush=True)
    r = subprocess.run(cmd, cwd=JUKE)
    if r.returncode: sys.exit(f"failed ({r.returncode}): {next((os.path.basename(c) for c in cmd if c.endswith('.py')), cmd[0])}. The lines above say why.")


def install(src, dest):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(src, dest + '.tmp')
    os.replace(dest + '.tmp', dest)            # one atomic step


def list_decks(ids):
    """Put the installed decks on the list the iPad and the service read, so a new recipe shows up."""
    path = os.path.join(DECKS, 'index.json')
    try:
        with open(path, encoding='utf-8') as f: index = json.load(f)
    except FileNotFoundError:
        index = {'default': ids[0], 'decks': []}
    entries = {d['id']: d for d in index['decks']}
    for i in ids:
        with open(config.recipes(JUKE)[i], encoding='utf-8') as f: r = json.load(f)
        entries[i] = {'id': i, 'name': r['name'], 'blurb': r.get('blurb', ''), 'order': r.get('order', 99)}
    index['decks'] = sorted(entries.values(), key=lambda d: d['order'])
    with open(path + '.tmp', 'w', encoding='utf-8') as f: json.dump(index, f, indent=1)
    os.replace(path + '.tmp', path)


def main():
    ids = sorted(config.recipes(JUKE)) if opts.get('all') else args
    if not ids: sys.exit(__doc__)
    lib = library()
    if not sources.available(lib): sys.exit(f'library not found: {lib}, and no music server set up')
    stage = tempfile.mkdtemp(prefix='stage-', dir=os.path.join(JUKE, 'data') if os.path.isdir(os.path.join(JUKE, 'data')) else None)
    sd, st = os.path.join(stage, 'decks'), os.path.join(stage, 'tracks')
    try:
        for i in ids:
            print(f'== {i}', flush=True)
            if i not in config.recipes(JUKE): sys.exit(f'no recipe: {i}')
            run(sys.executable, '-I', os.path.join(TOOLS, 'build_decks.py'), lib, f'--only={i}', f'--out={sd}', *(['--quick'] if opts.get('quick') else ['--lookup'] if opts.get('lookup') else []))
            run(sys.executable, '-I', os.path.join(TOOLS, 'map_tracks.py'), f'--decks={sd}', f'--out={st}', f'--only={i}', f'--prior={os.path.join(JUKE, "data", "tracks")}', '--report', *([f"--db={opts['db']}"] if opts.get('db') else []))
            m = json.load(open(os.path.join(st, i + '.json')))
            if m['missing'] and not opts.get('allow-missing'):
                sys.exit(f"{i}: {len(m['missing'])} songs could not be mapped to files in Navidrome; nothing was installed. "
                         f"Fix the library, or add --allow-missing.")
        for i in ids:                                                     # everything staged and checked: install, tracks before deck
            install(os.path.join(st, i + '.json'), os.path.join(TRACKS, i + '.json'))
            install(os.path.join(sd, i + '.json'), os.path.join(DECKS, i + '.json'))
            print(f'installed {i}', flush=True)
        list_decks(ids)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    if opts.get('no-leveling'):                          # the caller levels the volume in the background instead
        print('done. The deck is ready; the volume is evened out in the background.'); return
    run(sys.executable, '-I', os.path.join(TOOLS, 'measure_loudness.py'))
    print('done. The playback service picks the new decks up by itself.')


if __name__ == '__main__':
    main()
