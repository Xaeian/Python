# tests/test_media.py

"""
Media operations on files generated in tmp: no fixtures shipped, no Ghostscript required.

PDF compression shells out to Ghostscript and stays untested here;
the pypdf-backed operations and the image pipeline run for real.
"""

import logging, re, sys, threading, time, tracemalloc
import pytest

pytest.importorskip("PIL", reason="media needs the [media] extra")
pypdf = pytest.importorskip("pypdf", reason="media needs the [media] extra")

from PIL import Image
from pypdf import generic
from xaeian.extras import MissingExtra
from xaeian.media import (
  compress, scrub_metadata, pdf_merge, pdf_split, pdf_extract, pdf_insert, pdf_page_count,
  pdf_add_text, img_convert, img_resize, img_to_ico, parse_pages,
)

@pytest.fixture
def photo(tmp_path):
  """A JPEG large enough that resizing to 64px visibly shrinks it."""
  path = tmp_path / "photo.jpg"
  Image.new("RGB", (640, 480), (200, 60, 60)).save(path, quality=95)
  return str(path)

@pytest.fixture
def booklet(tmp_path):
  """A three-page PDF written by pypdf itself."""
  path = tmp_path / "booklet.pdf"
  writer = pypdf.PdfWriter()
  for _ in range(3):
    writer.add_blank_page(width=200, height=200)
  writer.write(path)
  return str(path)

@pytest.fixture
def form(tmp_path):
  """
  A filled form of three pages, each with a text. A link and a named place lead to the second.

  `code` is drawn twice on page 2, so its value sits in a parent that lies on no page.
  `name` is drawn on page 3, and page 2 lists the same object, as a page copied by a tool does.
  """
  def pdf(value): # plain Python as PDF objects, text opening with a slash being a name
    if isinstance(value, dict):
      return generic.DictionaryObject({generic.NameObject(k): pdf(v) for k, v in value.items()})
    if isinstance(value, list): return generic.ArrayObject([pdf(v) for v in value])
    if isinstance(value, int): return generic.NumberObject(value)
    if not isinstance(value, str): return value
    return generic.NameObject(value) if value[0] == "/" else generic.TextStringObject(value)
  writer = pypdf.PdfWriter()
  add = lambda value: writer._add_object(pdf(value))
  pages = []
  for text in ("First", "Second", "Third"):
    page = writer.add_blank_page(width=200, height=200)
    content = generic.DecodedStreamObject()
    content.set_data(f"({text} page) Tj".encode())
    page[generic.NameObject("/Contents")] = writer._add_object(content)
    pages.append(page)
  box = {"/Type": "/Annot", "/Rect": [10, 10, 50, 50]}
  link = add({**box, "/Subtype": "/Link", "/Dest": [pages[1].indirect_reference, "/Fit"]})
  name = add({**box, "/Subtype": "/Widget", "/FT": "/Tx", "/T": "name", "/V": "Jan"})
  code = add({"/FT": "/Tx", "/T": "code", "/V": "SECRET"})
  drawn = [add({**box, "/Subtype": "/Widget", "/Parent": code}) for _ in range(2)]
  code.get_object()[generic.NameObject("/Kids")] = pdf(drawn)
  for page, notes in zip(pages, ([link], [*drawn, name], [name])):
    page[generic.NameObject("/Annots")] = pdf(notes)
  xfa = generic.DecodedStreamObject()
  xfa.set_data(b"<code>SECRET</code>")
  fields = {"/Fields": [code, name], "/XFA": writer._add_object(xfa)}
  writer._root_object[generic.NameObject("/AcroForm")] = pdf(fields)
  writer.add_outline_item(title="Last", page_number=2)
  writer.add_named_destination("place", page_number=1)
  writer.add_metadata({"/Title": "Application"})
  path = tmp_path / "form.pdf"
  writer.write(path)
  return str(path)

@pytest.fixture
def spoil(form):
  """Puts a value at one spot of `form`, given by the way there from the root, or empties it."""
  def put(*path, value=None):
    writer = pypdf.PdfWriter(clone_from=form)
    holder = writer.root_object
    for step in path[:-1]: holder = holder[step].get_object()
    key = path[-1]
    if value is None: del holder[key]
    else: holder[generic.NameObject(key) if isinstance(key, str) else key] = value
    writer.write(form)
    return form
  return put

@pytest.fixture
def everything():
  """Reads all a file holds, shown by a viewer or not: each object, each stream unpacked."""
  def read(path):
    reader = pypdf.PdfReader(path)
    objects = [reader.get_object(number) for number in range(1, reader.trailer["/Size"])]
    streams = [o.get_data().decode("latin-1") for o in objects if hasattr(o, "get_data")]
    return "\n".join([repr(o) for o in objects] + streams)
  return read

#------------------------------------------------------------------------------------------- images

def compress_returns_one_row_per_file(photo, tmp_path):
  rows = compress(photo, str(tmp_path / "small.jpg"), max_px=64)
  assert len(rows) == 1
  row = rows[0]
  assert set(row) >= {"src", "dst", "orig_kB", "new_kB", "orig_size", "new_size", "format"}
  assert row["new_size"][0] <= 64
  assert row["new_kB"] < row["orig_kB"]

def scrub_metadata_writes_a_sibling_by_default(photo, tmp_path):
  out = scrub_metadata(photo)
  assert out.endswith("photo-nometa.jpg")
  assert Image.open(out).size == (640, 480)

def a_photo_turned_by_its_tag_comes_out_upright(tmp_path):
  """A phone stores the picture lying down and a tag that turns it, and no output keeps the tag."""
  src = str(tmp_path / "phone.jpg")
  lying = Image.new("RGB", (80, 40), (255, 0, 0))
  lying.paste((0, 0, 255), (40, 0, 80, 40)) # red left, blue right: turned, red is on top
  exif = Image.Exif()
  exif[0x0112] = 6 # to be viewed turned by 90° clockwise
  lying.save(src, exif=exif, quality=95)
  for out in (
    scrub_metadata(src),
    img_resize(src, str(tmp_path / "small.jpg"), width=40),
    img_convert(src, str(tmp_path / "photo.png")),
  ):
    image = Image.open(out).convert("RGB")
    assert image.size == (40, 80), out
    assert image.getpixel((20, 10))[0] > 200 and image.getpixel((20, 70))[2] > 200, out

@pytest.mark.parametrize("damage, size", [
  ((b"MM\0*", b"????"), (80, 40)), # no tag can be read, the rotation neither
  ((b"\x01\x31", b"\x01\x28"), (40, 80)), # the rotation can, and a text stands for a number
], ids=["header", "other tag"])
def a_photo_with_damaged_exif_comes_out_all_the_same(damage, size, tmp_path):
  """Turned when its rotation can be read, else lying as it is stored."""
  exif = Image.Exif()
  exif[0x0112] = 6 # to be viewed turned by 90° clockwise
  exif[0x0131] = "camera"
  src = str(tmp_path / "phone.png")
  Image.new("RGB", (80, 40)).save(src, exif=exif.tobytes().replace(*damage))
  for out in (
    scrub_metadata(src),
    img_resize(src, str(tmp_path / "same.png"), scale=1),
    img_convert(src, str(tmp_path / "photo.jpg")),
  ):
    assert Image.open(out).size == size, out

def a_picture_cut_short_is_refused(tmp_path):
  """Read again after it failed, a JPEG 2000 comes back blank and would be saved as whole."""
  src = tmp_path / "half.jp2"
  Image.effect_noise((200, 100), 80).save(src)
  half = src.read_bytes()[:8000]
  src.write_bytes(half)
  with pytest.raises(OSError):
    img_resize(str(src), scale=1, inplace=True)
  assert src.read_bytes() == half

@pytest.mark.parametrize("mode", ["RGBA", "LA"])
def a_see_through_picture_lands_on_white_in_a_jpeg(mode, tmp_path):
  """JPEG holds no transparency, and the colour lying under it is as a rule black."""
  src = str(tmp_path / "logo.png")
  Image.new(mode, (8, 8), 0).save(src)
  out = img_convert(src, str(tmp_path / "logo.jpg"))
  assert Image.open(out).convert("RGB").getpixel((4, 4)) == (255, 255, 255)

#--------------------------------------------------------------------------------------------- pdfs

def merge_split_and_extract_round_trip(booklet, tmp_path):
  extracted = pdf_extract(booklet, str(tmp_path / "middle.pdf"), 2)
  assert len(pypdf.PdfReader(extracted).pages) == 1
  merged = pdf_merge([booklet, extracted], str(tmp_path / "merged.pdf"))
  assert len(pypdf.PdfReader(merged).pages) == 4
  parts = pdf_split(booklet, str(tmp_path / "pages"))
  assert len(parts) == 3

def insert_puts_pages_in_place_keeping_bookmarks_links_and_info(booklet, tmp_path):
  from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject
  marked = tmp_path / "marked.pdf"
  writer = pypdf.PdfWriter()
  for _ in range(4):
    writer.add_blank_page(width=200, height=200)
  writer.add_outline_item(title="Fourth", page_number=3)
  link = DictionaryObject({ # page 1 → page 4, by the page itself, as a PDF maker links
    NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
    NameObject("/Rect"): ArrayObject([NumberObject(n) for n in (10, 10, 50, 50)]),
    NameObject("/Dest"): ArrayObject([writer.pages[3].indirect_reference, NameObject("/Fit")]),
  })
  writer.pages[0][NameObject("/Annots")] = ArrayObject([writer._add_object(link)])
  writer.add_metadata({"/Title": "Marked"})
  writer.write(marked)
  out = pdf_insert(str(marked), booklet, 2, replace=1, dst=str(tmp_path / "out.pdf"))
  reader = pypdf.PdfReader(out)
  assert len(reader.pages) == 6 # page 1, the booklet's three for page 2, then pages 3 and 4
  fourth = reader.pages[5].indirect_reference
  assert [reader.get_destination_page_number(item) for item in reader.outline] == [5]
  link = reader.pages[0]["/Annots"][0].get_object()
  assert link["/Dest"][0] == fourth # the link still leads to the page it led to
  assert reader.metadata.title == "Marked"
  with pytest.raises(ValueError):
    pdf_insert(str(marked), booklet, 5, replace=1)

def a_page_left_out_is_not_in_the_file(form, everything, tmp_path):
  """The link to it would carry it along, shown by no viewer and readable to anyone who digs."""
  one = pdf_extract(form, str(tmp_path / "one.pdf"), 1)
  for path in (one, pdf_split(form, str(tmp_path / "pages"))[0]):
    held = everything(path)
    assert "First page" in held and "Second page" not in held and "SECRET" not in held

def a_page_left_out_spares_the_font_of_the_others(form, tmp_path):
  """A damaged list of its notes may lead to one, and pages share their fonts."""
  writer = pypdf.PdfWriter(clone_from=form)
  kind, name = generic.NameObject("/Type"), generic.NameObject("/Font")
  font = writer._add_object(generic.DictionaryObject({kind: name}))
  writer.pages[0]["/Resources"][name] = font
  writer.pages[1]["/Annots"].append(font)
  writer.write(form)
  page = pypdf.PdfReader(pdf_extract(form, str(tmp_path / "one.pdf"), 1)).pages[0]
  assert page["/Resources"]["/Font"] == {"/Type": "/Font"}

def a_replaced_page_takes_along_what_was_typed_on_it(form, everything, booklet, tmp_path):
  out = pdf_insert(form, booklet, 2, replace=1, dst=str(tmp_path / "out.pdf"))
  held = everything(out)
  assert "Third page" in held and "Second page" not in held and "SECRET" not in held
  reader = pypdf.PdfReader(out)
  assert {name: field["/V"] for name, field in reader.get_fields().items()} == {"name": "Jan"}
  assert reader.pages[4]["/Annots"][0].get_object()["/T"] == "name" # still drawn on the last page

@pytest.mark.parametrize("path", [
  ("/AcroForm",),
  ("/AcroForm", "/Fields"),
  ("/AcroForm", "/CO"),
  ("/AcroForm", "/Fields", 1, "/Kids"),
  ("/AcroForm", "/Fields", 0, "/Kids", 0), # one of the two places `code` is drawn at
], ids=lambda path: " ".join(map(str, path)))
def a_null_in_the_form_does_not_keep_what_was_typed(path, spoil, everything, booklet, tmp_path):
  """In a PDF `null` is as good as nothing, and a thing deleted may leave one behind."""
  src = spoil(*path, value=generic.NullObject())
  held = everything(pdf_insert(src, booklet, 2, replace=1, dst=str(tmp_path / "out.pdf")))
  assert "Third page" in held and "SECRET" not in held

@pytest.mark.parametrize("key", ["/Next", "/Prev", "/N", "/V"])
def a_page_is_replaced_though_a_chain_breaks_off(key, form, booklet, tmp_path):
  """Bookmarks lead to one another, parts of an article too, and a deleted one leaves a hole."""
  writer = pypdf.PdfWriter(clone_from=form)
  link = lambda to: writer._add_object(generic.DictionaryObject({generic.NameObject(key): to}))
  chain = link(link(generic.IndirectObject(999, 0, writer))) # the last to what is not there
  writer.pages[0][generic.NameObject("/B")] = generic.ArrayObject([chain])
  writer.write(form)
  out = pdf_insert(form, booklet, 2, replace=1, dst=str(tmp_path / "out.pdf"))
  assert pdf_page_count(out) == 5

def a_replaced_page_without_fields_leaves_the_form_as_it_was(form, booklet, tmp_path):
  out = pypdf.PdfReader(pdf_insert(form, booklet, 1, replace=1, dst=str(tmp_path / "out.pdf")))
  assert set(out.get_fields()) == {"code", "name"}
  assert "/XFA" in out.root_object["/AcroForm"]

def insert_leaves_the_bookmarks_of_the_inserted_file_and_pypdf_quiet(booklet, tmp_path, caplog):
  # An article with bookmarks and a link inside it, as a publisher's PDF comes
  from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject
  article = tmp_path / "article.pdf"
  writer = pypdf.PdfWriter()
  for _ in range(2):
    writer.add_blank_page(width=200, height=200)
  writer.add_outline_item(title="Its own", page_number=1)
  link = DictionaryObject({
    NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
    NameObject("/Rect"): ArrayObject([NumberObject(n) for n in (10, 10, 50, 50)]),
    NameObject("/Dest"): ArrayObject([writer.pages[1].indirect_reference, NameObject("/Fit")]),
  })
  writer.pages[0][NameObject("/Annots")] = ArrayObject([writer._add_object(link)])
  writer.write(article)
  with caplog.at_level("WARNING"):
    out = pdf_insert(booklet, str(article), 2, dst=str(tmp_path / "out.pdf"))
  reader = pypdf.PdfReader(out)
  assert not reader.outline # its bookmarks would stand after all of the booklet's
  dest = reader.pages[1]["/Annots"][0].get_object()["/Dest"][0]
  assert dest == reader.pages[2].indirect_reference # its link leads on to its own page
  assert not [r for r in caplog.records if r.name.startswith("pypdf")]

def an_article_locked_with_aes_goes_in(booklet, tmp_path):
  locked = tmp_path / "locked.pdf"
  writer = pypdf.PdfWriter()
  writer.add_blank_page(width=200, height=200)
  writer.encrypt(user_password="", owner_password="owner", algorithm="AES-256")
  writer.write(locked)
  out = pdf_insert(booklet, str(locked), 2, dst=str(tmp_path / "out.pdf"))
  assert pdf_page_count(out) == 4

def a_scrub_clears_the_info_and_keeps_bookmarks_and_form(form):
  out = pypdf.PdfReader(scrub_metadata(form))
  assert out.metadata.title is None
  assert [item.title for item in out.outline] == ["Last"]
  assert set(out.get_fields()) == {"code", "name"}

def a_scrub_keeps_bookmarks_and_form_where_a_note_was_deleted(spoil):
  """The note's place in the list of its page may hold `null`."""
  src = spoil("/Pages", "/Kids", 0, "/Annots", 0, value=generic.NullObject())
  out = pypdf.PdfReader(scrub_metadata(src))
  assert [item.title for item in out.outline] == ["Last"]
  assert set(out.get_fields()) == {"code", "name"}

@pytest.mark.parametrize("path, value", [
  (("/Pages", "/Kids", 0, "/Annots", 0, "/A"), generic.DictionaryObject()), # an action of no kind
  (("/Names", "/Dests", "/Names", 1, "/D", 1), None), # page and height, no word on the view
], ids=["link", "named place"])
def a_scrub_of_a_damaged_file_keeps_its_pages(path, value, spoil, everything):
  """Such a link stops pypdf copying the whole, and such a place stops it writing the copy."""
  out = scrub_metadata(spoil(*path, value=value))
  assert pypdf.PdfReader(out).metadata.title is None
  held = everything(out)
  assert all(f"{text} page" in held for text in ("First", "Second", "Third"))

def threads_counting_pages_leave_the_pypdf_logger_as_it_was(booklet):
  """Each call quiets pypdf and restores it, so calls from two threads take turns."""
  log = logging.getLogger("pypdf")
  level = log.level
  for _ in range(10): # an unguarded race slips through one round at times, never ten
    threads = [threading.Thread(target=pdf_page_count, args=(booklet,)) for _ in range(8)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert log.level == level

def page_count_reads_the_pages_and_refuses_a_missing_file(booklet, tmp_path):
  assert pdf_page_count(booklet) == 3
  with pytest.raises(FileNotFoundError):
    pdf_page_count(str(tmp_path / "missing.pdf"))

def text_goes_on_the_pages_asked_its_baseline_starting_at_pos(booklet, tmp_path):
  """`pos` counts in points from the top-left corner to where the baseline starts."""
  pymupdf = pytest.importorskip("pymupdf", reason="text needs the [pymupdf] extra")
  out = pdf_add_text(booklet, str(tmp_path / "stamped.pdf"), "Board 1.0", (33, 20), "cobo", 10,
    pages=[0, 2])
  with pymupdf.open(out) as doc:
    spans = [(n, span["text"], tuple(round(v, 1) for v in span["origin"]), span["font"])
      for n, page in enumerate(doc) for block in page.get_text("dict")["blocks"]
      for line in block.get("lines", []) for span in line["spans"]]
  stamp = ("Board 1.0", (33.0, 20.0), "Courier-Bold")
  assert spans == [(0, *stamp), (2, *stamp)]

def text_beyond_latin_1_reads_as_written(booklet, tmp_path):
  """A built-in font named alone knows 256 signs and puts a dot for the rest."""
  pymupdf = pytest.importorskip("pymupdf", reason="text needs the [pymupdf] extra")
  out = pdf_add_text(booklet, str(tmp_path / "stamped.pdf"), "Zażółć gęślą jaźń", pages=[0, 1])
  with pymupdf.open(out) as doc:
    texts = [page.get_text().strip() for page in doc]
  assert texts == ["Zażółć gęślą jaźń", "Zażółć gęślą jaźń", ""]

def text_without_its_extra_names_the_one_to_install(booklet, monkeypatch):
  """PyMuPDF is AGPL, so `media` leaves it out and the error points at `pymupdf`."""
  monkeypatch.setitem(sys.modules, "pymupdf", None)
  with pytest.raises(MissingExtra, match=re.escape("pip install xaeian[pymupdf]")):
    pdf_add_text(booklet, text="Board 1.0")

def a_scrub_that_fails_midway_keeps_the_only_copy(booklet, monkeypatch):
  """In place the output is the source: a writer that dies halfway must not truncate it."""
  before = open(booklet, "rb").read()
  def broken(self, stream):
    stream.write(b"%PDF-1.3 half")
    raise OSError("disk full")
  monkeypatch.setattr(pypdf.PdfWriter, "write", broken)
  with pytest.raises(OSError):
    scrub_metadata(booklet, inplace=True)
  assert open(booklet, "rb").read() == before

def parse_pages_clamps_before_building_the_range():
  """"1-3000000" on a 5-page file never allocates the whole range."""
  tracemalloc.start()
  started = time.perf_counter()
  pages = parse_pages("1-3000000", total=5)
  peak = tracemalloc.get_traced_memory()[1]
  tracemalloc.stop()
  assert pages == [0, 1, 2, 3, 4]
  assert peak < 1_000_000, f"parse_pages allocated {peak} bytes for a 5-page document"
  assert time.perf_counter() - started < 1.0

def parse_pages_reads_ordinary_specs():
  assert parse_pages("1,3,5-7,!6", total=10) == [0, 2, 4, 6]
  assert parse_pages("8-", total=10) == [7, 8, 9]
  assert parse_pages("!1", total=3) == [1, 2]

#-------------------------------------------------------------------------------------------- icons

def an_icon_size_above_256_is_refused_by_name(photo):
  """The ICO directory stores a side in one byte: 257 and up cannot be written at all."""
  with pytest.raises(ValueError, match="1-256"):
    img_to_ico(photo, sizes=[16, 512])
