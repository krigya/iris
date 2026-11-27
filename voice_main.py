"""Phase 2b: hands-free voice.

Say "Iris, <request>" (or just "Iris", wait for "Yes?", then ask).
After she answers you have a few seconds to follow up without saying her name.
Talk over her to interrupt.
"Iris, go to sleep" = stop listening until "Iris, wake up".
"Iris, shut down" = quit.  Ctrl+C also quits.
"""
import os
import re
import time

import anthropic

from brain import Brain
from voice.mic import SILENCE_END, calibrate, record_utterance
from voice.stt import load_whisper, transcribe
from voice.tts import Speaker

FOLLOW_UP_SECONDS = float(os.getenv("IRIS_FOLLOW_UP", "5"))

# Whisper sometimes mishears the name - accept common variants.
WAKE = re.compile(r"\b(?:hey|hi|ok|okay|yo)?[\s,]*\b(iris|irus|iras|irish|eyeris|i ris)\b[\s,.!?]*",
                  re.IGNORECASE)
SLEEP = re.compile(r"\b(go to sleep|stop listening|sleep mode)\b", re.IGNORECASE)
WAKE_UP = re.compile(r"\b(wake up|start listening)\b", re.IGNORECASE)
QUIT = re.compile(r"\b(shut ?down|power (down|off)|turn (yourself )?off|quit|exit|log off|go offline)\b", re.IGNORECASE)


def main():
    print("Loading...")
    iris = Brain()
    whisper = load_whisper()
    speaker = Speaker()
    print("Loading brain onto GPU...")
    iris.warm_up(voice=True)
    print("Calibrating mic - stay quiet for a second...")
    calibrate()
    speaker.say("Iris online.", interruptible=False)
    print('\nListening. Say "Iris, ..."  (Ctrl+C to quit)\n')

    asleep = False
    follow_up = False          # True = next utterance doesn't need her name
    prefix = None              # audio captured when you interrupted her

    while True:
        audio = record_utterance(start_timeout=FOLLOW_UP_SECONDS if follow_up and not prefix else None,
                                 prefix=prefix)
        prefix = None
        t_heard = time.time()
        text = transcribe(whisper, audio)
        if not text:
            follow_up = False
            continue

        # --- decide whether this is meant for Iris ---
        if follow_up:
            command = WAKE.sub("", text, count=1).strip(" ,.!?") if WAKE.match(text) else text
        else:
            m = WAKE.search(text)
            if not m:
                continue                      # not talking to Iris
            command = (text[:m.start()] + " " + text[m.end():]).strip(" ,.!?")
        follow_up = False

        print(f"You: {text}")

        # --- sleep / wake / quit ---
        if asleep:
            if WAKE_UP.search(text):
                asleep = False
                speaker.say("I'm back.", interruptible=False)
            continue
        if SLEEP.search(command):
            asleep = True
            speaker.say("Going quiet. Say Iris, wake up, when you need me.", interruptible=False)
            continue
        if QUIT.search(command):
            speaker.say("Powering down.", interruptible=False)
            break

        # just "Iris" on its own -> ask what he wants
        if not command:
            speaker.say("Yes?", interruptible=False)
            command = transcribe(whisper, record_utterance(start_timeout=6))
            if not command:
                continue
            print(f"You: {command}")
            command = WAKE.sub(" ", command).strip(" ,.!?")
            if QUIT.search(command):
                speaker.say("Powering down.", interruptible=False)
                break
            if SLEEP.search(command):
                asleep = True
                speaker.say("Going quiet. Say Iris, wake up, when you need me.", interruptible=False)
                continue

        # --- think and speak (streamed: she starts talking on the first sentence) ---
        t_ask = time.time()
        first_sound, first_token = {}, {}
        print("Iris: ", end="", flush=True)

        def tokens():
            gen = iris.chat_stream(command, voice=True)
            try:
                for piece in gen:
                    first_token.setdefault("t", time.time())
                    print(piece, end="", flush=True)
                    yield piece
            except anthropic.APIError as e:
                yield f"Error talking to the brain: {e}"
            finally:
                gen.close()

        captured = speaker.speak_stream(tokens(), on_first_audio=lambda: first_sound.setdefault("t", time.time()))
        now = time.time()
        ack = first_sound.get("t", now) - t_heard + SILENCE_END
        brain = first_token.get("t", now) - t_ask
        print(f"\n[latency] pause {SILENCE_END:.1f}s | speech-to-text {t_ask - t_heard:.2f}s | "
              f"brain first word {brain:.2f}s | she started talking {ack:.2f}s after you stopped\n")
        if captured:                          # you talked over her
            print("(interrupted)")
            prefix = captured
        follow_up = True


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nIris: Powering down.")
