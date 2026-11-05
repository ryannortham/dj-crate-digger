"""Shared assessment text and request-local token accounting."""

AssessmentInput = str


class BilledTokens(int):
    """An integer token count carrying a request-local, cache-aware billing receipt."""

    usd: float
    portions: dict[str, int]

    def __new__(cls, total: int, usd: float, portions: dict[str, int]):
        result = super().__new__(cls, total)
        result.usd = usd
        result.portions = portions
        return result
