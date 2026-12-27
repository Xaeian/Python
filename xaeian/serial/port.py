# xaeian/serial/port.py

"""
Serial port communication with colored console output.

`SerialPort` prints timestamped colored lines, logs to file with ANSI preserved,
filters by address on multi-device buses, checks CRC, and closes itself as a context manager.
Colors are class attributes: `COLOR_TIME`, `COLOR_ADDR`, `COLOR_INFO`, `COLOR_ERROR`, `COLOR_OK`,
`COLOR_PORT`.
Lines of the port itself also carry `STYLE_OWN`, so they never pass for what a device sent.

Requires: `pyserial`

Example:
  >>> from xaeian.serial import SerialPort
  >>> with SerialPort("/dev/ttyUSB0", 115200) as sp:
  ...   sp.send("AT\\r\\n")
  ...   response = sp.read()
"""

import re, time
from datetime import datetime, timezone
from typing import Protocol, Self

from ..extras import MissingExtra, absent

try:
  import serial as pyserial
except ModuleNotFoundError as e:
  if not absent(e, "serial"): raise
  raise MissingExtra("Install with: pip install xaeian[serial]") from e

from ..colors import Color as c

#--------------------------------------------------------------------------------------------- Scan

def serial_scan() -> list[str]:
  """Device names of the available ports: `COM3` on Windows, `/dev/ttyUSB0` on Linux."""
  from serial.tools import list_ports # type: ignore
  return [p.device for p in list_ports.comports()]

#---------------------------------------------------------------------------------------- Protocols

class CRCProto(Protocol):
  """CRC protocol matching `crc.CRC` interface."""
  def encode(self, data:bytes) -> bytes: ...
  def decode(self, data:bytes) -> bytes|None: ...

#------------------------------------------------------------------------------------------ Helpers

# The pattern is pure ASCII, so the bytes twin is the same rule, never a second one
_ANSI = r"\x1B\[[0-?]*[ -/]*[@-~]"
_ANSI_RE = re.compile(_ANSI)
_ANSI_RE_BYTES = re.compile(_ANSI.encode())

def _remove_ansi(data:str|bytes) -> str|bytes:
  """Remove ANSI escape sequences, preserving input type and every other byte."""
  if isinstance(data, bytes): return _ANSI_RE_BYTES.sub(b"", data)
  return _ANSI_RE.sub("", data)

#--------------------------------------------------------------------------------------- SerialPort

class SerialPort:
  """
  Serial port handler with colored output and file logging.

  Args:
    timeout: Read timeout in seconds.
    buffer_size: Read chunk in bytes.
    print_file: Log file path, empty disables.
    address: Prefix byte for bus filtering, `None` disables.
    print_limit: Max chars printed per message, the returned data is never truncated.
    crc: `None` disables the integrity check, which only `read()` applies.
    debug: Raise exceptions instead of failing silently.
  """
  COLOR_TIME = c.GREY
  COLOR_ADDR = c.TURQUS
  COLOR_INFO = c.WHITE
  COLOR_ERROR = c.RED
  COLOR_OK = c.GREEN
  COLOR_PORT = c.VIOLET # the port opening and closing
  STYLE_OWN = "\033[3m" # italic

  def __init__(
    self,
    port:str,
    baudrate:int = 115200,
    timeout:float = 0.2,
    buffer_size:int = 8192,
    print_console:bool = True,
    print_file:str = "",
    time_disp:bool = True,
    time_utc:bool = False,
    time_format:str = "%Y-%m-%d %H:%M:%S.%f",
    address:int|None = None,
    print_limit:int = 256,
    crc:CRCProto|None = None,
    debug:bool = False,
  ) -> None:
    self.serial = None
    self.port = port
    self.baudrate = baudrate
    self.timeout = timeout
    self.buffer_size = buffer_size
    self.print_console = print_console
    self.print_file = print_file
    self.time_disp = time_disp
    self.time_utc = time_utc
    self.time_format = time_format
    self.connected = False
    self.address = address
    self.print_limit = print_limit
    self.crc = crc
    self.debug = debug

  #---------------------------------------------------------------------------------------- Context

  def __enter__(self) -> Self:
    self.connect()
    return self

  def __exit__(self, exc_type, exc_val, exc_tb) -> None:
    self.disconnect()

  #------------------------------------------------------------------------------------------ Print

  def _timestamp(self) -> str:
    now = datetime.now(timezone.utc) if self.time_utc else datetime.now()
    return now.strftime(self.time_format)

  def print(self, text:str, prefix:str="") -> None:
    """Render line with timestamp, prefix, address. Output to console + file."""
    if len(text) > self.print_limit:
      text = text[:self.print_limit] + f"...{c.END}" # reset color in case cut mid-ANSI
    # Envelope order: addr → prefix → time → text (each prepended to previous)
    if self.time_disp:
      text = f"{self.COLOR_TIME}{self._timestamp()}{c.END} {text}"
    if prefix: text = f"{prefix} {text}"
    if self.address is not None:
      text = f"{self.COLOR_ADDR}0x{self.address:02X}{c.END} {text}"
    if self.print_console: print(text)
    if self.print_file:
      try:
        with open(self.print_file, "a", encoding="utf-8") as f:
          print(text, file=f)
      except Exception:
        if self.debug: raise

  def _print_own(self, color:str, text:str) -> None:
    """Print a line of the port itself, set apart from device traffic by `STYLE_OWN`."""
    self.print(f"{self.STYLE_OWN}{color}{text}{c.END}")

  def print_info(self, text:str) -> None:
    """Print a line in `COLOR_INFO`."""
    self._print_own(self.COLOR_INFO, text)

  def print_error(self, text:str) -> None:
    """Print a line in `COLOR_ERROR`. Used for every swallowed exception."""
    self._print_own(self.COLOR_ERROR, text)

  def print_ok(self, text:str) -> None:
    """Print a line in `COLOR_OK`."""
    self._print_own(self.COLOR_OK, text)

  def print_conv2str(self, resp:bytes, str_color=c.WHITE, bytes_color=c.SALMON) -> str|None:
    """Print as utf-8 string, fallback to raw bytes. Returns the stripped text or `None`."""
    try:
      stripped = resp.decode("utf-8").rstrip()
      if stripped: self.print(f"{str_color}{stripped}{c.END}")
      return stripped or None
    except UnicodeDecodeError:
      self.print(f"{bytes_color}{resp}{c.END}")
      return None

  def bytes_to_string(self, data:bytes, encoding:str="utf-8", strict:bool=True) -> str|None:
    """Decode and strip. On decode failure `strict` returns `None`, else drops non-ASCII."""
    try:
      return data.decode(encoding).strip()
    except UnicodeDecodeError:
      if strict: return None
      cleaned = bytes(b for b in data if b < 128)
      return cleaned.decode(encoding, errors="ignore").strip()

  #------------------------------------------------------------------------------------- Connection

  def connect(self) -> bool:
    """Open serial port. Idempotent."""
    if self.connected: return True
    try:
      self.serial = pyserial.Serial(self.port, self.baudrate, timeout=self.timeout)
      self._print_own(self.COLOR_PORT, f"Connect {self.port}")
      self.connected = True
      return True
    except Exception as e: # missing, taken or refused: the driver's message tells which
      self.print_error(f"Serial port {self.port} cannot be opened - {e}")
      if self.debug: raise
    return False

  def disconnect(self) -> None:
    """Close serial port. Idempotent."""
    if not self.connected: return
    self._print_own(self.COLOR_PORT, f"Disconnect {self.port}")
    try: self.serial.close()
    except Exception:
      if self.debug: raise
    self.serial = None
    self.connected = False

  #---------------------------------------------------------------------------------- Address & CRC

  def _check_address(self, resp:bytes) -> bytes|None:
    """Strip leading address byte if matches `self.address`. `None` = not for us."""
    if resp and resp[0] == self.address: return resp[1:]
    return None

  def _crc_encode(self, data:bytes) -> bytes:
    """Append CRC if enabled, else pass through."""
    if self.crc: return self.crc.encode(data)
    return data

  def _crc_decode(self, data:bytes) -> bytes|None:
    """Verify and strip CRC if enabled. Returns `None` on mismatch."""
    if self.crc:
      result = self.crc.decode(data)
      if result is None:
        self.print_error("CRC check failed")
        if self.debug: raise ValueError("CRC check failed")
      return result
    return data

  def _require_connected(self) -> None:
    """A read or write before `connect()` is a programming error, not a quiet miss."""
    if self.serial is None:
      raise RuntimeError(f"Not connected: {self.port} - call connect() or use `with`")

  #------------------------------------------------------------------------------------------- Read

  def _read_chunk(self) -> bytes:
    """One physical read: up to `buffer_size` bytes, `b""` when nothing arrived."""
    self._require_connected()
    try:
      return self.serial.read(self.buffer_size) or b""
    except Exception as e:
      self.print_error(f"Read error: {e}")
      if self.debug: raise
      time.sleep(self.timeout) # a pulled cable fails at once, and a loop would flood the log
      return b""

  def read(
    self,
    str_color = c.WHITE,
    bytes_color = c.SALMON,
    print_conv2str:bool = False,
    remove_ansi:bool = False,
  ) -> bytes|None:
    """
    Read available bytes: up to `buffer_size`, blocking until `timeout`.
    With `crc`, a reply the timeout cut reads on until it verifies or the line goes quiet.

    `None` covers every miss alike: nothing arrived, the read failed,
    the address did not match, or the CRC did not verify.

    Args:
      print_conv2str: Try utf-8 decode for display, fallback to raw bytes.
      remove_ansi: Strip ANSI escape codes from the returned data.
    """
    resp = self._read_chunk()
    if not resp: return None
    while self.crc and self.crc.decode(resp) is None and len(resp) < self.buffer_size:
      more = self._read_chunk()
      if not more: break
      resp += more
    resp = self._crc_decode(resp) # CRC covers the address byte, as `send()` writes it
    if resp and self.address is not None: resp = self._check_address(resp)
    if not resp: return None
    if print_conv2str: self.print_conv2str(resp, str_color, bytes_color)
    else: self.print(f"{bytes_color}{resp}{c.END}")
    if remove_ansi: resp = _remove_ansi(resp)
    return resp

  def read_line(
    self,
    color = c.WHITE,
    conv2str:bool = True,
    remove_ansi:bool = True,
  ) -> bytes|str|None:
    """Read until newline. `str` when `conv2str`, else `bytes`. `None` on empty."""
    self._require_connected()
    try:
      resp = self.serial.readline(self.buffer_size)
    except Exception as e:
      self.print_error(f"Read error: {e}")
      if self.debug: raise
      time.sleep(self.timeout) # as in `_read_chunk`
      return None
    if self.address is not None: resp = self._check_address(resp)
    if not resp: return None
    if conv2str: resp = self.print_conv2str(resp, color, color)
    else: self.print(f"{color}{resp}{c.END}")
    if remove_ansi and resp: resp = _remove_ansi(resp)
    return resp

  def read_lines(self, color=c.WHITE, conv2str:bool=True) -> list[str|bytes|None]|None:
    """
    Read available bytes, split into lines, `None` on empty.

    Entries are `str` when `conv2str`, with a `None` entry where utf-8 decoding failed,
    raw `bytes` otherwise. Blank lines are dropped.
    """
    resp = self._read_chunk()
    if self.address is not None: resp = self._check_address(resp)
    if not resp: return None
    # Line breaks collapse to one first, so the split yields no empty line
    lines = re.sub(b"[\r\n]+", b"\n", resp).strip(b"\n").split(b"\n")
    result = []
    for line in lines:
      if conv2str: result.append(self.print_conv2str(line, color, color))
      else:
        self.print(f"{color}{line}{c.END}")
        result.append(line)
    return result

  def clear(self, color=c.GREY) -> None:
    """Drain the input buffer and flush output. The final empty read costs one `timeout`."""
    while True:
      resp = self.read_lines(color)
      if not resp: break
    self.flush()

  def flush(self) -> None:
    """Flush the pending tx bytes."""
    try: self.serial.flush()
    except Exception:
      if self.debug: raise

  #------------------------------------------------------------------------------------------- Send

  def send(self, message:str|bytes, str_color=c.GREY, bytes_color=c.SALMON) -> None:
    """Write to port and show it. `str` is utf-8 encoded, `bytes` sent raw."""
    if isinstance(message, str):
      self.print(f"{str_color}{message.strip()}{c.END}")
      self._write(message.encode("utf-8"))
    else:
      self.print(f"{bytes_color}{message}{c.END}")
      self._write(message)

  def _write(self, data:bytes) -> None:
    """Frame and write: address before CRC, CRC before the wire."""
    self._require_connected()
    if self.address is not None: data = bytes([self.address]) + data
    data = self._crc_encode(data)
    try: self.serial.write(data)
    except Exception as e:
      self.print_error(f"Write error: {e}")
      if self.debug: raise