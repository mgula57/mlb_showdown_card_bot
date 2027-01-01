"""Feature flags: who can use a feature that's still being built.

Every flag is a `Feature` with a definition here; an admin picks its audience on `/admin` (stored in
`internal.feature_flags`). A feature with no stored audience uses its definition's default, which should
never be EVERYONE, so a new flag (or a database without the table) doesn't release anything.

Not to be confused with `feature_status`, the "temporarily down" messages shown on menu pages.

Adding a flag: a `Feature`, its `FeatureDefinition`, and the key in `frontend/src/api/featureFlags.ts`.
Check it with `require_feature` (`api/feature_flags.py`) on the server and `useFeature` in the client.
"""

from dataclasses import dataclass
from enum import StrEnum


class Feature(StrEnum):
    LIVE_GAMES = 'live_games'
    FACEOFFS = 'faceoffs'


class FeatureAudience(StrEnum):
    OFF = 'off'
    ADMINS = 'admins'
    EVERYONE = 'everyone'


@dataclass(frozen=True)
class Viewer:
    """Who's asking. Signed out is the default."""

    user_id: str | None = None
    is_admin: bool = False


@dataclass(frozen=True)
class FeatureDefinition:
    label: str
    description: str
    default_audience: FeatureAudience = FeatureAudience.OFF


FEATURE_DEFINITIONS: dict[Feature, FeatureDefinition] = {
    Feature.LIVE_GAMES: FeatureDefinition(
        'Live Games', 'Play a game by hand, against a friend or the sim. Turning it off pauses games in progress.',
        FeatureAudience.ADMINS,
    ),
    Feature.FACEOFFS: FeatureDefinition(
        'Faceoffs', 'Sim one team against another and watch the replay. Playing one by hand needs Live Games too.',
    ),
}
assert set(FEATURE_DEFINITIONS) == set(Feature)


class FeatureFlags:
    """Every feature's audience, from the stored rows over the defaults."""

    def __init__(self, rows: list[dict]):
        stored = {row['feature_key']: row for row in rows}
        self._rows = {feature: stored.get(feature.value, {}) for feature in Feature}

    def audience(self, feature: Feature) -> FeatureAudience:
        audience = self._rows[feature].get('audience')
        if audience is None:
            return FEATURE_DEFINITIONS[feature].default_audience
        try:
            return FeatureAudience(audience)
        except ValueError:
            return FeatureAudience.OFF

    def is_enabled(self, feature: Feature, viewer: Viewer) -> bool:
        audience = self.audience(feature)
        return audience == FeatureAudience.EVERYONE or (audience == FeatureAudience.ADMINS and viewer.is_admin)

    def enabled_for(self, viewer: Viewer) -> list[str]:
        return [feature.value for feature in Feature if self.is_enabled(feature, viewer)]

    def as_admin_json(self) -> list[dict]:
        return [
            {
                'key': feature.value,
                'label': definition.label,
                'description': definition.description,
                'audience': self.audience(feature).value,
                'updated_at': self._rows[feature].get('updated_at'),
            }
            for feature, definition in FEATURE_DEFINITIONS.items()
        ]
