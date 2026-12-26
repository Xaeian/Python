# xaeian/cli/_table.py

"""
A CSV file as people save it, read into columns for `xn plot`, and which of them lead.

UTF-16 is known by its BOM, UTF-8 is tried next and Windows-1250 last.
The delimiter is a tab, `;` or `,`, whichever parts most lines into as many cells, else blanks;
a comma beside another delimiter is a decimal point.
The header stands above the data, past the lines that describe the file,
and a file without one starts with its data.
"""

import codecs, csv, re
from collections import Counter
from itertools import islice, zip_longest
from typing import NamedTuple
import numpy as np
from ..files import FILE
from ..plot import _UNIT, _parse_column

SAMPLE = 100 # rows at the top that say where the data starts and what each column holds
AGREED = 0.6 # share of the later rows at the top that hold a delimiter as many times

# A date as people write it, a clock maybe after it and a zone left out, so it shows as written:
# `2026-12-11`, `2026/12/11`, `11.12.2026`, `11.12.26`, or `26-12-11` as `%y-%m-%d` writes it
_MOMENT = re.compile(
  r"(?:(\d{4})[-/](\d\d?)[-/](\d\d?)|(\d\d?)\.(\d\d?)\.(\d\d(?:\d\d)?)|(\d\d)-(\d\d)-(\d\d))"
  r"(?:[T ]+(\d\d?:\d\d(?::\d\d(?:[.,]\d+)?)?))?(?:\s*(?:Z|[+-]\d\d:?\d\d))?")
_CLOCK = re.compile(r"\d\d?:\d\d(?::\d\d(?:[.,]\d+)?)?") # a time of day alone

# Names of a row counter, `column 1` among them: the name of a column without one, as pandas writes
_COUNTER = re.compile(r"(?:id|nr|no|lp|idx|index|row|record|column \d+)\.?", re.I)
_TIME = re.compile(r"time(?:stamp)?|t|czas|elapsed", re.I)
_RUNS = re.compile(r"seri(?:es|a)", re.I) # a column that names the run of every row
_SECONDS = ("s", "ms", "us", "µs", "ns")

class Column(NamedTuple):
  """A column as read: numbers or moments, `nan` or `NaT` for a gap, or text as written."""
  name: str
  values: np.ndarray # `float64`, `datetime64[us]` or `str`
  bad: int # filled cells that read as none of them, left as gaps

#-------------------------------------------------------------------------------------------- Cells

def _number(cell:str, decimal:str) -> float|None:
  """A number with `decimal` for its point, `None` for anything else, `1_000` included."""
  if not cell or "_" in cell: return None
  try: return float(cell.replace(decimal, "."))
  except ValueError: return None

def _clock(clock:str) -> str:
  """A time of day as ISO writes it: `4:03:22,250` → `04:03:22.250`."""
  return ("0" + clock if clock[1] == ":" else clock).replace(",", ".")

def _moment(cell:str) -> str|None:
  """A date with its time of day, if any, as ISO text; `None` for anything else."""
  m = _MOMENT.fullmatch(cell)
  if not m: return None
  y, mo, d, dd, dm, dy, sy, sm, sd, clock = m.groups()
  year, month, day = (y, mo, d) if y else (dy, dm, dd) if dd else (sy, sm, sd)
  if len(year) == 2: year = ("19" if int(year) >= 69 else "20") + year # as `%y` reads it
  date = f"{year}-{month:0>2}-{day:0>2}"
  return f"{date}T{_clock(clock)}" if clock else date

def _datetime(iso:str|None) -> np.datetime64|None:
  """ISO text as a moment, `None` for none or a day the calendar lacks, as `2026-02-30`."""
  if not iso: return None
  try: return np.datetime64(iso, "us")
  except ValueError: return None

def _value(cell:str, decimal:str) -> bool:
  return (_number(cell, decimal) is not None or _moment(cell) is not None
    or bool(_CLOCK.fullmatch(cell)))

def _roll(values:np.ndarray) -> np.ndarray:
  """Times of day from one day to the next: a step back by over half a day passed midnight."""
  read = ~np.isnat(values)
  days = np.cumsum(np.diff(values[read]) < np.timedelta64(-12, "h"))
  values[read] += np.concatenate(([0], days)) * np.timedelta64(1, "D")
  return values

def _values(cells:list[str], decimal:str) -> tuple[np.ndarray, int]:
  """
  Cells → numbers, moments or times of day, whichever the first filled ones read as,
  and how many filled cells read otherwise, left as gaps; text stays as written.
  Times of day alone count from the first day of 1970.
  """
  head = list(islice((cell for cell in cells if cell), SAMPLE))
  if any(_number(cell, decimal) is not None for cell in head):
    read = [_number(cell, decimal) for cell in cells]
    values = np.array([np.nan if v is None else v for v in read])
  elif any(_moment(cell) for cell in head):
    read = [_datetime(_moment(cell)) for cell in cells]
    values = np.array(["NaT" if v is None else v for v in read], dtype="datetime64[us]")
  elif any(_CLOCK.fullmatch(cell) for cell in head):
    read = [_datetime("1970-01-01T" + _clock(cell)) if _CLOCK.fullmatch(cell) else None
      for cell in cells]
    values = _roll(np.array(["NaT" if v is None else v for v in read], dtype="datetime64[us]"))
  else: return np.array(cells), 0
  return values, sum(1 for cell, v in zip(cells, read) if cell and v is None)

#-------------------------------------------------------------------------------------------- Table

def _decode(data:bytes) -> str:
  """UTF-16 by its BOM, else UTF-8, else Windows-1250, its few unused bytes replaced."""
  if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)): return data.decode("utf-16")
  try: return data.decode("utf-8-sig")
  except UnicodeDecodeError: return data.decode("cp1250", errors="replace")

def _delimiter(lines:list[str]) -> str:
  """
  A tab, `;` or `,` that parts most of the later `lines` into as many cells, and of them
  the one that parts most of all `lines` so, the header among them, as a `;` in text does not;
  else `" "` when blanks part them alike, or `""` for a column alone.
  On a tie a comma goes last: between the others it is a decimal point.
  """
  best, most = "", 0
  for mark in ("\t", ";", ","):
    counts = [len(row) for row in csv.reader(lines, delimiter=mark)]
    later = counts[len(counts) // 2:]
    cells, times = Counter(later).most_common(1)[0]
    if cells > 1 and times >= AGREED * len(later) and counts.count(cells) > most:
      best, most = mark, counts.count(cells)
  if best: return best
  later = [len(line.split()) for line in lines[len(lines) // 2:]]
  cells, times = Counter(later).most_common(1)[0]
  return " " if cells > 1 and times >= AGREED * len(later) else ""

def _named(row:list[str], width:int) -> bool:
  """A row that may name `width` columns: more than half as many names."""
  return 2 * (len(row) - row.count("")) > width

def _units(row:list[str]) -> bool:
  """A row of units: short cells, a known unit among them, as `s`, `V`, `m/s`."""
  cells = [cell.strip("[]()") for cell in row if cell]
  return any(_UNIT.fullmatch(cell) for cell in cells) and all(len(cell) <= 5 for cell in cells)

def _is_data(kinds:list[bool|None], valued:list[int]) -> bool:
  """A row of data: a value in the columns that mostly hold them, and no text in any of them."""
  found = [kinds[c] for c in valued]
  return True in found and False not in found

def _layout(rows:list[list[str]], decimal:str) -> tuple[int, list[str]]:
  """
  Where the data starts in `rows`, and the names of its columns, as `name [unit]` with units.

  Rows of data hold values, and no text, in the columns that mostly hold values.
  The header is the row above the first two of them with the most text in those columns,
  the last of such rows: the rows that describe the file come before it,
  and a meter's overload `OL` after it, in the data. A row of units may stand under it.
  """
  sample = rows[:SAMPLE]
  width = Counter(map(len, sample)).most_common(1)[0][0]
  kinds = [[_value(cell, decimal) if cell else None for cell in row] + [None] * (width - len(row))
    for row in sample]
  valued = [c for c, found in enumerate(zip(*kinds))
    if 0 < 2 * found.count(True) >= len(found) - found.count(None)]
  data = [_is_data(row, valued) for row in kinds]
  # Two rows of data in a row, or the last row: a lone row of values may describe the file;
  # with no data in sight the first line names the columns
  first = next((r for r, ok in enumerate(data)
    if ok and (r + 1 == len(data) or data[r + 1])), 1)
  if not first: return 0, []
  top = max(range(first), key=lambda r: (sum(kinds[r][c] is False for c in valued), r))
  if top and _units(rows[top]) and _named(rows[top - 1], width): top -= 1
  head = rows[top] if _named(rows[top], width) else []
  units = rows[top + 1] if head and top + 1 < first and _units(rows[top + 1]) else []
  if len(head) == width + 1 and head[0] in ("#", "%"): head = head[1:] # `# x y` above blanks
  elif head: head = [re.sub(r"^[#%]\s*", "", head[0]), *head[1:]]
  pairs = zip_longest(head, units, fillvalue="")
  names = [f"{name} [{unit.strip('[]()')}]" if name and unit else name for name, unit in pairs]
  return top + 1 + bool(units), names

def read_table(path:str) -> list[Column]:
  """The columns of the CSV file at `path`, as many as its widest row of data holds cells."""
  lines = _decode(FILE.load(path, binary=True)).splitlines()
  mark = _delimiter([line for line in lines[:SAMPLE * 4] if line.strip()][:SAMPLE] or [""])
  if mark == " ": cut = (line.split() for line in lines)
  elif mark: cut = csv.reader(lines, delimiter=mark)
  else: cut = ([line] for line in lines)
  rows = [cells for cells in ([cell.strip() for cell in row] for row in cut) if any(cells)]
  if not rows: return []
  decimal = "." if mark == "," else ","
  start, names = _layout(rows, decimal)
  data = rows[start:]
  columns = []
  for c in range(max(map(len, data), default=0)):
    cells = [row[c] if c < len(row) else "" for row in data]
    name = names[c] if c < len(names) else ""
    if not name and not any(cells): continue # a delimiter that closes every line
    columns.append(Column(name or f"column {c + 1}", *_values(cells, decimal)))
  return columns

#-------------------------------------------------------------------------------------------- Leads

def _counter(column:Column) -> bool:
  return column.values.dtype.kind == "f" and bool(_COUNTER.fullmatch(column.name))

def _timely(column:Column) -> bool:
  """A column of moments, or of numbers named as time or counted in seconds."""
  if column.values.dtype.kind == "M": return True
  name, unit = _parse_column(column.name)
  return column.values.dtype.kind == "f" and (bool(_TIME.fullmatch(name)) or unit in _SECONDS)

def _turns(values:np.ndarray) -> int:
  """How many times `values` turn back by more than a tenth of their range, counted up to 21."""
  seen = values[~np.isnan(values)].tolist()
  if not seen: return 0
  least = (max(seen) - min(seen)) / 10
  count, way, peak = 0, 0, seen[0]
  for value in seen:
    if not way:
      if abs(value - peak) > least: way, peak = (1 if value > peak else -1), value
    elif (value - peak) * way > 0: peak = value
    elif (peak - value) * way > least:
      count, way, peak = count + 1, -way, value
      if count > 20: break
  return count

def pick_x(columns:list[Column]) -> tuple[Column, list[Column]]:
  """
  The column for the x axis and the columns left beside it.

  The first takes the axis, unless it holds text, counts rows or turns back over 20 times,
  as one axis of a vibration does; then the first later column of times takes it,
  else a row counter keeps it, else the row number does.
  A row counter that gives the axis away is no column to draw,
  and runs named first leave the choice to the columns after them.
  """
  first, rest = columns[0], columns[1:]
  if rest and _RUNS.fullmatch(first.name):
    lead, others = pick_x(rest)
    return lead, [first, *others]
  kind = first.values.dtype.kind
  if kind == "M" or (kind == "f" and rest and not _counter(first) and _turns(first.values) <= 20):
    return first, rest
  x = next((column for column in rest if _timely(column)), None)
  if x is None and _counter(first): return first, rest
  if x is None: return Column("row number", np.arange(1.0, len(first.values) + 1), 0), columns
  kept = rest if _counter(first) else columns
  return x, [column for column in kept if column is not x]

def _float(values:np.ndarray) -> np.ndarray:
  """Numbers as they are, moments as microseconds, a gap `nan` either way."""
  if values.dtype.kind != "M": return values
  return np.where(np.isnat(values), np.nan, values.astype("int64").astype(float))

def _one_way(values:np.ndarray) -> bool:
  """True when `values` only rise or only fall, gaps aside."""
  steps = np.diff(values[~np.isnan(values)])
  return bool((steps > 0).all() or (steps < 0).all())

def split_by(columns:list[Column], x:np.ndarray) -> Column|None:
  """
  The column whose values take turns, as channels of one sweep: `x` repeats or turns back,
  yet runs one way within each value; up to 20 numbers of 5 rows each, or text of 2 rows each.
  """
  xs = _float(x)
  if _one_way(xs): return None
  for column in columns:
    keys, kind = column.values, column.values.dtype.kind
    if kind not in "fU" or (np.isnan(keys).any() if kind == "f" else (keys == "").any()): continue
    unique = np.unique(keys)
    rows = len(keys) / len(unique)
    if len(unique) < 2 or (len(unique) > 20 or rows < 5 if kind == "f" else rows < 2): continue
    if all(_one_way(xs[keys == key]) for key in unique): return column
  return None

def run_name(column:str, key:float|str) -> str:
  """A run's name: its text, or the number after its column's name, as `channel 1` or `Vgs 2V`."""
  if isinstance(key, str): return key
  name, unit = _parse_column(column)
  return f"{name} {key:g}{unit}"
