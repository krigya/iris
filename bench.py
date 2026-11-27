"""Speed test: finds what makes the brain slow.  Run: python bench.py"""
import time

import anthropic

import config
from brain.prompts import build_system_prompt
from tools import get_schemas

client = anthropic.Anthropic(api_key=config.API_KEY, base_url=config.BASE_URL)
QUESTION = [{"role": "user", "content": "What's the capital of France?"}]


def test(label, **kw):
    t0, first, kinds = time.time(), None, set()
    with client.messages.stream(model=config.FAST_MODEL, max_tokens=300, messages=QUESTION, **kw) as s:
        for ev in s:
            if ev.type == "content_block_start":
                kinds.add(ev.content_block.type)
            if ev.type == "content_block_delta" and first is None and ev.delta.type == "text_delta":
                first = time.time() - t0
    first_txt = f"{first:.2f}s" if first is not None else "none"
    print(f"{label:32} first word {first_txt:>6} | total {time.time() - t0:5.2f}s | blocks: {sorted(kinds)}")


import sys

model = sys.argv[1] if len(sys.argv) > 1 else config.FAST_MODEL
config.FAST_MODEL = model
print(f"Model: {model}")
sp, tl = build_system_prompt(), get_schemas()
for run in (1, 2):
    print(f"\n--- run {run} ---")
    test("current setup (/no_think)", system=sp + "\n/no_think", tools=tl, extra_body={"think": False})
    test("Claude-style thinking=disabled", system=sp, tools=tl, thinking={"type": "disabled"})
    test("both", system=sp + "\n/no_think", tools=tl, thinking={"type": "disabled"})
