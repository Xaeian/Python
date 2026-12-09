# xaeian/serial/sh.py

"""
Python client for embedded Shell (`lib/sh` C firmware).

Sends text commands and parses responses, dropping the device echo (`>> command^E\\r\\n`),
the ANSI escapes of its prompt and trailing whitespace.
The methods wrap the `cmd.h` built-ins; device-specific extensions go through `exec()`:

  >>> sh.exec("alarm 1 set everyday 06:00:00")

Example:
  >>> from xaeian.serial import Shell
  >>> with Shell("/dev/ttyUSB0") as sh:
  ...   if sh.ping():
  ...     sh.set_time()
  ...     sh.mbb_select("config")
  ...     data = sh.mbb_load_str()
"""

import re, struct, time
from datetime import datetime, timezone
from typing import Any, Callable, NamedTuple
from .port import SerialPort, _remove_ansi
from ..colors import Color as c
from ..crc import crc32_iso
from ..files import FILE

#------------------------------------------------------------------------------------------ Helpers

def convert_value(value:str|None) -> bool|int|float|str|None:
  """
  Convert a response token to a Python type.

  Empty/`null` → `None`, `true`/`false` → `bool`, then `int`, `float`, else the original `str`.
  """
  if not value or value.lower() == "null": return None
  lower = value.lower()
  if lower == "true": return True
  if lower == "false": return False
  try: return int(value)
  except ValueError:
    try: return float(value)
    except ValueError: return value

def ihex_to_bin(text:str, start:int|None=None, size:int|None=None) -> bytes:
  """
  Intel HEX as the bytes flash holds from `start` up, gaps erased to `0xFF`.

  `start` defaults to the lowest address in the file, and bytes below it are dropped.
  At the slot address, a full flash image with the bootloader in front gives the application.
  `size` drops the bytes from `start + size` up: option bytes or EEPROM far behind the code
  would stretch the image over all the erased flash between.

  Data, end-of-file and both extended-address records are honoured.
  Start-address records carry nothing for an image.
  A bad checksum, an empty file or nothing at `start` raises `ValueError`.
  """
  chunks: dict[int, bytes] = {}
  base = 0
  for line in text.splitlines():
    line = line.strip()
    if not line.startswith(":"): continue
    raw = bytes.fromhex(line[1:])
    if sum(raw) & 0xFF: raise ValueError("Intel HEX record with a bad checksum")
    count, addr, kind = raw[0], int.from_bytes(raw[1:3], "big"), raw[3]
    data = raw[4:4 + count]
    if kind == 0: chunks[base + addr] = data
    elif kind == 1: break
    elif kind == 2: base = int.from_bytes(data, "big") << 4
    elif kind == 4: base = int.from_bytes(data, "big") << 16
  if not chunks: raise ValueError("no data in the Intel HEX file")
  if start is None: start = min(chunks)
  if not any(addr <= start < addr + len(data) for addr, data in chunks.items()):
    raise ValueError(f"no data at 0x{start:08X} in the Intel HEX file")
  if size is not None:
    chunks = {addr: data for addr, data in chunks.items() if addr < start + size}
  end = max(addr + len(data) for addr, data in chunks.items())
  image = bytearray(b"\xff" * (end - start))
  for addr, data in chunks.items():
    if addr + len(data) <= start: continue
    skip = max(start - addr, 0)
    image[addr + skip - start:addr + len(data) - start] = data[skip:]
  return bytes(image[:size])

# Header of an image, past the vector table of its chip: 0x400 on H7, 0x200 on the rest
BOOT_HEADER_AT = (0x200, 0x400)
BOOT_MAGIC = 0x4E45504F    # "OPEN", opens the header of an image built under the bootloader
BOOT_TRAILER_SIZE = 72     # behind every image: the CRC, an erased word and the signature
BOOT_SIGNATURE_OFFSET = 8  # into the trailer, which opens with the CRC
BOOT_SIGNATURE_SIZE = 64   # Ed25519, erased in an unsigned image

class BootImage(NamedTuple):
  """Image of a build under the bootloader, as `boot begin` and `UPDATE_BEGIN` name it."""
  data: bytes            # bytes before the trailer, as they go out
  crc: int               # `crc32_iso` of the plain bytes
  signature: bytes|None  # off the trailer, an Ed25519 one, `None` in an unsigned build
  encrypted: bool        # `data` comes encrypted, for the device to decrypt

def _boot_size(image:bytes) -> int|None:
  """Size the header of an image names, `None` without the header in plain sight."""
  for at in BOOT_HEADER_AT:
    magic, size = struct.unpack_from("<II", image, at) if len(image) >= at + 8 else (0, 0)
    if magic == BOOT_MAGIC: return size
  return None

def _boot_plain(image:bytes) -> BootImage:
  """Plain image, its size named by the header; a file without the header raises `ValueError`."""
  size = _boot_size(image)
  if size is None or size > len(image):
    raise ValueError("Not an image built under the bootloader")
  # The signature field is linked erased, so anything else there is the signature Forge wrote
  signature = image[size + BOOT_SIGNATURE_OFFSET:size + BOOT_TRAILER_SIZE]
  signed = len(signature) == BOOT_SIGNATURE_SIZE and signature != b"\xff" * BOOT_SIGNATURE_SIZE
  data = image[:size] # the header's size: the file may carry an erased tail
  return BootImage(data, crc32_iso.checksum(data), signature if signed else None, False)

def _boot_encrypted(image:bytes) -> BootImage|None:
  """
  Encrypted `.bin` of `make dist CIPHER=`, as its plain trailer names it.

  Encryption covers the header too, so a header in plain sight gives `None`, the image plain.
  """
  size = len(image) - BOOT_TRAILER_SIZE
  if size <= BOOT_HEADER_AT[0]: return None
  if _boot_size(image) is not None: return None
  crc = struct.unpack_from("<I", image, size)[0]
  signature = image[size + BOOT_SIGNATURE_OFFSET:]
  signed = signature != b"\xff" * BOOT_SIGNATURE_SIZE
  return BootImage(image[:size], crc, signature if signed else None, True)

def boot_image(file:bytes, start:int|None=None, size:int|None=None) -> BootImage:
  """
  Image of a `.bin` or `.hex` file of a build under the bootloader.

  A `.hex` is cut at `start` for `size` bytes, the slot of the device,
  so a full flash image with the bootloader in front gives the application.
  A plain image names its size in the header at 0x200, 0x400 on H7, and may carry an erased tail.
  A `.bin` without the header in plain sight comes encrypted: its plain trailer gives the size,
  the CRC of the plain bytes and the signature, which carries the nonce of the cipher.
  A file too short for an image, a plain one cut short or a broken `.hex` raises `ValueError`.
  """
  # An Intel HEX record opens a `.hex`; an encrypted image may open with `:`, never with a record
  if re.match(rb":[0-9A-Fa-f]{8}", file):
    return _boot_plain(ihex_to_bin(file.decode(errors="ignore"), start, size))
  return _boot_encrypted(file) or _boot_plain(file)

#-------------------------------------------------------------------------------------------- Shell

class Shell(SerialPort):
  """
  Client for devices running the embedded SH shell.

  Args:
    console_mode: Auto-append `\\n` to commands, matching the device `console_mode`.
    strip_echo: Drop the echoed `>> command^E\\r\\n` first line of every response.
    pack_size: Chunk size in bytes for MBB transfers.
  """
  RE_UID = re.compile(r"\b[a-fA-F0-9]{24}\b")
  RE_DATETIME = re.compile(r"\b\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\b")
  RE_MBB_LIST = re.compile(r"(?:mbb|file)\s+list:\s*(.*)", re.IGNORECASE)
  RE_MBB_SIZE = re.compile(r"(\d+)\s*/\s*(\d+)")
  RE_PACK_NBR = re.compile(r"pack:\s*(\d+)")
  RE_BOOT = re.compile(r"\bBOOT (\w+)((?: \w+:\w+)*)")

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
    print_limit:int = 512,
    console_mode:bool = True,
    strip_echo:bool = True,
    pack_size:int = 1024,
    crc = None,
    debug:bool = False,
  ) -> None:
    self.console_mode = console_mode
    self.strip_echo = strip_echo
    self.pack_size = pack_size
    self._mbb_list:list[str]|None = None
    super().__init__(port, baudrate=baudrate, timeout=timeout, buffer_size=buffer_size,
      print_console=print_console, print_file=print_file, time_disp=time_disp,
      time_utc=time_utc, time_format=time_format,
      address=address, print_limit=print_limit, crc=crc, debug=debug)

  #------------------------------------------------------------------------------------------- Exec

  def exec(
    self,
    command:str|bytes,
    timeout_ms:int|None = None,
    retries:int = 0,
    retry_delay_ms:int = 100,
    validator:Callable[[str], bool]|None = None,
  ) -> str|None:
    """
    Send command and return the stripped response, `None` once every attempt failed.

    Args:
      timeout_ms: One-shot read timeout override, restored afterwards.
      retries: Extra attempts on empty response, validator failure or exception.
      validator: `Callable(response) → bool`, `False` triggers a retry.
    """
    original_timeout = self.serial.timeout if self.serial else self.timeout
    attempts = retries + 1
    while attempts:
      attempts -= 1
      if timeout_ms is not None and self.serial:
        self.serial.timeout = timeout_ms / 1000 # `pyserial` wants seconds
      try:
        resp = self._exec_once(command)
      except Exception as e:
        if timeout_ms is not None and self.serial:
          self.serial.timeout = original_timeout
        if self.debug: raise
        if not attempts:
          self.print_error(f"exec failed: {e}")
          return None
        time.sleep(retry_delay_ms / 1000)
        continue
      if timeout_ms is not None and self.serial:
        self.serial.timeout = original_timeout
      if resp is None or (validator and not validator(resp)):
        if not attempts: return None
        time.sleep(retry_delay_ms / 1000)
        continue
      return resp
    return None

  def _exec_once(self, command:str|bytes) -> str|None:
    """Single send/read cycle, one attempt of `exec`."""
    if self.console_mode and isinstance(command, str) and not command.endswith("\n"):
      command += "\n"
    self.send(command)
    resp = self.read(print_conv2str=True, remove_ansi=True)
    if resp is None: return None
    text = resp.decode("utf-8", errors="ignore") if isinstance(resp, bytes) else resp
    if self.strip_echo:
      nl = text.find("\n")
      if nl >= 0: text = text[nl + 1:]
      else: text = ""
    return text.strip()

  def _exec_bytes(self, command:str, timeout_ms:int|None=None) -> bytes|None:
    """Send text command, read raw bytes: no ANSI strip, no decode, MBB chunks are binary."""
    if self.console_mode and not command.endswith("\n"): command += "\n"
    original_timeout = self.serial.timeout if self.serial else self.timeout
    if timeout_ms is not None and self.serial:
      self.serial.timeout = timeout_ms / 1000
    self.send(command)
    resp = self.read()
    if timeout_ms is not None and self.serial:
      self.serial.timeout = original_timeout
    if resp is None: return None
    if self.strip_echo:
      nl = resp.find(b"\n")
      if nl >= 0: resp = resp[nl + 1:]
    return resp

  #------------------------------------------------------------------------------------------ Basic

  def ping(self, retries:int=3, retry_delay_ms:int=500) -> bool:
    """Check device liveness, `True` when the answer contains `pong`."""
    resp = self.exec(
      "ping", retries=retries, retry_delay_ms=retry_delay_ms,
      validator=lambda r: "pong" in r.lower(),
    )
    return resp is not None

  def uid(self) -> bytes|None:
    """Get device UID (12 bytes / 24 hex chars), or `None` on parse failure."""
    resp = self.exec("uid")
    if not resp: return None
    match = self.RE_UID.search(resp)
    if match: return bytes.fromhex(match.group())
    return None

  #-------------------------------------------------------------------------------------------- MBB

  def mbb_list(self, refresh:bool=False) -> list[str]:
    """
    Registered MBB names. Cached for the lifetime of the object.

    An unreadable reply caches as `[]`, so `refresh=True` is the only way back.
    """
    if refresh or self._mbb_list is None:
      resp = self.exec("mbb list")
      match = self.RE_MBB_LIST.search(resp or "")
      self._mbb_list = match.group(1).strip().split() if match else []
    return self._mbb_list

  def mbb_select(self, name:str) -> bool:
    """Select MBB for later use. `False` when `mbb_list` lacks the name or the device declines."""
    if name not in self.mbb_list(): return False
    resp = self.exec(f"mbb select {name}")
    return bool(resp and "selected" in resp.lower())

  def mbb_active(self) -> str|None:
    """Get name of currently active MBB."""
    resp = self.exec("mbb active")
    if not resp: return None
    # Format is firmware-dependent, assume the name is the last token
    tokens = resp.strip().split()
    return tokens[-1] if tokens else None

  def mbb_info(self) -> tuple[int, int]|None:
    """Get `(used, total)` byte counts of active MBB, or `None` on parse fail."""
    resp = self.exec("mbb info")
    if not resp: return None
    # A response is either "mbb info: name 123/2048 ..." or bare "name 123/2048 ..."
    match = self.RE_MBB_SIZE.search(resp)
    if match: return int(match.group(1)), int(match.group(2))
    return None

  def mbb_clear(self) -> bool:
    """Clear active MBB content."""
    resp = self.exec("mbb clear")
    return bool(resp and ("ok" in resp.lower() or "clear" in resp.lower()))

  def mbb_print(self) -> str|None:
    """Print active MBB metadata via device (name, size/limit, flash, mutex)."""
    return self.exec("mbb print")

  def mbb_copy(self, src:str, dst:str) -> bool:
    """Copy content `src` MBB → `dst` MBB."""
    resp = self.exec(f"mbb copy from {src} to {dst}")
    return bool(resp and ("ok" in resp.lower() or "copied" in resp.lower()))

  def mbb_save(self, data:str|bytes, append:bool=False) -> bool:
    """
    Save to the active MBB in `pack_size` chunks, one ack per chunk.

    `append=False` overwrites the whole MBB. `str` is encoded as utf-8.
    A refused chunk aborts and returns `False`, leaving the MBB half written.
    """
    if not data: return False
    if isinstance(data, str): data = data.encode("utf-8")
    info = self.mbb_info()
    if info is None:
      self.print_error("Cannot get MBB size")
      return False
    used, total = info
    free = total - used if append else total
    if len(data) > free:
      self.print_error("No space in selected MBB")
      return False
    pack_count = (len(data) + self.pack_size - 1) // self.pack_size
    action = "append" if append else "save"
    # Announce the incoming pack count, the device echoes it back as "pack: N"
    resp = self.exec(f"mbb {action} {pack_count}")
    if self._parse_pack_number(resp) != pack_count: return False
    # The device acks each chunk with the count still outstanding, down to 0
    offset = 0
    remaining = pack_count
    while remaining:
      chunk = data[offset:offset + self.pack_size]
      ack = self.exec(chunk)
      if self._parse_pack_number(ack) != remaining - 1: return False
      offset += self.pack_size
      remaining -= 1
    return True

  def mbb_load(self) -> bytes|None:
    """
    Load the entire content of the active MBB.

    Each `mbb load <limit> <offset>` reply is exactly `limit` raw bytes
    plus the `\\r\\n` of `DBG_Enter()`,
    so the exact count is read and the newline consumed, with no size guessing.
    Replies are read off `self.serial` directly, bypassing the `address` and `crc` handling.
    """
    info = self.mbb_info()
    if info is None: return None
    used, _ = info
    if used == 0: return b""
    result = bytearray()
    offset = 0
    while offset < used:
      limit = min(self.pack_size, used - offset)
      cmd = f"mbb load {limit} {offset}"
      if self.console_mode: cmd += "\n"
      self.send(cmd)
      if self.strip_echo:
        self.serial.read_until(b"\n")
      chunk = self.serial.read(limit)
      if len(chunk) != limit:
        self.print_error(f"mbb_load short read off={offset} {len(chunk)}/{limit}")
        return None
      self.print(f"{c.SALMON}{bytes(chunk)}{c.END}")
      result.extend(chunk)
      self.serial.read(2) # `DBG_Enter()` trailing `\r\n`
      offset += limit
    return bytes(result)

  def mbb_load_str(self, strict:bool=True) -> str|None:
    """Load active MBB as utf-8 string. `strict=False` drops non-ASCII bytes."""
    data = self.mbb_load()
    if data is None: return None
    return self.bytes_to_string(data, strict=strict)

  @classmethod
  def _parse_pack_number(cls, text:str|None) -> int|None:
    """Extract the pack counter from a response like `pack: 5`."""
    if not text: return None
    match = cls.RE_PACK_NBR.search(text)
    return int(match.group(1)) if match else None

  #------------------------------------------------------------------------------------------- BOOT

  @staticmethod
  def _boot_value(field:str, value:str) -> int|str:
    """`app`, `crc` and `loader` hex, other numbers decimal; words and `key` stay text."""
    if field in ("app", "crc", "loader"): return int(value, 16)
    return int(value) if value.isdigit() and field != "key" else value

  def _boot_reply(self, verb:str, timeout_s:float) -> dict[str, Any]|None:
    """
    Lines up to the `BOOT <verb>` reply, its `key:value` fields through `_boot_value`.

    The echo of the command and any log line in between are skipped in silence:
    a data line is 2kB of hex, worth nothing on screen.
    A refusal (`ERR`/`WRN` naming `boot`) is printed and gives `None`;
    so does silence past `timeout_s`.
    """
    deadline = time.monotonic() + timeout_s
    pending = b""
    while time.monotonic() < deadline:
      pending += self.serial.readline(self.buffer_size) # short of the newline on a timeout
      if not pending.endswith(b"\n"): continue
      line = _remove_ansi(pending.decode("utf-8", errors="ignore")).strip()
      pending = b""
      if line.startswith(("ERR", "WRN")) and "boot" in line.lower():
        self.print(f"{self.COLOR_ERROR}{line}{c.END}") # the device's line, so without `STYLE_OWN`
        return None
      match = self.RE_BOOT.search(line)
      if match and match.group(1) == verb:
        pairs = (field.split(":") for field in match.group(2).split())
        return {key: self._boot_value(key, value) for key, value in pairs}
    return None

  def _boot_exec(self, command:str, verb:str, timeout_s:float=2.0) -> dict[str, Any]|None:
    """One `boot` line and its reply; a data line of 2kB takes 0.4s to go and echo at 115200."""
    self._write(f"{command}\n".encode("utf-8")) # not shown: its echo is 2kB of hex
    return self._boot_reply(verb, timeout_s)

  def boot_info(self) -> dict[str, Any]|None:
    """
    `boot info` of a build under the bootloader.

    `boot` (1 = a slot exists), `app` (slot address), `slot` and `page` [B],
    `line` (console line limit), `image` [B] and `crc` of the running image,
    `active` (a transfer is open), `mode` (`plain` or `key`),
    `result` of the last start (`installed`, `none` or why an update was refused),
    `last` result of the last update request, kept until the next one,
    `epoch` and `revoked` floors (keys below `revoked` sign nothing),
    `loader` (CRC-32 of the bootloader code with its keys),
    `key` (fingerprints of the bootloader keys, comma-separated) and `rdp`.
    """
    return self._boot_exec("boot info", "info")

  def boot(
    self, image:bytes|str,
    progress:Callable[[int, int], None]|None = None,
    cipher:str|None = None,
  ) -> bool:
    """
    Install a build under the bootloader: the bytes or the path of its `.bin` or `.hex`.

    A `.hex` carries addresses, so the image is what lies at the slot the device reports.
    A full flash image with the bootloader in front then installs the application alone.
    The image goes over `boot begin`/`data`/`end`, and the device resets to install it.
    A build for the `key` bootloader sends the signature from its trailer along with `boot begin`.
    An encrypted `.bin` goes as it is, and `cipher` is the command of the application
    that hands its key to the transfer, answered with `BOOT` and the first word of the command.
    `progress(taken, size)` follows every line taken.
    `False` on a file showing no header and given no `cipher`,
    a device without a slot, an image over the slot or a refused line;
    the old image keeps running then.
    """
    if isinstance(image, str):
      if not FILE.exists(image):
        self.print_error(f"File {image} not found")
        return False
      image = FILE.load(image, binary=True)
    info = self.boot_info()
    if not info or not info.get("boot"):
      self.print_error("No bootloader slot on the device")
      return False
    try:
      found = boot_image(image, info["app"], info["slot"])
    except ValueError as e:
      self.print_error(str(e))
      return False
    if found.encrypted and not cipher:
      self.print_error("No image header in plain sight: "
        "a build without the bootloader, or an encrypted one without `cipher`")
      return False
    size = len(found.data)
    if size + BOOT_TRAILER_SIZE > info["slot"]: # the slot holds the image and its trailer
      self.print_error(f"Image of {size}B over the {info['slot']}B slot")
      return False
    # A data line holds the longest offset and the hex of a chunk, kept a multiple of 16B
    room = (info["line"] - len("boot data 4294967295 ")) // 2
    chunk = min(self.pack_size, room // 16 * 16)
    signature = f" {found.signature.hex()}" if found.signature else ""
    if not self._boot_exec(f"boot begin {size} 0x{found.crc:08x}{signature}", "begin"):
      return False
    # Before the first byte, so every line decrypts on its way to flash; the reply has no fields
    if found.encrypted and cipher:
      if self._boot_exec(cipher, cipher.split()[0]) is None: return False
    for offset in range(0, size, chunk):
      part = found.data[offset:offset + chunk]
      reply = self._boot_exec(f"boot data {offset} {part.hex()}", "data")
      if not reply or reply.get("offset") != offset + len(part): return False
      if progress: progress(offset + len(part), size)
    return self._boot_exec("boot end", "end") is not None

  #-------------------------------------------------------------------------------------------- RTC

  def get_time(self) -> datetime|None:
    """Read device RTC datetime. `None` when the RTC is unset or the reply unparsable."""
    resp = self.exec("rtc")
    if not resp: return None
    match = self.RE_DATETIME.search(resp)
    if match: return datetime.strptime(match.group(), "%Y-%m-%d %H:%M:%S")
    return None

  def set_time(self, utc:bool|None=None) -> None:
    """Set device RTC to the current host time. `utc=None` follows `self.time_utc`."""
    use_utc = utc if utc is not None else self.time_utc
    now = datetime.now(timezone.utc) if use_utc else datetime.now()
    self.exec(f"rtc {now.strftime('%Y-%m-%d %H:%M:%S')}")

  #------------------------------------------------------------------------------------------- Trig

  def trig(self, code:int) -> None:
    """Wake device handlers blocked on `TRIG_Wait`/`TRIG_WaitFor` with this `code`."""
    self.exec(f"trig {code}")

  #------------------------------------------------------------------------------------------ Power

  def reboot(self) -> None:
    """Issue `pwr reboot` to device."""
    self.exec("pwr reboot")

  def reset(self) -> None:
    """Issue `pwr reset` to device."""
    self.exec("pwr reset")

  def sleep(self, mode:str="stop") -> None:
    """Put device to sleep: `stop`, `stop0`, `stop1`, `standby`, `standbysram`, `shutdown`."""
    self.exec(f"pwr sleep {mode}")