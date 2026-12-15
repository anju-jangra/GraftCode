# Graftcode AI Booking System (Python + Docker + MCP + AntiGravity)

An AI-powered **Booking System** built in plain Python and hosted inside **Docker** via **Graftcode Gateway (`gg`)**, exposing backend methods directly as **MCP (Model Context Protocol)** tools — with **zero REST APIs, zero OpenAPI boilerplate, and zero custom MCP wrapper code**.

An AI agent (such as **AntiGravity**, Cursor, or Claude) discovers all booking operations automatically from the gateway's `/mcp` Streamable HTTP endpoint and executes real SQLite-backed reservations from natural language prompts.

---

## MCP Architecture

```mermaid
flowchart LR
    User["User Prompt<br/>(Natural Language)"] --> Agent["AntiGravity AI Agent<br/>(MCP Client)"]
    Agent -- "Streamable HTTP<br/>POST http://localhost:80/mcp" --> Container["Docker Container<br/>(Graftcode Gateway + Python 3.13)"]
    Container -- "In-process Hypertube<br/>Auto-discovers static methods" --> Service["BookingService<br/>(booking_service.py)"]
    Service --> DB[("SQLite Database<br/>/usr/app/data/bookings.db")]
    Container -- "Web UI" --> Vision["Graftcode Vision<br/>http://localhost:80/GV"]
```

### How It Works
1. **Plain Python Business Logic ([booking_service.py](booking-service/booking_service.py))**:
   `BookingService` defines stateless `@staticmethod` methods with strict Python type annotations (`str`, `int`, `float`, `bool`) and SQLite persistence. There are no FastAPI/Flask routes and no `FastMCP` decorators.
2. **Containerized Graftcode Gateway ([Dockerfile](Dockerfile) & [docker-compose.yml](docker-compose.yml))**:
   The Docker image installs `gg` on `python:3.13-bookworm` and runs `gg --modules ./booking-service/`. At startup, Graftcode Gateway inspects the public surface and automatically exposes:
   - **MCP Endpoint (`/mcp`)**: Streamable HTTP endpoint (`initialize`, `tools/list`, `tools/call`) for AI agents.
   - **Graftcode Vision (`/GV`)**: Built-in interactive inspector and configuration UI.
   - **Hypertube (`/ws`)**: Binary RPC endpoint for cross-language Graft clients.
3. **AntiGravity Agent Integration**:
   AntiGravity connects to `http://localhost:80/mcp` as a Streamable HTTP MCP server, discovers all 9 booking tools dynamically, and invokes them directly.

---

## Project Structure

```text
.
├── booking-service/            # Isolated Graftcode module directory (--modules target)
│   ├── pyproject.toml          # Module metadata & Python >=3.10 requirement
│   └── booking_service.py      # BookingService stateless @staticmethod facade + SQLite store
├── tests/
│   ├── test_booking_service.py # Unit tests for BookingService
│   └── verify_mcp_usecase.py   # End-to-end MCP use-case runner against Docker gateway
├── Dockerfile                  # Python 3.13 + Graftcode Gateway container image
├── docker-compose.yml          # Container setup loading .env and persisting SQLite data
├── mcp_config.example.json     # AntiGravity MCP configuration template
├── .env.example                # Template for GC_PROJECT_KEY (never commit .env)
├── .gitignore                  # Excludes .env, SQLite DBs, and caches
└── README.md
```

---

## Exposed MCP Tools (`BookingService`)

| Method | Parameters | Return Type | Description |
| --- | --- | --- | --- |
| `list_resources` | `category: str = ""` | `str` (JSON) | List rooms, desks, and consultations (`""` for all, or `meeting_room`, `desk`, `consultation`). |
| `is_slot_available` | `resource_id`, `booking_date`, `start_time`, `end_time` | `bool` | Check if a resource is free on `YYYY-MM-DD` between `HH:MM` times. |
| `check_availability` | `resource_id`, `booking_date`, `start_time`, `end_time` | `str` (JSON) | Return availability status, conflict reason, and existing booked slots for that day. |
| `calculate_booking_cost` | `resource_id`, `start_time`, `end_time` | `float` | Calculate total USD cost based on duration and hourly rate. |
| `create_booking` | `resource_id`, `customer_name`, `customer_email`, `booking_date`, `start_time`, `end_time`, `purpose` | `str` (JSON) | Create and persist a confirmed booking (prevents overlapping bookings). |
| `get_booking` | `booking_id: str` | `str` (JSON) | Retrieve full details for a booking by ID. |
| `list_bookings` | `customer_email: str = ""`, `status: str = ""` | `str` (JSON) | List bookings filtered by email and/or status (`CONFIRMED`, `CANCELLED`). |
| `reschedule_booking` | `booking_id`, `new_date`, `new_start_time`, `new_end_time` | `str` (JSON) | Move a `CONFIRMED` booking to a new non-conflicting window and recalculate cost. |
| `cancel_booking` | `booking_id: str`, `reason: str = ""` | `str` (JSON) | Cancel a booking and free the time slot. |

### Pre-seeded Bookable Resources
- `room-atlas` — **Atlas Boardroom** (`meeting_room`, capacity 12, \$75/hr, Floor 3, Wing A)
- `room-nova` — **Nova Huddle Pod** (`meeting_room`, capacity 4, \$30/hr, Floor 2, Wing B)
- `desk-zen-01` — **Zen Focus Desk 01** (`desk`, capacity 1, \$12/hr, Floor 1, Quiet Zone)
- `consult-ai` — **AI Architecture Clinic** (`consultation`, capacity 2, \$120/hr, Virtual / Room 401)

---

## Getting Started (Docker)

### 1. Configure Your Project Key
Create a `.env` file from `.env.example` and add your Project Key from the [Graftcode Portal](https://portal.graftcode.com/):

```bash
cp .env.example .env
# Edit .env and set GC_PROJECT_KEY=<your_project_key>
```

> **Security:** `.env` is listed in `.gitignore`. Never commit your `GC_PROJECT_KEY` to GitHub.

### 2. Build & Start Graftcode Gateway in Docker
Ensure Docker Desktop is running, then build and start the container:

```bash
docker compose up -d --build
```

- **Graftcode Vision:** http://localhost:80/GV
- **MCP Endpoint:** http://localhost:80/mcp
- **Health Check:** http://localhost:80/status

To view logs or stop the container:
```bash
docker compose logs -f
docker compose down
```

---

## Connect to AntiGravity

1. Start the Docker container (`docker compose up -d --build`).
2. Open Graftcode Vision at `http://localhost:80/GV` to inspect the discovered `BookingService` methods and copy the MCP configuration.
3. Add the server to AntiGravity's global MCP config at `~/.gemini/config/mcp_config.json` (or via **Additional Options (...) > MCP Servers** in the AntiGravity UI):

```json
{
  "mcpServers": {
    "booking-service": {
      "url": "http://localhost:80/mcp"
    }
  }
}
```

---

## Test End-to-End Agent Actions

### 1. Run Unit Tests
```bash
python3 -m unittest discover -s tests -v
```

### 2. Run the Full Booking Use Case via Docker MCP
With `docker compose up -d --build` running, execute the live MCP client verification script:
```bash
python3 tests/verify_mcp_usecase.py
```

### 3. Example Prompts for AntiGravity
Once `booking-service` is connected in AntiGravity, prompt it with real booking tasks:
- *"What rooms or desks are available to book, and what are their hourly rates?"*
- *"Check if Atlas Boardroom is free on 2026-12-28 from 09:00 to 11:00, and calculate the cost."*
- *"Book Atlas Boardroom for Anju (anju@example.com) on 2026-12-28 from 09:00 to 11:00 for an AI Workshop Live Demo."*
- *"Show all confirmed bookings for anju@example.com, then reschedule the booking to 14:00-15:00."*
- *"Cancel that booking because the meeting moved online."*
