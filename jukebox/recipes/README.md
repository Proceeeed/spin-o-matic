# Deck recipes

Recipes here are the shared starters. Put your own in `../personal/recipes/`; one with the same file name as a shared recipe
replaces it.

Each `*.json` file here is one deck the 111 window can load. `tools/build_decks.py` turns every recipe into
`data/decks/<id>.json` (240 cards = 480 songs) and writes `data/decks/index.json`.

| Field | Meaning |
|---|---|
| `id`, `name`, `blurb`, `order` | File name, the title and one-liner shown in the window, and its position in the list |
| `quotas: "families"` | Fill by genre quota (indie, rock, hip hop ...) instead of best score |
| `any_genre` | Draw from every song, with or without a genre |
| `decade_cap` | No decade may take more than this share of the deck (e.g. `0.2`) |
| `include_all` | Put every song in the pool on the deck, ignoring the per-artist limit (the holiday deck) |
| `also` | `[artist, title]` songs to include that the genre and words would miss |
| `genre` | Regex on the song's first genre in Navidrome. A song in the pool needs this (or `text`) to match |
| `text` | Regex on the song title or album, for songs the genre tag misses (Christmas, for one) |
| `allow_genre` | Genres the builder normally skips (Christmas, holiday) that this recipe wants |
| `exclude_genre`, `exclude_artist` | Keep these out of the pool |
| `years: [from, to]` | True first-release year range. Reissues are looked up on MusicBrainz, so this is slow the first time |
| `max_per_artist` | An artist may have this many cards. Extra cards must clear 150,000 listens. Same-artist cards are kept at least 8 cards apart |
| `min_listens` | The A-side needs this many ListenBrainz listens. `0` = no floor |
| `split_cards` | Songs by artists with only one song in the pool can share a card (two-artist split) |
| `main_max` | Cap on cards from the pool. The rest of the deck is filler |
| `filler` | `{genre, min_listens}` for what tops up a short deck. With no `filler`, the all-purpose mix fills it |

A recipe whose pool is short is topped up with filler, so every deck has 240 cards.

Add a deck: copy a recipe, change the fields, then run from `jukebox/`:

    python3 -I tools/build_decks.py --lookup

`--only=<id>` builds one recipe, `--report` prints the picks without writing, `--lookup` fetches popularity for artists
the cache has not seen (needs `LISTENBRAINZ_TOKEN` in `.env`).
