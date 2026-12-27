# xaeian/files/csv.py

"""CSV file operations."""

import io, os, csv, codecs
from typing import Any
from .config import get_context
from .path import PATH
from .dir import DIR
from .file import FILE

#------------------------------------------------------------------------------------ CSV namespace

class CSV:
  """CSV read/write, auto `.csv` extension."""
  @staticmethod
  def _cast(value:str, ctype:type) -> Any:
    """
    Cast to `ctype`, `None` on empty value or failed conversion.

    `bool` reads the word: `bool("0")` would be `True`, as any non-empty string is.
    """
    if value in (None, ""): return None
    if ctype is bool: return value.strip().lower() in ("1", "true", "yes", "on")
    try:
      return ctype(value)
    except (ValueError, TypeError):
      return None

  @staticmethod
  def _read_encoding(encoding:str) -> str:
    """
    UTF-8 read as `utf-8-sig`, which drops a leading BOM and reads the rest the same.

    Excel's "CSV UTF-8" starts with one, and it would stick to the first column name.
    """
    return "utf-8-sig" if codecs.lookup(encoding).name == "utf-8" else encoding

  @staticmethod
  def load(
    path:str,
    delimiter:str = ",",
    types:dict[str, type]|None = None,
  ) -> list[dict[str, Any]]:
    """
    Load CSV rows as dicts keyed by the header row, `[]` when the file is missing.

    Cells stay strings unless `types` maps a column to a converter;
    an empty or unconvertible cell becomes `None` rather than raising.
    """
    cfg = get_context()
    path = PATH.ensure_suffix(path, ".csv")
    path = PATH.resolve(path, read=True)
    if not os.path.isfile(path): return []
    rows: list[dict[str, Any]] = []
    with open(path, "r", encoding=CSV._read_encoding(cfg.encoding), newline="") as file:
      reader = csv.DictReader(file, delimiter=delimiter)
      for row in reader:
        if types:
          for col, ctype in types.items():
            if col in row: row[col] = CSV._cast(row[col], ctype)
        rows.append(row)
    return rows

  @staticmethod
  def load_raw(
    path:str,
    delimiter:str = ",",
    types:dict[str, type]|None = None,
    include_header:bool = True,
  ) -> list[list[Any]]:
    """
    Load CSV rows as lists, header row first unless `include_header` is `False`.

    `types` is keyed by header name and casts as in `load`.
    """
    cfg = get_context()
    path = PATH.ensure_suffix(path, ".csv")
    path = PATH.resolve(path, read=True)
    if not os.path.isfile(path): return []
    with open(path, "r", encoding=CSV._read_encoding(cfg.encoding), newline="") as file:
      reader = csv.reader(file, delimiter=delimiter)
      rows: list[list[Any]] = [r for r in reader]
    if not rows: return []
    if types:
      header = rows[0]
      idx_map: dict[int, type] = {
        i: types[name]
        for i, name in enumerate(header) if name in types
      }
      for r in rows[1:]:
        for i, ctype in idx_map.items():
          if i < len(r):
            r[i] = CSV._cast(r[i], ctype)
    return rows if include_header else rows[1:]

  @staticmethod
  def load_vectors(
    path:str,
    delimiter:str = ",",
    types:dict[str, type]|None = None,
    group_by:str|None = None,
  ) -> dict[str, list[Any]]|dict[Any, dict[str, list[Any]]]:
    """
    Load CSV as dict of column vectors.

    Returns `{column: [values...]}`, or `{group: {column: [values...]}}` when `group_by` is set,
    the grouping column itself left out of the inner vectors.
    """
    rows = CSV.load(path, delimiter=delimiter, types=types)
    if not rows: return {}
    columns = list(rows[0].keys())
    if group_by is None:
      result: dict[str, list[Any]] = {col: [] for col in columns}
      for row in rows:
        for col in columns:
          result[col].append(row.get(col))
      return result
    if group_by not in columns: raise ValueError(f"group_by column '{group_by}' not found")
    other_cols = [c for c in columns if c != group_by]
    grouped: dict[Any, dict[str, list[Any]]] = {}
    for row in rows:
      key = row.get(group_by)
      if key not in grouped:
        grouped[key] = {col: [] for col in other_cols}
      for col in other_cols:
        grouped[key][col].append(row.get(col))
    return grouped

  @staticmethod
  def add_row(
    path:str,
    datarow:dict[str, Any]|list[Any],
    delimiter:str = ",",
    header:list[str]|None = None,
  ) -> None:
    """
    Append one row, writing the header first when the file is new.

    A dict row reuses the header already in the file, so keys outside it raise `ValueError`;
    `header` supplies the header for list rows.
    """
    if datarow is None: raise ValueError("datarow must not be None")
    cfg = get_context()
    # Appends in place rather than through the atomic `FILE.save`, so it resolves its own path
    path = PATH.resolve(PATH.ensure_suffix(path, ".csv"), read=False)
    DIR.ensure(path, is_file=True)
    size = os.path.getsize(path) if os.path.isfile(path) else 0
    file_exists = size > 0
    with open(path, "a", newline="", encoding=cfg.encoding) as csv_file:
      # An editor may leave the last line without its end, and the new row would run on in it
      with open(path, "rb") as f:
        f.seek(max(size - 4, 0))
        tail = f.read().decode(cfg.encoding, "ignore").strip("\ufeff")
      if tail and tail[-1] not in "\r\n": csv_file.write("\r\n")
      if isinstance(datarow, dict):
        if file_exists:
          with open(path, "r", newline="", encoding=CSV._read_encoding(cfg.encoding)) as f:
            reader = csv.reader(f, delimiter=delimiter)
            field_names = next(reader, []) # a file holding only a BOM has an empty header
        else:
          field_names = list(datarow.keys())
        writer = csv.DictWriter(csv_file, fieldnames=field_names, delimiter=delimiter)
        if not file_exists: writer.writeheader()
        writer.writerow(datarow)
      elif isinstance(datarow, list):
        writer = csv.writer(csv_file, delimiter=delimiter)
        if not file_exists and header:
          writer.writerow(header)
        writer.writerow(datarow)
      else:
        raise ValueError("datarow must be dict or list")

  @staticmethod
  def save(
    path:str,
    data:list[dict[str, Any]]|list[list[Any]],
    field_names:list[str]|None = None,
    delimiter:str = ",",
  ) -> None:
    """
    Overwrite the whole file.

    `field_names` is required for list rows, dict rows fall back to the first row's keys.
    No rows leave the header alone, or an empty file without `field_names`:
    the rows of the previous save must not read as the current ones.
    """
    path = PATH.ensure_suffix(path, ".csv")
    # Rendered whole first, so a bad row cannot leave a truncated file behind
    csv_file = io.StringIO()
    if data and all(isinstance(row, dict) for row in data):
      field_names = field_names or list(data[0].keys())
      writer = csv.DictWriter(csv_file, fieldnames=field_names, delimiter=delimiter)
      writer.writeheader()
      writer.writerows(data)
    elif all(isinstance(row, list) for row in data):
      if data and not field_names: raise ValueError("field_names required for list rows")
      writer = csv.writer(csv_file, delimiter=delimiter)
      if field_names: writer.writerow(field_names)
      writer.writerows(data)
    else:
      raise ValueError("data must be list of dicts or list of lists")
    FILE.save(path, csv_file.getvalue())

  @staticmethod
  def save_vectors(
    path:str,
    *columns:list[Any],
    header:list[str]|None = None,
    delimiter:str = ",",
  ) -> None:
    """Save equal-length vectors as CSV columns."""
    if not columns: raise ValueError("No data vectors provided")
    vector_lengths = {len(col) for col in columns}
    if len(vector_lengths) > 1: raise ValueError("All vectors must have same length")
    if header and len(header) != len(columns):
      raise ValueError("Header length must match number of vectors")
    path = PATH.ensure_suffix(path, ".csv")
    file = io.StringIO()
    writer = csv.writer(file, delimiter=delimiter)
    if header: writer.writerow(header)
    for values in zip(*columns): writer.writerow(values)
    FILE.save(path, file.getvalue())
