"""Times each part of the voice pipeline separately.  Run: python bench_voice.py"""
import time

from brain import Brain

QUESTIONS = ["what's the time?", "what's two plus two?", "tell me one fun fact about Jupiter"]


def brain_test(iris, label):
    print(f"\n--- brain: {label} ---")
    for q in QUESTIONS:
        t0, first, out = time.time(), None, ""
        for piece in iris.chat_stream(q, voice=True):
            if first is None:
                first = time.time() - t0
            out += piece
        print(f"first word {first:.2f}s | total {time.time() - t0:.2f}s | {out.strip()[:60]}")


iris = Brain()
iris.warm_up(voice=True)
brain_test(iris, "alone")

from voice.tts import Speaker          # noqa: E402
speaker = Speaker()
print("\n--- voice synthesis ---")
for s in ["It's one thirty-eight PM.", "Jupiter is the largest planet in our solar system."]:
    t0 = time.time()
    audio, rate = speaker._synth(s)
    print(f"made {len(audio) / rate:.1f}s of speech in {time.time() - t0:.2f}s | {s}")

from voice.stt import load_whisper     # noqa: E402
whisper = load_whisper()
iris.reset()
brain_test(iris, "with Whisper + voice loaded")
