from datetime import datetime, timezone
from uuid import uuid4

import relate


DEMO_QUERY = "MATCH (:Demo {id: 'mountcheck-v2'}) RETURN true AS demo"
ARTWORK_QUERY = "MATCH (art:Artwork) RETURN art.id AS id, art.name AS name ORDER BY id"

FIT_QUERY = """MATCH (art:Artwork {id: $artwork})-[:ON_LOAN_UNDER]->(loan:Loan)
      -[:REQUIRES]->(req:Requirement)
MATCH (c:DisplayCase)
WHERE c.case_type = art.case_type
OPTIONAL MATCH (c)-[:FITTED_WITH]->(m:Mount)
OPTIONAL MATCH (m)-[approval:VERIFIED_FOR]->(req)
OPTIONAL MATCH (c)-[:HAS_CHECK]->(check:CaseCheck)
WHERE check.kind = req.kind
RETURN art.name AS artwork, art.context AS context, loan.id AS loan,
       loan.source AS source, loan.clause AS clause, req.name AS requirement,
       req.kind AS kind, req.threshold AS threshold, c.id AS id, c.name AS name, c.distance AS distance,
       c.closed AS closed, m.id AS mount_id, m.name AS mount,
       coalesce(approval.evidence, check.evidence) AS evidence,
       approval.finding AS finding, check.value AS observed,
       CASE req.kind
         WHEN 'mount' THEN approval.evidence IS NOT NULL
         WHEN 'light' THEN check.value <= req.threshold
         WHEN 'security' THEN check.value >= req.threshold
       END AS meets_requirement
ORDER BY distance, id"""

BOOKING_QUERY = """MATCH (c:DisplayCase)-[:HAS_BOOKING]->(b:Booking)
WHERE b.begins < $end AND $start < b.ends
RETURN c.id AS id, b.name AS name, b.begins AS begins, b.ends AS ends
ORDER BY begins, ends, b.id"""

REFIT_QUERY = """MATCH (:Artwork {id: $artwork})-[:ON_LOAN_UNDER]->(:Loan)
      -[:REQUIRES]->(req:Requirement {kind: 'mount'})
MATCH (m:Mount {portable: true})-[approval:VERIFIED_FOR]->(req)
MATCH (src:DisplayCase {closed: true})-[:FITTED_WITH]->(m)
MATCH (dst:DisplayCase {closed: false})-[fit:ACCEPTS_MOUNT]->(m)
OPTIONAL MATCH (dst)-[:HAS_BOOKING]->(booking:Booking)
WHERE booking.begins < $end AND $start < booking.ends
RETURN src.id AS source, dst.id AS destination, m.id AS mount,
       approval.evidence AS approval, fit.evidence AS compatibility,
       fit.finding AS finding, dst.distance AS distance, count(booking) = 0 AS available
ORDER BY available DESC, distance, destination, mount"""

MOVE_QUERY = """MATCH (art:Artwork {id: $artwork})
MATCH (src:DisplayCase {id: $source})-[old_source:FITTED_WITH]->(m:Mount {id: $mount})
MATCH (dst:DisplayCase {id: $destination})
OPTIONAL MATCH (dst)-[old_destination:FITTED_WITH]->(removed:Mount)
DELETE old_source, old_destination
CREATE (dst)-[:FITTED_WITH]->(m)
CREATE (event:Refit {id: $id, recorded_at: $recorded_at, removed: removed.id,
                    install_start: $start, previous_pick: $previous_pick,
                    previous_distance: $previous_distance})
CREATE (event)-[:FOR_ARTWORK]->(art), (event)-[:MOVED_MOUNT]->(m),
       (event)-[:FROM_CASE]->(src), (event)-[:TO_CASE]->(dst)
RETURN event.id AS id"""

RECEIPT_QUERY = """MATCH (event:Refit)-[:FOR_ARTWORK]->(:Artwork {id: $artwork})
MATCH (event)-[:MOVED_MOUNT]->(m:Mount)
MATCH (event)-[:FROM_CASE]->(src:DisplayCase)
MATCH (event)-[:TO_CASE]->(dst:DisplayCase)
RETURN event.id AS id, event.recorded_at AS recorded_at, event.removed AS removed,
       event.install_start AS install_start, m.id AS mount,
       src.id AS source, dst.id AS destination,
       event.previous_pick AS previous_pick, event.previous_distance AS previous_distance
ORDER BY recorded_at DESC, id DESC LIMIT 1"""


class RefitConflict(Exception):
    pass


def rows(connection, cypher, parameters=None):
    return [record.data() for record in connection.execute(cypher, parameters or {})]


def assess(connection, start, artwork="AD-01"):
    end = start + 60
    artwork_parameters = {"artwork": artwork}
    booking_parameters = {"start": start, "end": end}
    candidates = rows(connection, FIT_QUERY, artwork_parameters)
    if not candidates:
        raise RuntimeError("The demo store has no display cases for this artwork.")

    bookings_by_case = {}
    for booking in rows(connection, BOOKING_QUERY, booking_parameters):
        case_id = booking.pop("id")
        bookings_by_case.setdefault(case_id, []).append(booking)

    for case in candidates:
        case["bookings"] = bookings_by_case.get(case["id"], [])
        if case["closed"]:
            case["status"] = "closed"
        elif case["bookings"]:
            case["status"] = "reserved"
        elif not case["evidence"]:
            case["status"] = "unverified"
        elif not case["meets_requirement"]:
            case["status"] = "out_of_spec"
        else:
            case["status"] = "ready"

    refit_parameters = {**artwork_parameters, **booking_parameters}
    refit_destinations = {case["id"] for case in candidates if not case["closed"] and not case["evidence"]}
    refit_candidates = [
        option for option in rows(connection, REFIT_QUERY, refit_parameters)
        if option["destination"] in refit_destinations
    ]
    options = [option for option in refit_candidates if option["available"]]
    receipts = rows(connection, RECEIPT_QUERY, artwork_parameters)
    inventory_pick = next((case["id"] for case in candidates
                           if not case["closed"] and not case["bookings"]), None)
    relate_pick = next((case["id"] for case in candidates if case["status"] == "ready"), None)

    return {
        "artwork": candidates[0]["artwork"],
        "artwork_id": artwork,
        "start": start,
        "end": end,
        "cases": candidates,
        "inventory_pick": inventory_pick,
        "relate_pick": relate_pick,
        "refits": options,
        "refit_candidates": refit_candidates,
        "receipt": receipts[0] if receipts else None,
        "queries": [
            {"label": "Loan and case evidence", "cypher": FIT_QUERY, "parameters": artwork_parameters},
            {"label": "Overlapping bookings", "cypher": BOOKING_QUERY, "parameters": booking_parameters},
            {"label": "Rank compatible refits by availability and distance", "cypher": REFIT_QUERY,
             "parameters": refit_parameters},
            {"label": "Read the latest saved refit", "cypher": RECEIPT_QUERY, "parameters": artwork_parameters},
        ],
        "version": relate.__version__,
    }


def next_opening(connection, assessment):
    if assessment["relate_pick"]:
        return None
    eligible = [case for case in assessment["cases"] if not case["closed"]
                and case["evidence"] and case["meets_requirement"]]
    if not eligible:
        return None

    start = assessment["start"]
    bookings = rows(connection, BOOKING_QUERY, {"start": start, "end": 24 * 60})
    openings = []
    for case in eligible:
        available = start
        for booking in bookings:
            if booking["id"] == case["id"] and booking["begins"] < available + 60:
                available = max(available, booking["ends"])
        if available <= 23 * 60:
            openings.append((available, case["distance"], case["id"]))
    if not openings:
        return None
    available, _, case_id = min(openings)
    return {"start": available, "case": case_id}


def record_refit(connection, start, artwork, source, destination, mount):
    connection.autocommit = False
    try:
        before = assess(connection, start, artwork)
        if not any(
            (option["source"], option["destination"], option["mount"]) == (source, destination, mount)
            for option in before["refits"]
        ):
            raise RefitConflict("This refit is no longer available. Refresh the case assessment.")
        previous = next((case for case in before["cases"] if case["id"] == before["relate_pick"]), None)
        parameters = {
            "artwork": artwork,
            "source": source,
            "destination": destination,
            "mount": mount,
            "start": start,
            "id": uuid4().hex[:12],
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            "previous_pick": previous["id"] if previous else None,
            "previous_distance": previous["distance"] if previous else None,
        }
        records = rows(connection, MOVE_QUERY, parameters)
        if len(records) != 1:
            raise RefitConflict("Expected one source mount and at most one installed destination mount.")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.autocommit = True
    after = assess(connection, start, artwork)
    after["queries"].insert(0, {"label": "Commit the refit", "cypher": MOVE_QUERY, "parameters": parameters})
    return after
