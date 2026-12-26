"""Checks the model settings in .env with a two-step tool conversation, before you rely on them in an incident.

    docker compose run --rm nightwatch python -m nightwatch.check_llm
"""
import asyncio
import sys

from . import config as C
from .agent import tools
from .agent.llm import AnthropicBrain, LLMError, OpenAIBrain, Result


async def main() -> int:
    if C.LLM_PROVIDER == "rules":
        print("No API key found. Set one in .env, save the file, and run this again.")
        return 1
    key = C.ANTHROPIC_API_KEY if C.LLM_PROVIDER == "anthropic" else C.OPENAI_API_KEY
    print(f"Key found ({len(key)} characters). Model: {C.LLM_MODEL or 'default'}")
    try:
        brain = (AnthropicBrain if C.LLM_PROVIDER == "anthropic" else OpenAIBrain)(
            "This is a connection test, not a real incident. Call service_overview once. After its result, reply with the word ready.", tools.specs())
        turn = await brain.next([])
        if not turn.calls:
            print(f"FAILED: {brain.name} answered without calling a tool. Pick a model that supports tool calling.")
            return 1
        print(f"Step 1 of 2: the model called {turn.calls[0].name}")
        await brain.next([Result(c, f"T{i}", '{"most_abnormal_first": []}') for i, c in enumerate(turn.calls, 1)])
    except LLMError as e:
        print(f"FAILED: {e}")
        return 1
    print("Step 2 of 2: the model accepted the tool result")
    print(f"OK: {brain.name} is ready. Start NightWatch with: docker compose up")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
