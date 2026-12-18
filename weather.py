import json
import os
import ssl
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

import certifi
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

mcp = FastMCP("Weather")
ssl_context = ssl.create_default_context(cafile=certifi.where())


def _get_api_key() -> str:
    api_key = os.getenv("WEATHERAPI_KEY")
    if not api_key:
        raise RuntimeError("WEATHERAPI_KEY is not set in the environment or .env.")
    return api_key


def _get_json(endpoint: str, params: dict[str, str]) -> dict:
    request_url = (
        f"https://api.weatherapi.com/v1/{endpoint}?"
        f"{urlencode(params)}"
    )
    try:
        with urlopen(request_url, timeout=10, context=ssl_context) as response:
            data = json.loads(response.read())
    except HTTPError as exc:
        response_body = exc.read().decode("utf-8", errors="replace")
        try:
            error_message = json.loads(response_body).get("error", {}).get(
                "message", response_body
            )
        except (json.JSONDecodeError, AttributeError):
            error_message = response_body or str(exc)
        raise RuntimeError(
            f"WeatherAPI returned HTTP {exc.code}: {error_message}"
        ) from exc
    except URLError as exc:
        raise RuntimeError(f"Could not connect to WeatherAPI: {exc.reason}") from exc

    if "error" in data:
        raise RuntimeError(f"WeatherAPI error: {data['error']['message']}")
    return data


def _format_location(location: dict) -> str:
    parts = [location.get("name"), location.get("region"), location.get("country")]
    return ", ".join(part for part in parts if part)


@mcp.tool()
def get_current_weather(city: str) -> str:
    """Get the current weather for a city in a readable summary."""
    city = city.strip()
    if not city:
        raise ValueError("City must not be empty.")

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


@mcp.tool()
def get_weather_forecast(city: str, days: int = 3) -> str:
    """Get the weather forecast for a city (1-3 days on WeatherAPI free plan)."""
    city = city.strip()
    if not city:
        raise ValueError("City must not be empty.")
    if days < 1 or days > 14:
        raise ValueError("days must be between 1 and 14.")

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


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
