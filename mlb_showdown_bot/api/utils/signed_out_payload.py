import hashlib


class SignedOutPayload:
    """What a signed-out visitor gets of a payload made for signed-in users: no account ids, and no profile photos
    (an uploaded one's URL has the account id in it)."""

    _ID_KEYS = ('user_id', 'user_ids', 'published_by', 'created_by')

    def __init__(self, scope: str) -> None:
        """`scope` is what the payloads are about, like a league's id. Stand-in ids only match within it."""
        self.scope = scope

    def clean(self, value, key: str = ''):
        if isinstance(value, dict):
            return {k: self.clean(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(item, key) for item in value]
        if key == 'avatar_url':
            return None
        # NULL STAYS NULL, WHICH MEANS THE CPU RUNS THE TEAM
        return self.stand_in(value) if value and key.endswith(self._ID_KEYS) else value

    def stand_in(self, user_id: str) -> str:
        """Always the same for one person, so payloads can still be matched up (who the commissioner is, whose past seasons)."""
        return hashlib.sha256(f'{self.scope}:{user_id}'.encode()).hexdigest()[:16]
