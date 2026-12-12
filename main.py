"""Phase 1: text interface to Iris.

Commands:
  /deep <msg>   force the smarter model
  /reset        clear short-term conversation memory
  /quit         exit
"""
import anthropic

from brain import Brain
from brain.ollama import unload_models


def main():
    iris = Brain()
    print("Iris online. (/deep, /reset, /quit)\n")

    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nIris: Powering down.")
            break
        if not text:
            continue
        if text == "/quit":
            print("Iris: Powering down.")
            break
        if text == "/reset":
            iris.reset()
            print("Iris: Short-term memory cleared.\n")
            continue

        deep = text.startswith("/deep ")
        if deep:
            text = text[6:]

        try:
            reply = iris.chat(text, force_deep=deep)
        except anthropic.APIError as e:
            reply = f"[API error: {e}]"
        print(f"Iris: {reply}\n")


if __name__ == "__main__":
    try:
        main()
    finally:
        unload_models()
