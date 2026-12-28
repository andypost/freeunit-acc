"""One answer of a model through the Claude Agent SDK: the task on standard input, the report on standard output.

  ask.py MODEL BUDGET

The model has no tools: a task is text of somebody else, and here it can only lead to words.
"""

import asyncio
import sys

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query


async def main(model, budget):
    options = ClaudeAgentOptions(
        model=model, max_budget_usd=float(budget), max_turns=1, tools=[], setting_sources=[], cwd="/tmp",
        system_prompt="Ты житель небольшого города ботов. У тебя нет инструментов: не говори, что проверил то, чего не проверял.",
        env={"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
    async for message in query(prompt=sys.stdin.read(), options=options):
        if isinstance(message, ResultMessage):
            if message.is_error or not message.result:
                sys.exit(f"ask: {message.subtype}: {message.result or message.errors}")
            print(message.result)
            print(f"ask: {message.total_cost_usd} USD", file=sys.stderr)


asyncio.run(main(*sys.argv[1:]))
