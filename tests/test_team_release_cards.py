"""Offline checks for which release cards a team can hold (`core/card/team_builder/release_cards.py`), and for drafting from
editions on the server. Run as `python tests/test_team_release_cards.py`."""

import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from mlb_showdown_bot.core.card.team_builder.autofill import fetch_stratified_candidates
from mlb_showdown_bot.core.card.team_builder.player_filters import filters_for_source
from mlb_showdown_bot.core.card.team_builder.release_cards import TeamReleaseCards
from mlb_showdown_bot.core.card.team_builder.team import Team

failures: list[str] = []


def check(label: str, passed: bool, detail: str = '') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


def card(card_id: str, usable=True, shared=True, retired=False, two_way=False) -> dict:
    return {'release_card_id': card_id, 'name': card_id.title(), 'is_usable': usable, 'is_shared': shared, 'is_retired': retired, 'is_two_way_card': two_way}


class FakeDB:
    CARDS = {c['release_card_id']: c for c in (
        card('open'), card('mine', shared=False), card('theirs', usable=False, shared=False), card('retired', usable=False, retired=True), card('ohtani', two_way=True))}

    def __init__(self, roster=(), is_public=False):
        self.roster, self.is_public = roster, is_public

    def is_team_public(self, team_id): return self.is_public
    def get_team_roster_cards(self, team_id): return [('RELEASE', card_id) for card_id in self.roster]
    def get_release_card_access(self, card_ids, user_id): return [self.CARDS[i] for i in card_ids if i in self.CARDS]


def problem(*card_ids, on_team=(), was_public=False, team_id='t1', **payload):
    roster = [{'card_source': 'RELEASE', 'card_id': card_id} for card_id in card_ids] + [{'card_source': 'BOT', 'card_id': '2025-x-2005'}]
    return TeamReleaseCards(FakeDB(on_team, was_public), 'me').problem({'roster': roster, **payload}, team_id)


print("ADDING")
check("a published card can be added", problem('open') is None)
check("and one from your own private release, to a private team", problem('mine') is None)
check("but not someone else's private one", 'Theirs' in (problem('theirs') or ''))
check("or a retired one", 'No longer in its release' in (problem('retired') or ''))
check("or a two-way one", 'Two-way' in (problem('ohtani') or ''))
check("or one that doesn't exist", 'no longer exists' in (problem('gone') or ''))
check("a card that later retired or closed stays on its team", problem('retired', 'theirs', on_team=('retired', 'theirs')) is None)
check("other cards aren't this check's business", problem() is None)

print("PUBLIC TEAMS")
check("a public team can't add a private card", 'public team' in (problem('mine', was_public=True) or ''))
check("even when the save doesn't say it's public", 'public team' in (problem('mine', was_public=True, name='New') or ''))
check("one that already has it can still be saved", problem('mine', on_team=('mine',), was_public=True, is_public=True) is None)
check("a team with one can't go public", 'public team' in (problem('mine', on_team=('mine',), is_public=True) or ''))
check("without sending its roster either", 'public team' in (TeamReleaseCards(FakeDB(('mine',)), 'me').problem({'is_public': True}, 't1') or ''))
check("making it private with the card is fine", problem('mine', was_public=True, is_public=False) is None)

print("COPIES")
check("a copy keeps what it was copied from", problem('retired', on_team=('retired',), team_id=None, forked_from_id='t1') is None)
check("a new team doesn't get that", problem('retired', on_team=('retired',), team_id=None) is not None)

print("DRAFTING FROM EDITIONS")
limits = {'min_year': 2000, 'set_expansion': ['2003-BS'], 'release_edition_id': ['e1'], 'include_small_sample_size': ['false']}
check("only release cards are held to the team's editions", 'release_edition_id' not in filters_for_source(limits, 'BOT') and 'release_edition_id' not in filters_for_source(limits, 'WOTC'))
check("and they skip WOTC expansions and two-way cards",
      filters_for_source(limits, 'RELEASE') == {'min_year': 2000, 'release_edition_id': ['e1'], 'include_small_sample_size': ['false'], 'is_two_way_card': ['false']})
team = Team.model_validate({'name': 'T', 'abbreviation': 'T', 'allowed_sets': ['2005'], 'allowed_sets_by_source': {'RELEASE': ['2005']}})
check("sets don't limit release cards", team.sets_for_source('RELEASE') == [] and team.sets_for_source('BOT') == ['2005'])


class FakePool:
    def fetch_card_sample_by_price_band(self, filters, bands, columns, user_id):
        check(f"{filters['source']} cards come back with the id a roster holds", columns is None or ('id' in columns) == (filters['source'] == 'RELEASE'))
        both = {'card_id': '2025-a-2005', 'id': 'uuid-a' if filters['source'] == 'RELEASE' else '2025-a'}
        return [dict(both)] + ([{'card_id': '2025-b-2005', 'id': '2025-b'}] if filters['source'] == 'BOT' else [])


found = fetch_stratified_candidates(FakePool(), {}, {}, ['BOT', 'RELEASE'])
check("a release's copy of a Bot card stands in for it", [(c['card_id'], c['_card_source']) for c in found] == [('uuid-a', 'RELEASE'), ('2025-b-2005', 'BOT')], str(found))

print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'ALL PASSED'}")
sys.exit(1 if failures else 0)
