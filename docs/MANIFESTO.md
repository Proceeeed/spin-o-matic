# The Spin-O-Matic Manifesto

## Why this exists

Huge music libraries have a problem: they bury the music. iTunes, Apple Music, YouTube Music and the algorithm-driven
playlists built on them offer everything, and everything is too much to choose from. The algorithms narrow it down, but
they narrow it along one track, and the feed that results is tunneled. It plays more of what you already played.

A jukebox in a bar, a bowling alley or a diner did something different. Its selection was small and curated, meant to
please a room of different people. The best ones carried songs across genres, so you found something you didn't know you
wanted. Discovery and surprise came from the limits, not despite them.

I learned this at home. Friends would come over and be overwhelmed by the music I kept, physical and digital, and they
couldn't choose. I was overwhelmed too. When I cut my collection down to a narrow window, sliced across genres, years or
artists with only the simplest rules, it surfaced songs I hadn't played in years. Much of the joy in my own collection
had been hiding in plain sight.

## What it is

A simple tool for playing, and discovering, the music in your own collection.

It's wrapped in the look of a classic wall-box jukebox, because that design is intuitive and because it makes the
limit a feature. You see a few hundred songs, laid out on printed strips. You pick one, and the room hears it.

## Principles

1. **A small selection is the point.** The jukebox shows a deliberately limited set of songs. Choice is easier, and more
   fun, when it's bounded.
2. **Curated, not infinite.** The set is chosen on purpose, either by hand or by simple rules. It is never an endless feed.
3. **Across genres.** A good deck mixes. It shouldn't narrow to one sound, one decade or one artist, unless the theme asks
   for it, and then it still leaves room for surprises. Repeat artists are allowed when they earn it, and are spread out
   so the same name doesn't fill a block.
4. **For a room, not for one listener.** It should please a range of people at once. A guest can walk up, with no account
   and no setup, and play something.
5. **Your own collection.** It plays what you own and already keep. It doesn't sell or recommend anything.
6. **Simple rules, visible choices.** Decks are built from short recipes anyone can read, such as a decade, a set of
   artists, a playlist or the most popular songs. Genre and mood can shape a deck where your tags support them, but the
   jukebox doesn't depend on them. The host can always see why a song is there and change it.
7. **Hand-curate or let it choose.** A host can pick every song, or hand the work to a few simple rules. Both are
   first-class.
8. **Fair to the ears.** Recordings differ in loudness, so the jukebox levels the volume from song to song. Very short
   and very long tracks should be easy to keep out.
9. **Restocked, not static.** Decks are built from recipes on demand, using popularity, and new additions and play counts
   where they can be trusted. They can be rebuilt, in part or in whole, at any time. New records come in and the
   least-played go out, as on a real jukebox route.
10. **Free.** It's free to use and the code is open source (GPL-3.0 or later). The title strips and the jukebox's visual design are my own
    and carry their own license (CC BY-NC-ND).

## Decks are living, like a real jukebox's

A deck isn't a file that's made once. Each deck is built from a recipe, on demand, from whatever is in the library at the
time. New music gets added, play counts change, and popularity signals shift, so the same recipe can produce a
different deck next month.

That is how vintage jukeboxes worked. A route operator brought new records on a regular basis and pulled the ones that earned
the least, because the goal was to keep the jukebox earning money. Ours has no coin slot, but mixing it up is just as
important: the selection should stay fresh, and a record that nobody picks should make room for one you haven't heard in a
while.

Every deck therefore has a **Rebuild** button, which builds it again from its recipe. Smaller changes happen one card at a
time: the host can 86 a song from the jukebox screen and a fresh one takes its place, and filler cards can be swapped for songs by
similar artists while nobody is picking. The songs playing and queued carry on untouched.

Still to come: a partial rebuild, where the host chooses how much to replace, the least-played cards go first, the most-played
can be protected, and cards that stay keep their codes, so a favorite like B7 doesn't move.

## What the host brings

Your music, in whatever shape it's in. A deck only needs a few hundred good songs, so a messy library shouldn't stop
you. The jukebox uses what it can rely on, leaves out what it can't, tells you what it skipped, and never changes your
files.

Better tags still make better decks. Tagging to the MusicBrainz standard is the ideal, and the weaker the tagging, the
more you may want to pick songs by hand.

## Where it stands

| Idea | State |
|---|---|
| Wall-box look, strips, keypad, guest picks | Built and in daily use |
| Decks from simple recipes, mixed across genres, repeat artists spread out | Built: a deck builder page with six steps, two decks included and examples to start from |
| Playback through Navidrome | Built: on the computer by the speakers, or on the jukebox screen's own speakers |
| A good first deck from a messy library, with a list of what was skipped | Built: first-run setup, and the Library tab lists what decks leave out |
| Volume leveling | Built, always on; an on/off switch is planned |
| Skip songs shorter than X or longer than Y | Planned |
| Decks rebuilt from their recipe on demand | Built: a Rebuild button, ranking by popularity or by your stars, ratings and plays, with optional deep cuts. New-arrival signals and a partial rebuild are planned |
| Hand-curated decks | Partly: a deck can come from your Navidrome playlists. An editor for picking songs one by one is planned |
| Other servers that speak the Subsonic API | Planned |
| Streaming services such as Apple Music or Spotify | A pipe dream. Each has its own tagging, and we'd have to learn it |
