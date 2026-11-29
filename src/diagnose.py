"""Run from the repository root: python src/diagnose.py. Never prints keys."""
import json
import sys
from groq import Groq
import config
import tools
from agent import safe_error


def main():
    print("APP_API_TOKEN configured:", bool(config.APP_API_TOKEN))
    print("GROQ_API_KEY configured:", bool(config.GROQ_API_KEY))
    print("MODEL_NAME:", config.MODEL_NAME)
    print("Tavily is not required for CSV analysis.")
    if not config.GROQ_API_KEY:
        print("FAIL: Add GROQ_API_KEY to .env locally or to the backend's Render environment.")
        return 1
    try:
        with Groq(api_key=config.GROQ_API_KEY, timeout=30, max_retries=0) as client:
            client.chat.completions.create(model=config.MODEL_NAME,
                messages=[{"role": "user", "content": "Reply with OK."}], max_tokens=64)
            print("PASS: Groq authentication and basic model request.")
            reply = client.chat.completions.create(model=config.MODEL_NAME,
                messages=[{"role": "user", "content": "Use calculate to compute 2+2."}],
                tools=tools.definitions(False),
                tool_choice={"type": "function", "function": {"name": "calculate"}},
                max_tokens=256, temperature=0)
            calls = reply.choices[0].message.tool_calls or []
            if not calls:
                print("FAIL: Model did not produce a tool call.")
                return 1
            call = calls[0]
            if call.function.name != "calculate":
                print("FAIL: Model did not select the requested tool.")
                return 1
            args = tools.Calculate.model_validate(json.loads(call.function.arguments))
            if tools.calculate(args.expression)["result"] != 4:
                print("FAIL: Model generated an unexpected calculation.")
                return 1
            print("PASS: Tool schema accepted; model generated a valid calculation call.")
            print("Next: restart the backend, load sample files in the UI, and test a new chat.")
            print("This checks the local environment, not a separately deployed Render environment.")
            return 0
    except Exception as exc:
        print("FAIL:", safe_error(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
