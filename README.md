# Spin-O-Matic

**A curated jukebox for the music you own.**

A wall-box jukebox for the music you already own. Guests pick from a small, curated slice of your collection, on printed
title strips on any screen with a web browser, by strip and code, with no search, no account and no setup. The computer plays them. Why it exists: [the manifesto](docs/MANIFESTO.md).

This is an early release, made for people comfortable with a command line.

## What you need
- A Linux computer connected to speakers, with PipeWire
- Python 3, `mpv`, `ffmpeg` and `curl`
- [Navidrome](https://www.navidrome.org/) on the same computer, finished scanning your music
- A free [ListenBrainz](https://listenbrainz.org/) account, for its user token (song popularity)
- Enough music: each deck holds 480 songs, two per card on 240 cards, from a few hundred artists. Step 1 below tells you whether
  your library is big enough, in plain words, before anything long runs.

## Install
```
git clone https://github.com/Proceeeed/spin-o-matic.git ~/spin-o-matic
cd ~/spin-o-matic
cp .env.example .env                                   # then fill it in

python3 -I jukebox/tools/check_library.py              # 1. can your library fill the decks? (a few seconds, no network)
python3 -I jukebox/tools/build_decks.py --quick        # 2. optional: one first deck in about 5 minutes (29,000 songs), to see it working
python3 -I jukebox/tools/build_decks.py --lookup       # 3. build all the decks (first time: 51 minutes for 29,000 songs)
python3 -I jukebox/tools/map_tracks.py                 # 4. match each song to its file
python3 -I jukebox/tools/measure_loudness.py           # 5. even out the volume (first time: about 15 minutes)
```

Start it, and have it start with the computer:
```
mkdir -p ~/.config/systemd/user
ln -sf ~/spin-o-matic/jukebox/service/spin-o-matic.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now spin-o-matic
loginctl enable-linger $USER
```
Then open `http://<computer's address>:8877` in a web browser on any screen that can reach the computer over your home network: a tablet, laptop, monitor or TV. The jukebox is built for landscape screens from 4:3 (an iPad) to 16:9, at least 1024 by 700 pixels. Phones are not supported. It only sends picks; the computer plays the music through its own speakers. If there is a firewall, allow that port on your home network only.
There is no login, so do not expose it to the internet.

## Using it
- Tap a title to add it to the queue.
- Host codes, typed on the number keys: `111` chooses a deck, `999` skips the song, and `86` followed by a tap on a title removes
  that song from the deck and loads another.

## Decks
Four decks are included: Something for Everyone, Holiday and Cheer, The 70s and The 80s. Each is a short recipe in
`jukebox/recipes/`. Put your own in `jukebox/personal/recipes/`; see [the recipe notes](jukebox/recipes/README.md) and
`jukebox/tools/config.py` for other personal settings. To rebuild one deck: `python3 -I jukebox/tools/refresh_deck.py <deck-id> --lookup`.

Your music files are never changed. The jukebox sends artist and song identifiers or names to ListenBrainz and MusicBrainz to look
up popularity and release years.

## License
- **Code:** Copyright (C) 2026 Proceeeed. [GNU GPL version 3](LICENSE) or, at your option, any later version. It comes with no warranty.
- **Design** (title strips, icons, colors and layout styling, in `jukebox/prototype/design/`):
  [CC BY-NC-ND 4.0](jukebox/prototype/design/README.md).
