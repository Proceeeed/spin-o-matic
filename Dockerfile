# Spin-O-Matic in a container. Build:  docker build -t spin-o-matic .
# Run it with docker-compose.yml (it mounts your music, Navidrome's database and the sound server).
FROM python:3.12-slim-bookworm

# mpv plays the songs (PipeWire and PulseAudio output included; the pipewire package brings the client settings mpv needs to reach the host's PipeWire); ffmpeg measures loudness; curl makes the lookups. The jukebox itself is plain Python.
RUN apt-get update \
 && apt-get install -y --no-install-recommends mpv ffmpeg curl ca-certificates pipewire \
 && rm -rf /var/lib/apt/lists/*

# Not root. The two folders below hold everything that is yours (decks, settings, keys); the compose file keeps them in volumes.
RUN useradd --uid 1000 --create-home jukebox \
 && mkdir -p /app/jukebox/data /app/jukebox/personal \
 && chown -R jukebox /app/jukebox/data /app/jukebox/personal
WORKDIR /app
COPY --chown=root:root jukebox /app/jukebox
COPY --chown=root:root README.md LICENSE /app/
RUN chown -R jukebox /app/jukebox/data /app/jukebox/personal

USER jukebox
ENV JUKEBOX_ENV_FILE=/app/jukebox/personal/env \
    MUSIC_PATH=/music \
    NAVIDROME_DB=/navidrome/navidrome.db \
    PIPEWIRE_RUNTIME_DIR=/pipewire \
    PULSE_SERVER=unix:/pulse/native \
    PYTHONUNBUFFERED=1
EXPOSE 8877
VOLUME ["/app/jukebox/data", "/app/jukebox/personal"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8877/api/state', timeout=4)" || exit 1
CMD ["python3", "-I", "/app/jukebox/service/jukebox_service.py"]
