# Tabletop rules reference

The official Wizards of the Coast rules for MLB Showdown, condensed into one checkable spec, and
how this engine compares to each rule. Use it to answer "what does the real game do here?" and
"does the sim do the same?". It covers more than the code does on purpose: the engine is meant
to grow toward these rules, one optional rule at a time (see
[Adding a tabletop rule](#adding-a-tabletop-rule)).

> For how the engine is built, see [README.md](README.md). For a plain-language walkthrough of a
> season, see [SIMULATION_GUIDE.md](SIMULATION_GUIDE.md).

**Sources** (the original PDFs are not checked in):

| Source | What it covers |
|---|---|
| WOTC *MLB Showdown* 2004 rulebook (©2004, 20 pages) | Game play: basic, advanced and expert rules, plus team construction |
| WOTC *MLB Showdown DCI Floor Rules*, 2004 season, effective 2004-07-08 (§500–540) | Sanctioned tournaments: rosters, rotation, backups, rainouts, deck sizes, Limited and auction drafts |

The floor rules layer on top of the rulebook (§503: card text and game play still come from the
rulebook). Where the two disagree, see [Where the sources disagree](#where-the-sources-disagree).

### Status key

| Mark | Meaning |
|---|---|
| ✅ | The engine does this. |
| ⚙️ | A rule players choose in `GameRules` ([rules.py](rules.py)); the default noted. |
| 🎮 | Live games only: a call a person makes on the board (`live_game.py`). Season sims don't make it. |
| ⛔ | Not modeled, by product decision. Don't raise it as a bug. |
| ❗ | Differs from the rulebook, with no decision on record yet. |
| — | Not built (strategy cards, tournaments). |

**Notation:** d20 is one twenty-sided die. "Beats" means strictly greater. **Ties always go to the
runner or batter.**

---

## 1. Game play (2004 rulebook)

### Basic: pitch and swing

| Rule | Engine |
|---|---|
| Pitch: d20 + Control (+ modifiers). **Greater than** the batter's On-Base gives the pitcher the advantage; tied or lower, the batter. | ✅ |
| Swing: d20, read off the chart of whoever has the advantage. On-Base is not added. Below 1 counts as 1. | ✅ |
| The rulebook doesn't say what a swing above 20 does. | ✅ Our call: 2002–2005 and EXPANDED charts have their own slots above 20. 2000, 2001 and CLASSIC charts stop at 20, so anything higher is their last result (if 20 is an HR, so is 21). |
| A batting pitcher gets no pitch roll and always swings on the opposing pitcher's chart. | ⛔ Every game uses a DH, so pitchers never bat. |
| BB moves forced runners only. 1B: all runners +1. 2B: all +2. 3B and HR: everyone scores. PU, SO: runners hold. | ✅ |
| 1B+: a single, then before the next pitch the batter takes 2nd without a throw if it's open. | ✅ Our call on timing: after any pitching change, right before the pitch. |
| 2004 renamed the chart labels (Out(PU) → PU, Walk → BB, Single+ → 1B+, Homer → HR). They play the same. | ✅ |

### Advanced: setup and positions

| Rule | Engine |
|---|---|
| Home team at random. The home team rolls d20 for the rotation slot both teams use (1–5 = #1, 6–10 = #2, 11–15 = #3, 16–20 = #4). | Seasons follow their own schedule and rotation. Faceoffs and live games set up their own. |
| AL/NL (DH) follows the home team. | ⛔ Every game uses a DH. |
| Positions: P, C, 1B, 2B, 3B, SS, LF, CF, RF. OF covers LF/CF/RF; IF covers the four infield spots. "—" means DH or pinch hit only. | ✅ |
| A two-position card uses the number for the spot it plays; the two are never added. | ✅ |
| Catchers have Arm instead of Fielding. **Catchers and pitchers count as +0 Fielding.** | ✅ The IF and OF totals leave the catcher out. |
| All pitchers are Speed C (8). Speed letters matter only for strategy cards. | ✅ |
| The DH must be a full-cost player. A DH who takes the field ends the DH. | ⛔ Universal DH. |

### Advanced: ground balls and fly balls

| Rule | Engine |
|---|---|
| GB with 1st empty: the batter is out, and runners on 2nd and 3rd move up one with no throw. | ✅ |
| GB with a runner on 1st: that runner is out. Then d20 + **the four infielders' total Fielding**; if it beats the batter's Speed, a double play. | ✅ |
| No run scores on a play that makes the 3rd out. | ✅ |
| FB that isn't the 3rd out: runners on 2nd and 3rd may tag (extra-base rule). | ✅ Only 2nd and 3rd. The rulebook doesn't say whether a runner on 1st may tag; our call is that he can't. |
| SO and PU are plain outs. | ✅ |

### Advanced: extra bases

| Rule | Engine |
|---|---|
| After a 1B or 2B, a runner who ended on 2nd or 3rd may try for one more base. After a non-3rd-out FB, runners on 2nd and 3rd may try. | ✅ Advances happen only on FB, 1B, 1B+ and 2B (`Result.is_advanceable`). The batter is never sent. |
| **Every runner may go. The defense throws at one; the rest are safe.** | 🎮 Live games: the offense sends (`SEND`) and the defense picks (`THROW_AT`, `PlateAppearance._run_on_one_throw`). ⚙️ `runners_sent` where the sim manages, default one runner (trailing runner first); `all` is this rule. An autopilot side in a live game always sends one. |
| Target = runner's Speed, **+5 going home**, **+5 if there were 2 outs before the swing**. | ✅ |
| The throw: d20 + **total OF Fielding**. Beating the target is an out. | ✅ |
| A throw-out never cancels a run already scored on the play, even as the 3rd out. | ✅ |

> Rulebook example: 2 outs, a C(12) runner going to 3rd has a target of 17. The roll is 13, plus OF
> +5, for 18: he's out, and the runner who scored ahead of him still counts.

### Advanced: innings pitched (fatigue)

| Rule | Engine |
|---|---|
| Past his IP, a pitcher takes **−1 to the pitch total for each inning he has pitched in** beyond it (IP 6 in the 9th = −3). | ⚙️ `fatigue`. Live games default to `managed`: only clubs a person plays pay it, since the sim's manager pulls tired pitchers itself. Games the sim plays choose `always` or `off` (the default, except in leagues). The entry inning counts. House rule: ⚙️ `reliever_control_loss` can take more from relievers (−1 then −2, −2 or −3 an inning), default −1. |
| A pitcher who enters mid-inning is charged a full inning of IP. | ✅ |

### Advanced: substitutions

| Rule | Engine |
|---|---|
| Order at the start of each at-bat: offense may pinch hit; defense may change pitchers; if it did, the offense may pinch hit again (the only time one PH replaces another). | ✅ The offense's answer is a live-game `ANSWER_CHANGE` turn. |
| A replaced player can't come back. | ✅ |
| **A starter can come out only after the 4th inning, at 10+ runs allowed, or when a strategy card forces it.** | ⛔ The AI can pull a shelled starter in any inning: from 5 runs, later with a worn bullpen or a lopsided score (`starter_hook`), and a person may change pitchers any time. |
| A new pitcher must be a reliever or closer, never another starter. Closer and reliever differ only for strategy cards. | ✅ |
| A pinch hitter needn't play the old position, but the team must field a legal defense when it next takes the field. If it can't, it forfeits. | ✅ Live games ask for a legal defense (`SET_DEFENSE`, `DefenseRules` in [defense.py](defense.py)). When none exists the engine plays someone out of position instead of forfeiting. |
| A starting player bats once before anyone pinch hits for him. | ✅ |

### Advanced: icons

The expert rules don't use these. ⚙️ `icons`, default off ([icons.py](icons.py): `IconBook` tracks
uses, `IconPolicy` calls them for autopilot sides).

| Icon | Rule | Engine |
|---|---|---|
| K | Once per game, turn any result into SO after the swing. | ✅ |
| G | Once per game, +10 to his Fielding. Pitchers never get it. | ✅ |
| HR | Once per game, turn a 2B or 3B into an HR. | ✅ |
| V (MVP) | **Twice** per game, a player with it may reroll any **out** result. | ✅ For hitters. Rerolling an out never helps a pitcher, so his does nothing by default. ⚙️ `pitcher_v` is a house rule: he makes the batter reroll a hit or a walk, and either club may answer the new result. |
| SB | Once per game, steal an open base (not home) with no throw. | ✅ The sim's manager takes 2nd with it at the first chance, or 3rd with under 2 outs. A live game's autopilot side never calls it. |
| 20 | One pitch per inning, +3 Control, announced before the pitch. | ✅ |
| CY | After any 1-2-3 inning, +1 IP, no limit. **An inning with a DP isn't 1-2-3.** | ✅ |
| RP | Once per game, a reliever or closer gets +3 Control for one inning after the 6th. | ✅ |
| S | Once per game, turn a 1B or 1B+ into a 2B. | ✅ |
| R, RY | Only matter to strategy cards. | Do nothing. |

### Expert

| Rule | Engine |
|---|---|
| **Strategy deck**: 60 cards, at most 4 of a name. Draw 3 before the game, then each manager draws 1 whenever either team comes to bat. No two of one name in one at-bat. A card is discarded after the at-bat unless it says otherwise. No draws once the deck runs out. **The card wins any conflict with the rulebook.** Red cards on offense, blue on defense, utility either way; never between innings or between pitch and swing. | — Not built. The season sims' random roll nudges are a stand-in (⚙️ `random_roll_adjustments`, seasons only, on by default). |
| **Steals** (cards only; never home): the catcher rolls d20 + Arm, **+5 for a steal of 3rd**; beating the runner's Speed is an out. With two runners going, the defense picks one. | ⛔ By default the sim steals on its own, with a throw at the runner. ⚙️ `steal_rate` `cards` leaves only the 1B+ and the SB icon, this rule's closest match. 🎮 Live games: the offense calls `STEAL` and the defense picks the runner. |
| **Fielding check**: d20 + the named players' Fielding; 21 or more passes. | — Cards only. |
| **Bats and throws** matter only to strategy cards; no platoon effect on the charts. A switch hitter bats opposite the pitcher. | ⚙️ `platoon_roll_adjustment`, seasons only, default 0 (off). |
| **Expert IP**: a run is charged to whoever was pitching when that runner reached. **−1 IP per 3 runs charged**, right away, even mid-inning; IP can go below 0. | ✅ `SimPitcher.effective_ip` takes effect from the next pitch. House rules for relievers: ⚙️ `reliever_runs_per_ip` (default 3) and `reliever_walks_per_ip` (default never). |
| A reliever who pitched in 2 games in a row starts the next at IP 0. One game off restores him. | ⚙️ `reliever_days_in_a_row`, seasons only, default 0 (off). At 2 he sits the next day out; with `tired_relievers` at `pitch` he can pitch at IP 0 as here, once nobody rested is left. It counts days, not games. House rule: ⚙️ `reliever_over_ip_rest` sits him after going past his IP. |
| **IBB and sacrifice bunt**: the defense declares an IBB first, then the offense a bunt; either skips the pitch and swing. **2004 bunt: swing on the pitcher's chart. PU: the batter is out and runners hold. Anything else: the batter is out and every runner moves up 1.** No bunt with a runner on 3rd or after an IBB. (The glossary's older auto-success bunt is superseded.) | 🎮 Live-game calls (`Result.SAC`). ⚙️ `bunts_and_walks` has the sim call them late in close games, default off. |
| **1B out of position**: any non-pitcher may play 1B at **−1** Fielding, or **−2** with no position at all. | ✅ `SimPlayer.defense_for_position_slot`. Builders and the league drafter let any hitter fill 1B only (`getEligiblePositions`, `DraftCard.can_be_placed`). |
| A pinch runner goes in before the next batter. Defensive changes happen on taking the field or at a pitching change. A double switch puts the new players in any batting spots. Lineup legality is checked only on defense. | ✅ (`PINCH_RUN`, queued defensive changes). Double switch skipped: with a universal DH it changes nothing. |

**Expert at-bat sequence.** The defense decides first at each step. Steps 5, 7 and 9 go back and
forth until both managers pass in a row.

1. Offense pinch hits.
2. Defense changes pitchers; if it does, the offense may pinch hit again.
3. Defense may call an IBB.
4. Offense may call a bunt.
5. Cards played "before the pitch".
6. Pitch roll (none for a batting pitcher), then the swing. Neither happens after an IBB or bunt.
7. Cards played "on a result".
8. The result plays out.
9. Cards played "after a result".

### Team construction (rulebook)

| Rule | Engine |
|---|---|
| Exactly **25 players**, at most **5,000 points**, **exactly 4 starters**, at least 9 hitters. No duplicates. Every position filled; the DH full cost. Bench vs bullpen split is free. | Team Builder enforces its own roster settings (see the DCI section for how tournaments vary these). |
| **Backups**: extra hitters only (reliever prices already include the discount), at **1/5 cost**. **Before the 7th, a backup may only pinch hit for a pitcher and can't take the field; the home team may use one in the bottom of the 6th.** The glossary adds: no PH for the starter before the 5th. A backup may pinch run any time but still can't field early. | ⚙️ `backup_inning`, default 7. Where the sim manages, it only matters with `sim_substitutions` on (default off), which never starts before the 7th. Backups are the bench players bought at a discount (`bench_pts_multiplier` < 1), all or none per team. The home club may pinch hit with one in the bottom of the inning before. |
| Rotation: a fixed order wrapping from #4 to #1, no relievers. | ✅ |

---

## 2. Tournaments (DCI floor rules, 2004)

Nothing in this section is built yet. It's the reference for any tournament, auction-draft or
"official ruleset" feature.

### Formats (§501–505)

- **Constructed**: *Standard* = the 2003 and 2004 sets (Base, Trading Deadline, Pennant Run,
  promos). *Extended* = every 2000–2004 set and promo. Both use the Banned/Restricted/Errata list
  (not in this document).
- **Limited**: Sealed, Booster Draft, Rochester Draft, Auction Draft.
- New sets are legal on release day (Limited: at prereleases too). A re-released strategy card is
  legal in either version. Pre-2002 strategy cards mix with 2002+ ones only in opaque sleeves.
- At least 4 managers for a sanctioned event.

### Roster (§506, §523–524)

- Exactly **25**: **4 starters, 9 regulars, 12 backups or relievers**. At most **5,000 points**,
  counting everyone.
- **The rotation is ordered by point value, highest first; ties go alphabetically by last name.**
  Each starter always pitches in his own slot.
- Regulars fill C, 1B, 2B, SS, 3B, LF, CF and RF (plus DH). An OF-listed hitter qualifies at all
  three outfield spots.
- **Anyone may play 1B: −1 Fielding if not qualified there, −2 for a DH.** This applies to every
  tournament game, not just expert play.
- **Relievers always count at full value.**
- **Each extra hitter is listed one of two ways:**
  - *Backup hitter*, at 1/5 cost: **may pinch hit at any time**, but stays in after the 3rd out
    only if he entered after the 6th inning.
  - *Additional regular*, at full cost: may replace a starter at any time and stay in.
- Constructed: no duplicate players. The roster sheet lists each player's (discounted) value.

### League and DH (§507, §513)

- Each team declares AL or NL on its roster sheet, for the whole event. Any card may play for
  either.
- The coin-toss winner picks home or visitor. **The home team's league decides the DH**: AL = 9
  regulars; NL = 8 regulars and the starting pitcher bats.

### Running a game (§508, §511–518)

- One game per match by default; multi-game matches must be an odd number. 60 minutes is the
  suggested limit, plus 40 per extra game.
- Pregame, in order: home and visitor; note the scheduled starter; set the batting order; swap
  sideboard cards; shuffle, opponent shuffles or cuts, owner may cut once more; draw 3; play.
- **The rotation carries across the event's games** (round 1 = #1, round 2 = #2, …). A bye or an
  intentional draw counts as a complete game by the scheduled starter and rests the whole bullpen.
- Scoresheet: hitters' outs, strikeouts and bases each inning; each pitcher's IP and runs. **A
  manager without one treats every reliever as having pitched the last two games**, so the
  back-to-back reliever rule is enforced at events.
- **§516: a starter can't be removed before the 5th inning unless he's tired; a tired starter may
  come out right away.**
- IP-changing strategy cards stay on the table next to the pitcher.
- **Rainout (§518)**: when time runs out, finish the inning. After at least 5 innings the leader
  wins; a tie, or a game that didn't reach the 6th, is a draw. Single-elimination games play to a
  winner.
- Standings: win 3, draw 1, loss 0. Ties break by the organizer's handbook, then **run
  differential**.

### Strategy decks (§521–522, §531–532, §540)

- Constructed: **exactly 60**, plus an optional sideboard of **exactly 15**; **at most 4 of a card
  across both**. Swaps are one for one and only before a game. No looking at the sideboard during
  play.
- A deck is used once; the discard pile is never reshuffled.
- Limited: at least 30 cards. Sealed allows any number of copies, and unused cards are the
  sideboard (swaps needn't be one for one).

### Limited and drafts (§533–539)

- Duplicate players are allowed. **No backups: every hitter is a full-value regular.**
- An empty field position gets a **generic player who always hits off the pitcher's chart and has
  +0 defense**.
- Too few starters: in Sealed, the lowest-valued starter fills the empty slots, as a different
  pitcher each time; in drafts, the lowest-valued drafted starter is proxied (random among ties).
- Draft pack: 45 strategy and 15 player cards. Booster: 2 strategy and 7 player cards. Managers
  play only within their pod.
- **Auction draft**: pods of 4 with a table judge. The 88 player cards are sorted by position
  (starters and relievers apart, outfielders together), with 5 minutes to look them over. Managers
  nominate in turn. Bids go up by **10 points**. To bid you need an open slot the player fits, the
  points, and **10 points held back for each open slot still to fill**. A bid that would pass
  5,000 is rejected (the next-highest bidder gets him), and that manager stops until the others
  finish, then fills from what's left. Starters are drafted face down so everyone can count them;
  once every manager has 4, starters can be taken any time. AL or NL is declared after the
  auction. Suggested play: best of 3, or round-robin single games with total runs as the
  tiebreaker.

---

## Where the sources disagree

| Topic | Rulebook | DCI floor rules | Our call |
|---|---|---|---|
| Starter removal | After the 4th, 10+ runs, or a card | Not before the 5th unless tired | Neither: no limit (⛔). |
| Backups | Before the 7th: PH for a pitcher only, no fielding (home: bottom 6th) | PH any time; must leave at the 3rd out unless entered after the 6th | Players pick the inning backups may enter (`backup_inning`). "After the 6th" means from the 7th, not during the 6th. The "leaves at the 3rd out" version won't be modeled. |
| Backup vs full-cost bench | Implied per player | Chosen per player | Engine: one discount per team (`bench_pts_multiplier`). |
| Rotation slot | Home team rolls d20 | Fixed order, advancing each game of the event | Not built for tournaments. |
| Home team | Random | Coin-toss winner chooses | Not built. |

The floor rules also disagree with themselves:

- **Roster size.** §506 says "twenty positions" and the auction draft fills 4 + 9 + 7 = 20, but
  §506's counts and the change log say 25 (12 backups). It's leftover text from the 20-player rule
  of September 2003. **Decision:** tournaments let the organizer set a minimum and maximum roster
  size.
- **Rainout length.** The leader wins after "at least five innings", yet it's a draw if "the sixth
  inning was not reached". **Decision:** 5 full innings are enough, so the leader wins. A tie is still a draw.

## Product decisions

These are deliberate. Don't raise them as rule differences.

- **No starter-removal limits.** Not the rulebook's, not DCI's.
- **The sim steals on its own** by default. The rulebook allows steals only by card or the SB icon (`steal_rate`).
- **A DH in every game.** No NL rules, so pitchers never bat.
- **Back-to-back reliever rest is a choice** (`reliever_days_in_a_row`), off by default, though DCI enforces it.
- **Reliever rest counts days, not games**, so a team's day off rests its bullpen. In a round-robin league with an even
  number of teams everyone plays every day, so the two come out the same.
- **The extra-innings runner is a choice** (`extra_inning_runner`), off by default. It isn't in the rulebook: it's MLB's
  rule since 2020. He's charged to no pitcher, and a season's postseason never has him.
- **Icons are optional** and off by default. A pitcher's V (`pitcher_v`) is a house rule, also off by default.
- **Backups enter from an inning players choose** (above).
- **Tournaments set their own min/max roster size.**
- **Online rainout (planned, off by default):** a game is called when a player doesn't come back
  for a set number of real hours or days, not on a match clock. The score at that point settles
  it, by the §518 innings rule: once 5 full innings are played, the game is over and the leader wins.
- **`runners_sent` stays at one runner by default**, and a live game's autopilot side always sends one.
- **The home club may pinch hit with a backup in the bottom of the inning before `backup_inning`**, as the rulebook
  has it.

## Adding a tabletop rule

[rules.py](rules.py) is the one place a game's rules live. To add one:

1. Add a `GameRules` field whose **default reproduces today's behavior**, so stored games replay
   unchanged.
2. Read it in the engine through `game.rules` / `team.rules`.
3. To let players choose it, add `json_schema_extra=_choosable(...)`; the rules editor and the
   saved-rulesets routes pick it up from `GameRules.catalog()`.
4. Update this file: change the rule's mark to ⚙️ and name the field.
