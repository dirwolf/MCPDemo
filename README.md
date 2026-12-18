# MCPDemo

A Python [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) demo using LangChain, `langchain-mcp-adapters`, and Groq (`ChatGroq`) to connect an interactive CLI chatbot to multiple MCP tool servers.

## Components

- **`client.py`** — Interactive CLI chatbot using `MultiServerMCPClient` and `ChatGroq` (`openai/gpt-oss-20b`).
- **`mathserver.py`** — MCP server over `stdio` exposing `add` and `multiply` tools.
- **`weather.py`** — MCP server over `streamable-http` (`http://localhost:8000/mcp`) backed by [WeatherAPI](https://www.weatherapi.com/), exposing:
  - `get_current_weather(city)`
  - `get_weather_forecast(city, days=3)`
  - `get_weather_history(city, start_date, end_date)`
- **`neon.ts`** — Neon project and branch configuration.

## Setup

1. **Create and activate a virtual environment, then install dependencies:**

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables in `.env`:**

   ```env
   GROQ_API_KEY=your_groq_api_key
   WEATHERAPI_KEY=your_weatherapi_key
   ```

   If using Neon Postgres, also set `DATABASE_URL` (or run `neon init` to populate Neon environment variables).

## Running

1. **Start the Weather MCP server** in one terminal:

   ```bash
   python weather.py
   ```

2. **Start the chatbot client** in a second terminal (this automatically launches `mathserver.py` via `stdio`):

   ```bash
   python client.py
   ```

Type `exit` or `quit` to end the chat.
