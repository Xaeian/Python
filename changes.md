# Changes `xaeian`

## `1.2.5` Plot & fixes

- Fix: `xn plot` reads CSV files as loggers and spreadsheets save them
- Fix: `plot` draws and zooms a million samples at once
- Fix: `plot.columns` keeps `phase_A`, `phase_B`, `phase_C` as names
- Fix: a PDF carries no pages left out of it, a KiCad ZIP no earlier BOM or ZIP
- Fix: `transaction` and `start` in `db` raise `DatabaseError`, as queries do
- Fix: `S3.sync_pull(delete=True)` keeps local files when nothing is under the prefix
- Fix: `sort_by` keeps `None` last in a key of several columns

## `1.2.4` Logs

- `cli`: one palette, every message opens with a word
- `serial`: `Shell.boot` installs an encrypted image through `cipher`, `boot_image` reads one
- `media`, `eda`: no AGPL inside, `pdf_add_text` and `pdf_layout` take PyMuPDF from `xaeian[pymupdf]`
- Fix: `xn commit` commits the rest when a secret, a file over 5MB or a repository stays out
- Fix: `xn commit` takes a tracked file under a path `.gitignore` names
- Fix: `cmd.which` spells a file name as its folder does

## `1.2.3` Fixes

- Fix: `xn release` waits for CI only with a push workflow
- Fix: `cstruct` keeps `-0.0` signed and refuses an empty `IntEnum`
- Fix: `Time` refuses a long non-interval text at once, a far interval with `ValueError`
- Fix: `Time` handles dates before 1970 on Windows

## `1.2.2` PDF & processes

- `media`: `pdf_insert`, `pdf_page_count`, PDFs locked with AES open
- `cmd`: `start` runs a command in the background, `stop` ends it, on Windows with its children
- `cmd`: `run(binary=True)` gives bytes, text survives a byte that is no UTF-8
- `files`: `FILE.read` a byte range, `DIR.free_space`, `PATH.same`, `JSON.parse`
- Fix: `PATH.resolve` keeps a `$` inside a path

## `1.2.1` Struct & filters

- `cstruct`: `Struct("name", *members)`, `decode` one record, `records` many, `raw=True` the wire
- `cstruct`: nested structs, `char` text, enums, a C header the compiler checks
- `cstruct`: records of fixed size decode several times faster
- `dsp`: filters keep the `order` and -3dB edges asked for, `filtfilt` for plain arrays
- `serial`: `read` with a CRC completes a reply cut by the timeout

## `1.2.0` GIT

- `cli`: `xn commit` adds, commits and pushes all changes
- `cli`: `xn release` merges into `main`, tags and publishes
- `serial`: `print_info` in white, `Connect` and `Disconnect` in `COLOR_PORT`
- `colors`: `grey` and `fmt_*` color a value by its role
- `files`: `FILE.put` writes only when content changed
- `files`: `JSON` and `CSV` take their extension in any case

## `1.1.1` Key order

- `db`: `KeyValue` keeps dict key order

## `1.1.0` KeyValue

- `db`: `KeyValue` keeps `created_at` of every key beside `updated_at`

## `1.0.1` Signed boot

- `serial`: `Shell.boot` and `boot_info` support bootloader `key`

## `1.0.0` Stable

- `serial`: `Shell.boot` installs from a full flash `.hex`; `Recorder` reconnects after a dropout
- `plot`: `columns()` draws a table as a waveform, `xn plot log.csv` opens one in a window
- `dsp`: every number in the signal's units or refused, amplitudes true under any window
- `eda`: `spice` reads every `wrdata` column under its ngspice name
- Silent data faults fixed across `files`, `net`, `db`, `log`, `media` and `eda`

Breaking: `dsp` wants `fs` and the sensor's scale, `magnitudes` is `amplitudes`, `sig[i]` a float;
`Signal` drops `copy`, `samples` and `freq_response`, its spectral numbers live on `fft()`;
`db` never reads a string as a date, SQLite enforces foreign keys; `CSV.save([])` empties the file;
`spice.parse_output` reads named `wrdata` only.

## `0.9.5` Embedded

- `cstruct`: `Frame.pending`, bytes of a frame still on its way

## `0.9.4` Embedded

- `eda`: inner copper layers in gerbers and the layout PDF
- `cstruct`: `Frame` cuts a stream into messages
- `cstruct`: `crc_frame` and `crc_auth` fold into `crc`

Breaking: `Struct(crc=)` guards every record; a list used to get one tail

## `0.9.3` Download

- `net`: `download(url, local)`, plain HTTP into a file
- `files`: `DIR.zip(keep_fresh=True)` skips an archive newer than its tree

## `0.9.2` S3

- `net`: `S3` joins `FTP` and `SFTP`, stdlib only: SigV4 by hand, sync exact on the ETag
- `net`: one `filter` prunes one tree, on every client and on both sides of a sync

## `0.9.1` Boot

- `serial`: `Shell.boot` installs a `.bin` or `.hex` image, `Shell.boot_info` reads the slot
- `net`: FTP and SFTP fail alike: missing is `FileNotFoundError`, refused is `PermissionError`
- `cli`: `xn host <ip>` shows an entry, `--drop` removes it

## `0.9.0` Correctness & layers

- Silent data faults fixed across `db`, `media`, `files`, `cstruct` and `eda`
- One seam for sync and async in `db`, `files` and `net`
- `import xaeian` 1.5s → 120ms, tests 465 → 685

Breaking: `?` in raw SQL, `shape=` in `DIR` listings, `FILE.exists`/`DIR.exists`,
one dict per file from `compress`, short names on `Print`, `Time` vs `Time`/`datetime`,
no walk into a link, optional exports on first use.

## `0.8.2` CLI host keys

- `cli`: `xn host` lists pinned hosts, `xn host <ip>` drops one after a server rebuild

## `0.8.1` SFTP host keys

- `net`: `SFTP` pins first-contact host keys, so a changed server key aborts

## `0.8.0` Safety audit

- Safer atomic writes, paths, database transactions, file transfers, and media replacement
- Correctness and performance fixes across serial, EDA, strings, time, and checksums

Breaking: `FILE.save`/`append` preserve line endings, `split_sql` drops comments,
and `pdf_compress` verifies its output.

## `0.7.5` FTP & SFTP, SQLite fix

- `db`: async `get_rows`/`get_dicts` commit `RETURNING` writes
- `net`: hardened `FTP` and `SFTP`, fixed data loss in `sync_pull(delete=True)`
- `eda`: footprint generator updates
- Added `net` and async SQLite test suites

## `0.7.4` Refactor

- `files`: `INI` accepts `.conf`/`.cfg`, `YAML.save` keeps `.yml`
- Fixed extras: `[serial]`, `[sftp]`, `[yaml]` install their deps again
- Bug fixes across `cstruct`, `db`, `table`, `log`, `xtime`, `media`, `serial`
- Full style pass, dead code removed

## `0.7.3` SFTP, tests

- `net`: `SFTP.exec` `check` flag, `filter` prunes remote dirs
- Added test suite

## `0.7.2` Fixes

- Bug fixes across `files_async`, `xstring`, `xtime`, `cstruct`, `eda`, `dsp`, `net`
- Internal refactor, **no public API changes**

## `0.7.1` Fix

- `serial`: `mbb_load` fix, recorders own their threads
- `eda`: BOM/CPL refinements, 3D render colors

## `0.7.0` Serial submodule

- `serial`: new submodule, replaces `serial_port` and `cbash` _(breaking)_
- `Recorder`, `RecorderPool`: threaded value capture with CSV
- `Shell`: renamed from `CBash`

## `0.6.2` Recorder

- `serial_port`: Recorder bug fix
- `eda`: minor fixes

## `0.6.1` Remove PDF module

- Extract PDF generation into a separate package
- Minor fixes in `cli/fonts` and `KeyValue` in `db`

## `0.6.0` KiCad, Database key-value & Fixes

- `eda`: KiCad footprint and symbol generation and cleanup
- `db`: key-value store `KeyValue` and `AsyncKeyValue`
- `db`: connection pool in async MySQL and PostgreSQL
- `cli/fonts`: converts fonts for web use
- `files`: `DIR.unzip` beside `DIR.zip`
- Bug fixes, immutability hardening and dependency declarations across modules

## `0.5.3` YAML

- `files`: split into subpackage, added YAML namespace
- `log`: `Print.level` property with string setter _(`"DBG"`, `"WRN"`, ...)_

## `0.5.2` Refactor

- `files.py`: many bugs, full refactor

## `0.5.1` FTP

- `net`: FTP client + `Remote()` factory unifying SFTP and FTP
- `net/sftp`: fixed remote paths on Windows

## `0.5.0` SFTP, CLI & scripts

- `sftp`: SFTP/SSH client, push/pull sync, remote exec
- `cli`: `xn` entry point with dispatcher _(`wifi`, `meta`, ...)_
- `toml.py`: `[project.scripts]` from `__scripts__`
- `log`: `Print` and `Logger` compatible as `log=` argument

## `0.4.1` Fix

- `eda`: added `__extras__`, exposed `Simulation`/`parse_output`

## `0.4.0` Plot, DSP & Spice

- `plot`: fluent matplotlib wrapper, stacked panels, twinx, auto datetime
- `dsp`: immutable Signal with SOS filters, FFT, vibration metrics, operators
- `eda/spice`: ngspice runner with template substitution, caching, parallel sweep
- `table`: `markdown()`, `markdown_raw()`

## `0.3.0` Electronics & fixes

- `elc`: E-series, VConv divider finder, KiCad production export
- `mf/ico.py`: multi-size `.ico` generator
- Fixes in `crc`, `table.aggregate` and `img_compress`

## `0.2.0` New features

- `files.py`: extended `PATH`, `DIR`, `FILE` & new `CSV.load_vectors(group_by=)`
- `files.py`: `Files(root_path=...)` object, removed `set_context()`
- `mf`: basic **pdf** & **img** operations (media files)
- `pdf`: PDF document generation
- `cli`: utility scripts (dupes, tree, wifi)
- `cbash.py`: `ping(retries=3)` with automatic retry

## `0.1.0` Initial release

- `files`, `files_async`: file operations with context paths
- `xstring`: string utilities, password generation
- `xtime`: datetime parsing and arithmetic
- `colors`, `log`: colored terminal output and logging
- `crc`: CRC-8/16/32
- `cstruct`: binary struct serialization
- `serial_port`, `cbash`: serial communication
- `db`: database abstraction _(SQLite, MySQL, PostgreSQL)_
