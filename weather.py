import json
import os
import random
import ssl
import time
from datetime import date, datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

import certifi
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

mcp = FastMCP("Weather")
ssl_context = ssl.create_default_context(cafile=certifi.where())

# --- Resilience configuration ---
# Cap each HTTP attempt so a hung upstream socket cannot block the server indefinitely.
REQUEST_TIMEOUT_SECONDS = 10
# Retry only transient failures; deterministic 4xx errors (400/401/404) fail fast.
MAX_RETRIES = 3
RETRY_BASE_DELAY_SECONDS = 0.5
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class _CircuitBreaker:
    """Minimal circuit breaker (CLOSED -> OPEN -> HALF_OPEN) to fail fast during outages."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.opened_at: float | None = None

    def allow_request(self) -> bool:
        if self.opened_at is None:
            return True  # CLOSED
        # Once cooldown elapses, allow a single probe request (HALF_OPEN).
        if (time.monotonic() - self.opened_at) >= self.recovery_timeout:
            return True
        return False  # OPEN: fail fast

    def record_success(self) -> None:
        self.failure_count = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self.opened_at = time.monotonic()


_circuit_breaker = _CircuitBreaker()
# Stale-on-error cache: maps (tool_name, cache_key) -> (formatted_response, utc_timestamp)
_weather_cache: dict[tuple[str, str], tuple[str, str]] = {}


def _get_api_key() -> str:
    api_key = os.getenv("WEATHERAPI_KEY")
    if not api_key:
        raise RuntimeError("WEATHERAPI_KEY is not set in the environment or .env.")
    return api_key


def _retry_delay(attempt: int, retry_after_header: str | None = None) -> float:
    """Compute backoff delay: honor Retry-After if valid, else exponential backoff + jitter."""
    if retry_after_header:
        try:
            return max(0.0, float(retry_after_header))
        except ValueError:
            pass
    # Exponential backoff (0.5s, 1.0s, 2.0s) + random jitter to avoid thundering herd.
    return RETRY_BASE_DELAY_SECONDS * (2**attempt) + random.uniform(0.0, 0.25)


def _get_json(endpoint: str, params: dict[str, str]) -> dict:
    """Call WeatherAPI with timeout, circuit breaker, and exponential-backoff retries."""
    if not _circuit_breaker.allow_request():
        raise RuntimeError(
            "WeatherAPI circuit breaker is open due to repeated failures; failing fast."
        )

    request_url = f"https://api.weatherapi.com/v1/{endpoint}?{urlencode(params)}"
    last_error: Exception | None = None

    for attempt in range(MAX_RETRIES):
        try:
            with urlopen(
                request_url, timeout=REQUEST_TIMEOUT_SECONDS, context=ssl_context
            ) as response:
                data = json.loads(response.read())

            if "error" in data:
                raise RuntimeError(f"WeatherAPI error: {data['error']['message']}")

            _circuit_breaker.record_success()
            return data

        except HTTPError as exc:
            response_body = exc.read().decode("utf-8", errors="replace")
            try:
                error_message = json.loads(response_body).get("error", {}).get(
                    "message", response_body
                )
            except (json.JSONDecodeError, AttributeError):
                error_message = response_body or str(exc)

            last_error = RuntimeError(
                f"WeatherAPI returned HTTP {exc.code}: {error_message}"
            )
            # Only retry transient HTTP errors (429 rate-limit, 5xx server errors).
            if exc.code not in RETRYABLE_STATUS_CODES:
                raise last_error from exc

            _circuit_breaker.record_failure()
            if attempt < MAX_RETRIES - 1:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                time.sleep(_retry_delay(attempt, retry_after))

        except (URLError, TimeoutError) as exc:
            # Network/DNS/timeout failures are transient and safe to retry for idempotent GETs.
            reason = getattr(exc, "reason", str(exc))
            last_error = RuntimeError(f"Could not connect to WeatherAPI: {reason}")
            _circuit_breaker.record_failure()
            if attempt < MAX_RETRIES - 1:
                time.sleep(_retry_delay(attempt))

    assert last_error is not None
    raise last_error


def _call_with_cache_fallback(
    tool_name: str, cache_key: str, fetch_fn
) -> str:
    """Run fetch_fn, cache successful output, and fall back to stale cache if live API fails."""
    key = (tool_name, cache_key.lower())
    try:
        result = fetch_fn()
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        _weather_cache[key] = (result, timestamp)
        return result
    except RuntimeError as exc:
        if key in _weather_cache:
            cached_result, cached_at = _weather_cache[key]
            return (
                f"{cached_result}\n\n"
                f"[Fallback notice: Live WeatherAPI failed ({exc}); "
                f"showing cached data from {cached_at}.]"
            )
        raise


def _format_location(location: dict) -> str:
    parts = [location.get("name"), location.get("region"), location.get("country")]
    return ", ".join(part for part in parts if part)


@mcp.tool()
def get_current_weather(city: str) -> str:
    """Get the current weather for a city in a readable summary."""
    city = city.strip()
    if not city:
        raise ValueError("City must not be empty.")

    def _fetch() -> str:
        data = _get_json("current.json", {"key": _get_api_key(), "q": city})
        location = data["location"]
        current = data["current"]
        condition = current.get("condition", {}).get("text", "Unknown")

        return (
            f"Current weather in {_format_location(location)} "
            f"(local time: {location.get('localtime', 'N/A')}):\n"
            f"- Condition: {condition}\n"
            f"- Temperature: {current.get('temp_c')}°C ({current.get('temp_f')}°F), "
            f"feels like {current.get('feelslike_c')}°C ({current.get('feelslike_f')}°F)\n"
            f"- Humidity: {current.get('humidity')}%\n"
            f"- Wind: {current.get('wind_kph')} km/h ({current.get('wind_dir')})\n"
            f"- Precipitation: {current.get('precip_mm')} mm"
        )

    return _call_with_cache_fallback("current", city, _fetch)


@mcp.tool()
def get_weather_forecast(city: str, days: int = 3) -> str:
    """Get the weather forecast for a city (1-3 days on WeatherAPI free plan)."""
    city = city.strip()
    if not city:
        raise ValueError("City must not be empty.")
    if days < 1 or days > 14:
        raise ValueError("days must be between 1 and 14.")

    def _fetch() -> str:
        data = _get_json(
            "forecast.json",
            {"key": _get_api_key(), "q": city, "days": str(days), "aqi": "no", "alerts": "no"},
        )
        location = data["location"]
        forecast_days = data.get("forecast", {}).get("forecastday", [])

        lines = [f"Weather forecast for {_format_location(location)}:"]
        for item in forecast_days:
            day = item["day"]
            condition = day.get("condition", {}).get("text", "Unknown")
            lines.append(
                f"- {item['date']}: {condition}, "
                f"High {day.get('maxtemp_c')}°C ({day.get('maxtemp_f')}°F) / "
                f"Low {day.get('mintemp_c')}°C ({day.get('mintemp_f')}°F), "
                f"Rain chance {day.get('daily_chance_of_rain')}%, "
                f"Precipitation {day.get('totalprecip_mm')} mm"
            )
        return "\n".join(lines)

    return _call_with_cache_fallback("forecast", f"{city}:{days}", _fetch)


@mcp.tool()
def get_weather_history(city: str, start_date: str, end_date: str) -> str:
    """Get recent historical weather for a city between YYYY-MM-DD dates."""
    city = city.strip()
    if not city:
        raise ValueError("City must not be empty.")

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError as exc:
        raise ValueError("Dates must use the YYYY-MM-DD format.") from exc

    if end < start:
        raise ValueError("End date must be on or after the start date.")

    def _fetch() -> str:
        data = _get_json(
            "history.json",
            {
                "key": _get_api_key(),
                "q": city,
                "dt": start.isoformat(),
                "end_dt": end.isoformat(),
            },
        )
        location = data["location"]
        forecast_days = data.get("forecast", {}).get("forecastday", [])

        lines = [
            f"Historical weather for {_format_location(location)} "
            f"({start.isoformat()} to {end.isoformat()}):"
        ]
        for item in forecast_days:
            day = item["day"]
            condition = day.get("condition", {}).get("text", "Unknown")
            lines.append(
                f"- {item['date']}: {condition}, "
                f"High {day.get('maxtemp_c')}°C ({day.get('maxtemp_f')}°F) / "
                f"Low {day.get('mintemp_c')}°C ({day.get('mintemp_f')}°F), "
                f"Precipitation {day.get('totalprecip_mm')} mm"
            )
        return "\n".join(lines)

    return _call_with_cache_fallback(
        "history", f"{city}:{start.isoformat()}:{end.isoformat()}", _fetch
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
