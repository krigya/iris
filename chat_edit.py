"""Makes a Tk text box behave like any other Windows text box. Tk's own shortcuts are a mix of Windows and Emacs
(Ctrl+K deletes the line, Ctrl+Backspace deletes one letter, Ctrl+Z can wipe everything)."""
import tkinter as tk


def _kind(c: str) -> int:
    return 0 if c.isspace() else 1 if c.isalnum() or c in "_'’" else 2


def word_left(text: str, i: int) -> int:
    """Where Ctrl+Left goes from position i: the start of the word before it."""
    while i > 0 and _kind(text[i - 1]) == 0:
        i -= 1
    if i:
        k = _kind(text[i - 1])
        while i > 0 and _kind(text[i - 1]) == k:
            i -= 1
    return i


def word_right(text: str, i: int) -> int:
    """Where Ctrl+Right goes: the start of the next word."""
    n = len(text)
    if i < n and (k := _kind(text[i])):
        while i < n and _kind(text[i]) == k:
            i += 1
    while i < n and _kind(text[i]) == 0:
        i += 1
    return i


# Emacs habits built into Tk that no Windows app has
_REMOVE = "bdefhiknopt"


def setup(t: tk.Text):
    def bind(keys, fn):
        """Letters are bound both ways, so Caps Lock doesn't matter."""
        for k in keys:
            t.bind(k, lambda e, fn=fn: (fn(), "break")[1])

    def pos():
        return len(t.get("1.0", "insert"))

    def selected():
        return bool(t.tag_ranges("sel"))

    def delete(to):
        t.edit_separator()
        if selected():
            t.delete("sel.first", "sel.last")
        else:
            here, there = sorted((pos(), to(t.get("1.0", "end-1c"), pos())))
            t.delete(f"1.0+{here}c", f"1.0+{there}c")
        t.edit_separator()
        t.see("insert")

    def move(to, extend):
        old = t.index("insert")
        if extend and not selected():
            t.mark_set("sel_from", old)
        t.mark_set("insert", f"1.0+{to(t.get('1.0', 'end-1c'), pos())}c")
        t.tag_remove("sel", "1.0", "end")
        if extend:
            a, b = "sel_from", "insert"
            if t.compare(a, ">", b):
                a, b = b, a
            t.tag_add("sel", a, b)
        t.see("insert")

    def select_all():
        t.tag_add("sel", "1.0", "end-1c")
        t.mark_set("insert", "end-1c")

    def history(step):
        try:
            step()
        except tk.TclError:                              # nothing left to undo or redo
            pass
        t.see("insert")

    def paste():
        t.edit_separator()
        try:
            text = t.clipboard_get()
        except tk.TclError:                              # an image or nothing at all
            return
        if selected():
            t.delete("sel.first", "sel.last")
        t.insert("insert", text.replace("\r\n", "\n"))
        t.edit_separator()
        t.see("insert")

    for k in _REMOVE:
        bind((f"<Control-{k}>", f"<Control-{k.upper()}>"), lambda: None)
    bind(("<Control-BackSpace>",), lambda: delete(word_left))
    bind(("<Control-Delete>",), lambda: delete(word_right))
    bind(("<Control-Left>",), lambda: move(word_left, False))
    bind(("<Control-Right>",), lambda: move(word_right, False))
    bind(("<Control-Shift-Left>",), lambda: move(word_left, True))
    bind(("<Control-Shift-Right>",), lambda: move(word_right, True))
    bind(("<Control-a>", "<Control-A>"), select_all)
    bind(("<Control-z>",), lambda: history(t.edit_undo))
    bind(("<Control-y>", "<Control-Y>", "<Control-Shift-Z>", "<Control-Shift-z>"), lambda: history(t.edit_redo))
    bind(("<<Paste>>",), paste)
    t.bind("<Key>", lambda e: t.edit_separator() if e.char and e.char.isspace() else None, add="+")   # undo by word

    menu = tk.Menu(t, tearoff=0)
    for label, event in (("Undo", None), ("Cut", "<<Cut>>"), ("Copy", "<<Copy>>"), ("Paste", "<<Paste>>")):
        menu.add_command(label=label, command=(lambda e=event: t.event_generate(e)) if event else
                         lambda: history(t.edit_undo))
    menu.add_command(label="Select all", command=select_all)

    def popup(e):
        t.focus_set()
        menu.tk_popup(e.x_root, e.y_root)
        menu.grab_release()
    t.bind("<Button-3>", popup)
