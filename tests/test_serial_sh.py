# tests/test_serial_sh.py

"""
`Shell.boot` against a scripted device: the `boot` command of `lib/sh` under the bootloader,
and `boot_image` telling a plain image from an encrypted one.

The fake echoes every line the way the console does,
answers `BOOT <verb> key:value` lines with colors on,
and drops a log line into the stream now and then.
"""

import struct
import pytest

pytest.importorskip("serial", reason="serial needs the [serial] extra")

from xaeian.crc import crc32_iso
from xaeian.serial import Shell, SerialPort, ihex_to_bin, boot_image

class FakeDevice:
  """The `boot` verbs on a console: echo, colored `INF`/`ERR` tags, a log line every third call."""
  def __init__(
    self,
    slot:int = 253952,
    line:int = 2047,
    boot:int = 1,
    torn:bool = False,
    stubborn:bool = False,
    key:str = "8a1fe3c0",
    refuse_cipher:bool = False,
  ):
    self.slot, self.line, self.boot, self.torn, self.stubborn = slot, line, boot, torn, stubborn
    self.key, self.refuse_cipher = key, refuse_cipher
    self.pending, self.out = b"", []
    self.size = self.crc = self.offset = 0
    self.staged = bytearray()
    self.signature = None # hex of the signature `boot begin` takes after the CRC
    self.ciphered = False # `cipher` came after `boot begin`, so data lines decrypt
    self.calls = 0
    self.ended = False

  def say(self, text:str, level:str="INF"):
    self.out.append(f"\x1b[38;5;71m{level}\x1b[0m {text}\r\n".encode())

  def write(self, data:bytes):
    self.pending += data
    while b"\n" in self.pending:
      line, self.pending = self.pending.split(b"\n", 1)
      self.out.append(b"\x1b[38;5;173m>> \x1b[0m" + line + b"\x1b[38;5;71m^E\x1b[0m\r\n")
      self.handle(line.decode().split(" "))

  def handle(self, argv:list[str]):
    self.calls += 1
    if self.calls % 3 == 0: self.say("Loop alive")
    if argv[0] == "cipher":
      if self.refuse_cipher: self.say("BOOT cipher refused, the transfer closed", "ERR")
      else: self.say("BOOT cipher")
      self.ciphered = not self.refuse_cipher
      return
    verb = argv[1]
    if verb == "info":
      self.say(f"BOOT info boot:{self.boot} app:08002000 slot:{self.slot} page:2048 "
        f"line:{self.line} image:100 crc:0000abcd active:0 "
        f"mode:key result:chip last:installed epoch:2 revoked:1 loader:00123456 "
        f"key:{self.key} rdp:1")
    elif verb == "begin":
      self.size, self.crc, self.offset = int(argv[2]), int(argv[3], 16), 0
      self.signature = argv[4] if len(argv) > 4 else None
      self.staged = bytearray()
      self.ciphered = False
      self.say(f"BOOT begin size:{self.size} crc:{self.crc:08x}")
    elif verb == "data":
      offset, payload = int(argv[2]), bytes.fromhex(argv[3])
      if self.ciphered: payload = Image.crypt(payload, offset)
      if len(argv[3]) + len("boot data 4294967295 ") > self.line:
        self.say("BOOT line over the console limit", "ERR")
      elif self.stubborn or offset != self.offset or len(payload) > self.size - self.offset:
        self.say(f"BOOT data at {offset} refused, expected {self.offset}", "ERR")
      else:
        self.staged += payload
        self.offset += len(payload)
        self.say(f"BOOT data offset:{self.offset}")
    elif verb == "end":
      self.ended = self.offset == self.size and crc32_iso.checksum(bytes(self.staged)) == self.crc
      if self.ended: self.say(f"BOOT end crc:{self.crc:08x} reset")
      else: self.say("BOOT image incomplete or corrupt", "ERR")

  def readline(self, n:int=0) -> bytes:
    if not self.out: return b""
    line = self.out.pop(0)
    if self.torn and len(line) > 12: # the reader sees a line in two pieces
      self.out.insert(0, line[12:])
      return line[:12]
    return line

  def read(self, n:int) -> bytes: return self.readline()
  def close(self): pass
  def flush(self): pass

class Image:
  """A class keeps these helpers out of reach of `python_functions = ["*"]` collection."""
  @staticmethod
  def built(size:int, signature:bytes=b"\xff" * 64, at:int=0x200) -> bytes:
    """
    The `.bin` of a build: header at `at`, 72-byte trailer behind the image.

    `signature` fills its last 64 bytes, erased in an unsigned build.
    """
    body = bytearray((i * 7 + 3) & 0xFF for i in range(size))
    struct.pack_into("<II", body, at, 0x4E45504F, size)
    return bytes(body) + b"\xff" * 8 + signature

  @staticmethod
  def crypt(data:bytes, offset:int=0) -> bytes:
    """The cipher of these tests: a keystream byte of its position, so it is its own inverse."""
    return bytes(b ^ ((offset + i) * 131 + 7) & 0xFF for i, b in enumerate(data))

  @staticmethod
  def encrypted(size:int, signature:bytes=bytes(range(64))) -> bytes:
    """
    The `.bin` of `make dist CIPHER=`: the bytes of `built` encrypted, the trailer plain.

    The trailer keeps the CRC of the plain bytes, an erased word and `signature`.
    """
    plain = Image.built(size)[:size]
    trailer = struct.pack("<II", crc32_iso.checksum(plain), 0xFFFFFFFF) + signature
    return Image.crypt(plain) + trailer

  @staticmethod
  def hex(image:bytes, origin:int=0x08002000) -> str:
    """The same image as Intel HEX, the way `objcopy` writes it: 16-byte records, one segment."""
    def record(kind:int, addr:int, data:bytes) -> str:
      raw = bytes([len(data), addr >> 8, addr & 0xFF, kind]) + data
      return f":{raw.hex()}{(-sum(raw)) & 0xFF:02x}".upper()
    lines = [record(4, 0, (origin >> 16).to_bytes(2, "big"))]
    for offset in range(0, len(image), 16):
      lines.append(record(0, (origin + offset) & 0xFFFF, image[offset:offset + 16]))
    lines.append(record(1, 0, b""))
    return "\n".join(lines) + "\n"

@pytest.fixture
def shell(monkeypatch):
  """A `Shell` whose `connect()` plugs in a `FakeDevice` instead of opening hardware."""
  def build(**device_kw):
    device = FakeDevice(**device_kw)
    sh = Shell("FAKE", print_console=False, timeout=0.01)
    def connect(self):
      self.serial = device
      self.connected = True
      return True
    monkeypatch.setattr(SerialPort, "connect", connect)
    sh.connect()
    return sh, device
  return build

def a_whole_image_is_staged_and_the_device_resets(shell):
  sh, device = shell()
  image = Image.built(5000)
  assert sh.boot(image) is True
  assert device.ended and bytes(device.staged) == image[:5000]

def an_intel_hex_file_is_the_same_image(shell):
  image = Image.built(3000)
  assert ihex_to_bin(Image.hex(image)) == image
  sh, device = shell()
  assert sh.boot(Image.hex(image).encode()) is True
  assert device.ended and bytes(device.staged) == image[:3000]

def a_full_flash_image_installs_the_application_alone(shell):
  """The bootloader in front has a header at 0x200 too; the slot address picks the right one."""
  boot, app = Image.built(1500), Image.built(3000)
  full = Image.hex(boot, 0x08000000).replace(":00000001FF\n", "") + Image.hex(app)
  sh, device = shell()
  assert sh.boot(full.encode()) is True
  assert device.ended and bytes(device.staged) == app[:3000]

def gaps_in_a_hex_are_erased_as_flash_holds_them():
  vectors, body = bytes(range(0xC0)), Image.built(1000)[0x200:]
  text = Image.hex(vectors).replace(":00000001FF\n", "") + Image.hex(body, 0x08002200)
  image = ihex_to_bin(text)
  assert image[0xC0:0x200] == b"\xff" * 0x140
  assert image[:0xC0] == vectors and image[0x200:] == body

def data_far_beyond_the_slot_stays_out_of_the_image(shell):
  """Option bytes at 0x1FFF7800 would stretch the image over 400MB of erased flash."""
  image = Image.built(3000)
  text = Image.hex(image).replace(":00000001FF\n", "") + Image.hex(b"\xaa\x55\x00\xff", 0x1FFF7800)
  assert ihex_to_bin(text, 0x08002000, size=0x10000) == image
  sh, device = shell()
  assert sh.boot(text.encode()) is True
  assert device.ended and bytes(device.staged) == image[:3000]

def a_hex_with_nothing_at_the_slot_is_refused(shell):
  sh, device = shell()
  assert sh.boot(Image.hex(Image.built(2000), 0x08010000).encode()) is False
  assert device.calls == 1 and not device.ended # asked where the slot is, sent nothing

def a_broken_hex_record_is_refused(shell):
  sh, device = shell()
  text = Image.hex(Image.built(1000)).replace("\n:10", "\n:11", 1)
  assert sh.boot(text.encode()) is False
  assert device.calls == 1

def a_path_is_read_and_sent(shell, tmp_path):
  image = Image.built(2000)
  path = tmp_path / "app.hex"
  path.write_text(Image.hex(image))
  sh, device = shell()
  assert sh.boot(str(path)) is True
  assert device.ended and bytes(device.staged) == image[:2000]
  assert sh.boot(str(tmp_path / "missing.bin")) is False

def data_lines_follow_the_console_line_of_the_device(shell):
  sh, device = shell(line=511)
  assert sh.boot(Image.built(3000)) is True
  assert device.ended

def a_reply_split_across_reads_is_joined(shell):
  sh, device = shell(torn=True)
  assert sh.boot(Image.built(2500)) is True
  assert device.ended

def a_signed_build_sends_its_signature_with_begin(shell):
  signature = bytes(range(64))
  sh, device = shell()
  assert sh.boot(Image.built(3000, signature)) is True
  assert device.ended and device.signature == signature.hex()

def an_unsigned_build_sends_no_signature(shell):
  sh, device = shell()
  assert sh.boot(Image.built(3000)) is True
  assert device.ended and device.signature is None

def info_reads_numbers_and_words(shell):
  """Numbers as numbers, `app`, `crc` and `loader` in hex; words and `key` as the device says."""
  sh, _ = shell()
  info = sh.boot_info()
  assert info["boot"] == 1 and info["app"] == 0x08002000 and info["slot"] == 253952
  assert info["crc"] == 0xABCD and info["line"] == 2047 and info["rdp"] == 1
  assert info["mode"] == "key" and info["result"] == "chip" and info["key"] == "8a1fe3c0"
  assert info["last"] == "installed" and info["epoch"] == 2 and info["revoked"] == 1
  assert info["loader"] == 0x123456

def a_key_fingerprint_of_digits_stays_text(shell):
  sh, _ = shell(key="12345678")
  assert sh.boot_info()["key"] == "12345678"

def a_file_without_the_header_never_goes_out(shell):
  sh, device = shell()
  assert sh.boot(b"\xff" * 0x300) is False
  assert device.calls == 1

def a_device_without_a_slot_is_refused(shell):
  sh, device = shell(boot=0)
  assert sh.boot(Image.built(2500)) is False
  assert device.calls == 1

def an_image_over_the_slot_is_refused_before_a_byte_goes(shell):
  sh, device = shell(slot=4096)
  assert sh.boot(Image.built(5000)) is False
  assert device.calls == 1
  sh, device = shell(slot=4096) # 4060B fits alone, not with its 72B trailer
  assert sh.boot(Image.built(4060)) is False
  assert device.calls == 1

def a_refused_line_stops_the_transfer(shell):
  sh, device = shell(stubborn=True)
  assert sh.boot(Image.built(3000)) is False
  assert device.calls == 3 and not device.ended # info, begin, one refused data line

def an_encrypted_bin_goes_as_it_is_after_the_cipher_command(shell):
  sh, device = shell()
  assert sh.boot(Image.encrypted(3000), cipher="cipher") is True
  assert device.ended and device.signature == bytes(range(64)).hex()

def an_encrypted_bin_without_cipher_never_goes_out(shell):
  sh, device = shell()
  assert sh.boot(Image.encrypted(3000)) is False
  assert device.calls == 1

def a_refused_cipher_stops_the_transfer(shell):
  sh, device = shell(refuse_cipher=True)
  assert sh.boot(Image.encrypted(3000), cipher="cipher") is False
  assert device.calls == 3 and not device.ended # info, begin, the refused `cipher`

def boot_image_tells_a_plain_image_from_an_encrypted_one():
  """Both give the size and CRC of the plain bytes, the encrypted one off its trailer."""
  plain, sealed = boot_image(Image.built(3000)), boot_image(Image.encrypted(3000))
  assert not plain.encrypted and plain.signature is None and len(plain.data) == 3000
  assert sealed.encrypted and sealed.data == Image.encrypted(3000)[:3000]
  assert sealed.crc == plain.crc and sealed.signature == bytes(range(64))

def a_header_past_a_long_vector_table_is_found():
  """H7 keeps it at 0x400, as its 150 interrupts outgrow 0x200."""
  image = Image.built(3000, at=0x400)
  found = boot_image(image)
  assert not found.encrypted and found.data == image[:3000]

def an_encrypted_image_opening_with_a_colon_is_no_hex():
  image = bytearray(Image.encrypted(3000))
  image[0] = 0x3A
  assert boot_image(bytes(image)).encrypted

def no_header_in_plain_sight_is_encrypted_and_the_device_judges_the_rest():
  """An unsigned one too: the device refuses it, the parser does not guess."""
  unsigned = boot_image(Image.encrypted(3000, b"\xff" * 64))
  assert unsigned.encrypted and unsigned.signature is None

def a_plain_image_cut_short_and_a_file_without_room_raise():
  for image in (Image.built(3000)[:2000], b"\x00" * 0x240):
    with pytest.raises(ValueError, match="Not an image built under the bootloader"):
      boot_image(image)
