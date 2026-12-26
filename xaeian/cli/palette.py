# xaeian/cli/palette.py

"""
Palette of the `xn` tools: one meaning per color, picked here alone.

A message colors a value by what it is, never by a hue it likes,
so a new message reads like the old ones and no color stands for two kinds:

- teal: a file or folder, read or written, through `fmt_path`
- blue: a quantity, a count through `fmt_count` or a measure such as `12.3MB`
- lime: the width of a table, its count of columns
- sky: a name of a column, host, extra, release or tag; several through `fmt_list`
- violet: a branch; gold: a commit; cyan: a tool
- cream: a handle through `fmt_id`; grey: the ground and notes

Four things keep colors of their own: a command through `fmt_cmd`, `xn` gold in it,
the drawing of `xn tree`, which shows a folder as a console does,
the list of `xn commit`: a path plain, then `new` cream, `changed` grey or `deleted` salmon,
and the list of `xn wifi`: a network cream, its password plain, an open one grey as a whole.
"""

from ..colors import Color as c, fmt_count

CHANGES = {"new": c.CREAM, "changed": c.GREY, "deleted": c.SALMON}

# The roles `xaeian.colors` leaves to `xn`
def fmt_change(word:str) -> str: return f"{CHANGES[word]}{word}{c.END}"
def fmt_value(text:object) -> str: return f"{c.BLUE}{text}{c.END}"
def fmt_columns(n:int) -> str: return fmt_count(n, "column", color=c.LIME)
def fmt_name(name:object) -> str: return f"{c.SKY}{name}{c.END}"
def fmt_branch(name:str) -> str: return f"{c.VIOLET}{name}{c.END}"
def fmt_sha(commit:str) -> str: return f"{c.GOLD}{commit[:7]}{c.END}"
def fmt_tool(name:str) -> str: return f"{c.CYAN}{name}{c.END}"
def fmt_network(name:str) -> str: return f"{c.CREAM}{name}{c.END}"
