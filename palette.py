"""Iris's colours, shared by the icon, the orb and the chat window."""
CYAN, INDIGO, VIOLET = "#38d6fa", "#5446f0", "#a45cff"      # the three petals: top, right, left
WHITE, GREY, AMBER = "#f0faff", "#8a8f98", "#ffb547"


def rgb(hex_colour: str) -> tuple[int, int, int]:
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
