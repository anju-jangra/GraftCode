"""End-to-end MCP use-case runner against the Dockerized Graftcode Gateway."""

import json
import os
import sys
import urllib.error
import urllib.request

MCP_URL = os.environ.get("MCP_URL", "http://localhost:80/mcp")


def mcp_call(payload: dict, session_id: str | None = None) -> tuple[str | None, dict]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id

    req = urllib.request.Request(
        MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        sid = resp.headers.get("Mcp-Session-Id") or session_id
        return sid, json.loads(resp.read().decode("utf-8"))


def call_tool(session_id: str, req_id: int, name: str, arguments: dict) -> dict:
    _, response = mcp_call(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        session_id=session_id,
    )
    if "error" in response:
        raise RuntimeError(f"MCP error calling {name}: {response['error']}")
    return response["result"]


def main() -> int:
    print(f"Connecting to Graftcode MCP endpoint: {MCP_URL}")
    session_id, init_res = mcp_call(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "booking-usecase-runner", "version": "1.0.0"},
            },
        }
    )
    if not session_id:
        raise RuntimeError("Missing Mcp-Session-Id from initialize response")
    print("1. MCP session initialized:", session_id[:16] + "...")

    _, tools_res = mcp_call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session_id)
    tool_names = [t["name"] for t in tools_res["result"]["tools"]]
    print("2. Discovered MCP tools:", tool_names)

    res_list = call_tool(session_id, 3, "list_resources", {"category": ""})
    resources = json.loads(res_list["structuredContent"]["value"])
    print(f"3. list_resources -> {len(resources)} resources available")

    res_cost = call_tool(
        session_id,
        4,
        "calculate_booking_cost",
        {"resource_id": "room-atlas", "start_time": "09:00", "end_time": "11:00"},
    )
    print(f"4. calculate_booking_cost -> ${res_cost['structuredContent']['value']}")

    res_create = call_tool(
        session_id,
        5,
        "create_booking",
        {
            "resource_id": "room-atlas",
            "customer_name": "Anju Jangra",
            "customer_email": "anju@example.com",
            "booking_date": "2026-12-28",
            "start_time": "09:00",
            "end_time": "11:00",
            "purpose": "AI Workshop Live Demo",
        },
    )
    created = json.loads(res_create["structuredContent"]["value"])
    booking_id = created["booking_id"]
    print(
        f"5. create_booking -> {booking_id} ({created['status']}, ${created['total_cost']})"
    )

    res_avail = call_tool(
        session_id,
        6,
        "check_availability",
        {
            "resource_id": "room-atlas",
            "booking_date": "2026-12-28",
            "start_time": "10:00",
            "end_time": "12:00",
        },
    )
    avail = json.loads(res_avail["structuredContent"]["value"])
    assert avail["is_available"] is False
    print(f"6. check_availability (conflict test) -> available={avail['is_available']}, reason={avail['conflict_reason']}")

    res_resched = call_tool(
        session_id,
        7,
        "reschedule_booking",
        {
            "booking_id": booking_id,
            "new_date": "2026-12-28",
            "new_start_time": "14:00",
            "new_end_time": "15:00",
        },
    )
    rescheduled = json.loads(res_resched["structuredContent"]["value"])
    print(
        f"7. reschedule_booking -> {rescheduled['start_time']}-{rescheduled['end_time']} (${rescheduled['total_cost']})"
    )

    res_get = call_tool(session_id, 8, "get_booking", {"booking_id": booking_id})
    fetched = json.loads(res_get["structuredContent"]["value"])
    assert fetched["start_time"] == "14:00"
    print(f"8. get_booking -> verified {fetched['booking_id']} at {fetched['start_time']}-{fetched['end_time']}")

    res_cancel = call_tool(
        session_id,
        9,
        "cancel_booking",
        {"booking_id": booking_id, "reason": "Demo completed"},
    )
    cancelled = json.loads(res_cancel["structuredContent"]["value"])
    assert cancelled["success"] is True
    print(f"9. cancel_booking -> {cancelled['status']} ({cancelled['message']})")

    res_after = call_tool(
        session_id,
        10,
        "is_slot_available",
        {
            "resource_id": "room-atlas",
            "booking_date": "2026-12-28",
            "start_time": "14:00",
            "end_time": "15:00",
        },
    )
    assert res_after["structuredContent"]["value"] is True
    print("10. is_slot_available (after cancel) -> True")
    print("\nEnd-to-end Docker MCP booking use case PASSED.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except urllib.error.URLError as exc:
        print(f"Failed to reach {MCP_URL}: {exc}", file=sys.stderr)
        raise SystemExit(1)
