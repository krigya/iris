"""Phase 2a: push-to-talk voice interface.
Press Enter, speak, pause - Iris answers out loud. Type q + Enter to quit."""
import anthropic

from brain import Brain
from voice.stt import load_whisper, record_until_silence, transcribe
from voice.tts import Speaker


def main():
    print("Loading...")
    iris = Brain()
    whisper = load_whisper()
    speaker = Speaker()
    speaker.say("Iris online.")

    while True:
        cmd = input("\n[Enter] to talk, q to quit: ").strip().lower()
        if cmd == "q":
            speaker.say("Powering down.")
            break

        print("Listening...")
        text = transcribe(whisper, record_until_silence())
        if not text:
            print("(didn't catch that)")
            continue
        print(f"You: {text}")

        try:
            reply = iris.chat(text)
        except anthropic.APIError as e:
            reply = f"Error talking to the brain: {e}"
        print(f"Iris: {reply}")
        speaker.say(reply)


if __name__ == "__main__":
    main()
