import asyncio

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_groq import ChatGroq
from langchain_mcp_adapters.client import MultiServerMCPClient

load_dotenv()

# Timeout budgets prevent a hung MCP server or LLM call from freezing the CLI.
MCP_CONNECT_TIMEOUT_SECONDS = 10.0
AGENT_TURN_TIMEOUT_SECONDS = 45.0

SERVER_CONFIGS = {
    "math": {
        "command": "python",
        "args": ["mathserver.py"],
        "transport": "stdio",
    },
    "weather": {
        "transport": "streamable_http",
        "url": "http://localhost:8000/mcp",
    },
}


async def _load_tools_with_fallback(server_configs: dict) -> list:
    """Load tools from each MCP server independently for graceful degradation.

    If one server (e.g., weather on localhost:8000) is down or times out, we log
    a warning and continue with the remaining healthy servers instead of crashing.
    """
    tools = []
    for name, config in server_configs.items():
        try:
            client = MultiServerMCPClient({name: config})
            server_tools = await asyncio.wait_for(
                client.get_tools(), timeout=MCP_CONNECT_TIMEOUT_SECONDS
            )
            tools.extend(server_tools)
            print(f"[MCP] Loaded {len(server_tools)} tool(s) from '{name}'.")
        except Exception as exc:
            print(
                f"[Warning] Could not connect to '{name}' MCP server ({exc}). "
                "Continuing without its tools."
            )
    return tools


def _build_agent(model_name: str, tools: list, system_prompt: str):
    """Create an agent with LLM-level request timeout and built-in transient retries."""
    model = ChatGroq(
        model=model_name,
        timeout=30.0,   # Cap individual LLM API calls
        max_retries=2,  # Retry transient 429/5xx Groq errors automatically
    )
    return create_agent(model, tools, system_prompt=system_prompt)


async def main():
    tools = await _load_tools_with_fallback(SERVER_CONFIGS)
    if not tools:
        print("[Error] No MCP tools could be loaded. Exiting.")
        return

    system_prompt = (
        "You are a helpful, concise chatbot. Use tools when they are needed. "
        "For weather requests, use get_current_weather for current conditions, "
        "get_weather_forecast for upcoming weather, and get_weather_history for "
        "recent past dates. Always reply in clear, user-readable prose or bullet "
        "points—never output raw JSON. Ask for the city (or dates for historical "
        "requests) if missing, and do not invent values that are absent."
    )

    # Primary and fallback agents: if the primary model fails or hits rate limits,
    # fall back to a smaller/faster model for the current turn.
    primary_agent = _build_agent("openai/gpt-oss-20b", tools, system_prompt)
    fallback_agent = _build_agent("llama-3.1-8b-instant", tools, system_prompt)

    print(primary_agent.get_graph().draw_mermaid())
    messages = []

    print("Chatbot ready. Type 'exit' or 'quit' to stop.")
    while True:
        try:
            user_input = await asyncio.to_thread(input, "You: ")
        except EOFError:
            break

        if user_input.strip().lower() in {"exit", "quit"}:
            break
        if not user_input.strip():
            continue

        # Append to a candidate list first so a failed turn doesn't corrupt history.
        pending_messages = [*messages, {"role": "user", "content": user_input}]
        try:
            response = await asyncio.wait_for(
                primary_agent.ainvoke({"messages": pending_messages}),
                timeout=AGENT_TURN_TIMEOUT_SECONDS,
            )
            messages = response["messages"]
            print("Assistant:", messages[-1].content)
        except Exception as primary_exc:
            print(
                f"[Warning] Primary model failed ({primary_exc}); "
                "retrying with fallback model..."
            )
            try:
                response = await asyncio.wait_for(
                    fallback_agent.ainvoke({"messages": pending_messages}),
                    timeout=AGENT_TURN_TIMEOUT_SECONDS,
                )
                messages = response["messages"]
                print("Assistant:", messages[-1].content)
            except Exception as fallback_exc:
                print(
                    f"[Error] Both primary and fallback models failed: {fallback_exc}"
                )

    print("Chat ended.")


if __name__ == "__main__":
    asyncio.run(main())