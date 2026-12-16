#!/usr/bin/env python3 -I
"""Measure the loudness of every song the decks use, so the playback service can level them.

Run (needs ffmpeg) after tools/map_tracks.py:

  python3 -I tools/measure_loudness.py [--jobs=4] [--limit=N]

For each file in data/tracks/*.json it runs ffmpeg's EBU R128 meter and stores the integrated loudness (LUFS) and the
true peak (dBFS) in data/loudness.json, keyed by the path relative to MUSIC_PATH. Files already measured (same size) are
skipped, so it can be stopped and restarted. The service turns these into a per-song gain (JUKEBOX_TARGET_LUFS).
Standard library only.
"""
import concurrent.futures as cf, fcntl, glob, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config
JUKE = os.path.join(HERE, '..')
REPO = os.path.join(JUKE, '..')
OUT = os.path.join(JUKE, 'data', 'loudness.json')


def music_path():
    path = os.path.expanduser(config.env('MUSIC_PATH'))
    if not path: sys.exit('MUSIC_PATH is not set (in the environment or in .env)')
    return path


def measure(full):
    r = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-i', full, '-vn', '-af',
                        'ebur128=peak=true', '-f', 'null', '-'], capture_output=True, text=True)
    i = re.findall(r'\bI:\s+(-?[\d.]+|-inf)\s+LUFS', r.stderr)
    p = re.findall(r'\bPeak:\s+(-?[\d.]+|-inf)\s+dBFS', r.stderr)
    if r.returncode != 0 or not i or not p:
        return None
    try:
        return {'lufs': float(i[-1]), 'peak': float(p[-1]), 'size': os.path.getsize(full)}
    except ValueError:
        return None


STATUS = os.path.join(JUKE, 'data', 'leveling.json')
LOCK = os.path.join(JUKE, 'data', 'leveling.lock')


def save(path, obj):
    """Written whole or not at all: the playback service may be reading it."""
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w') as f: json.dump(obj, f, indent=0)
    os.replace(tmp, path)


def only_one():
    """Hold the meter's lock for as long as this process lives. None if another one is at work."""
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    f = open(LOCK, 'a')
    try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close(); return None
    return f


def progress():
    """{'done', 'total'} while songs are being measured, else None. Safe to ask at any time."""
    if not os.path.exists(STATUS): return None
    lock = only_one()
    if lock:                                   # nobody holds it: the file is left over from a meter that was stopped
        lock.close(); return None
    try:
        with open(STATUS) as f: return json.load(f)
    except (OSError, ValueError): return None


def mapped():
    out = set()
    for f in glob.glob(os.path.join(JUKE, 'data', 'tracks', '*.json')):
        try:
            with open(f) as h: out.update(t['path'] for t in json.load(h)['tracks'].values())
        except (OSError, ValueError, KeyError): pass
    return out


def main():
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    jobs, limit, root = int(opts.get('jobs', 4)), int(opts.get('limit', 0)), music_path()
    lock = only_one()
    for _ in range(5):                          # someone asking "how far is it?" holds the lock for an instant
        if lock: break
        time.sleep(0.2); lock = only_one()
    if not lock: return print('another run is already measuring; it will pick up any new songs')
    done = json.load(open(OUT)) if os.path.exists(OUT) else {}
    seen, failed, measured, tried = set(), [], 0, 0
    try:
        while True:                             # a deck built while this runs adds songs: take another pass for them
            paths = sorted(mapped() - seen)
            if not paths: break
            seen.update(paths)
            gone = [p for p in paths if not os.path.isfile(os.path.join(root, p))]
            if gone:
                print(f"{len(gone)} mapped files are not on the drive and will be skipped (they will play without loudness gain, or not at all):", flush=True)
                for p in gone[:10]: print("   missing file:", p, flush=True)
            paths = [p for p in paths if p not in gone]
            todo = [p for p in paths if p not in done or done[p].get('size') != os.path.getsize(os.path.join(root, p))]
            print(f'{len(paths)} songs, {len(paths) - len(todo)} already measured, measuring {len(todo)} with {jobs} jobs', flush=True)
            if limit: todo = todo[:limit]
            if not todo: continue
            save(STATUS, {'done': 0, 'total': len(todo)})
            t0, n = time.time(), 0
            with cf.ThreadPoolExecutor(jobs) as ex:
                futs = {ex.submit(measure, os.path.join(root, p)): p for p in todo}
                for fut in cf.as_completed(futs):
                    p, m = futs[fut], fut.result()
                    n += 1; tried += 1
                    if m: done[p] = m; measured += 1
                    else: failed.append(p)
                    if n % 10 == 0 or n == len(todo):
                        save(OUT, done); save(STATUS, {'done': n, 'total': len(todo)})
                        print(f'{n}/{len(todo)}  {int(time.time() - t0)}s  failed {len(failed)}', flush=True)
    finally:
        try: os.remove(STATUS)
        except OSError: pass
    save(OUT, done)
    for p in failed[:10]:
        print('could not measure:', p)
    if len(failed) > 10: print(f'... and {len(failed) - 10} more could not be measured')
    if tried and not measured:
        sys.exit('ffmpeg could not measure any song. Check that ffmpeg is installed and can open your files; without this the songs play at their own volume.')
    v = sorted(m['lufs'] for m in done.values() if m['lufs'] > -70)
    if v: print(f'loudness range over {len(v)} songs: quietest {v[0]:.1f}, median {v[len(v)//2]:.1f}, loudest {v[-1]:.1f} LUFS')


if __name__ == '__main__':
    main()
