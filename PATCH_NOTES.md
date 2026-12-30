# Showdown Bot Patch Notes

What's new in each Showdown Bot release, newest first.

## 4.5.5 Release — 2026 Showdown Recap
_Released 2026-12-29 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.5.5)_

This release focuses on the 2026 Showdown Recap, a first fictional player, and Team Builder improvements.

### 2026 Showdown Recap
Look back at your year on Showdown Bot, one slide at a time. Find it on the home page from December 31 through January 7.
- See your top player, favorite set, top clubs and decades, and your highest-point card
- Find out which of 8 builder types you are, like `Superfan`, `Time Traveler`, or `Perfectionist`
- Relive your year as a GM: teams built, seasons simulated, and your best season
- See what the whole community built, including the top players, sets, clubs, and eras
- Share your recap as an image, with your choice of featured card
- Your own recap covers cards built while signed in; everyone can see the community recap

### Fictional Players
- Pablo Sanchez from Backyard Baseball has arrived! Search for him in the Custom Card Builder and build his card in any set
- Build him as a `Hitter`, `Pitcher`, or `Two-Way` card

### Team Builder
- `Browse` can now feature sections of community teams built around a shared theme, like "30 for 30"
- Teams in a themed section show its tag, and tapping the tag on a team's page opens the rest of the section
- Drafting an infield or outfield spot now includes cards listed as `IF` or `OF`
- Challenge rules are clearer, like "No lefties" instead of "R/S bats"

### Bug Fixes
- Fixed filter menus closing without selecting anything when opened inside a slide-out panel
- Fixed headlines showing in the wrong font in Firefox
- Season simulations from the 1920s through 1940s no longer mix Negro Leagues games into the AL/NL schedule
- Fixed challenges limited to Negro Leagues players not recognizing eligible cards on your roster

---

## 4.5.3 Release — Card Overrides
_Released 2026-12-03 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.5.3)_

- New `Overrides` menu in the Custom Card Builder, under the player search
- Use `Type` to build any player as a `Hitter`, `Pitcher`, or `Two-Way` card, like Bartolo Colon's 2016 hitting card or a position player's mop-up innings
- Use `Team` to build a traded player's card from just one club's stats, like Max Scherzer's 2023 Rangers card, picking from the clubs he played for that season
- Typing "(Pitcher)" or "(TEX)" after a name still works: it moves into the `Overrides` menu for you
- Hitter and pitcher overrides on older seasons now load faster
- On two-way cards, the hitting/pitching switch in card details now sits right under the player's name

### Bug Fixes
- Two-way cards with a photo for only one side now show the default silhouette on the other side instead of leaving it empty
- Two-way cards now put a shared photo on the player's main role (Bartolo Colon's pitching side), not whichever side is worth more points
- Picking a type the player has no stats for (like Mike Trout as a pitcher) now explains what went wrong

---

## 4.5.2 Release — Two-Way Cards
_Released 2026-12-01 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.5.2)_

This release focuses on two-way player cards, putting them to work in Team Builder and Release Builder, and smoother card search filters.

### Two-Way Cards
Both hitter and pitcher charts on one image.
- Search a two-way season (like 2026 Ohtani) in the Custom Card Builder and pick `Two-Way`
- Custom design on every set: 2000-2005, Classic, and Expanded
- Player images are blended automatically for both sides, or create your own via the Google Drive integration
- Parallels and background styles work on two-way cards
- Two-way cards are marked with a new two-way badge everywhere they appear

### Card Explorer
- Two-way cards now show in search, next to the separate hitter and pitcher cards
- New `Two-Way?` filter to show only two-way cards, or leave them out
- Flip a card between `HIT` and `PITCH`, or swipe it on mobile
- Card details switch between `Hitting` and `Pitching` for every chart and stat
- Filter sections now collapse, with a `Popular` section up top and chips showing what you've changed in a closed section
- A new copy button next to a player's name copies their name, Baseball Reference ID, MLB ID, or the card image

### Team Builder
- Draft a two-way card into a lineup spot and a pitching spot at the same time
- Or draft just one side, like Ohtani as a hitter only
- New `Two-Way Discount` team setting: a points multiplier or a flat points discount for two-way cards
- Challenges always count a two-way card at its full points

### Release Builder
- New `Two-Way Players` setting: build one two-way card, or separate hitter and pitcher cards
- Set algorithm now pick fewer catchers by default, closer to the original sets

### Card Images
- The year box on 2000-2003 cards now matches the style of each set's own set number box
- Added option to color match the chart background for 2004/2005 sets.

### Bug Fixes
- Projected ERA and WHIP on pitcher cards are more accurate (WHIP no longer counts hit batters, and innings include outs on the bases)
- Pitchers now show games started next to their real stats
- Fixed stat highlights getting cut off on card images

---

## 4.5.1 Release — 2027 Offseason
_Released 2026-11-22 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.5.1)_

This release focuses on following the 2027 offseason, simulating next season before it starts, and upgrades to season simulation results.

### 2027 Offseason
Follow every trade and signing this winter, with each player's MLB Showdown card attached.
- Added a `Transactions` tab to `Seasons`, listing every trade, signing, free agent move, and waiver claim of the 2027 offseason
- Filter moves by team or type, or search by player or team name
- Each move shows the cards involved and their total points; prospects count for half their points, marked with `*`
- Added `Hot Stove` to the home page, showing the `Biggest` or `Latest` offseason moves
- Upcoming seasons are marked `(Upcoming)` in the season picker and open on `Transactions`
- `Projected standings` rank each club by the points of its current roster
- Open any card from a move to see its full chart and stats

### Season Simulations
- Simulate the 2027 season before Opening Day using 2026 cards on each club's current roster
- Clubs missing a position or enough pitchers get replacement-level fill-ins so every team can take the field
- `Return free agents` sends unsigned free agents back to their 2026 club
- `Sign free agents` lets you choose where unsigned free agents land
- A new `Offseason Moves` tab shows how traded and signed players performed for their new clubs
- See your team's season on the field view, with each player's sim OPS or ERA on their card
- `Run again` now starts from the same settings, takeover club, and free agent signings as the last run
- Past sims show how each season ended at a glance: `Champions`, `Pennant`, playoff seed, or whether you cleared the goal

### Release Builder
- Editions with rendered images now open on the `Images` tab
- Conditional style rules and filters can now match a card's icons, such as `R` for rookie seasons

### Bug Fixes
- Rookie of the Year eligibility now follows the season being simulated, not the card's season
- Relief pitchers win the sim Cy Young less often
- Challenge rules that apply to every card now show their label correctly
- Updated the `Privacy` page to explain what usage data the app records

---

## 4.5 Release — Release Builder
_Released 2026-11-12 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.5)_

This release focuses on the new Release Builder, new image parallels, comments, and a full visual refresh of Showdown Bot.

### Release Builder
Design your own MLB Showdown set from start to finish, then render every card, publish it, and share it. A release is your set, and editions are the sub-sets inside it, like a Base Set plus a Trading Deadline follow-up.
- Start from a WOTC base set template (2000–2005) that matches the original set's position mix, average points, and share of low-point cards, or start from `Custom`
- Build each edition in three steps: `Setup`, `Player Pool`, and `Review & Publish`
- A short tour walks you through your first build, and a built-in guide has tips for every step
- `Duplicate` an edition to reuse its setup and cards, including into a different Showdown set

#### Setup
- Choose the seasons, Showdown sets, and number of cards each edition draws from
- Use `Different Sets for Pitchers` to pull hitters and pitchers from separate Showdown sets
- Limit an edition to certain `Teams`, set a minimum number of cards per team, and keep players who are already in your other editions out
- Pick a `Stats Period` for the whole edition, with 1st and 2nd half shortcuts for trade deadline or second-half style sets
- Turn on `Variable Speed` for 2000 and 2001 hitters
- Set numbers are easier to assign by hand, with warnings for duplicate numbers and for cards from a different year than the rest of the edition

#### Player Pool
Fill an edition with the `Algorithm`, `Manual` search, or `Customs` you made in the Card Builder.
- The Algorithm builds a balanced set from point buckets and position targets you can adjust
- Priority weights (`Quality`, `Volume`, `Teams`, `PTS Fit`, `Career`) shift which players get picked first
- Force a player in or out with Manual Picks, and every run respects them
- Preview the Algorithm's picks before saving them, with a time estimate while it runs
- The `Summary` tab charts the pool by points, positions, command, speed, teams, and defense, and compares it against a WOTC base set
- The `Cutoff` tab shows the last players in, the closest calls left out, and why each one landed where they did
- Group, sort, and filter the pool by position, team, command, and more
- Tag cards, and use `Suggest foils` to pick about 15% of the set for foil treatment (you approve each pick)

#### Card Style & Images
- Set one `Card Style` for a whole edition, and still restyle single cards from their detail view
- Style rules restyle every card that matches a condition (like all Hall of Famers or one team) without editing each card
- Render every card image in the background with a progress bar, and keep working while they come in
- Images are flagged as out of date when you change a card or the style later
- See which players have a matching image in your connected Google Drive folder before you render
- Download an edition's images as a zip
- Card borders are hidden by default when browsing, with a `Show Border` toggle to see them

#### Publishing & Sharing
- The `Review & Publish` step checks the release before it goes live, sorting issues into must fix, check, and polish, each with a link to fix it
- Choose who can find a release: `Listed`, `Link only`, or `Only me`
- Editing a published release saves changes privately until you publish them as a new version with notes
- Visitors see version history, a "New in v2" summary, and `New` labels on recently added editions
- Cards you remove from a published edition stay on any teams that already use them
- Share a release or a single card with a short link that shows a preview image when posted
- Release links now include the owner's username, and links shared earlier (or before a username change) keep working
- `Remix` someone else's release to start your own from it, with credit back to the original (owners can turn this off)
- Mark a release `WIP` so people know more cards are coming, and downloads of its images ask you to confirm first since cards may still change
- Releases from Showdown Bot are marked `Official` and are grouped into themed collections on the Releases page

#### Browsing Releases
- The `Releases` page shows your releases, Official releases, and Community releases, with search and `Popular` and `New` sorting
- Like and save releases, and see view counts
- New releases now appear on the Home page
- Search published release cards in Explore with the `Release Cards` source

### Image Parallels
- New `Breakout` and `Booster` parallels, in the Card Builder and the Release Builder
- New `Parallel Coloring` option to color team-colored parallels separately from the rest of the image

### Comments
- Comment on releases and saved teams, with replies
- Owners can turn comments off

### Card Builder
- New `Normalizer` option blends a small sample (like a September call-up) toward a baseline such as replacement level, league average, or the player's career
- Postseason cards can be isolated to one `Round`: Wild Card, Division Series, LCS, or World Series
- World Series cards show that year's World Series logo
- New `Set Year` and `Set Number` options
- Bordered card images have a `Show Border` toggle in the card details

### New Look
Showdown Bot has a new look inspired by the original late-90s and early-2000s cards.
- New fonts, with bold condensed headlines and a cleaner body font
- Plate-style labels, pinstripe backdrops, and a home plate command badge throughout the app
- A silver light mode with better contrast in charts and card details
- Redesigned side menu and mobile nav bar
- Loading skeletons in place of spinners, and new empty-state messages
- Layouts fit better on short screens, iPad, and phones
- Animations respect your device's reduced motion setting
- An animated game reel on the Home page

### Also New
- Search boxes work from the keyboard: type then press `Enter` to pick the top result, and use the arrow keys or `Tab` to move through results
- Set a closer and rank your bullpen in a saved team's depth chart
- `Next Inning` button when replaying a simulated game

### Bug Fixes
- Fixed the set dropdown in Explore
- Fixed scrolling in the `Images` tab and the zip download popup on mobile
- Fixed text cut off on release tiles and card details
- Fixed the Discord link
- Fixed the points chart in the Release Builder `Summary` tab
- Fixed releases sometimes failing to load

---

## 4.43 Release — 2026 Card Balancing, Phase 4
_Released 2026-10-21 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.43)_

This release focuses on more accurate 2026 hitter charts in the 2003–2005 sets, more variety in unusual chart shapes, and a new batch of curated charts.

### 2026 Hitter Charts (2003–2005 Sets)
When the bot picks a hitter's OnBase and Outs, it scores every possible combination on how closely it matches the player's real stats. In the 2003–2005 sets, matching the player's estimated OnBase from using the WOTC linear scaling method was used to count for half of that score, so a chart could win even if its OPS was well above or below the player's real OPS.
- Matching estimated OnBase now counts for 30% of the score instead of 50%, and matching OPS counts for 30% instead of 10%
- Applies only to 2026+ cards. Cards from earlier seasons are unchanged
- About 1 in 10 hitters gets a new chart in each set (66 in 2003, 75 in 2004, and 71 in 2005, out of 659)
- On the cards that changed, the average gap to real OPS shrank from about .025 to under .010
- Fewer hitters are far off on OPS: cards missing by more than .030 dropped by 15–20% in each set
- Most changed cards lose a few points, because their old charts tended to overshoot the player's real OPS
- The trade-off: a hitter's OnBase can land slightly further from their estimate

| Player | Set | Real OPS | Old Chart | New Chart |
|---|---|---|---|---|
| Bryce Harper | 2004, 2005 | .865 | 12 OnBase / 6 Outs (.908 OPS) | 13 OnBase / 7 Outs (.872 OPS) |
| Randy Arozarena | 2004, 2005 | .865 | 12 OnBase / 6 Outs (.916 OPS) | 13 OnBase / 7 Outs (.869 OPS) |
| Junior Caminero | 2003 | .884 | 11 OnBase / 6 Outs (.907 OPS) | 11 OnBase / 7 Outs (.869 OPS) |
| Luke Keaschall | 2005 | .781 | 12 OnBase / 7 Outs (.737 OPS) | 11 OnBase / 4 Outs (.795 OPS) |
| Trevor Larnach | 2005 | .788 | 11 OnBase / 7 Outs (.747 OPS) | 10 OnBase / 5 Outs (.787 OPS) |

### Unusual Chart Shapes
Some charts use an unusual OnBase/Outs or Control/Outs combination, like a high OnBase with lots of outs. In the 2003 and later sets, the bot gives these charts a small accuracy penalty so they don't take over the set. For 2026 cards, that penalty is now lighter when the chart is otherwise very accurate.
- Hitters with an unusual but accurate chart are a bit more likely to get it as their default
- Pitchers get unusual Control/Outs charts more often when the rest of the chart matches well, adding more variety to the top of the pitching ranks

### Curated Charts
Added 13 new hand-picked 2026 charts. Each one shows a `Curated` badge and an explanation in the chart breakdown, and the other options are still available under `Chart Version`.
- **2000:** Colson Montgomery (also 2001), Max Muncy (ATH), Albert Suárez, Griffin Jax
- **2001:** Andrés Giménez (a rare 6 OnBase / 0 Outs chart), Foster Griffin
- **2002:** Michael Busch, Eugenio Suárez, Cam Schlittler
- **2003:** Fernando Tatis Jr., Vladimir Guerrero Jr.
- **2004, 2005, and Expanded:** Alex Vesia, Brent Headrick

---

## 4.42 Release — Google Drive Image Libraries
_Released 2026-10-08 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.42)_

This release focuses on using your own player images from Google Drive, the next round of 2026 card balancing, and a few fixes.

### Image Libraries
Link a Google Drive folder of your own player images, and cards with an automatic image will use them, with no more uploading an image for every card.
- Connect up to 5 Google Drive folders under `Image Libraries` on your `Account` page
- `Test connection` checks your folder and points out any images that don't follow the naming format
- Set the order libraries are searched; the built-in Showdown Bot library is always on the list
- Share a folder link with friends so they can connect your library too
- Cards now show where their player image came from (your library, the Showdown Bot library, an upload, or a link)
- The Custom Card Builder shows your `Image search order` with a quick link to manage it
- Added a [step-by-step setup guide](https://github.com/mgula57/mlb_showdown_card_bot/blob/master/docs/user_image_libraries/README.md), including a Photoshop template for images that fit every set

### 2026 Card Balancing
Phase 2 of the 2026 set adjustments is complete, with final adjustments targeted for October 15th.
- Rebalanced 2026 charts so simulated games play out more like real results, including slightly stronger pitchers in the 2003–2005 and `Expanded` sets
- 2026 hitters get a more realistic mix of home runs and doubles in the 2004, 2005, and `Expanded` sets
- First basemen now need more games at the position to earn plus defense on 2026 cards

### Bug Fixes
- Fixed some award winners not showing their card on the `Seasons` page when MLB lists the wrong position
- Fixed negative first base defense ratings on `Classic` and `Expanded` cards

---

## 4.41 Release — Guided Draft & 2026 Card Balancing
_Released 2026-10-04 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.41)_

This release focuses on a new Guided Draft mode in the Team Builder, a rebalance of every card set for 2026, and smoother Custom Card Builder workflows.

### Team Builder
- New `Guided` draft mode walks you through building a roster step by step, starting with your ace, a star hitter, and other core players before filling out the rest
- Each guided pick offers options sized to your remaining budget, with scarce lineup positions offered first
- Added a restart button to start a guided draft over
- Team settings now use a cleaner grid layout

### Card Balancing
- Balanced the 2000, 2001, 2002, 2003, 2004, 2005, `Classic`, and `Expanded` sets to better fit 2026 results
- Adjusted speed ratings for 2026 players to account for changes in stolen bases
- Some players now have a hand-picked chart chosen as the default when the most accurate chart isn't the most representative one. These cards show a `Curated` badge and a note on why in the chart breakdown, and other chart options remain available via `Chart Version`

### Custom Card Builder
- New button on a card's explore card detail screen to open that card in the Custom Card Builder and tweak it
- Smoother animations when the form opens and changes
- Updated the look of the set selection dropdowns and form sections
- Cards in lists now use a tighter, cleaner format

### Sims/Challenges
- The simulation progress screen now includes a guide to what's happening
- Challenges no longer accept teams containing original WOTC cards
- Challenges are now more strategic, with reduction of player pools to add more diversity.

### Bug Fixes
- Fixed the All-Star Game and Rainbow Foil options not working together
- Fixed the page jumping to the wrong spot when viewing a card on mobile
- Fixed blur staying on card details that were already loaded
- Fixed the set dropdown size and the clear button in search
- Fixed sorting of defensive positions
- Fixed color picker issues
- Fixed some players missing from rosters

---

## 4.4 Release — Team Builder & Season Simulator
_Released 2026-09-27 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.4)_

This release focuses on the brand new Team Builder, full-season simulations for any MLB season, a revamped live game experience, and upgrades to the Custom Card Builder and Explore.

### Team Builder
Draft your own MLB Showdown roster from any era, then put it to the test in a simulated season.
- Build a roster from any era with live points tracking and a running draft history
- `Autofill` completes your lineup, rotation, and bullpen in one click, favoring players with a full season of stats
- `Fits my roster` toggle hides cards you can't afford or don't have a spot for
- Set your lineup and depth chart on an interactive field view
- Set manager tendencies for your club, like how quickly to pull a tired starter
- Browse, like, and copy community teams and curated all-time teams from the `Browse` tab
- Your teams are organized in `My Teams`, including teams copied from others
- Works on mobile, with a slide-over panel for drafting

### Challenges
Rotating scenarios that test how well you can build and manage a team.
- New `Challenges` tab with limited-time scenarios, like hitting a target win total
- Each challenge sets its own rules, such as a points cap, eligible players, and roster minimums
- Leaderboards show the best managers for each challenge

### Season Simulator
Pick any MLB season on the `Seasons` page and hit `Simulate this season` to play it out start to finish.
- A brand new engine rolls the full 162-game schedule, plus the postseason
- `Take over a club` swaps one of your Team Builder teams in for a real club
- Start from today's real standings, or skip straight to the real postseason
- Optional injuries, trade deadline moves, and handedness matchups for extra realism
- Watch a live progress view while the season plays out
- Results include standings, a win percentage chart, league leaders, `Awards`, `Transactions`, and `League Stats`
- Compare how simulated stats stack up against what really happened
- Awards now include MVP, Cy Young, Rookie of the Year, Gold Glove, Silver Slugger, series MVPs, and pitching Triple Crowns
- New PTS+ rating shows how a team's card points compare to the rest of the league
- Past sims are saved in the `Sims` tab so you can revisit them
- A built-in guide explains how the simulator works

### Live Games
Follow any game pitch by pitch, or take over and let Showdown decide the rest.
- Replay games with play, pause, fast-forward, rewind, and adjustable playback speed
- Take over a game mid-way through and simulate the rest with Showdown cards
- Results stay hidden during a replay so you can play through it without spoilers
- Box scores now include home runs and pitcher wins, losses, and saves

### Seasons
- New `Awards` page for every past season: MVP, Cy Young, Gold Glove, Silver Slugger, and more
- Revamped team pages for browsing historical rosters, with year filters and all-time teams
- Standings now show each team's historical card points
- The game schedule is grouped by month and refreshes automatically

### Custom Card Builder
- New option to hide the split or date text on a card
- New option to pull small sample sizes toward replacement level for more realistic stats
- UI and animation updates

### Explore
- Flip between card sets right from a card's detail view
- New filters for card sets, and a redesigned browse menu

### Bug Fixes
- Fixed player search for names with a period (e.g. J.D. Martinez)
- Fixed players being counted twice in some simulated stat lines
- Fixed two-way players on historical rosters
- Fixed older teams not appearing due to changed team abbreviations
- Fixed sign-in sending you back to the home page
- Fixed drafting on mobile touch screens

---

## 4.3 Release — 2026 All-Star Game
_Released 2026-07-16 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.3)_

Adds 2026 All-Star Game design, available via the All-Star Game edition.

### Other Updates

- Add high-res versions of all historical all star games
- Add more variety to 2026+ pitcher charts
- Update 2026 avg stats
- Update side menu icons

---

## 4.2 Release — User Accounts
_Released 2026-06-16 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.2)_

Users can now sign up for a free Showdown Bot login to save settings, card history/images, and more across devices. Card Builder has been redesigned with Savant style percentiles and all new interactive breakdowns.

### Card Builder
- Sign in to save your custom card images
- Browse/search your creations in Gallery view
  - Combines multiple edits of a player + year into "stacks" for easier change tracking
- All surrounding card detail tables/graphs have been redesigned
  - Card vs Real: Add Savant style percentiles
  - Points Breakdown: Convert to bar chart
  - Chart Selection: Convert to bar chart, add KPI tiles
  - Baseline Opponent: Add chart representation
  - Outcome Probabilities: New breakdown that lets you quickly see card outcomes vs different Ctrl/Onbases or vs a specific Showdown Bot Card
  - WOTC Comps: Shows top WOTC cards that are most similar to your custom
- Add dedicated 'Showdown Style' selector that overrides the user's global default. Allows you to create cards across styles within the custom card editor without disrupting other tabs
- Change indexing for faster search

### Account Page
- Manage settings that apply across devices
- Sign-in with Google, Discord, or Email

### Explore
- 2026 Cards, updated daily
  - Shows WoW points trend to help you understand who's trending
- "Quick filter" presets available for all users
  - Current Season
  - Award Winners
  - HOF
- Create custom quick filter presets to quickly toggle to the cards you care about
- Improved sorting button
- Adjust width of Card Detail side window on desktop

### Home Page
- Add "Quick Nav" buttons on mobile for easier navigation to other tabs
- View recently created custom cards
- General spacing optimization

---

## 4.11 Release — 2026 Live Seasons
_Released 2026-04-22 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.11)_

This release focuses on Minor League card support, an enhanced live game companion, 2026 season tracking, and bug fixes stemming from the migration to MLB's API.

### Live Game Companion
The live game companion lets you follow any regular season game live using what you know best — MLB Showdown cards!
- Combines live MLB box score tracking with MLB Showdown cards
- Now uses 2026 cards that update live throughout the game
- Track which players rose or fell based on their performance
- Shows cards for the live pitcher vs. hitter matchup

### Season Tracking
Use the `Seasons` tab to follow standings, live games, rosters, and leaders with the context of MLB Showdown cards.
- Added a `Leaders` tab showing cards for live hitting and pitching leaders
- Updated the `Teams` tab to display live rosters and cards with PTS trends
- Added `Today's Games` on Showdown Bot's home page, letting users quickly view a banner of game box scores and WHIP/OPS leaders
- Improved load times

### MiLB Card Support
Added support for Minor League cards via the `League` dropdown in the _Customs_ tab.
- Supports all minor league stats available on MLB.com
- Some limitations apply compared to MLB data — see the README for details
- Coming soon:
  - MiLB team logos (currently shows a generic league logo)
  - Team/level filtering (e.g. AAA only)

### Bug Fixes
- Fixed handedness for pitchers with a different batting hand (MLB API only)
- Fixed player type overrides and two-way players (MLB API only)
- Enabled 2026 players in the search box

---

## 4.1 Release — Live WBC Content!
_Released 2026-03-10 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.1)_

The World Baseball Classic has arrived in Showdown Bot! This update adds several new WBC-themed features to celebrate the tournament.

### WBC-Themed Cards

You can now create World Baseball Classic cards for players participating in the tournament.
For 2026, WBC players from the following leagues are available:
- KBO
- NPB
- Minor Leagues
This allows you to see MLB Showdown cards for players in international or developmental leagues while they compete in the WBC.

### New Live WBC Tab
A brand new WBC tab has been added so you can follow the tournament in real time. From this tab you can:
- Track live games
- Check tournament standings
- Browse all WBC team rosters
- Search WBC cards across all countries

This update is designed to make it easier than ever to follow the WBC - using MLB Showdown cards!

---

## 4.01 Release — Home Page
_Released 2026-01-19 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.01)_

### Home Page
- New splash page to introduce users to Showdown Bot.
- **How to Play** now explains the core game mechanics, helping bring Showdown to new audiences.
- **Card of the Day:** A randomly selected card that rotates daily.
- **Trends:** Highlights trending cards from the past two weeks, most-created cards of all time, and curated spotlights tied to recent events.
- **FAQ:** Covers the most common user questions.

### Explore
- WOTC cards have been added to Explore.
  - Filter across all attributes from the original WOTC cards.
  - See which WOTC cards have the highest PTS value when processed through the Bot.
  - Errata cards are flagged, along with notes for special cases.
  - Real-life stats are included for context and tailored to expansions and unique scenarios (e.g., Mark McGwire 2001).
  - Users can now generate card images using original WOTC stats.
- When switching sets on desktop with Card Details open, the Bot will automatically reprocess the selected card in the new set.

#### Filters
- Updated UI.
- Added Hall of Fame (HOF) filter.

### Custom Cards
- Improved multi-year and career card generation for faster speed and greater reliability.
- Added WOTC All-Star Game templates (2002 Tan template and 2004 “Lines” design).

### Formula Updates
- Multi-season defense now uses a weighted average instead of a median.
- Reduced the number of small-sample 1B+2 defensive ratings by requiring at least 90 games played at 1B.

### Backend
- Migrated to a new database backend.
- Optimized data models to support future features and scaling.
- Added enhanced logging to better track usage patterns.
- Upgraded frontend packages.
- Laid the groundwork to remove dependency on Baseball-Reference for the 2026 season.

---

## 4.0 Release — New Frontend
_Released 2025-10-06 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v4.0.0)_

**Showdown Bot 4.0** introduces a complete visual and structural overhaul, making it easier than ever to explore, build, and customize your favorite cards and players.

### 🚀 Highlights
- Modern frontend framework for a faster, smoother experience
- Brand-new **Explore 2.0** with clean card previews and advanced filters
- Smarter, contextual **Custom Card Builder** search
- Collapsible sections and split-screen layout for easier customization

### Frontend
- Rebuilt on a modern framework that works seamlessly across all devices
- New side navigation for quick switching between **Explore** and **Customize** modes
- Consistent design language across all tabs
- Choose your Showdown set (e.g., *2001, 2005, Expanded*) once in the top-right — it applies across all tabs

### Explore 2.0
- Completely redesigned and now runs natively within Showdown Bot
- Clean, easy-to-read card previews matching **Classic** and **Expanded** designs
- Click any card to view the same detailed view used in the Custom Card Builder
- Filter by **real-world attributes** (e.g., PA, IP, team, league) or **Showdown stats** (e.g., Control/On-base, Speed)
- Quick search to instantly find players by name

### Custom Card Builder
- **Smarter Search:** Contextual search helps you find players faster, complete with player details and ranked results
- **Organized Sections:** Inputs are grouped into collapsible sections, making it easier to focus on the settings you care about; your preferences are saved across sessions
- **Split-Screen Layout:** On desktop, inputs and outputs are displayed side-by-side for a streamlined editing experience

---

## 3.9.5 Release — 2025 ASG Cards!
_Released 2025-07-15 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v3.9.5)_

### 2025 All Star Edition

Adds new custom designed all star game cards. Select `All-Star Game` edition for any 2025 card to try it yourself!

---

## 3.9.4 Release — Live Cards!
_Released 2025-05-26 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v3.9.4)_

### Live Cards

Using MLB's Realtime Stats API, Showdown Bot now has the ability to update cards in realtime. The Bot will display current game information and player statlines as well as the change in their card's points vs before the game.

### Player Trends

2 Graphs have been added to display _Career_ Trends and _In-Season_ Card Evolution. Users can quickly see weekly change in points next to the player's name. In-Season only available for 2020+ seasons, historical seasons will be backfilled in the coming weeks.

### Shuffle Button Filters

Shuffle Button now dynamically reduces sample based on user selections
- Year
  - Filters to only that season. Works with multiple season as well (ex: 2023-2024)
- Era
  - Filters to only seasons within era
- Edition (see below for requirements)
  - Cooperstown Collection: Only players in the Hall of Fame
  - Super Season: Must either be an all star or meet bWAR requirement.
  - All Star Game: Must be an all star
  - Rookie Season: Must be a rookie

The loading indicator will display to the user what the parameters of their shuffle are.

### Defense

An analysis was conducted in order to ensure defense is consistently handled across eras and shortened seasons.
- All defense is normalized to be per 150 games
  - Boosts defense for shortened seasons like 1994
- Implement slight tweaks to increase accuracy vs original WOTC
- Update small sample sizes and mid-season defense calculations to be more flexible

### Adjustable Outer Glow

Users can adjust the glow or shadow around players (where applicable). Options are 2x or 3x the default glow/shadow.

### UI Updates

- Add loading indicator to top right, allowing user to make edits for next card while processing
- Change default/blank image to match set's template
- Updated Showdown Bot Logo
- Misc Small Tweaks and Optimizations

### Team Logos

- Add 75+ historical logos
- Correct 15+ logo year ranges

### Set Specific Changes

2000/2001
- Fix stat highlights being cut off when expansion is shown

2002
- Update Super Season Text Font

2003
- Update Super Season Text Font

2004/2005
- Change Super Season Ellipse Locations
- Update Super Season Text Font

CLASSIC/EXPANDED
- Fix nationality cards not showing chart gradient

### Explore
- Add ability to filter players by whether they have an automated image

### Bug Fixes
- Use Bing instead of Google for Indexing
  - Google now blocks all Bot requests
  - Helps reduce errors on Rookies

### Code Enhancements
- Increase bulk card creation speed
- Store historical game log and postseason data for quicker access

---

## 3.9.3 Release — Quality of Life Improvements
_Released 2024-11-25 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v3.9.3)_

This update includes a few minor updates that improve the user experience and card creation process

- Auto populate form inputs based on last card created on page load
- Redesign stat highlight visuals to be customized per set
- Remove constraints on stat highlight categories and add ranking system to prioritize
- Auto fill width of highlights container with player stats
- Programmatically apply glow and drop shadow on images
- Make name font size adjustment more dynamic
- Order defensive positions based on games played
- Fix Multi-Year cards for players that skipped years
- Handle new pitcher enhanced tables on bref
- Use weighted avg for cross year OPS based on games
- Handle lighter colors on CLASSIC/EXPANDED Super Season text

---

## 3.9.2 Release — Formula Enhancements
_Released 2024-10-29 · [GitHub release](https://github.com/mgula57/mlb_showdown_card_bot/releases/tag/v3.9.2)_

### Formula Updates

**Dynamic Command/Out Selection**
  - Remove hard coded list of command/out combinations, allowing the possibility for any command/out.
  - Manage frequency of "Outlier" charts by slightly reducing their accuracy
    - "Boost" mechanism will nullify this reduction if accuracy > 99%
  - Update match accuracy weights between `obp`, `slg`, and `ops`
  - Add `Command Estimation` category

**Year to Year Automatic Adjustments**
  - Cards now use year to year averages instead of era wide averages to buff/nerf cards to replicate that year's run scoring environment
  - Increases accuracy of cards in a simulation environment
  - Reduces maintenance of 3500+ lines of code

**Add Post-calculation Chart Adjustments**
   - After the first pass at creating a chart, the Bot will check projections and see if it is under/overrating the card due to rounding.
   - If it detects the ability to make SLG/OPS more accurate, it will identify the SLG category that is least accurate between 2B/3B/HR and will add or remove a value.

**Stronger Expanded Pitching Charts**
  - WOTC weights result in too much offense when simulating an entire season
  - Make baseline opponent batter slightly stronger (causing better pitcher charts) to get accurate simulation results
  - Will usually result in 1+ Out or Tier difference for pitchers

**Chart Calculations**
  - Improve allocation logic for 21+ Expanded Slots
    - Slightly reduce slot values for 1-20 slots
      - Ex: Instead of 1.0, use 0.975
    - Assign remaining slot values to 21+ results
      - Example:
         - If 1-20 slots are worth 0.975 each the total from 1-20 is 19.5
         - The remaining 0.5 slots would be allocated across 21-30 slots
    - Benefits:
      - Creates better estimations vs real stat
      - Allows for more chart variety
      - Accounts for strategy card use
  - Change the way chart values are populated
    - Add `Pct` fill method for outs (in some sets). Distributes chart values by multiplying total chart slots by real percent of total. Ignores opponent chart.
      - Ex: 30% of a hitter's real life outs happen via groundballs. If the player has 6 outs on their chart, 1.8 (rounded to 2) would be assigned `GB`.
  - Update baseline opponents for each set

**Speed Updates**
  - For players post 2016 with a SB/400 PA of 21+, change speed metric weighting from `75% SB / 25 % SPRINT SPEED` to `80% SB / 20% SPRINT SPEED`
  - Also change SB Speed requirement from 21 to 19.

**Points Updates**
  - Increase Points consistency and accuracy vs WOTC
    - Remove WOTC point outliers from testing
  - Change points decay method from complicated exponential logic to linear
    - Ex: In some sets, points over 500 cost 75% of normal

**Defense Updates**
  - Cap small sample size defense
  - Give any player that played all 4 infield positions in a season `IF` eligibility
    - Add ability to get `IF+2`
  - Add LF/RF eligibility for all CF in CLASSIC/EXPANDED sets

**Misc**
  - Add mechanism to change baseline opponent between relievers and starters for some sets
  - Reduce Size of Team Logo for 2004/2005 sets
  - Fix issue with mid-season team overrides
  - Add games played to stat highlights

### Website
- Add more detailed breakdowns to website
    - `Diff` column on stats
    - `Percentile` column on points
    - `OPS` and `Notes` on chart
- Explore Updates
  - Add 2024 stats
  - Add filter to see "Outlier" charts
  - Add ability to search specific Command Out combinations (ex: '5-17')
  - Fix filtering of Icons
- Fix fonts not showing correctly on Windows
- Update padding on smaller screen sizes
