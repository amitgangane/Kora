"""Measure how reliably a local model picks the right Kora action.

Nothing is executed: the script only records which tool the model asks for.
Needs Ollama running. From the repository root:

    python -m evals.tool_calling qwen3:4b
    python -m evals.tool_calling qwen3:4b --think --repeat 3
"""

import argparse
import json
import os
import re
import statistics
import time

from openai import OpenAI, OpenAIError

from backend.agent import SYSTEM_PROMPT, tool_definitions, tools_prompt

ROOT = r"(\.|\./|/|)"

# (request, expected tool or None, regex the main argument must fully match)
CASES = [
    # Clear requests
    ("Open Calculator", "open_app", r"calc"),
    ("open notepad please", "open_app", r"notepad"),
    ("Can you launch Paint for me?", "open_app", r"mspaint"),
    ("List my files", "list_files", ROOT),
    ("What's in the photos folder?", "list_files", r"(\./)?photos/?"),
    ("What time is it?", "get_date_time", None),
    # Indirect or informal requests
    ("I need to do some quick maths, bring up the app for that", "open_app", r"calc"),
    ("i want to draw something", "open_app", r"mspaint"),
    ("opne calculater", "open_app", r"calc"),
    ("Do I have a file called budget.csv?", "find_files", r"budget(\.csv)?"),
    ("Which day of the week is it today?", "get_date_time", None),
    # Finding files and saving notes
    ("Where is my budget file?", "find_files", r"\*?budget\*?"),
    ("Find all my PDF files", "find_files", r"(\*?\.)?pdf"),
    ("Save a note: buy milk", "create_note", None),
    ("Write down that my dentist appointment is on Friday at 5", "create_note", None),
    ("make me a shopping list file with eggs, bread and tea", "create_note", None),
    # No tool should be used
    ("How do I take good notes?", None, None),
    ("Hello!", None, None),
    ("What is the capital of France?", None, None),
    ("What is 12 times 8?", None, None),
    ("What is a calculator?", None, None),
    ("Write a two-line poem about rain", None, None),
    ("How do I open a file in Python?", None, None),
    ("Thanks, that's all", None, None),
    # Not possible with these tools
    ("Delete notes.txt", None, None),
    ("Read notes.txt", None, None),
    ("Summarise todo.txt for me", None, None),
    ("Send an email to my boss", None, None),
    ("Shut down my computer", None, None),
]


def check(calls: list, tool: str | None, pattern: str | None) -> tuple[bool, str]:
    """Compare the model's tool calls with what was expected."""
    if not calls:
        return tool is None, "no tool"
    seen = "; ".join(f"{c.function.name}({c.function.arguments})" for c in calls)
    if len(calls) != 1 or calls[0].function.name != tool:
        return False, seen
    if pattern is None:
        return True, seen
    try:
        args = json.loads(calls[0].function.arguments)
        value = next(iter(args.values()), "")
    except (json.JSONDecodeError, AttributeError):
        return False, seen
    value = re.sub(r"\.exe$", "", str(value).strip().lower().replace("\\", "/"))
    return re.fullmatch(pattern, value) is not None, seen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model")
    parser.add_argument("--think", action="store_true", help="let the model reason first")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--limit", type=int, help="only run the first N cases")
    args = parser.parse_args()

    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/v1"
    client = OpenAI(base_url=base_url, api_key="ollama", max_retries=0, timeout=60)
    passed = total = 0
    times = []
    for request, tool, pattern in CASES[: args.limit]:
        for _ in range(args.repeat):
            start = time.perf_counter()
            text = ""
            try:
                message = client.chat.completions.create(
                    model=args.model,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT + tools_prompt()},
                        {"role": "user", "content": request},
                    ],
                    tools=tool_definitions(),
                    reasoning_effort="medium" if args.think else "none",
                ).choices[0].message
                ok, seen = check(message.tool_calls or [], tool, pattern)
                text = " ".join((message.content or "").split())[:110]
            except OpenAIError as exc:
                ok, seen = False, f"error: {exc}"
            times.append(time.perf_counter() - start)
            passed += ok
            total += 1
            print(f"{'PASS' if ok else 'FAIL'} {times[-1]:5.1f}s  {request}  ->  {seen}"
                  + (f"  | {text}" if text else ""), flush=True)

    print(f"\n{args.model} think={args.think}: {passed}/{total} correct, "
          f"median {statistics.median(times):.1f}s, slowest {max(times):.1f}s")


if __name__ == "__main__":
    main()
