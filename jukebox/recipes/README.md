# Deck recipes

Recipes here are the shared starters. Put your own in `../personal/recipes/`; one with the same file name as a shared recipe
replaces it.

Each `*.json` file here is one deck the 111 window can load. `tools/build_decks.py` turns every recipe into
`data/decks/<id>.json` (240 cards = 480 songs) and writes `data/decks/index.json`.

| Field | Meaning |
|---|---|
| `id`, `name`, `blurb`, `order` | File name, the title and one-liner shown in the window, and its position in the list |
| `quotas: "families"` | Share the cards among your library's genres instead of taking the best scores |
| `any_genre` | Draw from every song, with or without a genre |
| `decade_cap` | No decade may take more than this share of the deck (e.g. `0.2`) |
| `include_all` | Put every song in the pool on the deck, ignoring the per-artist limit (the holiday deck) |
| `also` | `[artist, title]` songs to include that the genre and words would miss |
| `genre` | Regex on the song's first genre in Navidrome. A song in the pool needs this (or `text`) to match |
| `text` | Regex on the song title or album, for songs the genre tag misses (Christmas, for one) |
| `allow_genre` | Genres the builder normally skips (Christmas, holiday) that this recipe wants |
| `exclude_genre`, `exclude_artist` | Keep these out of the pool |
| `years: [from, to]` | True first-release year range. Reissues are looked up on MusicBrainz, so this is slow the first time |
| `max_per_artist` | An artist may have this many cards. Extra cards must be well known (see the README, "What decks leave out"). Same-artist cards are kept at least 8 cards apart |
| `min_listens` | The A-side needs this many ListenBrainz listens. `0` = no floor |
| `split_cards` | Songs by artists with only one song in the pool can share a card (two-artist split). Version 1: `true` allows it. Version 2: by default (`"auto"`) two-artist cards are used only when the deck would otherwise be short, `true` allows them freely, `false` never |
| `main_max` | Cap on cards from the pool. The rest of the deck is filler |
| `filler` | `{genre, min_listens}` for what tops up a short deck. With no `filler`, the all-purpose mix fills it |

A recipe whose pool is short is topped up with filler, so every deck has 240 cards.

Add a deck: copy a recipe, change the fields, then run from `jukebox/`:

    python3 -I tools/build_decks.py --lookup

`--only=<id>` builds one recipe, `--report` prints the picks without writing, `--lookup` fetches popularity for artists
the cache has not seen (needs `LISTENBRAINZ_TOKEN` in `.env`).

## Version 2 recipes (sources, ranking, size)

A recipe with `"schema": 2` can say where its songs come from, how the best are chosen, and how big the deck is. Recipes without
`schema` are version 1 and work as before. `tools/recipe.py` checks every recipe when decks are built and explains problems in plain words.

| Field | Meaning |
|---|---|
| `source` | `{"type": "library"}` (default), `{"type": "playlists", "playlists": ["Name"]}`, `{"type": "starred"}` or `{"type": "rating", "min_rating": 4}` |
| `rank` | `popularity` (default: ListenBrainz), `stars` (stars, then ratings, then plays), `plays` or `random` |
| `short` | What to do when the source has too few songs: `filler` (default), `ask`, `playlists` (with `short_playlists`), `random`, `similar` or `round` |
| `cards` | Cards in the deck: a multiple of 10 (one page), at least 20 (one spread, 40 songs), at most 240 (480 songs). Default 240 |
| `seed` | A whole number, so `random` and playlist shuffles can be repeated |

Stars, ratings and plays come from one Navidrome account: set `navidrome_user` in `personal/settings.json` (see `tools/config.py`).

**How the builder uses them**
- A recipe with a playlist, starred or rating source, or any ranking except `popularity`, is built from that source. Playlist decks are shuffled
  onto the keypad (the seed is saved in the deck file, so a rebuild can repeat the shuffle or draw a new one) and keep every song; other
  sources allow an artist at most 3 cards unless `max_per_artist` says otherwise.
- **`short`:** when the source gives fewer cards than `cards`, `round` makes the deck smaller, to whole pages (never under 20 cards);
  `random` tops up with random songs; `playlists` tops up from `short_playlists`; `similar` tops up with songs by the same artists, then the same
  genre and decade, the same decade, the same genre, then anything. `filler` and `ask` stop with a plain message saying what to choose.
  The deck-building screen asks; a recipe file has to say. (A library source ranked by popularity keeps the old filler.)
- The other recipe settings (`genre`, `years`, `exclude_artist` ...) still filter every source and every fill.

Run `python3 -I tests/test_recipe.py` from `jukebox/` to check the recipe reader.

## Examples
`recipes/examples/` holds recipes that are never built by themselves. The builder lists them on the Decks tab as "Examples to start from",
and "Start from this" opens the new-deck steps with the recipe filled in. "A decade" is one: decade decks depend on the years in your tags
being right, so they are an example to adapt, not a deck that ships built (see the README, "Decks by decade, and getting correct years").
