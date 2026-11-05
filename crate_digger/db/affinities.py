"""Manual offsets from automatic affinity; mutations require BEGIN IMMEDIATE."""

from decimal import Decimal, InvalidOperation

from crate_digger.text.timeutil import now

ROLES = ("producer", "selector")


def validate_role(role):
    if role not in ROLES:
        raise ValueError("role must be producer or selector")


def decimal_value(value, limit=1):
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(
            f"affinity must be a finite number between {-limit} and {limit}"
        ) from error
    if not result.is_finite() or not -limit <= result <= limit:
        raise ValueError(f"affinity must be a finite number between {-limit} and {limit}")
    return result


def all_adjustments(conn):
    return [
        dict(r)
        for r in conn.execute(
            "SELECT a.*, p.name FROM artist_adjustments a JOIN people p ON p.id=a.person_id "
            "ORDER BY a.person_id, a.role"
        )
    ]


def save(conn, person_id, role, value):
    validate_role(role)
    value = decimal_value(value, 2)
    conn.execute(
        "INSERT INTO artist_adjustments VALUES (?, ?, ?, ?) "
        "ON CONFLICT(person_id, role) DO UPDATE SET value=excluded.value, "
        "updated_at=excluded.updated_at",
        (person_id, role, str(value), now()),
    )


def step(conn, person_id, role, current, automatic, direction, operation_id=None):
    validate_role(role)
    if isinstance(direction, bool) or direction not in (-1, 1):
        raise ValueError("direction must be -1 or 1")
    if operation_id:
        existing = conn.execute(
            "SELECT person_id, role, direction FROM artist_adjustment_steps WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
        if existing:
            if tuple(existing) != (person_id, role, direction):
                raise ValueError("operation_id was already used for another step")
            return
    value = min(Decimal(1), max(Decimal(-1), decimal_value(current) + Decimal(direction) / 10))
    save(conn, person_id, role, value - decimal_value(automatic))
    if operation_id:
        conn.execute(
            "INSERT INTO artist_adjustment_steps VALUES (?, ?, ?, ?)",
            (operation_id, person_id, role, direction),
        )
