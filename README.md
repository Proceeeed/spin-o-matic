# Spin-O-Matic

**A curated jukebox for the music you own.**

Spin-O-Matic turns a small, curated slice of your music library into a wall-box jukebox on a screen. Guests pick a song by tapping a
title strip or typing its code. There is no search box, no account, and nothing to install on their side. The computer next to your
speakers plays it. Why it exists: [the manifesto](docs/MANIFESTO.md).

It reads your music from [Navidrome](https://www.navidrome.org/) and plays it with `mpv`. Your music files are never changed.

This is an early release. Setup happens mostly in a web page, but you start the service from a terminal, and it runs on Linux only for now
(see [Where it is going](#where-it-is-going)).

## How this was made
I'm a graphic designer, not a software developer. Spin-O-Matic is my idea and my design: the title strips, the look, and how guests use
it. I made the product decisions, and Claude, an AI model, wrote the code under my direction. I use it at home, but no professional
developer has reviewed the code.

## What it looks like
![The jukebox in use: pages of title strips flipping and songs being picked](docs/images/jukebox-demo.gif)

![The jukebox: two pages of title strips, a keypad, the song that is playing and the lights at the sides](docs/images/jukebox.jpg)

Guests tap a strip, or type its letter and number. Each strip has two songs, an A side and a B side. The ticker along the top shows what is
playing and what is up next, and the logo lights up while music plays. The lights at the sides appear on screens wider than 16:9.

![Choosing a deck](docs/images/choose-a-deck.jpg)

A deck is a short list of songs picked from your library. The host switches decks from the window behind the `111` code, or by holding the logo and
entering the PIN.

The host builds and manages decks in a separate page, `builder.html`, behind a PIN:

![The deck builder: the list of decks](docs/images/builder-decks.png)
![The deck builder: making a new deck, step 1 of 6, where the songs come from](docs/images/builder-new-deck.png)
![First-run setup: a plain-words look at your library](docs/images/setup-library.png)

On the first visit, setup walks through a host PIN, your music, a plain-words look at your library (above), a first deck, where the music should
play, and starting the jukebox. Later, the Library tab shows the same look, plus the genres and the settings for what decks leave out.

## The design
<img src="jukebox/prototype/design/showcase/logo.svg" alt="The Spin-O-Matic logo" width="424">

The title strips come in four styles: arrows, bars, hex and stars. I drew them in Illustrator, and the jukebox colors them by genre.

<img src="jukebox/prototype/design/showcase/strips.svg" alt="Four blank title strips: arrows, bars, hex and stars" width="482">

## What you need
- A Linux computer connected to speakers, with PipeWire
- Python 3, `mpv` and `ffmpeg`
- [Navidrome](https://www.navidrome.org/) on the same computer, finished scanning your music. Optional: Navidrome splits genre tags at slashes by
  default, so "Hip Hop/Rap" becomes two genres. To keep such names whole, put `[Tags.genre]` and `Split = [";"]` in its `navidrome.toml`.
- Optional: a free [ListenBrainz](https://listenbrainz.org/) account, for its user token. It adds what the world listens to, so decks favor
  well-known songs. Without it, decks rank songs by your own plays, ratings and what you own, and the Library tab says so.
- Enough music. A standard deck is 240 cards, 480 songs, from a few hundred artists. Smaller decks work too, down to 40 songs. The setup
  page tells you in plain words whether your library is big enough, before anything long runs.

## Your Navidrome is left as it is
Spin-O-Matic only reads from Navidrome. Plays, blocked songs and everything it looks up go into its own database, `jukebox/data/spinomatic.db`,
and never into Navidrome's. It reads the library from Navidrome's database file (opened read-only), or, if you sign in to the server on the
Settings page, through the Subsonic API (the music files are still needed, in the music folder).

If you want the party to count in Navidrome too, turn on **Send plays to the music server** on the Settings page. It is off unless you do. It
sends one scrobble for each song heard (past half, or four minutes), through the server's own interface. If your Navidrome passes scrobbles on
to Last.fm or ListenBrainz, they go there as well. Stars and ratings are never sent: the jukebox has no way to give them.

## Install
There are two ways: **Docker** (a download that needs no Python, and the easiest on a NAS or home server) and **a plain install** on Linux.

### With Docker (Linux)
1. Download [`docker-compose.yml`](docker-compose.yml). That one file is all you need: the image comes ready-built, for PCs and for ARM
   boards such as a Raspberry Pi. (To build it yourself instead, get the whole repository and put `build: .` in place of the `image:` line.)
2. In `docker-compose.yml`, change the three lines marked CHANGE: the folder Navidrome reads, the folder holding Navidrome's `navidrome.db`
   (both are mounted read-only), and, only if you do not use PipeWire, the sound line (below).
3. `docker compose up -d`, then open `http://<the computer's address>:8877`. The setup page does the rest: the music and database are already
   in place, so it asks for a host PIN, an optional ListenBrainz token, and builds your first deck.

**Docker ignores `ufw`.** A port that Docker publishes is open to your whole network even when a `ufw` firewall says otherwise, and the
jukebox has no login for guests by design. To keep it to one computer, change the compose line to `"127.0.0.1:8877:8877"`. Do not publish it
to the internet.

Your decks, play history, PIN and keys live in two Docker volumes, so rebuilding or updating the image keeps them.

**Sound.** The container plays through the computer's sound server, so it needs one on the same machine.
- **PipeWire** (most current Linux desktops): nothing to change. The compose file shares your user's PipeWire socket.
- **PulseAudio:** replace the PipeWire line with `${XDG_RUNTIME_DIR:-/run/user/1000}/pulse/native:/pulse/native`, and add the setting
  `JUKEBOX_AO: pulse` under `environment:`.
- **A speaker or output other than the default:** add `JUKEBOX_AUDIO_DEVICE` under `environment:` (see `.env.example`).
- **Your user is not number 1000** (`id -u`): uncomment the `user:` line in the compose file with your numbers.

**On a Mac or Windows,** Docker Desktop runs containers in a hidden virtual machine with no route to the sound hardware, so the server
stays silent. Play on your device instead: type `111` and choose **This device** (see "Play on: Server or This device" below). Installing
on a Mac or Windows has not been tried yet.

### A plain install on Linux
1. Get the code and start the service, so it also starts with the computer:
   ```
   git clone https://github.com/Proceeeed/spin-o-matic.git ~/spin-o-matic
   mkdir -p ~/.config/systemd/user
   ln -sf ~/spin-o-matic/jukebox/service/spin-o-matic.service ~/.config/systemd/user/
   systemctl --user daemon-reload && systemctl --user enable --now spin-o-matic
   loginctl enable-linger $USER
   ```
2. Open `http://<the computer's address>:8877` in a web browser on any screen that can reach the computer over your home network. With
   nothing set up yet, the page leads to setup. It walks you through choosing a host PIN, your music folder and Navidrome's
   `navidrome.db` (it looks for them itself, with a Browse button if it cannot find them), an optional ListenBrainz token, a plain-words
   look at your library, building a first deck, choosing where the music plays, and starting the jukebox.
   It writes the `.env` file for you. **Until the PIN is set, anyone on your network can reach the setup**, so do that first.
   To use the jukebox on a tablet or another web browser on your network, the last setup screen and the Settings tab give the address.
   A router can hand the computer a new one after a restart, so reserve its address in the router to keep bookmarks working.
3. Build more decks. The Decks tab lists the included ones as "not built yet", each with a Build button, and the New deck tab makes your own.

**How long it takes.** For example, on a library of 29,000 songs a first deck took about 5 minutes with a ListenBrainz token, which is the
popularity lookup, and well under a minute without one. Later builds reuse what was looked up and take seconds. Two things carry on in the background while the jukebox
plays: evening out the volume, and looking up first-release years for songs whose tags do not settle it. The decks are corrected as the years come in.

**The screen.** Any screen with a web browser works: a tablet, laptop, monitor or TV. It is for landscape screens, from 4:3 (an iPad) to
16:9. The jukebox draws a fixed-size stage and scales it to fit, with dark bars where the screen is a different shape, and on a very wide
screen the bars hold a set of lights. Portrait screens, phones and very small windows get a "turn the screen sideways" notice. The screen only
sends picks: the music plays on the server (the computer running the jukebox), or on one device if you choose (below). If you run a firewall, allow port 8877 on your home network only.
**There is no login for picking songs, so do not expose the jukebox to the internet.** Anyone on your network can queue, skip and change
the deck; removing songs and building decks need the host PIN. Requests made by other websites are refused. Reach the jukebox by its IP
address or a home network name; if you use a domain of your own, add it to `JUKEBOX_HOSTS` (see `.env.example`).

**Play on: Server or This device.** By default the music plays on the server, the computer that runs the jukebox. If it has no sound hardware (a container on a Mac or Windows, a NAS), or you'd rather hear it where you're tapping, open the 111 window and choose **This device**: that browser then plays the songs, levelled the same way. Only one device plays at a time, there is one queue for everyone, and if the playing device sleeps or disconnects the music pauses. It's convenience quality, not bit-perfect, because the browser resamples. Browsers only allow sound after a tap, and some (Safari on an iPad) pause it when the screen locks, so turn off auto-lock for a party.

## Using it
- Tap a title to add it to the queue. Or use the keypad: press a letter to turn to that page, then a number to pick the song, such as C then 4
  for C4. Each strip holds two songs, and its letter and numbers are printed on its rail.
- Forgot the codes? Press and hold the logo for two seconds and enter the host PIN: the `111` window opens.
- Host codes, typed on the number keys: `111` chooses a deck (and links to the deck builder), `999` skips the song, and `86` followed by a tap on
  a title removes that song from the deck and loads another. The first time a screen uses 86 it asks for the host PIN, and stays signed in
  for up to 8 hours. After an 86 the screen asks whether to keep that song, or all of that artist's
  songs, off every deck from the next build on. Not answering means no. The Library tab of the builder lists what is blocked and lets it back in.

## What decks leave out
The Library tab of the builder page (`builder.html`, behind the host PIN) lists what is left off, from your own library, with the number of songs. Untick
anything you want to hear.
- **Christmas and holiday songs:** kept off decks that do not ask for them. The Holiday deck does.
- **Not music:** genres such as podcast, spoken word and sound effects, unless you choose that genre for a deck.
- **Any other genre you choose:** under the list, "Leave off another genre" offers the genres in your library.
- **Blocked songs and artists:** see 86 above.
- **Songs with no genre or year tag:** only when a deck filters by that tag. The preview says how many were left out and why.

Live songs, remixes and demos are not left out. When you own more than one version of a song, the studio version usually goes first.

Decks ranked by popularity take the best-known songs first. Tick **Mix in deep cuts** on a deck's ranking step and a quarter of it goes to
less-known songs by the artists on it, chosen by your stars, ratings and plays. Without any popularity data, songs rank by your stars, ratings and plays instead.

## Settings
The Settings tab of the builder page (behind the host PIN) holds the ListenBrainz token (add, test or remove it), the music folder and Navidrome
database, the music server sign-in and whether to send plays to it, whose stars and plays to use, and the host PIN. A saved token is never shown again. In Docker the two folders are set in
the compose file, so the page shows them but cannot change them.

## Building your own decks
Open `builder.html` on the jukebox, or press `111` and tap "Decks and settings". It asks for the host PIN, which setup asked you to choose
(it is `"host_pin"` in `jukebox/personal/settings.json`; with no PIN the builder stays off). Pick where the songs come from (the whole
library, playlists, starred or rated songs, or [a mood](#decks-by-sound)), narrow them down by years, genre or artist, choose how the best are picked, choose the size, look
at a preview of the strips, then install. A deck is always whole pages: at least two pages (40 songs), so guests always see a full spread. If
the songs you ask for are too few, the builder asks what to do: add other playlists, fill with random or similar songs, or make a smaller deck.
The page has no encryption of its own, so keep the jukebox on your home network. Choose a PIN of 6 or more characters if you can. Wrong
guesses pause the sign-in for longer each time, up to an hour; restarting the jukebox clears the pause.

### Decks by sound
If you run [AudioMuse-AI](https://github.com/NeptuneHub/AudioMuse-AI) on the same music server and it has analysed your library, give its address, user and password on the
Settings tab. A new deck can then start from **Describe a mood** ("upbeat party songs to dance to") or **Sounds like** (a song, or your playlists).
Years, genres, ranking and size work as for any deck. It hears energy and feel better than style, so for a jazz deck tick the genre too. New
music has to be analysed by AudioMuse before it can turn up: give it a nightly scan. The jukebox only asks it for songs, and never changes anything in it. It is off until you
give an address.

### Similar-artist matches
When a deck runs short, it is topped up with "filler". Turn on **Improve filler with similar-artist matches** on the Settings page and filler
follows what listeners play together: ListenBrainz is asked which artists go with the deck's (only their public MusicBrainz ids are sent; no account or token is needed), and
songs by those you own come before the genre-and-decade fill. Installed decks are updated too, when nothing is queued and nobody has picked a
song for five minutes. Only filler cards change, a few at a time, and the Library tab lists each swap with an Undo. It is off unless you turn it
on. Decks built before this version need one rebuild first, so that their filler cards are marked. Songs without MusicBrainz ids are not
matched. For artists whose songs have no genre, the Library tab suggests one; nothing is written to your files.

## The included decks
Two decks come with it: Something for Everyone and Holiday and Cheer. Each is a short recipe in `jukebox/recipes/`. Put your own in
`jukebox/personal/recipes/`; see [the recipe notes](jukebox/recipes/README.md) and `jukebox/tools/config.py` for the personal settings.
To rebuild a deck, use the Rebuild button on the Decks tab.

The Decks tab also lists **examples to start from**, such as "A decade". An example is never built by itself. "Start from this" opens the
new-deck steps with the example filled in, and you change what you like and name it.

### Decks by decade, and getting correct years
A decade deck is only as good as the years in your tags, which is why none comes built in. A song on a compilation or a reissue often carries
that release's year, not the song's: a 1990 "Remasters" album full of songs from the 1970s puts them in a 1990s deck.

How the jukebox reads a year: a song's **original date** tag counts first, then its album year. On a compilation, a date that only repeats the
release year is not trusted, and the original album in your own library, when it is there, dates the song. For songs that leaves unsettled, the jukebox
asks MusicBrainz in the background when the recording first came out: the songs on your decks first, then the rest of the library, which can take a day or more. It
puts the right year on the strip, and on a deck that keeps to certain years it replaces a song that turns out not to be from them.

To get correct years into the files themselves:
- Look at the **Library tab**: it counts the songs with no year.
- Tag your files from MusicBrainz, which keeps a first-release date for every recording. Tools such as MusicBrainz Picard and beets do that;
  check what they write into the *original date* tag, because for a song on a compilation the date of the compilation is not the date of the song.
- Or edit the original date by hand with any tag editor, for the albums that matter to you.

Then rebuild the deck, and use its preview to see the years.

## What it sends out
Artist and song names or MusicBrainz identifiers are sent to MusicBrainz and ListenBrainz to look up release years and, if you gave a token,
popularity. With similar-artist matches on, ListenBrainz is also asked about artist ids. A music server you sign in to hears from it too, and gets your plays only if you turned that on. An AudioMuse server you connect gets the moods you type and the ids of songs to match. Nothing else
leaves your computer. Your music files are never changed or uploaded.

## Where it is going
This release needs Linux, and a terminal to install and start it. The aim is a setup that works on more than Linux and needs no command line.

## License
- **Code:** Copyright (C) 2026 Proceeeed. [GNU GPL version 3](LICENSE) or, at your option, any later version. It comes with no warranty.
- **Design** (the logo, title strips, icons, colors and layout styling, in `jukebox/prototype/design/`):
  [CC BY-NC-ND 4.0](jukebox/prototype/design/README.md).
- **Fonts** (in `jukebox/prototype/fonts/`): TeX Gyre Heros, Termes and Cursor, and Inter, each under
  [its own free licence](jukebox/prototype/fonts/README.md).

Spin-O-Matic is an independent project, not affiliated with or endorsed by Navidrome, MusicBrainz, ListenBrainz or any jukebox maker.
