# `xaeian.serial`

Serial communication: low-level port, threaded value recorders, embedded shell client.
Requires `pip install xaeian[serial]`.

## `SerialPort`

Base class with colored console output, file logging, address filtering, optional CRC.
Context manager support.

```py
from xaeian.serial import SerialPort, serial_scan
from xaeian.crc import crc16_modbus

serial_scan() # ["COM3", "COM4", "/dev/ttyUSB0"]

with SerialPort("COM3", 115200) as sp:
  sp.send(b"AT\r\n")
  raw = sp.read()          # bytes
  lines = sp.read_lines()  # list[str]
  line = sp.read_line()    # one line, str

# Multi-device bus with address filter + CRC
with SerialPort("COM3", 9600, address=0x42, crc=crc16_modbus) as sp:
  sp.send(b"\x01\x03\x00\x00")  # auto-prepend address, append CRC
  resp = sp.read()              # auto-verify CRC, strip address
```

Color attrs are class-level, so override them in a subclass or per instance:

```py
from xaeian import Color

class QuietPort(SerialPort):
  COLOR_TIME = Color.CREMA
  COLOR_INFO = Color.SKY

# Or at runtime
sp = SerialPort("COM3")
sp.COLOR_TIME = Color.SILVER
```

## `Recorder`

Single numeric value read from the newest complete line.
Robust to values split across reads (Brymen, Rigol).
Built-in regex patterns for common multimeter formats.

```py
from xaeian.serial import Recorder

# Class-level regex constants
Recorder.SCI_NORM  # 1.23456e+02 (SCPI, Brymen, Rigol)
Recorder.SCI       # general scientific notation
Recorder.FLOAT     # 123.456
Recorder.NUM       # int or float (default)

rec = Recorder("COM7", baudrate=9600, name="U1",
  regex=Recorder.SCI_NORM, err_delay_ms=5000)

rec.connect()
while True:
  v = rec.read_value() # latest float, or None on timeout/no match
```

## `MultiRecorder`

For instruments emitting N values per line (separator-delimited), like STM32/Arduino.
Wrong-shape line returns `None` (error signal).

```py
from xaeian.serial import MultiRecorder

mr = MultiRecorder("COM9", count=4, separator=",", name="STM")

mr.connect()
vals = mr.read_values() # [12.5, 0.34, 25.0, 1500] or None
```

## Recording pattern

Recorders are pure data sources: `start()` spawns a reader thread that keeps `.value` / `.values` fresh.
Output (CSV, DB, MQTT, plot) is application code: run a reap loop that snapshots values at a fixed period, as below.

```py
import threading
from xaeian import CSV, Time
from xaeian.serial import Recorder

recs = [
  Recorder("COM7", name="U1", regex=Recorder.SCI_NORM),
  Recorder("COM8", name="I1", regex=Recorder.SCI_NORM),
]
stop = threading.Event()

def reap():
  while not stop.wait(1.0):
    row = {"time": Time().to("%Y-%m-%d %H:%M:%S.%f")}
    for r in recs: row[r.name] = r.value
    CSV.add_row("series.csv", row)

for r in recs: r.start()
threading.Thread(target=reap, daemon=True).start()
# ... later
stop.set()
for r in recs: r.stop()
```

## `Shell`

Python client for embedded SH shell (`lib/sh` C firmware).
Wraps standard built-ins; use `exec()` for everything else.

```py
from xaeian.serial import Shell

with Shell("/dev/ttyUSB0") as sh:
  # Basic
  sh.ping()  # True/False (retries 3x)
  sh.uid()   # bytes (12-byte device UID)

  # RTC
  sh.set_time()  # sync to host time
  sh.get_time()  # datetime|None

  # MBB file operations
  sh.mbb_list()                # ["config", "data", "log"]
  sh.mbb_select("config")
  used, total = sh.mbb_info()  # (123, 2048)
  cfg = sh.mbb_load_str()
  sh.mbb_save(cfg + "\nextra", append=False)
  sh.mbb_copy("config", "config_bak")
  sh.mbb_clear()

  # Cooperative wakeup
  sh.trig(42) # wakes `TRIG_Wait` / `TRIG_WaitFor` on device

  # Power
  sh.reboot()
  sh.reset()
  sh.sleep("standby") # stop|stop0|stop1|standby|standbysram|shutdown

  # Firmware of a build under the bootloader (`CMD_BOOT` on the device)
  sh.boot_info()      # {"boot": 1, "app": 0x08002000, ..., "result": "installed", "rdp": 1}
  sh.boot("app.bin")  # path or bytes of the `.bin` or `.hex`; the device resets to install it
  sh.boot("app.hex")  # a `.hex` is cut at the slot, so a full image with the bootloader works too
  # An encrypted `.bin` of `make dist CIPHER=` goes as it is, `cipher` the command handing the key
  sh.boot("app.bin", cipher="cipher")

  # Non-standard via exec
  sh.exec("alarm 1 set everyday 06:00:00")
  sh.exec("flash erase 5", timeout_ms=2000)
  sh.exec("ping", retries=3,
    validator=lambda r: "pong" in r.lower())
```

Helper for parsing response tokens:

```py
from xaeian.serial import convert_value

convert_value("true")   # True
convert_value("123")    # 123
convert_value("3.14")   # 3.14
convert_value("hello")  # "hello"
convert_value("null")   # None
convert_value(None)     # None
```

What `boot` sends, read without a device:

```py
from xaeian import FILE
from xaeian.serial import boot_image

image = boot_image(FILE.load("app.bin", binary=True))
image.crc        # `crc32_iso` of the plain bytes
image.signature  # off the trailer, an Ed25519 one, `None` in an unsigned build
image.encrypted  # `True` for a `.bin` of `make dist CIPHER=`
```
