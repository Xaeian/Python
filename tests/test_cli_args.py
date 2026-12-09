# tests/test_cli_args.py

"""Shared pieces of the `xn` subcommands: a missing extra, named, with its install as the tip."""

import re
from pathlib import Path
import pytest
import xaeian
from xaeian.extras import MissingExtra
from xaeian.cli.args import missing

ANSI = re.compile(r"\x1b\[[0-9;]*m")

def a_missing_extra_is_named_and_its_install_is_the_tip(capsys):
  with pytest.raises(SystemExit) as e:
    missing(MissingExtra("Install with: pip install xaeian[media]"))
  assert e.value.code == 1
  out = ANSI.sub("", capsys.readouterr().out)
  assert "ERR Missing xaeian[media]\n" in out
  assert "TIP Install it: pip install xaeian[media]" in out

def every_missing_extra_reads_install_with():
  """`missing` takes the command out of this form, so every raise keeps it."""
  said = [m for path in Path(xaeian.__file__).parent.rglob("*.py")
    for m in re.findall(r'MissingExtra\("([^"]*)"\)', path.read_text(encoding="utf-8"))]
  assert said
  assert [m for m in said if not m.startswith("Install with: ")] == []
