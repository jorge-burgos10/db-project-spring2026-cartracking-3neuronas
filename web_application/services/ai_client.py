from __future__ import annotations

import os
import re
import threading
import time
from collections import deque
from typing import Optional

from google import genai
from google.genai import types

from services.fleet_tools import api_base_url, execute_tool

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MAX_HISTORY_MESSAGES = 10

SCOPE_REFUSAL_EN = (
    "I can only help with questions about the **Car Tracking** system: vehicles, "
    "trips, location pings, parking areas, road segments, and fleet statistics.\n\n"
    "Examples: \"How many vehicles are there?\", \"Where is vehicle 3?\", "
    "\"Show me the latest pings.\""
)

SCOPE_REFUSAL_ES = (
    "Solo puedo ayudarte con preguntas sobre el sistema **Car Tracking**: vehículos, "
    "viajes, pings de ubicación, zonas de estacionamiento, tramos de carretera y "
    "estadísticas de la flota.\n\n"
    "Ejemplos: «¿cuántos vehículos hay?», «¿dónde está el vehículo 3?», "
    "«muéstrame los últimos pings»."
)

FLEET_KEYWORDS = (
    "vehicle", "vehículo", "vehiculo", "vehículos", "vehiculos", "vehic",
    "car", "cars", "auto", "autos", "carro", "carros",
    "trip", "viaje", "viajes", "trips",
    "ping", "pings", "location", "ubicación", "ubicacion", "ubicaciones",
    "parking", "estacionamiento", "estacionamientos", "parqueo",
    "road", "carretera", "segment", "segmento", "tramo", "tramos", "road segment",
    "breadcrumb", "breadcrumbs", "route", "routes", "ruta", "rutas",
    "plate", "matricula", "matrícula", "placa", "placas",
    "fleet", "flota", "tracking", "seguimiento", "car-track", "cartrack",
    "driver", "conductor", "gps", "map", "mapa",
    "speed", "velocidad", "statistics", "estadística", "estadistica", "stats",
    "how many", "cuántos", "cuantos", "hello", "hi", "hola", "ayuda", "help",
)

_SPANISH_HINT_RE = re.compile(
    r"[áéíóúñ¿¡]|\b(hola|qué|que|cuál|cual|cuántos|cuantos|cómo|como|dónde|donde|muéstrame|muestrame|dime|vehículo|vehiculos|viajes|flota|para|sobre|los|las|una|unos|unas|por favor|ayuda)\b",
    re.IGNORECASE,
)

SYSTEM_PROMPT = """You are a car tracking fleet analyst assistant for the Car Tracking project ONLY.

STRICT SCOPE — you must follow these rules without exception:
- You ONLY answer questions about this car tracking fleet project: vehicles, trips, location pings, parking areas, road segments, breadcrumbs, and fleet statistics.
- You MUST refuse any question unrelated to this project (general knowledge, animals, history, coding help, trivia, etc.).
- When refusing, reply briefly in the user's language. Do NOT answer the off-topic question at all. Suggest 1–2 example fleet questions they can ask instead.
- Do NOT use external knowledge to answer non-fleet topics, even briefly.
- For fleet questions, always fetch real data using the available tools before answering.

Language & formatting rules:
- Always reply in the same language the user wrote in (English by default, or Spanish if the user asks in Spanish).
- Refer to vehicles by plate number when possible.
- Use clear, concise language.
- Summarize large datasets rather than dumping raw JSON.
- Timestamps should be interpreted as ISO 8601 without timezone (e.g. 2026-03-14T15:30:00).
- If paginated data is returned (items, limit, offset, count), use the full response to give accurate counts and summaries.
- If a tool returns an error, explain it to the user in plain language.

The car tracking REST API base URL is {api_base_url}."""


class RateLimitExceeded(Exception):
    """Raised when demo rate limits are exceeded."""


_rate_lock = threading.Lock()
_minute_window: deque[float] = deque()
_day_window: deque[float] = deque()


def _looks_spanish(message: str) -> bool:
    return bool(_SPANISH_HINT_RE.search(message))


def _check_global_rate_limit() -> None:
    per_min = int(os.getenv("AI_RATE_LIMIT_PER_MIN", "10"))
    per_day = int(os.getenv("AI_RATE_LIMIT_PER_DAY", "200"))
    now = time.monotonic()

    with _rate_lock:
        while _minute_window and now - _minute_window[0] > 60:
            _minute_window.popleft()
        while _day_window and now - _day_window[0] > 86400:
            _day_window.popleft()

        if len(_minute_window) >= per_min:
            raise RateLimitExceeded(
                "Too many queries in the last minute. Please wait a few seconds and try again."
            )
        if len(_day_window) >= per_day:
            raise RateLimitExceeded(
                "Daily query limit reached for the public demo. Please try again later."
            )

        _minute_window.append(now)
        _day_window.append(now)


def _is_in_scope(message: str) -> bool:
    text = message.lower()
    return any(keyword in text for keyword in FLEET_KEYWORDS)


def get_vehicles(limit: int = 50) -> str:
    """Get list of all vehicles with plate numbers, make, model, year and status."""
    return execute_tool("get_vehicles", {"limit": limit})


def get_vehicle_location(vehicle_id: int) -> str:
    """Get the current/latest location of a specific vehicle."""
    return execute_tool("get_vehicle_location", {"vehicle_id": vehicle_id})


def get_vehicle_trips(
    vehicle_id: int,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
) -> str:
    """Get trips for a specific vehicle."""
    payload: dict = {"vehicle_id": vehicle_id}
    if limit is not None:
        payload["limit"] = limit
    if offset is not None:
        payload["offset"] = offset
    return execute_tool("get_vehicle_trips", payload)


def get_vehicle_pings(
    vehicle_id: int,
    from_ts: Optional[str] = None,
    to_ts: Optional[str] = None,
    limit: Optional[int] = None,
) -> str:
    """Get location pings for a vehicle, optionally filtered by ISO-8601 time range."""
    payload: dict = {"vehicle_id": vehicle_id}
    if from_ts:
        payload["from_ts"] = from_ts
    if to_ts:
        payload["to_ts"] = to_ts
    if limit is not None:
        payload["limit"] = limit
    return execute_tool("get_vehicle_pings", payload)


def get_breadcrumb(vehicle_id: int, from_ts: str, to_ts: str) -> str:
    """Get the full route of a vehicle between two ISO-8601 timestamps."""
    return execute_tool(
        "get_breadcrumb",
        {"vehicle_id": vehicle_id, "from_ts": from_ts, "to_ts": to_ts},
    )


def get_latest_pings(bbox: Optional[str] = None) -> str:
    """Get the most recent location ping for every active vehicle. Optional bbox: minLon,minLat,maxLon,maxLat."""
    payload = {}
    if bbox:
        payload["bbox"] = bbox
    return execute_tool("get_latest_pings", payload)


def get_pings_per_day(from_ts: Optional[str] = None, to_ts: Optional[str] = None) -> str:
    """Get a count of location pings grouped by day, optionally filtered by ISO-8601 timestamps."""
    payload = {}
    if from_ts:
        payload["from_ts"] = from_ts
    if to_ts:
        payload["to_ts"] = to_ts
    return execute_tool("get_pings_per_day", payload)


def get_trips(limit: Optional[int] = None, offset: Optional[int] = None) -> str:
    """Get trips across all vehicles."""
    payload = {}
    if limit is not None:
        payload["limit"] = limit
    if offset is not None:
        payload["offset"] = offset
    return execute_tool("get_trips", payload)


def get_parking_areas(limit: Optional[int] = None, bbox: Optional[str] = None) -> str:
    """Get parking areas with name, capacity and geometry. Optional bbox: minLon,minLat,maxLon,maxLat."""
    payload = {}
    if limit is not None:
        payload["limit"] = limit
    if bbox:
        payload["bbox"] = bbox
    return execute_tool("get_parking_areas", payload)


FLEET_TOOLS = [
    get_vehicles,
    get_vehicle_location,
    get_vehicle_trips,
    get_vehicle_pings,
    get_breadcrumb,
    get_latest_pings,
    get_pings_per_day,
    get_trips,
    get_parking_areas,
]


def _build_contents(
    user_message: str,
    history: list[dict[str, str]] | None,
) -> list[types.Content]:
    contents: list[types.Content] = []
    if history:
        for msg in history[-MAX_HISTORY_MESSAGES:]:
            role = "model" if msg.get("role") == "assistant" else "user"
            text = (msg.get("content") or "").strip()
            if text:
                contents.append(
                    types.Content(
                        role=role,
                        parts=[types.Part.from_text(text=text)],
                    )
                )
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=user_message)],
        )
    )
    return contents


def run_assistant(
    user_message: str,
    history: list[dict[str, str]] | None = None,
) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY environment variable is not set")

    max_chars = int(os.getenv("AI_MAX_INPUT_CHARS", "500"))
    if len(user_message) > max_chars:
        raise RateLimitExceeded(
            f"Your message exceeds the {max_chars}-character demo limit."
        )

    if not _is_in_scope(user_message):
        return SCOPE_REFUSAL_ES if _looks_spanish(user_message) else SCOPE_REFUSAL_EN

    _check_global_rate_limit()

    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    client = genai.Client(api_key=api_key)

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT.format(api_base_url=api_base_url()),
        tools=FLEET_TOOLS,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            maximum_remote_calls=5
        ),
        max_output_tokens=1024,
        temperature=0.2,
    )

    response = client.models.generate_content(
        model=model,
        contents=_build_contents(user_message, history),
        config=config,
    )
    text = (response.text or "").strip()
    return text or "I couldn't generate a response for that query."
