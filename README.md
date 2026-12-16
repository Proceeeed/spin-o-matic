# Spin-O-Matic

**A curated jukebox for the music you own.**

A wall-box jukebox for the music you already own. Guests pick from a small, curated slice of your collection, on printed
title strips on any screen with a web browser, by strip and code, with no search, no account and no setup. The computer plays them. Why it exists: [the manifesto](docs/MANIFESTO.md).

This is an early release, made for people comfortable with a command line.

## What you need
- A Linux computer connected to speakers, with PipeWire
- Python 3, `mpv`, `ffmpeg` and `curl`
- [Navidrome](https://www.navidrome.org/) on the same computer, finished scanning your music
- Optional: a free [ListenBrainz](https://listenbrainz.org/) account, for its user token. It adds what the world listens to, so decks favor well-known songs.
  Without it, decks rank songs by your own plays, ratings and what you own, and say so on the Library tab.
- Enough music: each deck holds 480 songs, two per card on 240 cards, from a few hundred artists. Step 1 below tells you whether
  your library is big enough, in plain words, before anything long runs.

## Install
```
git clone https://github.com/Proceeeed/spin-o-matic.git ~/spin-o-matic
cd ~/spin-o-matic
cp .env.example .env                                   # then fill it in (see below)

python3 -I jukebox/tools/check_library.py              # 1. can your library fill the decks? (a few seconds, no network)
python3 -I jukebox/tools/build_decks.py --quick        # 2. optional: one first deck in minutes, to see it working
python3 -I jukebox/tools/build_decks.py --lookup       # 3. build all the decks (the slow step: the first run looks up every song)
python3 -I jukebox/tools/map_tracks.py                 # 4. match each song to its file
python3 -I jukebox/tools/measure_loudness.py           # 5. even out the volume (about 15 minutes for a large library)
```

Only two settings in `.env` are needed: `MUSIC_PATH` (the folder Navidrome reads) and `NAVIDROME_DB` (the path to its `navidrome.db`).
`LISTENBRAINZ_TOKEN` is optional, as above. The rest have working defaults.

**How long it takes.** On a library of 29,000 songs the first-deck step took about 5 minutes, the full build 51 minutes, and the volume step
is estimated at 15 minutes. Smaller libraries are quicker. You only do this once; later builds reuse what was looked up.

Start it, and have it start with the computer:
```
mkdir -p ~/.config/systemd/user
ln -sf ~/spin-o-matic/jukebox/service/spin-o-matic.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now spin-o-matic
loginctl enable-linger $USER
```
Then open `http://<computer's address>:8877` in a web browser on any screen that can reach the computer over your home network: a tablet, laptop, monitor or TV. The jukebox is for landscape screens only, from 4:3 (an iPad) to 16:9. It draws a fixed-size stage and scales it to fit the screen, so it looks the same on a small tablet and a large monitor, with dark bars where the screen is a different shape. Portrait screens, phones and very small windows get a "turn the screen sideways" notice. It only sends picks; the computer plays the music through its own speakers. If there is a firewall, allow that port on your home network only.
There is no login, so do not expose it to the internet.

## Using it
- Tap a title to add it to the queue.
- Host codes, typed on the number keys: `111` chooses a deck (and links to the deck builder), `999` skips the song, and `86` followed by a tap on
  a title removes that song from the deck and loads another. After an 86 the screen asks whether to keep that song, or all of that artist's
  songs, off every deck from the next build on. Not answering means no. The Library tab of the builder lists what is blocked and lets it back in.

## First run
With no music folder or decks set up yet, the jukebox starts in setup mode, and any page you open leads to `builder.html`. It walks through:
choosing a host PIN, giving the music folder and Navidrome's `navidrome.db` (and, optionally, a ListenBrainz token), a plain-words look
at your library, and building a first deck. Then it starts the jukebox. Until the PIN is set, anyone on your network can reach the setup.
The Library tab of the same page shows the same check later: how many songs lack a genre, year or MusicBrainz id and what each gap costs,
whose stars and ratings to use, and the one rule that keeps songs off the regular decks: Christmas and holiday songs. That rule is a setting
(`skip_genres` in `personal/settings.json`, or the box on the Library tab); the Holiday deck uses those songs either way.

Standard decks follow your library's own genres, not a fixed list: each genre gets a share of the cards by how much of it you have (a small
genre still gets a place, and none takes more than about 15% of a deck). Only genres that are not music, such as spoken word and sound effects,
are kept off. The Library tab shows the genres in use. An older fixed list of eleven families is still available as `"genre_mode": "families"`.

## Building your own decks
Open `builder.html` on the jukebox (or press `111` and tap "Build or change decks"). It asks for the host PIN, which you set as
`"host_pin"` in `jukebox/personal/settings.json`; with no PIN set the builder stays off. Pick where the songs come from (the whole library,
playlists, starred or rated songs), narrow them down, choose how the best are picked, choose the size, look at a preview of the strips,
then install. A deck is always whole pages: at least two pages (40 songs), so guests always see a full spread.
The page has no encryption of its own, so keep the jukebox on your home network.

## Decks
Four decks are included: Something for Everyone, Holiday and Cheer, The 70s and The 80s. Each is a short recipe in
`jukebox/recipes/`. Put your own in `jukebox/personal/recipes/`; see [the recipe notes](jukebox/recipes/README.md) and
`jukebox/tools/config.py` for other personal settings. To rebuild one deck: `python3 -I jukebox/tools/refresh_deck.py <deck-id> --lookup`.

Your music files are never changed. The jukebox sends artist and song identifiers or names to ListenBrainz and MusicBrainz to look
up popularity and release years.

## Where it is going
This release needs a command line and Linux. The aim is a setup that runs from a browser page, without the command line, and works on
more than Linux: a container image, a browser-based first-run setup that checks your library and builds the decks, and a way to play the
music on the screen's own device.

## License
- **Code:** Copyright (C) 2026 Proceeeed. [GNU GPL version 3](LICENSE) or, at your option, any later version. It comes with no warranty.
- **Design** (title strips, icons, colors and layout styling, in `jukebox/prototype/design/`):
  [CC BY-NC-ND 4.0](jukebox/prototype/design/README.md).
