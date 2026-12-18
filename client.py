from langchain.agents import create_agent
from langchain_groq import ChatGroq
from langchain_mcp_adapters.client import MultiServerMCPClient


from dotenv import load_dotenv
load_dotenv()

import asyncio


async def main():
    client=MultiServerMCPClient({
            "math" :{
                "command" : "python",
                "args" : ["mathserver.py"],  ##absolute path
                "transport" : "stdio"
            },
            "weather" :{
                "transport" : "streamable_http",
                "url": "http://localhost:8000/mcp"
            }
    })
    
    tools = await client.get_tools()
    model=ChatGroq(model="openai/gpt-oss-20b")
    system_prompt = (
        "You are a helpful, concise chatbot. Use tools when they are needed. "
        "For weather requests, use get_current_weather for current conditions, "
        "get_weather_forecast for upcoming weather, and get_weather_history for "
        "recent past dates. Always reply in clear, user-readable prose or bullet "
        "points—never output raw JSON. Ask for the city (or dates for historical "
        "requests) if missing, and do not invent values that are absent."
    )
    agent=create_agent(model, tools, system_prompt=system_prompt)
    print(agent.get_graph().draw_mermaid())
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

        messages.append({"role": "user", "content": user_input})
        response = await agent.ainvoke({"messages": messages})
        messages = response["messages"]
        print("Assistant:", messages[-1].content)

    print("Chat ended.")


if __name__ == "__main__":
    asyncio.run(main())