from datetime import UTC, datetime, timedelta


def _normalised_score(affinity: float | int, plays: float | int, max_affinity: float, max_plays: float) -> float:
    if max_affinity == 0 and max_plays == 0:
        return 0.0
    
    n_aff = (affinity / max_affinity) if max_affinity > 0 else 0
    n_plays = (plays / max_plays) if max_plays > 0 else 0
    
    return (n_aff * 0.7 + n_plays * 0.3) * 100

def _cutoff_iso(recent_days: int | None) -> str | None:
    if not recent_days:
        return None
    return (datetime.now(UTC) - timedelta(days=recent_days)).isoformat()
