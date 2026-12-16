"""Sending things back to the music server. Off unless the host turns it on in Settings; then only through the server's own
Subsonic interface, never by writing into its database."""
import config, sources


def enabled():
    return config.personal('settings.json', {}).get('write_back') is True


def scrobble(song_id, when, log=print):
    """Tell the server a song was played. True only if it took it. A server that is away costs nothing: the play is already in
    Spin-O-Matic's own database."""
    if not enabled(): return False
    server = sources.server_settings()
    if not server: return False
    try:
        sources.Subsonic(*server, timeout=15).call('scrobble', id=song_id, time=int(when * 1000), submission='true')
        return True
    except sources.SourceError as e:
        log('could not send the play to the music server:', e)
        return False
