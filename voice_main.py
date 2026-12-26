"""Iris in the terminal (handy for debugging - shows latency lines).
For the normal hidden version with the floating orb, run iris_app.py (or the 'Iris' shortcut)."""
from brain.ollama import unload_models
from voice.loop import VoiceLoop


class ConsoleUI:
    def state(self, name):
        pass

    def heard(self, text, typed=False):
        print(f"\nYou: {text}")

    def busy(self, on):
        pass

    def confirm(self, question):
        pass

    def hint(self, text):
        print(f"\n* {text}")

    def code(self, block):
        print(f"\n{block}")

    def problem(self, text):
        pass

    def notice(self, text):
        print(f"\n* {text}")

    def reply_start(self, typed=False):
        print("Iris: ", end="", flush=True)

    def reply_piece(self, text):
        print(text, end="", flush=True)

    def log(self, msg):
        print(f"\n{msg}" if msg.startswith("[") or msg.startswith("(") else msg)


if __name__ == "__main__":
    loop = VoiceLoop(ConsoleUI())
    try:
        loop.setup()
        loop.run()
    except KeyboardInterrupt:
        print("\nIris: Powering down.")
    finally:
        unload_models()
