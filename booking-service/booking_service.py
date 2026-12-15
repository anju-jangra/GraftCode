from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
import sqlite3
import uuid


@dataclass
class _BookableResource:
    resource_id: str
    name: str
    category: str
    capacity: int
    hourly_rate: float
    location: str


@dataclass
class _BookingRecord:
    booking_id: str
    resource_id: str
    resource_name: str
    customer_name: str
    customer_email: str
    booking_date: str
    start_time: str
    end_time: str
    purpose: str
    total_cost: float
    status: str
    created_at: str


@dataclass
class _AvailabilityResponse:
    resource_id: str
    booking_date: str
    is_available: bool
    conflict_reason: str
    booked_slots: list[str]


@dataclass
class _ActionStatus:
    success: bool
    booking_id: str
    status: str
    message: str


_DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data", "bookings.db"
)

_SEED_RESOURCES = [
    ("room-atlas", "Atlas Boardroom", "meeting_room", 12, 75.0, "Floor 3, Wing A"),
    ("room-nova", "Nova Huddle Pod", "meeting_room", 4, 30.0, "Floor 2, Wing B"),
    ("desk-zen-01", "Zen Focus Desk 01", "desk", 1, 12.0, "Floor 1, Quiet Zone"),
    ("consult-ai", "AI Architecture Clinic", "consultation", 2, 120.0, "Virtual / Room 401"),
]


def _get_db_path() -> str:
    return os.environ.get("BOOKING_DB_PATH", _DEFAULT_DB_PATH)


def _connect() -> sqlite3.Connection:
    db_path = os.path.abspath(_get_db_path())
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resources (
            resource_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            capacity INTEGER NOT NULL,
            hourly_rate REAL NOT NULL,
            location TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bookings (
            booking_id TEXT PRIMARY KEY,
            resource_id TEXT NOT NULL,
            customer_name TEXT NOT NULL,
            customer_email TEXT NOT NULL,
            booking_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            purpose TEXT NOT NULL,
            total_cost REAL NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (resource_id) REFERENCES resources (resource_id)
        )
        """
    )
    existing = conn.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
    if existing == 0:
        conn.executemany(
            """
            INSERT INTO resources (resource_id, name, category, capacity, hourly_rate, location)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            _SEED_RESOURCES,
        )
    conn.commit()


def _validate_date(booking_date: str) -> str:
    cleaned = booking_date.strip()
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Invalid booking_date '{booking_date}'. Expected YYYY-MM-DD.") from exc
    return cleaned


def _parse_minutes(time_str: str, label: str) -> tuple[str, int]:
    cleaned = time_str.strip()
    try:
        parsed = datetime.strptime(cleaned, "%H:%M")
    except ValueError as exc:
        raise ValueError(f"Invalid {label} '{time_str}'. Expected 24-hour HH:MM.") from exc
    return parsed.strftime("%H:%M"), parsed.hour * 60 + parsed.minute


def _validate_time_range(start_time: str, end_time: str) -> tuple[str, str, float]:
    norm_start, start_min = _parse_minutes(start_time, "start_time")
    norm_end, end_min = _parse_minutes(end_time, "end_time")
    if end_min <= start_min:
        raise ValueError("end_time must be strictly after start_time.")
    return norm_start, norm_end, (end_min - start_min) / 60.0


def _validate_window(booking_date: str, start_time: str, end_time: str) -> tuple[str, str, str, float]:
    norm_date = _validate_date(booking_date)
    norm_start, norm_end, hours = _validate_time_range(start_time, end_time)
    return norm_date, norm_start, norm_end, hours


def _times_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    return start_a < end_b and start_b < end_a


def _row_to_resource(row: sqlite3.Row) -> _BookableResource:
    return _BookableResource(
        resource_id=row["resource_id"],
        name=row["name"],
        category=row["category"],
        capacity=int(row["capacity"]),
        hourly_rate=float(row["hourly_rate"]),
        location=row["location"],
    )


def _row_to_booking(row: sqlite3.Row) -> _BookingRecord:
    return _BookingRecord(
        booking_id=row["booking_id"],
        resource_id=row["resource_id"],
        resource_name=row["resource_name"],
        customer_name=row["customer_name"],
        customer_email=row["customer_email"],
        booking_date=row["booking_date"],
        start_time=row["start_time"],
        end_time=row["end_time"],
        purpose=row["purpose"],
        total_cost=float(row["total_cost"]),
        status=row["status"],
        created_at=row["created_at"],
    )


def _fetch_booking_row(conn: sqlite3.Connection, booking_id: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT b.*, r.name AS resource_name
        FROM bookings b
        JOIN resources r ON b.resource_id = r.resource_id
        WHERE b.booking_id = ?
        """,
        (booking_id,),
    ).fetchone()


def _get_resource(conn: sqlite3.Connection, resource_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM resources WHERE resource_id = ?",
        (resource_id.strip(),),
    ).fetchone()
    if row is None:
        raise ValueError(f"Resource '{resource_id}' not found.")
    return row


def _check_conflicts(
    conn: sqlite3.Connection,
    resource_id: str,
    norm_date: str,
    norm_start: str,
    norm_end: str,
    exclude_booking_id: str = "",
) -> tuple[bool, str, list[str]]:
    rows = conn.execute(
        """
        SELECT booking_id, start_time, end_time
        FROM bookings
        WHERE resource_id = ? AND booking_date = ? AND status = 'CONFIRMED'
        ORDER BY start_time ASC
        """,
        (resource_id, norm_date),
    ).fetchall()

    booked_slots: list[str] = []
    conflict_reason = ""
    for row in rows:
        if exclude_booking_id and row["booking_id"] == exclude_booking_id:
            continue
        slot = f"{row['start_time']}-{row['end_time']}"
        booked_slots.append(slot)
        if not conflict_reason and _times_overlap(
            norm_start, norm_end, row["start_time"], row["end_time"]
        ):
            conflict_reason = f"Overlaps with existing booking {row['booking_id']} ({slot})."

    return conflict_reason == "", conflict_reason, booked_slots


class BookingService:
    """Stateless booking management service exposed via Graftcode Gateway as MCP tools."""

    @staticmethod
    def list_resources(category: str = "") -> str:
        """List bookable resources as JSON. Pass empty string "" for all, or filter by category (meeting_room, desk, consultation)."""
        with _connect() as conn:
            cleaned = category.strip().lower()
            if cleaned:
                rows = conn.execute(
                    "SELECT * FROM resources WHERE LOWER(category) = ? ORDER BY name ASC",
                    (cleaned,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM resources ORDER BY category ASC, name ASC").fetchall()
            return json.dumps([asdict(_row_to_resource(r)) for r in rows], indent=2)

    @staticmethod
    def is_slot_available(
        resource_id: str,
        booking_date: str,
        start_time: str,
        end_time: str,
    ) -> bool:
        """Return True if resource_id is available on YYYY-MM-DD between HH:MM start_time and end_time."""
        norm_date, norm_start, norm_end, _ = _validate_window(booking_date, start_time, end_time)
        with _connect() as conn:
            _get_resource(conn, resource_id)
            is_available, _, _ = _check_conflicts(
                conn, resource_id.strip(), norm_date, norm_start, norm_end
            )
            return is_available

    @staticmethod
    def check_availability(
        resource_id: str,
        booking_date: str,
        start_time: str,
        end_time: str,
    ) -> str:
        """Check availability for resource_id on YYYY-MM-DD (HH:MM start_time/end_time) and return JSON with conflict details and booked_slots."""
        norm_date, norm_start, norm_end, _ = _validate_window(booking_date, start_time, end_time)
        with _connect() as conn:
            _get_resource(conn, resource_id)
            is_available, conflict_reason, booked_slots = _check_conflicts(
                conn, resource_id.strip(), norm_date, norm_start, norm_end
            )
            result = _AvailabilityResponse(
                resource_id=resource_id.strip(),
                booking_date=norm_date,
                is_available=is_available,
                conflict_reason=conflict_reason,
                booked_slots=booked_slots,
            )
            return json.dumps(asdict(result), indent=2)

    @staticmethod
    def calculate_booking_cost(resource_id: str, start_time: str, end_time: str) -> float:
        """Calculate the total booking cost in USD for resource_id between HH:MM start_time and end_time."""
        _, _, hours = _validate_time_range(start_time, end_time)
        with _connect() as conn:
            resource = _get_resource(conn, resource_id)
            return round(hours * float(resource["hourly_rate"]), 2)

    @staticmethod
    def create_booking(
        resource_id: str,
        customer_name: str,
        customer_email: str,
        booking_date: str,
        start_time: str,
        end_time: str,
        purpose: str,
    ) -> str:
        """Create and persist a confirmed booking on YYYY-MM-DD (24h HH:MM times). Returns booking JSON."""
        if not customer_name.strip():
            raise ValueError("customer_name is required.")
        if "@" not in customer_email or not customer_email.strip():
            raise ValueError("A valid customer_email is required.")

        norm_date, norm_start, norm_end, hours = _validate_window(booking_date, start_time, end_time)
        clean_resource_id = resource_id.strip()

        with _connect() as conn:
            resource = _get_resource(conn, clean_resource_id)
            is_available, conflict_reason, _ = _check_conflicts(
                conn, clean_resource_id, norm_date, norm_start, norm_end
            )
            if not is_available:
                raise ValueError(f"Time slot unavailable: {conflict_reason}")

            booking_id = f"bk_{uuid.uuid4().hex[:8]}"
            total_cost = round(hours * float(resource["hourly_rate"]), 2)
            created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            conn.execute(
                """
                INSERT INTO bookings (
                    booking_id, resource_id, customer_name, customer_email,
                    booking_date, start_time, end_time, purpose, total_cost, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', ?)
                """,
                (
                    booking_id,
                    clean_resource_id,
                    customer_name.strip(),
                    customer_email.strip().lower(),
                    norm_date,
                    norm_start,
                    norm_end,
                    purpose.strip() or "General booking",
                    total_cost,
                    created_at,
                ),
            )
            conn.commit()

            row = _fetch_booking_row(conn, booking_id)
            assert row is not None
            return json.dumps(asdict(_row_to_booking(row)), indent=2)

    @staticmethod
    def get_booking(booking_id: str) -> str:
        """Fetch full booking details as JSON by booking_id."""
        with _connect() as conn:
            row = _fetch_booking_row(conn, booking_id.strip())
            if row is None:
                raise ValueError(f"Booking '{booking_id}' not found.")
            return json.dumps(asdict(_row_to_booking(row)), indent=2)

    @staticmethod
    def list_bookings(customer_email: str = "", status: str = "") -> str:
        """List bookings as JSON. Pass "" for no filter, or filter by customer_email and/or status (CONFIRMED, CANCELLED)."""
        clauses: list[str] = []
        params: list[str] = []

        if customer_email.strip():
            clauses.append("LOWER(b.customer_email) = ?")
            params.append(customer_email.strip().lower())
        if status.strip():
            clauses.append("UPPER(b.status) = ?")
            params.append(status.strip().upper())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT b.*, r.name AS resource_name
            FROM bookings b
            JOIN resources r ON b.resource_id = r.resource_id
            {where_sql}
            ORDER BY b.booking_date ASC, b.start_time ASC
        """
        with _connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return json.dumps([asdict(_row_to_booking(r)) for r in rows], indent=2)

    @staticmethod
    def reschedule_booking(
        booking_id: str,
        new_date: str,
        new_start_time: str,
        new_end_time: str,
    ) -> str:
        """Reschedule an existing CONFIRMED booking to new_date (YYYY-MM-DD) and new HH:MM times. Returns updated JSON."""
        norm_date, norm_start, norm_end, hours = _validate_window(
            new_date, new_start_time, new_end_time
        )
        clean_id = booking_id.strip()

        with _connect() as conn:
            existing = conn.execute(
                """
                SELECT b.*, r.hourly_rate, r.name AS resource_name
                FROM bookings b
                JOIN resources r ON b.resource_id = r.resource_id
                WHERE b.booking_id = ?
                """,
                (clean_id,),
            ).fetchone()
            if existing is None:
                raise ValueError(f"Booking '{booking_id}' not found.")
            if existing["status"] != "CONFIRMED":
                raise ValueError(
                    f"Only CONFIRMED bookings can be rescheduled (current: {existing['status']})."
                )

            is_available, conflict_reason, _ = _check_conflicts(
                conn,
                existing["resource_id"],
                norm_date,
                norm_start,
                norm_end,
                exclude_booking_id=clean_id,
            )
            if not is_available:
                raise ValueError(f"New time slot unavailable: {conflict_reason}")

            new_cost = round(hours * float(existing["hourly_rate"]), 2)
            conn.execute(
                """
                UPDATE bookings
                SET booking_date = ?, start_time = ?, end_time = ?, total_cost = ?
                WHERE booking_id = ?
                """,
                (norm_date, norm_start, norm_end, new_cost, clean_id),
            )
            conn.commit()

            updated = _fetch_booking_row(conn, clean_id)
            assert updated is not None
            return json.dumps(asdict(_row_to_booking(updated)), indent=2)

    @staticmethod
    def cancel_booking(booking_id: str, reason: str = "") -> str:
        """Cancel a confirmed booking by booking_id and return status JSON."""
        clean_id = booking_id.strip()
        with _connect() as conn:
            row = conn.execute(
                "SELECT booking_id, status FROM bookings WHERE booking_id = ?",
                (clean_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Booking '{booking_id}' not found.")
            if row["status"] == "CANCELLED":
                return json.dumps(
                    asdict(
                        _ActionStatus(
                            success=False,
                            booking_id=clean_id,
                            status="CANCELLED",
                            message="Booking was already cancelled.",
                        )
                    ),
                    indent=2,
                )

            conn.execute(
                "UPDATE bookings SET status = 'CANCELLED' WHERE booking_id = ?",
                (clean_id,),
            )
            conn.commit()
            suffix = f" Reason: {reason.strip()}" if reason.strip() else ""
            return json.dumps(
                asdict(
                    _ActionStatus(
                        success=True,
                        booking_id=clean_id,
                        status="CANCELLED",
                        message=f"Booking {clean_id} cancelled.{suffix}",
                    )
                ),
                indent=2,
            )
