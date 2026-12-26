# Deck recipes

Recipes here are the shared starters. Put your own in `../personal/recipes/`; one with the same file name as a shared recipe
replaces it. The New deck tab of the deck builder writes them for you, and a file you put there yourself shows on the Decks tab with a Build button.

Each `*.json` file is one deck. `tools/build_decks.py` turns it into `data/decks/<id>.json`, with the file each code plays in
`data/tracks/<id>.json`. `tools/recipe.py` checks every recipe first and explains problems in plain words.

| Field | Meaning |
|---|---|
| `schema` | `2` |
| `id`, `name`, `blurb`, `order` | File name, the title and one-liner shown in the window, and its position in the list |
| `source` | `{"type": "library"}` (default), `{"type": "playlists", "playlists": ["Name"]}`, `{"type": "starred"}`, `{"type": "rating", "min_rating": 4}`, or by sound (below) |
| `rank` | `popularity` (default: ListenBrainz), `stars` (stars, then ratings, then plays), `plays` or `random` |
| `cards` | Cards in the deck: a multiple of 10 (one page), at least 20 (one spread, 40 songs), at most 240 (480 songs). Default 240 |
| `short` | What to do when the source has too few songs (below). Default `ask` |
| `seed` | A whole number, so `random` and playlist shuffles can be repeated |

**By sound.** With an AudioMuse-AI server set up on the Settings tab, `{"type": "mood", "text": "upbeat party songs"}` takes the songs that sound
like the words, `{"type": "like", "song": {"id": "...", "title": "...", "artist": "..."}}` those that sound like a song, and
`{"type": "like", "playlists": ["Name"]}` those that sound like a playlist (12 of its songs speak for it). The filters come first, then the closest matches are kept (8 songs for
every card, at least 400, more when they do not fill the deck), and `rank` picks among those.

**Filters.** They apply to every source, and to what tops a deck up.

| Field | Meaning |
|---|---|
| `genre` | Regex on the song's first genre. Naming a genre that is normally left off as not music lets it on |
| `genre_any` | Regex on any of the song's genres |
| `text` | Regex on the song title or album, for songs the genre tag misses (Christmas, for one) |
| `allow_genre` | Lets on Christmas and holiday songs, which are left off otherwise |
| `exclude_genre`, `exclude_artist` | Keep these out |
| `years: [from, to]` | First-release year range |

**The cards**

| Field | Meaning |
|---|---|
| `max_per_artist` | Cards an artist may have: 3 by default, no limit for playlists. It only holds while there is a choice. Same-artist cards are kept at least 8 cards apart |
| `decade_cap` | No decade may take more than this share of the deck (e.g. `0.2`) while there is a choice |
| `deep_cuts` | `true`: a quarter of the deck goes to less-known songs by the artists on it, chosen by stars, ratings and plays (popularity ranking only) |
| `split_cards` | Two artists' songs sharing a card. By default (`"auto"`) only when the deck would otherwise be short; `true` allows it freely, `false` never |

**`short`:** `round` makes the deck smaller, to whole pages (never under 20 cards). `random` tops up with random songs. `playlists` tops up from
`short_playlists`. `similar` tops up with songs by the same artists, then the same genre and decade, the same decade, the same genre, then
anything. `filler` tops up with the genre named in `filler`, such as `{"genre": "pop|soul"}`, then anything. `ask` stops and says what to choose;
the deck-building screen turns that into a question.

Stars, ratings and plays come from one Navidrome account: set `navidrome_user` in `personal/settings.json` (see `tools/config.py`).

## Examples
`recipes/examples/` holds recipes that are never built by themselves. The builder lists them on the Decks tab as "Examples to start from",
and "Start from this" opens the new-deck steps with the recipe filled in. "A decade" is one: decade decks depend on the years in your tags
being right, so they are an example to adapt, not a deck that ships built (see the README, "Decks by decade, and getting correct years").
