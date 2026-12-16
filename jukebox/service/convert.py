"""Apple Lossless for browsers that cannot play it (Chrome, Firefox): a FLAC copy, which is just as lossless, made with ffmpeg.

The copies are temporary. Only the last few are kept, the folder is emptied when the jukebox starts, and the music files are only read."""
import hashlib, os, shutil, subprocess, threading

KEEP = 6                      # the song playing, the next one, and a few to go back to
_locks, _guard, _alac = {}, threading.Lock(), {}


def clear(folder): shutil.rmtree(folder, ignore_errors=True)


def is_alac(path):
    """An .m4a holds either AAC, which every browser plays, or Apple Lossless: ask ffprobe which."""
    if os.path.splitext(path)[1].lower() not in ('.m4a', '.mp4'): return False
    if path not in _alac:
        try:
            r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', path],
                               capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired): return False
        if r.returncode: return False
        _alac[path] = r.stdout.strip() == 'alac'
    return _alac[path]


def flac(path, folder):
    """The FLAC copy of an Apple Lossless file, made now if need be. None for any other file, or if it could not be made."""
    if not is_alac(path): return None
    out = os.path.join(folder, hashlib.sha1(path.encode('utf-8', 'surrogateescape')).hexdigest() + '.flac')
    with _guard: lock = _locks.setdefault(out, threading.Lock())
    with lock:                                                   # asked twice at once: convert once
        if os.path.isfile(out): os.utime(out); return out
        part = out + '.part'
        try:
            os.makedirs(folder, exist_ok=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', path, '-map', '0:a:0', '-compression_level', '2', '-f', 'flac', part],
                           capture_output=True, check=True, timeout=180)
            os.replace(part, out)
        except (OSError, subprocess.SubprocessError):
            if os.path.exists(part): os.remove(part)
            return None
        _trim(folder)
    return out


def _trim(folder):
    def age(name):
        try: return os.path.getmtime(os.path.join(folder, name))
        except OSError: return 0
    for name in sorted((n for n in os.listdir(folder) if n.endswith('.flac')), key=age, reverse=True)[KEEP:]:
        try: os.remove(os.path.join(folder, name))              # one being sent stays readable until it is closed
        except OSError: pass
