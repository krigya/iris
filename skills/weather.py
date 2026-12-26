"""Weather in one sentence."""
import re

import config
from . import skill


@skill(r"(?:what(?:'s| is)|how(?:'s| is)) (?:the |today's |tomorrow's )?(?:weather|forecast)(?: like| looking| going to be)*(?: outside| today| tomorrow| now)*|"
       r"weather(?: today| tomorrow)?|(?:is it|will it|is it going to|gonna) (?:be )?(?:rain(?:ing|y)?|snow(?:ing)?|cold|hot|warm|dry|sunny)(?: today| tomorrow| later| outside| tonight)?|"
       r"do i need (?:an? |my )?(?:umbrella|coat|jacket)(?: today| tomorrow)?|how (?:cold|hot|warm) is it(?: outside| today| tomorrow)?")
def weather(m, remote):
    from integrations import weather as w
    text = m.group(0)
    day = 1 if "tomorrow" in text else 0
    try:
        if re.search(r"umbrella|rain", text):
            wet = w.rain(day)
            return f"Yes, {wet}." if wet else f"No, it should stay dry{' tomorrow' if day else ''}."
        return w.summary(day)
    except Exception as e:
        config.log(f"[weather] {type(e).__name__}: {e}")
        return "I can't get the weather right now."
