# xaeian/xtime.py

"""
Extended datetime with human-friendly interface.

`Time` subclasses `datetime` and adds string parsing, interval arithmetic,
format conversion and rounding down to a unit. Requires `pytz`, `tzlocal`.

Example:
  >>> from xaeian.xtime import Time
  >>> Time("2d").round("h").to("iso")
"""

from __future__ import annotations

__extras__ = ("time", ["pytz", "tzlocal"])

from datetime import datetime, timedelta, timezone, tzinfo
from typing import overload
import calendar, re

from .extras import MissingExtra, absent

try:
  import pytz, tzlocal
except ModuleNotFoundError as e:
  if not absent(e, "pytz", "tzlocal"): raise
  raise MissingExtra("Install with: pip install xaeian[time]") from e

type TimeInput = str | int | float | datetime | timedelta | Time

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc) # unix seconds count from it

class Time(datetime):
  """
  `datetime` accepting a single value in place of the y/m/d signature:

  - `Time()`: current local time
  - `Time("2025-03-01 12:00")`: parse datetime string
  - `Time(1700000000)`: unix timestamp
  - `Time("2d")`: now + 2 days
  - `Time("-6h 30m")`: now − 6 hours + 30 minutes

  Naive values are treated as local time; comparisons run in UTC.
  Comparison accepts only `Time` and `datetime`: wrap anything else, `t == Time("2025-03-01")`.
  Digit-only text is a unix timestamp, never a date: `Time("20250301")` lands in 1970.
  """
  #----------------------------------------------------------------------------------- Construction

  @overload
  def __new__(cls, v:TimeInput=...) -> Time: ...

  @overload
  def __new__(
    cls,
    year:int,
    month:int,
    day:int,
    hour:int = 0,
    minute:int = 0,
    second:int = 0,
    microsecond:int = 0,
    tzinfo:tzinfo|None = None,
  ) -> Time: ...

  def __new__(cls, *args, **kwargs) -> Time:
    if not args and not kwargs: return cls._now()
    if len(args) == 1 and not kwargs and not isinstance(args[0], bytes): return cls._parse(args[0])
    return datetime.__new__(cls, *args, **kwargs) # bytes too: so `copy` and `pickle` rebuild one

  def __hash__(self) -> int:
    """Hashed in UTC, as equality compares: values that compare equal have to hash alike."""
    return hash(self._to_utc())

  @classmethod
  def _from_datetime(cls, dt:datetime) -> Time:
    return datetime.__new__(cls,
      dt.year, dt.month, dt.day,
      dt.hour, dt.minute, dt.second,
      dt.microsecond, tzinfo=dt.tzinfo, fold=dt.fold, # fold picks the pass over a repeated hour
    )

  @classmethod
  def _now(cls) -> Time:
    """Current time in local timezone."""
    return cls._from_datetime(datetime.now(tz=tzlocal.get_localzone()))

  def to_datetime(self) -> datetime:
    """Downcast to a plain `datetime`."""
    return datetime(
      self.year, self.month, self.day,
      self.hour, self.minute, self.second,
      self.microsecond, tzinfo=self.tzinfo, fold=self.fold,
    )

  def _aware(self) -> datetime:
    """Plain `datetime` with its zone: a naive `Time` is local."""
    dt = self.to_datetime()
    return dt if dt.tzinfo else dt.replace(tzinfo=tzlocal.get_localzone())

  def _since_epoch(self) -> timedelta:
    """
    Exact time since 1970, counted, not asked of the OS: Windows refuses years before 1970.
    Subtracting by offsets builds no date in UTC, which near the calendar's ends would not exist.
    """
    return self._aware() - _EPOCH

  def timestamp(self) -> float:
    """Unix seconds, a naive `Time` read as local."""
    return self._since_epoch().total_seconds()

  def copy(self) -> Time:
    """Copy of this instance."""
    return Time._from_datetime(self.replace())

  #------------------------------------------------------------------------------------- Formatting

  def to(self, fmt:str) -> float|int|str|Time:
    """
    Convert or format by specifier:

    - "ts"|"timestamp": unix seconds (float)
    - "s"|"second": whole unix seconds (int), rounded down, before 1970 too
    - "ms"|"millisecond": whole unix milliseconds (int), rounded down
    - "utc"|"local": same instant as a `Time` in that zone
    - "iso": ISO 8601 string
    - "tz:Zone/Name"|"iso:Zone/Name": ISO 8601 string in that zone
    - other: passed to `strftime`
    """
    raw = fmt.strip()
    cmd = raw.lower()
    match cmd:
      case "ts"|"timestamp": return self.timestamp()
      case "s"|"second": return self._since_epoch() // timedelta(seconds=1)
      case "ms"|"millisecond": return self._since_epoch() // timedelta(milliseconds=1)
      case "utc": return Time._from_datetime(self._to_utc())
      case "local": return Time._from_datetime(self._aware().astimezone(tzlocal.get_localzone()))
      case "iso": return self._aware().isoformat(timespec="seconds")
    if cmd.startswith("tz:") or cmd.startswith("iso:"):
      zone = raw.split(":", 1)[1].strip()
      if not zone: tz = self.tzinfo or tzlocal.get_localzone()
      elif zone.lower() == "utc": tz = pytz.utc
      else: tz = pytz.timezone(zone)
      return self._aware().astimezone(tz).isoformat(timespec="seconds")
    return self.strftime(fmt)

  #--------------------------------------------------------------------------------------- Rounding

  def round(self, unit:str) -> Time:
    """Round down to unit: ms, s, m, h, d, w (Monday start), mo, y."""
    match unit.lower():
      case "ms"|"millisecond":
        us = (self.microsecond // 1000) * 1000
        dt = self.replace(microsecond=us)
      case "s"|"second": dt = self.replace(microsecond=0)
      case "m"|"minute": dt = self.replace(second=0, microsecond=0)
      case "h"|"hour": dt = self.replace(minute=0, second=0, microsecond=0)
      case "d"|"day": dt = self.replace(hour=0, minute=0, second=0, microsecond=0)
      case "w"|"week":
        start = self - timedelta(days=self.weekday())
        dt = start.replace(hour=0, minute=0, second=0, microsecond=0)
      case "mo"|"month": dt = self.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
      case "y"|"year":
        dt = self.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
      case _: raise ValueError(f"Invalid unit '{unit}', expected: ms, s, m, h, d, w, mo, y")
    return Time._from_datetime(dt)

  #------------------------------------------------------------------------------------- Arithmetic

  def __add__(self, v:str|int|float|timedelta) -> Time:
    """Add an interval string, a number of seconds, or a timedelta."""
    if isinstance(v, (int, float)): return Time._from_timestamp(self.timestamp() + v, self.tzinfo)
    if isinstance(v, timedelta): return Time._from_datetime(datetime.__add__(self, v))
    if isinstance(v, str): return self._apply_intervals(v)
    raise TypeError(f"Unsupported operand: Time + {type(v).__name__}")

  def __radd__(self, v:int|float|timedelta) -> Time:
    return self.__add__(v)

  def __sub__(self, v:TimeInput|None) -> Time|timedelta:
    """Subtract interval/seconds/timedelta (→ Time) or datetime (→ timedelta). `None` → self."""
    if v is None: return self
    if isinstance(v, (int, float)): return Time._from_timestamp(self.timestamp() - v, self.tzinfo)
    if isinstance(v, timedelta): return Time._from_datetime(datetime.__sub__(self, v))
    # Each from 1970: two dates of one zone would subtract by the clock alone, past a DST change
    if isinstance(v, (datetime, Time)): return self._since_epoch() - Time._parse(v)._since_epoch()
    if isinstance(v, str): return self._apply_intervals(v, -1)
    raise TypeError(f"Unsupported operand: Time - {type(v).__name__}")

  #------------------------------------------------------------------------------------- Comparison

  def _to_utc(self) -> datetime:
    """Plain `datetime` in UTC: plain, so comparing and hashing do not re-enter this class."""
    return self._aware().astimezone(pytz.utc)

  @staticmethod
  def _other_utc(v) -> datetime|None:
    """Comparison operand in UTC, `None` for anything that is not a `datetime`."""
    if not isinstance(v, datetime): return None
    return Time._from_datetime(v)._to_utc()

  def __eq__(self, v) -> bool:
    other = Time._other_utc(v)
    if other is None: return NotImplemented
    return datetime.__eq__(self._to_utc(), other)

  def __ne__(self, v) -> bool:
    result = self.__eq__(v)
    if result is NotImplemented: return result
    return not result

  def __lt__(self, v) -> bool:
    other = Time._other_utc(v)
    if other is None: return NotImplemented
    return datetime.__lt__(self._to_utc(), other)

  def __le__(self, v) -> bool:
    other = Time._other_utc(v)
    if other is None: return NotImplemented
    return datetime.__le__(self._to_utc(), other)

  def __gt__(self, v) -> bool:
    other = Time._other_utc(v)
    if other is None: return NotImplemented
    return datetime.__gt__(self._to_utc(), other)

  def __ge__(self, v) -> bool:
    other = Time._other_utc(v)
    if other is None: return NotImplemented
    return datetime.__ge__(self._to_utc(), other)

  def between(self, low:TimeInput, high:TimeInput, inclusive:bool=True) -> bool:
    """Bounds check, `inclusive=False` makes both ends strict."""
    lo, hi = Time._parse(low), Time._parse(high)
    if inclusive: return lo <= self <= hi
    return lo < self < hi

  #----------------------------------------------------------------------------------------- String

  def __str__(self) -> str:
    if self.microsecond: return self.strftime("%Y-%m-%d %H:%M:%S.%f")
    return self.strftime("%Y-%m-%d %H:%M:%S")

  def __repr__(self) -> str:
    return f"Time({self.to('iso')})"

  #------------------------------------------------------------------------------- Interval parsing

  # A number reads one way only, `5`, `1.5` or `.5`:
  # digits that split several ways make a long text that fails take exponential time.
  # Unit alternation is longest-first: `m` must not shadow `mo` or `ms`.
  INTERVAL_PATTERN = r"[+\-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:mo|ms|µs|us|y|w|d|h|m|s)"
  INTERVAL_RE = re.compile(INTERVAL_PATTERN)
  INTERVALS_RE = re.compile(rf"^(?:{INTERVAL_PATTERN}\s*)+$")

  @classmethod
  def is_interval(cls, text:str) -> bool:
    """`True` for one interval token, like `-6h`."""
    return bool(cls.INTERVAL_RE.fullmatch(text.strip()))

  @classmethod
  def is_intervals(cls, text:str) -> bool:
    """`True` for a sequence of interval tokens, like `-6h 30m`."""
    return bool(cls.INTERVALS_RE.fullmatch(text.strip()))

  def _apply_interval(self, interval:str, sign:int=1) -> Time:
    """
    Shift by one token, its number times `sign`;
    `y`/`mo` keep the day number, clamped to the target month length.
    """
    unit = re.sub(r"[^a-zµ]", "", interval)
    value = sign * float(re.sub(r"[a-zµ]", "", interval)) # what the unit leaves: `-1.5`, `+2`
    dt = self.to_datetime()
    if unit in ("y", "mo"):
      months = int(value * 12) if unit == "y" else int(value)
      month = dt.month - 1 + months
      year = dt.year + month // 12
      month = month % 12 + 1
      day = min(dt.day, calendar.monthrange(year, month)[1])
      return Time._from_datetime(dt.replace(year=year, month=month, day=day))
    match unit:
      case "w": delta = timedelta(weeks=value)
      case "d": delta = timedelta(days=value)
      case "h": delta = timedelta(hours=value)
      case "m": delta = timedelta(minutes=value)
      case "s": delta = timedelta(seconds=value)
      case "ms": delta = timedelta(milliseconds=value)
      case "µs"|"us": delta = timedelta(microseconds=value)
      case _: return self
    return Time._from_datetime(dt + delta)

  def _apply_intervals(self, text:str, sign:int=1) -> Time:
    """Shift by every token of `text`, each number times `sign`: `-1` subtracts."""
    text = text.strip()
    if not self.is_intervals(text): raise ValueError(f"Invalid interval: '{text}'")
    result = self
    try:
      for token in self.INTERVAL_RE.findall(text): result = result._apply_interval(token, sign)
    except (OverflowError, ValueError): # `datetime` refuses a date past its calendar either way
      raise ValueError(f"Interval '{text}' out of range") from None
    return result

  #---------------------------------------------------------------------------------------- Factory

  # (strptime format, full-match guard), tried in order after ISO 8601 fails
  PARSE_PATTERNS = [
    ("%Y-%m-%d", r"\d{4}-\d{2}-\d{2}"),
    ("%d-%m-%Y", r"\d{2}-\d{2}-\d{4}"),
    ("%d.%m.%Y", r"\d{2}\.\d{2}\.\d{4}"),
    ("%Y/%m/%d", r"\d{4}/\d{2}/\d{2}"),
    ("%Y-%m-%d %H:%M", r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}"),
    ("%Y-%m-%d %H:%M:%S", r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"),
    ("%Y-%m-%d %H:%M:%S.%f", r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3,6}"),
    ("%d.%m.%Y %H:%M", r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}"),
    ("%d.%m.%Y %H:%M:%S", r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}"),
    ("%d.%m.%Y %H:%M:%S.%f", r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}\.\d{3,6}"),
    ("%m/%d/%y", r"\d{2}/\d{2}/\d{2}"),
    ("%m/%d/%y %H:%M", r"\d{2}/\d{2}/\d{2} \d{2}:\d{2}"),
    ("%m/%d/%y %H:%M:%S", r"\d{2}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}"),
    ("%m/%d/%y %H:%M:%S.%f", r"\d{2}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}\.\d{3,6}"),
  ]

  @classmethod
  def _from_timestamp(cls, seconds:float, zone:tzinfo|None=None) -> Time:
    """
    Unix seconds → `Time` in `zone`, else the local one, counted as `timestamp` counts them.
    Past the calendar it is refused in plain words: milliseconds, common on devices, land there.
    """
    try: dt = (_EPOCH + timedelta(seconds=seconds)).astimezone(zone or tzlocal.get_localzone())
    except (OverflowError, ValueError):
      raise ValueError(f"Timestamp {seconds:.0f}s out of range: milliseconds?") from None
    return cls._from_datetime(dt)

  @classmethod
  def _parse(cls, v:TimeInput) -> Time:
    """Any input → `Time`, `TypeError` for unsupported types, `ValueError` for unreadable text."""
    if isinstance(v, Time): return v
    if isinstance(v, datetime): return cls._from_datetime(v)
    if isinstance(v, timedelta):
      return cls._from_datetime(datetime.now(tz=tzlocal.get_localzone()) + v)
    if isinstance(v, (int, float)): return cls._from_timestamp(v)
    if not isinstance(v, str): raise TypeError(f"Cannot create Time from {type(v).__name__}")
    s = v.strip()
    if s.lower() == "now": return cls._now()
    if re.fullmatch(r"-?\d+(?:\.\d+)?", s): # `2025-03` is no timestamp, it fails as a date
      return cls._from_timestamp(float(s))
    if cls.is_intervals(s): return cls._now()._apply_intervals(s)
    try: return cls._from_datetime(datetime.fromisoformat(s))
    except ValueError: pass
    norm = s.replace("T", " ").replace(",", ".")
    for fmt, pattern in cls.PARSE_PATTERNS:
      if re.fullmatch(pattern, norm):
        try: return cls._from_datetime(datetime.strptime(norm, fmt))
        except ValueError: continue
    raise ValueError(f"Cannot parse time: '{v}'")

def time_to(v:TimeInput|None, fmt:str) -> str|int|float|Time|None:
  """`None` or empty → `None`, else `Time(v).to(fmt)`."""
  if v is None: return None
  if isinstance(v, str) and not v.strip(): return None
  return Time(v).to(fmt)

#-------------------------------------------------------------------------------------------- Tests

if __name__ == "__main__":
  from .log import Print
  print = Print() # claims stdout for UTF-8, prints like the builtin
  t1 = Time()
  t2 = Time("2025-03-01 12:00")
  t3 = Time("03/01/25 12:00:00")
  t4 = Time("2d")
  t5 = Time("-6h 30m")
  t6 = Time(1700000000)
  t7 = Time(timedelta(days=1, hours=5))
  t8 = Time("2025-03-01T12:00:00+02:00")
  print("now:", t1)
  print("parsed:", t2)
  print("alt format:", t3)
  print("now + 2d:", t4)
  print("-6h 30m:", t5)
  print("timestamp:", t6)
  print("timedelta:", t7)
  print("ISO with tz:", t8, "→", t8.to("iso"))
  print()
  print("t2 + 1w:", t2 + "1w")
  print("t2 - 3d:", t2 - "3d")
  print("t2 - t1:", t2 - t1)
  print()
  print("round(h):", t1.round("h"))
  print("round(d):", t1.round("d"))
  print("round(w):", t1.round("w"))
  print("round(mo):", t1.round("mo"))
  print()
  print("to(ts):", t2.to("ts"))
  print("to(iso):", t2.to("iso"))
  print("to(utc):", t2.to("utc"))
  print("to(tz:America/New_York):", t2.to("tz:America/New_York"))
  print("to(%d.%m.%Y):", t2.to("%d.%m.%Y"))
