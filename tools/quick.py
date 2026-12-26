"""Lets the brain use the instant skills (timers, volume, media, lock, keys) when his wording didn't match one.
The brain rewords the request as a plain command; the same skill code then does it, with the same rules."""
import skills
from . import tool

NOT_DONE = "NOT done: that isn't a command I know. Tell him in one sentence that you couldn't do it."


@tool(
    "quick_command",
    "Set, check or cancel a timer or reminder; weather; daily briefing; change the volume (whole PC or one app); play, pause or skip music; say what's "
    "playing; lock the PC; press a shortcut. Pass ONE plain command, reworded like these: 'set a timer for 30 seconds', "
    "'cancel the timer', 'how long is left on the timer', 'set the volume to 40', 'turn it down', 'mute discord', "
    "'pause the music', 'next song', 'lock my pc', 'press ctrl+s', 'remind me to call mum at 6pm', 'what are my reminders', 'what's the weather tomorrow', 'brief me'. Also how long he used an app: 'how long did I play rocket league yesterday' "
    "(or 'on 25 december', 'this week'). For several things, call it once for each. "
    "Then tell him what it returned.",
    {"command": {"type": "string", "description": "The plain command."}},
    ["command"],
)
def quick_command(command: str, remote: bool = False):
    return skills.handle(command, remote=remote) or NOT_DONE
