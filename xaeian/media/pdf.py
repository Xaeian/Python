# xaeian/media/pdf.py

"""
PDF manipulation: compress, merge, split, extract, metadata, text overlay.

Compression shells out to Ghostscript, structure edits use pypdf.
Text goes on with PyMuPDF, AGPL, so it comes with an extra of its own: `xaeian[pymupdf]`.
"""

import itertools, logging, os, subprocess, threading
from contextlib import contextmanager
from io import BytesIO
from typing import Literal, NoReturn, Sequence
from ..extras import MissingExtra, absent
from ..files import FILE
from ..cmd import which
from .utils import require_file, resolve_dst

_tmp_seq = itertools.count() # a fixed temp name could sit on a file we do not own

try:
  from pypdf import PdfReader, PdfWriter
except ModuleNotFoundError as e:
  if not absent(e, "pypdf"): raise
  raise MissingExtra("Install with: pip install xaeian[media]") from e

#-------------------------------------------------------------------------------------------- Types

PdfCompatLevel = Literal["1.2", "1.3", "1.4", "1.5", "1.6", "1.7"]
PdfSettings = Literal["/screen", "/ebook", "/printer", "/prepress", "/default"]

def _write(writer:PdfWriter, path:str) -> str:
  """Render in memory, then `FILE.save`: a writer that fails midway never truncates the target."""
  bio = BytesIO()
  writer.write(bio)
  FILE.save(path, bio.getvalue())
  return path

_LOG_LOCK = threading.RLock() # pypdf's logger is one per process: one thread quiets it at a time

@contextmanager
def _quiet():
  """
  pypdf's own warnings kept off the console while it works,
  as `Annotation sizes differ` over a link it carries over whole.
  A fault it cannot pass raises all the same.
  Two threads take turns, or the later one would restore the level the earlier one set.
  """
  with _LOG_LOCK:
    log = logging.getLogger("pypdf")
    level = log.level
    log.setLevel(logging.ERROR)
    try:
      yield
    finally:
      log.setLevel(level)

#----------------------------------------------------------------------------------------- Compress

def pdf_compress(
  src:str,
  dst:str|None = None,
  level:PdfCompatLevel = "1.7",
  settings:PdfSettings = "/ebook",
  programs:Sequence[str] = ("gswin64c", "gswin32c", "gs"),
  inplace:bool = False,
  verify:bool = True,
) -> str:
  """
  Compress PDF, one of `programs` must be on PATH.

  `settings` ranges from /screen (smallest) to /prepress (largest), it drives image downsampling,
  so a text-only PDF may come out no smaller.
  `dst=None` → `-min` suffix beside the source, or the source itself when `inplace`.

  Ghostscript exits 0 on damaged input after writing a stub,
  so `verify` reads the page count before and after and refuses a result that lost pages.
  A source that cannot be read is refused outright,
  since a conversion cannot be checked against an original nobody can open.
  Passing `verify=False` compresses a malformed file anyway
  and accepts a silently truncated result.
  """
  src = require_file(src, "PDF")
  src_pages = _page_count(src) if verify else 0
  if verify and not src_pages: _refuse_unreadable(src)
  gs_cmd = which(*programs)
  if gs_cmd is None: raise RuntimeError("Ghostscript not found")
  out_path = resolve_dst(src, dst, inplace, "min")
  # GS can't read and write the same file, and a refused result must never reach `out_path`
  base, ext = os.path.splitext(out_path)
  tmp_path = f"{base}-{os.getpid()}.{next(_tmp_seq)}-tmp{ext}"
  cmd = [
    gs_cmd,
    "-dNOPAUSE", "-dBATCH", "-dQUIET",
    "-sDEVICE=pdfwrite",
    f"-dCompatibilityLevel={level}",
    f"-dPDFSETTINGS={settings}",
    "-o", tmp_path,
    src,
  ]
  proc = subprocess.run(cmd, check=False)
  if proc.returncode != 0 or not os.path.exists(tmp_path):
    FILE.remove(tmp_path)
    raise RuntimeError(f"Ghostscript failed (code {proc.returncode})")
  out_pages = _page_count(tmp_path) if verify else src_pages
  if out_pages < src_pages:
    FILE.remove(tmp_path)
    raise RuntimeError(f"Ghostscript dropped pages: {out_pages} of {src_pages}")
  os.replace(tmp_path, out_path)
  return out_path

def _page_count(path:str) -> int:
  """Page count, `0` when the file cannot be read as PDF."""
  try:
    return pdf_page_count(path)
  except Exception:
    return 0

def _refuse_unreadable(path:str) -> NoReturn:
  """Raise naming why the PDF could not be read, so the caller knows what to repair."""
  try:
    reason = "encrypted" if PdfReader(path).is_encrypted else "no pages"
  except Exception as e:
    reason = f"malformed ({type(e).__name__})"
  raise RuntimeError(
    f"Cannot read PDF, refusing to compress unverifiable input: {path} - {reason}. "
    "Repair it first, or pass verify=False to compress it unchecked.",
  )

#----------------------------------------------------------------------------------------- Metadata

def pdf_scrub_metadata(src:str, dst:str|None=None, inplace:bool=False) -> str:
  """
  Rebuild a PDF with an empty document info dictionary.

  Pages are copied whole, so anything riding on a page (annotations, embedded files) is kept:
  this clears the document info, it does not strip every trace of provenance.
  `dst=None` → `-nometa` suffix beside the source, or the source itself when `inplace`.
  """
  src = require_file(src, "PDF")
  reader = PdfReader(src)
  writer = PdfWriter()
  for page in reader.pages:
    writer.add_page(page)
  writer.add_metadata({})
  return _write(writer, resolve_dst(src, dst, inplace, "nometa"))

#---------------------------------------------------------------------------------------- Structure

def pdf_merge(paths:Sequence[str], dst:str) -> str:
  """Merge PDFs into one, pages in the order `paths` are given."""
  if not paths: raise ValueError("No input files")
  writer = PdfWriter()
  for path in paths:
    path = require_file(path, "PDF")
    for page in PdfReader(path).pages:
      writer.add_page(page)
  return _write(writer, os.path.abspath(dst))

def pdf_insert(
  src:str, insert:str, at:int,
  replace:int = 0,
  dst:str|None = None,
  inplace:bool = False,
) -> str:
  """
  Insert the pages of `insert` into `src` before its page `at`, 1-based.

  The `replace` pages from there are taken out.
  The bookmarks, links and info of `src` stay, and the links of `insert` come along.
  Its bookmarks stay behind: they would follow the last of `src`, out of page order.
  `dst=None` → `-merged` suffix beside the source, or the source itself when `inplace`.
  """
  src, insert = require_file(src, "PDF"), require_file(insert, "PDF")
  with _quiet():
    writer = PdfWriter(clone_from=src)
    if not 1 <= at <= len(writer.pages) - replace + 1:
      raise ValueError(f"No page {at} to insert before, {replace} taken out, in {src}")
    added = pdf_page_count(insert)
    writer.merge(at - 1, insert, import_outline=False)
    for _ in range(replace):
      writer.remove_page(at - 1 + added)
    return _write(writer, resolve_dst(src, dst, inplace, "merged"))

def pdf_page_count(src:str) -> int:
  """How many pages the PDF at `src` holds."""
  src = require_file(src, "PDF")
  with _quiet():
    return len(PdfReader(src).pages)

def pdf_split(src:str, dst_dir:str, prefix:str="page") -> list[str]:
  """Split PDF into one file per page, named `<prefix>_001.pdf` upward."""
  src = require_file(src, "PDF")
  dst_dir = os.path.abspath(dst_dir)
  created: list[str] = []
  for i, page in enumerate(PdfReader(src).pages, 1):
    writer = PdfWriter()
    writer.add_page(page)
    created.append(_write(writer, os.path.join(dst_dir, f"{prefix}_{i:03d}.pdf")))
  return created

#-------------------------------------------------------------------------------------------- Pages

def parse_pages(spec:str|int|Sequence[str|int], total:int) -> list[int]:
  """
  Parse a 1-based page spec into sorted 0-based indices.

  `spec` takes 5, "1,3,5-7,!2" or [1, "5-7", "!2"]:
  `!` excludes, an open range "5-" runs to `total`,
  and a spec holding only exclusions starts from every page.

  Numbers beyond `total` are dropped, so an over-wide range is a safe way to say "rest":
  the range is clamped before it is built, never materialised at its stated width.
  """
  if isinstance(spec, int): spec = str(spec)
  elif not isinstance(spec, str): spec = ",".join(str(x) for x in spec)
  include: set[int] = set()
  exclude: set[int] = set()
  has_include = False
  for part in spec.replace(" ", "").split(","):
    if not part: continue
    neg = part.startswith("!")
    if neg: part = part[1:]
    if "-" in part:
      a, b = part.split("-", 1)
      lo = max(int(a), 1)
      hi = min(int(b) if b else total, total)
      rng = set(range(lo, hi + 1))
    else:
      rng = {int(part)}
    if neg: exclude |= rng
    else:
      include |= rng
      has_include = True
  if not has_include:
    include = set(range(1, total + 1))
  result = sorted((include - exclude) & set(range(1, total + 1)))
  return [p - 1 for p in result]

def pdf_extract(src:str, dst:str, pages:str|int|Sequence[str|int]) -> str:
  """Extract pages into a new PDF, `pages` in the 1-based spec of `parse_pages`."""
  src = require_file(src, "PDF")
  reader = PdfReader(src)
  indices = parse_pages(pages, len(reader.pages))
  writer = PdfWriter()
  for i in indices:
    writer.add_page(reader.pages[i])
  return _write(writer, os.path.abspath(dst))

#--------------------------------------------------------------------------------------------- Text

# PyMuPDF base-14 codes: helv/tiro/cour = Helvetica/Times/Courier regular,
# a bo/it/bi ending marks bold, italic, bold-italic; symb = Symbol, zadb = ZapfDingbats.
FitzFontname = Literal[
  "helv", "hebo", "heit", "hebi",
  "tiro", "tibo", "tiit", "tibi",
  "cour", "cobo", "coit", "cobi",
  "symb", "zadb",
]

def pdf_add_text(
  src:str,
  dst:str|None = None,
  text:str = "",
  pos:tuple[float, float] = (50, 50),
  fontname:FitzFontname = "helv",
  fontsize:float = 12,
  color:tuple[float, float, float] = (0, 0, 0),
  pages:Sequence[int]|None = None,
  inplace:bool = False,
) -> str:
  """
  Add a text overlay to PDF pages.

  Args:
    dst: `None` → `-text` suffix beside the source, or the source itself when `inplace`.
    pos: (x, y) in points from the top-left corner, marking the text baseline start.
      `fontsize` is in points as well, 72 to the inch.
    color: RGB, 0.0-1.0 per channel.
    pages: 0-based indices, `None` → every page.

  Needs `xaeian[pymupdf]`: PyMuPDF is AGPL, so no other extra brings it.
  """
  try:
    import pymupdf
  except ModuleNotFoundError as e:
    if not absent(e, "pymupdf"): raise
    raise MissingExtra("Install with: pip install xaeian[pymupdf]") from e
  src = require_file(src, "PDF")
  out_path = resolve_dst(src, dst, inplace, "text")
  doc = pymupdf.open(src)
  for i in range(doc.page_count):
    if pages is None or i in pages:
      doc[i].insert_text(pos, text, fontname=fontname, fontsize=fontsize, color=color)
  # PyMuPDF cannot save over the file it opened
  if out_path == src:
    base, ext = os.path.splitext(src)
    tmp_path = f"{base}-{os.getpid()}.{next(_tmp_seq)}-tmp{ext}"
    doc.save(tmp_path)
    doc.close()
    os.replace(tmp_path, src)
  else:
    doc.save(out_path)
    doc.close()
  return out_path