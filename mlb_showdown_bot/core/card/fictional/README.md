# Fictional players

Made-up characters that can be built in the Custom Card Builder. Their stats come from here, so they
never touch Baseball Reference, the MLB API or the archive.

## Add a player

Add `players/{name}.json` (copy `pablo_sanchez.json`):

- `id`: `fict_` plus lowercase letters, numbers and underscores. No hyphens, and it can't contain or be
  contained in another player's id, since images are matched on it.
- `universe`: the game, show or book. Searching it lists everyone from it.
- `team`: the name of a file in `teams/`.
- `seasons`: per year, a `hitting` stat line, a `pitching` one, or both for a two-way player (searchable as
  Two-Way, Hitter or Pitcher; Auto builds the hitting card). A hitter needs at least `hand`, `G`, `PA`, `AB`,
  `H`, `2B`, `3B`, `HR`, `BB`, `SO`, `SB` and `positions`. A pitcher's counting stats are what opponents hit
  against him, plus `IP`, `G`, `GS`, `W`, `SV` and `positions: {"P": ...}`. AVG/OBP/SLG are worked out from
  the counting stats.
- `accolades` (optional, per season): short lines from the character's story that stand in for real awards on
  Super Season cards, best first. 2004/2005 fit 16, 15 and 11 characters per line, so include short ones.

- `two_way_photo_framing` (optional): per set, the set whose photo crop two-way cards use instead, e.g.
  `{"2001": "2000"}` zooms out on 2001 when a character's head is too big for its tighter crop.

## Add a club and logo

Add `teams/{team}.json` with its name, abbreviation, colors and `logo`, then drop the art in `team_logos/`:

- `{logo}.png`: square, transparent background, 1000x1000 like the real logos.
- `{logo}-A.png` (optional): the alternate used on 2004 and later sets.

Until a logo is added the card shows the MLB logo.

On 2000/2001 the logo also sits large in the card background. To tune it like a real wide logo, set
`background_logo` per set, e.g. `{"2001": {"size": 1000, "offset": [-180, -130]}}` (the Diamondbacks' ARI-1).

## Add player images

Put them in the Showdown Bot image folder on Google Drive, or a folder connected in Account settings, with the
player's id in the name:

    CUT-1997-Sanchez-(fict_pablo_sanchez)-(MLB).png
    BG-1997-Sanchez-(fict_pablo_sanchez)-(MLB).png

Then run `python tests/test_fictional_players.py`.
