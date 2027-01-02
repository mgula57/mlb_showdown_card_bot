from typing import Optional

from pydantic import BaseModel

from ..card.team_builder.team import CardSource
from ..shared.player_position import PlayerSubType, PlayerType
from .models import PostseasonRound, SeasonSimulationResult
from .reporting import HITTER_CATEGORIES, PITCHER_CATEGORIES
from .stats import SimStatLine, StatCategory, Stats, builder_sim_id, real_card_id


class AwardWinner(BaseModel):
    category: str            # "MVP" | "CY_YOUNG" | "ROY" | "SILVER_SLUGGER"
    league: str
    position: Optional[str] = None   # SILVER SLUGGER ONLY
    value: float                     # THE DECIDING METRIC, FOR SORTING
    value_label: str                 # FORMATTED FOR DISPLAY, E.G. "2.87 ERA"
    player: SimStatLine


class SeriesMVP(BaseModel):
    """Most valuable player of one postseason series (LCS or World Series). Always drawn from the
    winning club. `player.stats` are that player's line over the series itself, not the season."""

    round: str                       # PostseasonRound.value: "CS" | "WS"
    league: Optional[str] = None     # "AL" / "NL" FOR AN LCS, None FOR THE WORLD SERIES
    team: str                        # WINNING TEAM SCHEDULE KEY
    value: float                     # RUNS ABOVE AVERAGE OVER THE SERIES, FOR SORTING
    value_label: str                 # E.G. "3 HR, 8 RBI" | "2-0, 1.42 ERA"
    player: SimStatLine


class SeasonAwards(BaseModel):
    mvp: list[AwardWinner] = []
    cy_young: list[AwardWinner] = []
    rookie_of_year: list[AwardWinner] = []
    silver_sluggers: list[AwardWinner] = []
    series_mvps: list[SeriesMVP] = []


class AwardsBuilder:
    """Computes end-of-season awards from a finished season's full player pool - one set per
    league, mirroring how the real awards are split.

    None of these are the real voting criteria (there are no all-star ballots or beat-writer
    votes in the sim), so each category picks a single deciding stat already materialized
    elsewhere in the pipeline:
      - MVP: wRC+ weighted by playing time, with small bumps for defensive value and net base
        stealing. Hitters only - wRC+ has no pitcher equivalent.
      - Cy Young: runs saved versus the league-average ERA and WHIP, scaled by innings pitched (see
        `_cy_young_score`). A pure ERA race would hand the award to any reliever who ran a tiny
        sample of scoreless innings - weighting by IP means a reliever has to be truly
        exceptional (elite ERA AND a heavy workload for the role) to beat a workhorse starter,
        and a reliever's score is further discounted so an RP Cy Young stays rare.
      - Rookie of the Year: reuses the MVP score for rookie hitters and the Cy Young score for
        rookie pitchers, then picks whichever rookie ranks higher by percentile within their own
        type's full qualified pool - i.e. "how dominant were you relative to your peers,"
        which is comparable across hitters and pitchers even though the raw scores aren't.
        Best-effort - the card's `is_rookie` flag is only reliably populated for MLB-API-sourced
        seasons (2026+), so a league with nobody flagged simply has no RoY rather than a guessed
        one.
      - Silver Slugger: highest OPS per position, one per league, and at most one per player. The
        card's own primary position never distinguishes LF from RF - both print as the combined
        `LF/RF` position (see `Position.is_valid_in_game`) - so the two are split by which of the
        two positions a player actually logged more plate appearances at this season
        (`Stats.positions_played`, the `PositionSlot` each plate appearance was actually fielded
        from). DH is widened past the card's own position the same way: anyone whose season was
        majority-DH by plate appearances qualifies, not just a card whose own primary position is
        DH. A player eligible at two slots that way (his carded position plus a majority-DH
        season) wins only the earlier, more natural one - the other slot falls to the next-best
        bat.
    """

    _SILVER_SLUGGER_POSITIONS = ['C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH']
    _DEFENSE_BOOST_PER_POINT = 0.01     # EACH +1 CARD DEFENSE RATING NUDGES MVP SCORE UP 1%
    _NET_SB_BOOST_PER_STEAL = 0.001     # EACH NET STOLEN BASE (SB - CS) NUDGES MVP SCORE UP 0.1%
    _CY_YOUNG_RELIEVER_WEIGHT = 0.6     # RELIEVER RUNS SAVED COUNT 60% - KEEPS RP CY YOUNGS RARE (SEE `_cy_young_score`)
    _CY_YOUNG_WHIP_WEIGHT = 0.3         # SHARE OF THE CY YOUNG SCORE THAT COMES FROM WHIP - THE REST IS ERA
    _DH_PA_MAJORITY_THRESHOLD = 0.5    # SHARE OF SEASON PAs AT DH NEEDED TO QUALIFY WITHOUT A DH-CARDED POSITION

    def __init__(self, result: SeasonSimulationResult) -> None:
        self.result = result

    # ------------------------------------------------------------------
    # LEAGUE / QUALIFICATION
    # ------------------------------------------------------------------

    @property
    def _team_leagues(self) -> dict[str, str]:
        return {
            record.name: record.league
            for records in self.result.standings.divisions.values()
            for record in records
            if record.league
        }

    @property
    def leagues(self) -> list[str]:
        return sorted(set(self._team_leagues.values()))

    @property
    def _takeover_player_leagues(self) -> dict[str, str]:
        """Player id -> league, for a takeover roster's own players.

        Statlines report the builder team's own abbreviation rather than the replaced club's
        schedule key (see `SimTeam.from_builder_team`), so `_team_leagues.get(s.team)` never
        finds them. Resolve by roster membership instead, mirroring
        `SeasonSummaryBuilder.roster_player_ids`.
        """
        takeover_team = self.result.config.takeover_team
        replaced_abbr = self.result.config.takeover_replaces_abbr
        if takeover_team is None or replaced_abbr is None:
            return {}
        league = self._team_leagues.get(replaced_abbr)
        if league is None:
            return {}
        return {builder_sim_id(replaced_abbr, slot.card_id): league for slot in takeover_team.roster}

    def _players_in_league(self, league: str, player_type: PlayerType) -> list[Stats]:
        team_leagues = self._team_leagues
        takeover_leagues = self._takeover_player_leagues
        return [
            s for s in self.result.player_stats
            if s.player_type == player_type and (takeover_leagues.get(s.id) or team_leagues.get(s.team)) == league
        ]

    def _qualified_hitters(self, league: str) -> list[Stats]:
        return [s for s in self._players_in_league(league, PlayerType.HITTER) if s.stat(StatCategory.PA) >= self.result.stats_min_pa]

    def _qualified_pitchers(self, league: str) -> list[Stats]:
        starters = [
            s for s in self._players_in_league(league, PlayerType.PITCHER)
            if s.player_sub_type == PlayerSubType.STARTING_PITCHER and s.stat(StatCategory.IP) >= self.result.stats_min_ip
        ]
        relievers = [
            s for s in self._players_in_league(league, PlayerType.PITCHER)
            if s.player_sub_type == PlayerSubType.RELIEF_PITCHER and s.stat(StatCategory.IP) >= self.result.stats_min_ip_rp
        ]
        return starters + relievers

    # ------------------------------------------------------------------
    # STATLINE MATERIALIZATION
    # ------------------------------------------------------------------

    def _line(self, stats: Stats, player_type: PlayerType) -> SimStatLine:
        return SimStatLine.build(
            stats=stats,
            categories=HITTER_CATEGORIES if player_type == PlayerType.HITTER else PITCHER_CATEGORIES,
            league_stats=self.result.league_totals.get(player_type.value),
            woba_weights=self.result.woba_weights,
            card_source=self.result.config.card_sources.get(real_card_id(stats.id), CardSource.BOT.value),
        )

    @property
    def _playing_time_denominator(self) -> int:
        """Games per club that MVP playing time is measured against.

        Uses the per-team game count (e.g. 162), not `schedule_length`, which counts every game
        league-wide (e.g. 2430) and would shrink every score by the same ~1/15 factor.

        A `merge_real_stats` resume's stat lines cover the whole regular season (real portion +
        simulated remainder), so they're measured against the full schedule - the same reasoning
        `Season._build_result` uses for its qualifying thresholds. That's also what keeps a
        postseason-only resume working at all: it simulates zero regular-season games, so its
        `schedule_length` is 0 and would zero out every MVP score, leaving the award to whoever
        happens to be listed first.
        """
        result = self.result
        config = result.config
        if config.resume_from_real_season and config.merge_real_stats:
            return result.original_games_per_team or result.games_per_team or result.original_schedule_length or result.schedule_length
        return result.games_per_team or result.schedule_length

    def _mvp_score(self, stats: Stats) -> float:
        league_stats = self.result.league_totals.get(PlayerType.HITTER.value)
        wrc_plus = stats.stat(StatCategory.wRC_PLUS, league_stats=league_stats, woba_weights=self.result.woba_weights)
        games = stats.stat(StatCategory.G)
        denominator = self._playing_time_denominator
        playing_time_pct = (games / denominator) if denominator else 0
        net_steals = stats.stat(StatCategory.SB) - stats.stat(StatCategory.CS)
        defense_bonus = self._DEFENSE_BOOST_PER_POINT * stats.defense
        baserunning_bonus = self._NET_SB_BOOST_PER_STEAL * net_steals
        return wrc_plus * playing_time_pct * (1 + defense_bonus + baserunning_bonus)

    def _cy_young_score(self, stats: Stats) -> float:
        """Runs saved versus a league-average pitcher, scaled by innings pitched.

        Plain ERA rewards a reliever's small sample as much as a starter's full workload -
        (league ERA - ERA) * (IP / 9) is the earned runs they saved versus a league-average
        pitcher who threw exactly as many innings, so a short, dominant relief season only
        outscores a good, deep starting season if it's truly special.

        WHIP counts for `_CY_YOUNG_WHIP_WEIGHT` of that, as the ERA a pitcher's baserunners would
        usually lead to: 20% fewer than the league's is worth an ERA 20% under it. That puts both
        in runs, and favors the pitcher who kept the bases empty over one who got out of jams.

        A reliever's runs saved are further discounted by `_CY_YOUNG_RELIEVER_WEIGHT`. Sim bullpens
        routinely hand elite relievers 100-140 IP, and undiscounted they won about half of the 2027
        Cy Youngs - real voters almost never pick a reliever. At 0.6 a reliever has to save ~1.67x
        the runs of the league's best starter to win.
        """
        league_stats = self.result.league_totals.get(PlayerType.PITCHER.value)
        league_era = league_stats.era if league_stats else 0.0
        if league_era <= 0:
            return -stats.era
        league_whip = league_stats.whip
        whip_era = league_era * stats.whip / league_whip if league_whip > 0 else stats.era
        blended_era = (1 - self._CY_YOUNG_WHIP_WEIGHT) * stats.era + self._CY_YOUNG_WHIP_WEIGHT * whip_era
        ip = stats.stat(StatCategory.IP)
        runs_saved = (league_era - blended_era) * (ip / 9)
        if stats.player_sub_type == PlayerSubType.RELIEF_PITCHER and runs_saved > 0:
            runs_saved *= self._CY_YOUNG_RELIEVER_WEIGHT
        return runs_saved

    @staticmethod
    def _percentile_rank(value: float, population: list[float]) -> float:
        """Fraction of `population` that `value` meets or beats - a unitless [0, 1] score that
        lets MVP-scale and Cy-Young-scale numbers be compared on equal footing for RoY."""
        if not population:
            return 0.0
        return sum(1 for v in population if v <= value) / len(population)

    # ------------------------------------------------------------------
    # CATEGORIES
    # ------------------------------------------------------------------

    def mvp(self) -> list[AwardWinner]:
        winners = []
        for league in self.leagues:
            candidates = self._qualified_hitters(league)
            if not candidates:
                continue
            best = max(candidates, key=self._mvp_score)
            score = self._mvp_score(best)
            winners.append(AwardWinner(
                category='MVP', league=league, value=round(score, 1),
                value_label=f"{round(score)} MVP score",
                player=self._line(best, PlayerType.HITTER),
            ))
        return winners

    def cy_young(self) -> list[AwardWinner]:
        winners = []
        for league in self.leagues:
            candidates = self._qualified_pitchers(league)
            if not candidates:
                continue
            best = max(candidates, key=self._cy_young_score)
            ip = best.stat(StatCategory.IP)
            winners.append(AwardWinner(
                category='CY_YOUNG', league=league, value=round(self._cy_young_score(best), 1),
                value_label=f"{best.era:.2f} ERA, {best.whip:.2f} WHIP, {ip:.0f} IP",
                player=self._line(best, PlayerType.PITCHER),
            ))
        return winners

    def rookie_of_year(self) -> list[AwardWinner]:
        winners = []
        for league in self.leagues:
            all_hitters = self._qualified_hitters(league)
            all_pitchers = self._qualified_pitchers(league)
            rookie_hitters = [s for s in all_hitters if s.is_rookie]
            rookie_pitchers = [s for s in all_pitchers if s.is_rookie]
            if not rookie_hitters and not rookie_pitchers:
                continue  # BEST EFFORT - OMITTED WHEN THE SEASON NEVER POPULATED is_rookie

            candidates = []
            if rookie_hitters:
                best_hitter = max(rookie_hitters, key=self._mvp_score)
                score = self._mvp_score(best_hitter)
                percentile = self._percentile_rank(score, [self._mvp_score(s) for s in all_hitters])
                candidates.append((percentile, best_hitter, score, f"{round(score)} MVP score"))
            if rookie_pitchers:
                best_pitcher = max(rookie_pitchers, key=self._cy_young_score)
                score = self._cy_young_score(best_pitcher)
                percentile = self._percentile_rank(score, [self._cy_young_score(s) for s in all_pitchers])
                candidates.append((percentile, best_pitcher, score, f"{best_pitcher.era:.2f} ERA, {best_pitcher.whip:.2f} WHIP, {best_pitcher.stat(StatCategory.IP):.0f} IP"))

            _, best, score, label = max(candidates, key=lambda c: c[0])
            winners.append(AwardWinner(
                category='ROY', league=league, value=round(score, 1),
                value_label=label,
                player=self._line(best, best.player_type),
            ))
        return winners

    def _silver_slugger_candidates(self, candidates: list[Stats], position: str) -> list[Stats]:
        """Candidates for one Silver Slugger slot.

        Every infield/catcher slot matches the card's own primary position, same as always. LF
        and RF share one card position ('LF/RF') - split by whichever position a player actually
        logged more plate appearances at this season. DH is widened past the card's own position
        to anyone who spent the majority of their plate appearances at DH this season, since a
        team's actual DH usage in a sim season doesn't always match a card's real-life-derived
        primary position.
        """
        if position in ('LF', 'RF'):
            outfield = [s for s in candidates if s.position == 'LF/RF']
            lf_pa = lambda s: s.positions_played.get('LF', 0)
            rf_pa = lambda s: s.positions_played.get('RF', 0)
            if position == 'LF':
                return [s for s in outfield if lf_pa(s) >= rf_pa(s)]
            return [s for s in outfield if rf_pa(s) > lf_pa(s)]
        if position == 'DH':
            return [
                s for s in candidates
                if s.position == 'DH' or (
                    s.stat(StatCategory.PA) > 0
                    and s.positions_played.get('DH', 0) / s.stat(StatCategory.PA) > self._DH_PA_MAJORITY_THRESHOLD
                )
            ]
        return [s for s in candidates if s.position == position]

    def silver_sluggers(self) -> list[AwardWinner]:
        winners = []
        for league in self.leagues:
            candidates = self._qualified_hitters(league)
            # POSITIONS ARE WALKED IN `_SILVER_SLUGGER_POSITIONS` ORDER (DH LAST), SO A PLAYER
            # ELIGIBLE AT TWO SLOTS TAKES THE EARLIER ONE AND IS SKIPPED FOR THE LATER.
            won_ids: set[str] = set()
            for position in self._SILVER_SLUGGER_POSITIONS:
                at_position = [s for s in self._silver_slugger_candidates(candidates, position) if s.id not in won_ids]
                if not at_position:
                    continue
                best = max(at_position, key=lambda s: s.ops)
                won_ids.add(best.id)
                winners.append(AwardWinner(
                    category='SILVER_SLUGGER', league=league, position=position, value=best.ops,
                    value_label=f"{best.ops:.3f} OPS",
                    player=self._line(best, PlayerType.HITTER),
                ))
        return winners

    # ------------------------------------------------------------------
    # POSTSEASON SERIES MVP
    # ------------------------------------------------------------------

    # HITTER COUNTING-STAT NUDGES, IN RUNS. MVP VOTERS REWARD THE BIG MOMENTS (HR, RBI) BEYOND
    # WHAT wRAA CREDITS. TUNED OVER 80 SIMULATED 2026 POSTSEASONS (240 LCS/WS SERIES): PURE
    # wRAA VS RUNS SAVED (PLUS THE OLD HALF-RUN W/SV BONUS) HANDED PITCHERS ~63% OF MVPS; THESE
    # WEIGHTS WITH NO W/SV BONUS LAND AT ~1/3 - STILL MORE ARMS THAN RECENT REAL VOTING (~20-25%).
    _SERIES_MVP_RUNS_PER_HR = 0.25
    _SERIES_MVP_RUNS_PER_RBI = 0.1

    def _series_value(self, stats: Stats) -> float:
        """A series performance in runs above average, comparable across bats and arms.

        Hitters: `wRAA` - weighted runs created above a league-average bat over the same PAs -
        plus a small nudge per HR and RBI (see `_SERIES_MVP_RUNS_PER_HR`).
        Pitchers: earned runs prevented versus a league-average arm over the same innings,
        `(league ERA - ERA) * IP / 9`. No extra credit for wins/saves - those runs are already
        counted in runs saved, and the double count skewed MVPs heavily toward pitchers.
        """
        if stats.player_type == PlayerType.PITCHER:
            league = self.result.league_totals.get(PlayerType.PITCHER.value)
            league_era = league.era if league and league.era > 0 else 4.50
            ip = stats.stat(StatCategory.IP)
            return (league_era - stats.era) * (ip / 9) if ip > 0 else 0.0
        wraa = stats.wRAA(
            league_stats=self.result.league_totals.get(PlayerType.HITTER.value),
            weights=self.result.woba_weights,
        )
        return (
            wraa
            + self._SERIES_MVP_RUNS_PER_HR * stats.stat(StatCategory.HOMERUNS)
            + self._SERIES_MVP_RUNS_PER_RBI * stats.stat(StatCategory.RBI)
        )

    @staticmethod
    def _series_value_label(stats: Stats) -> str:
        if stats.player_type == PlayerType.PITCHER:
            wins, losses, saves = (int(stats.stat(c)) for c in (StatCategory.WINS, StatCategory.LOSSES, StatCategory.SAVES))
            record = f"{wins}-{losses}" + (f", {saves} SV" if saves else "")
            return f"{record}, {stats.era:.2f} ERA, {stats.ip_display} IP"
        hr, rbi = int(stats.stat(StatCategory.HOMERUNS)), int(stats.stat(StatCategory.RBI))
        slash = f"{stats.ba:.3f}/{stats.obp:.3f}/{stats.slg:.3f}".replace("0.", ".")
        return f"{slash}, {hr} HR, {rbi} RBI"

    def series_mvps(self) -> list[SeriesMVP]:
        postseason = self.result.postseason
        if postseason is None:
            return []
        winners: list[SeriesMVP] = []
        for round_value in (PostseasonRound.CHAMPIONSHIP.value, PostseasonRound.WORLD_SERIES.value):
            for series in postseason.rounds.get(round_value, []):
                if not series.winner or not series.player_stats:
                    continue
                best = max(series.player_stats, key=self._series_value)
                winners.append(SeriesMVP(
                    round=round_value,
                    league=series.league,
                    team=series.winner,
                    value=round(self._series_value(best), 2),
                    value_label=self._series_value_label(best),
                    player=self._line(best, best.player_type),
                ))
        return winners

    def build(self) -> SeasonAwards:
        return SeasonAwards(
            mvp=self.mvp(),
            cy_young=self.cy_young(),
            rookie_of_year=self.rookie_of_year(),
            silver_sluggers=self.silver_sluggers(),
            series_mvps=self.series_mvps(),
        )
