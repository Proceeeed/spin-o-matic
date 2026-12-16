#!/usr/bin/env python3 -I
"""Measure the loudness of every song the decks use, so the playback service can level them.

Run (needs ffmpeg) after tools/map_tracks.py:

  python3 -I tools/measure_loudness.py [--jobs=4] [--limit=N]

For each file in data/tracks/*.json it runs ffmpeg's EBU R128 meter and stores the integrated loudness (LUFS) and the
true peak (dBFS) in data/loudness.json, keyed by the path relative to MUSIC_PATH. Files already measured (same size) are
skipped, so it can be stopped and restarted. The service turns these into a per-song gain (JUKEBOX_TARGET_LUFS).
Standard library only.
"""
import concurrent.futures as cf, glob, json, os, re, subprocess, sys, time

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


def main():
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    jobs, limit, root = int(opts.get('jobs', 4)), int(opts.get('limit', 0)), music_path()
    paths = sorted({t['path'] for f in glob.glob(os.path.join(JUKE, 'data', 'tracks', '*.json'))
                    for t in json.load(open(f))['tracks'].values()})
    done = json.load(open(OUT)) if os.path.exists(OUT) else {}
    gone = [p for p in paths if not os.path.isfile(os.path.join(root, p))]
    if gone:
        print(f"{len(gone)} mapped files are not on the drive and will be skipped (they will play without loudness gain, or not at all):", flush=True)
        for p in gone[:10]: print("   missing file:", p, flush=True)
    paths = [p for p in paths if p not in gone]
    todo = [p for p in paths if p not in done or done[p].get('size') != os.path.getsize(os.path.join(root, p))]
    print(f'{len(paths)} songs, {len(paths) - len(todo)} already measured, measuring {len(todo)} with {jobs} jobs', flush=True)
    if limit:
        todo = todo[:limit]
    t0, n, failed = time.time(), 0, []
    with cf.ThreadPoolExecutor(jobs) as ex:
        futs = {ex.submit(measure, os.path.join(root, p)): p for p in todo}
        for fut in cf.as_completed(futs):
            p, m = futs[fut], fut.result()
            n += 1
            if m: done[p] = m
            else: failed.append(p)
            if n % 25 == 0 or n == len(todo):
                json.dump(done, open(OUT, 'w'), indent=0)
                print(f'{n}/{len(todo)}  {int(time.time() - t0)}s  failed {len(failed)}', flush=True)
    json.dump(done, open(OUT, 'w'), indent=0)
    for p in failed[:10]:
        print('could not measure:', p)
    if len(failed) > 10: print(f'... and {len(failed) - 10} more could not be measured')
    if todo and len(failed) == len(todo):
        sys.exit('ffmpeg could not measure any song. Check that ffmpeg is installed and can open your files; without this the songs play at their own volume.')
    v = [m['lufs'] for m in done.values() if m['lufs'] > -70]
    if v:
        v.sort(); print(f'loudness range over {len(v)} songs: quietest {v[0]:.1f}, median {v[len(v)//2]:.1f}, loudest {v[-1]:.1f} LUFS')


if __name__ == '__main__':
    main()
