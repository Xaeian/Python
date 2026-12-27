# tests/test_db_sqlite.py

"""
SQLite end to end: `AbstractDatabase`, `SqliteDatabase` and `KeyValue` on a real file.
The only backend testable without a server.

A file rather than `":memory:"` on purpose:
each call outside a transaction opens a fresh connection,
and an in-memory database would be wiped between them.
"""

from datetime import datetime
import pytest
from xaeian.db import Database, KeyValue, DatabaseError

@pytest.fixture
def db(tmp_path):
  database = Database("sqlite", str(tmp_path / "app.db"))
  database.exec(
    "CREATE TABLE users ("
    "id INTEGER PRIMARY KEY, name TEXT, active INTEGER, meta TEXT)",
  )
  return database

#------------------------------------------------------------------------------------------ execute

def ping_succeeds_on_live_db(db):
  assert db.ping() is True

def exec_reports_affected_row_count(db):
  assert db.exec("INSERT INTO users (name) VALUES (?)", "Jan") == 1

def bad_sql_raises_database_error(db):
  with pytest.raises(DatabaseError):
    db.get_value("SELECT * FROM does_not_exist")

def debug_shows_a_query_that_reads_as_well(db, capsys):
  db.debug = True
  db.get_rows("SELECT 1")
  db.get_dicts("SELECT 2 AS n")
  out = capsys.readouterr().out
  assert "get_rows: SELECT 1" in out and "get_dicts: SELECT 2" in out

#--------------------------------------------------------------------------------------------- CRUD

def insert_returning_gives_back_the_new_id(db):
  assert db.insert("users", {"name": "Jan"}, returning="id") == 1

def insert_many_then_count_and_exists(db):
  db.insert_many("users", [{"name": "Ada"}, {"name": "Bo"}, {"name": "Cy"}])
  assert db.count("users") == 3
  assert db.exists("users", "name = ?", "Ada") is True
  assert db.exists("users", "name = ?", "Zoe") is False

def update_and_delete_return_affected_rows(db):
  db.insert_many("users", [{"name": "a", "active": 0}, {"name": "b", "active": 0}])
  assert db.update("users", {"active": 1}, "active = ?", 0) == 2
  assert db.delete("users", "active = ?", 1) == 2
  assert db.count("users") == 0

#------------------------------------------------------------------------------------ query builder

def find_filters_orders_and_limits(db):
  db.insert_many("users", [
    {"name": "Ada", "active": 1}, {"name": "Bo", "active": 0}, {"name": "Cy", "active": 1},
  ])
  active = db.find("users", active=True, order="name")
  assert [u["name"] for u in active] == ["Ada", "Cy"]
  assert db.find_one("users", name="Bo")["active"] == 0
  assert len(db.find("users", limit=1)) == 1

def find_one_returns_none_when_no_match(db):
  assert db.find_one("users", name="ghost") is None

def paginate_splits_results_into_pages(db):
  db.insert_many("users", [{"name": f"u{i}"} for i in range(5)])
  page = db.paginate("SELECT * FROM users", page=1, per_page=2)
  assert page["total"] == 5
  assert page["pages"] == 3
  assert len(page["items"]) == 2

def paginate_refuses_a_page_size_it_cannot_divide_by(db):
  """`per_page=0` is refused before the page count divides by it."""
  db.insert("users", {"name": "Ada"})
  with pytest.raises(ValueError, match="per_page"):
    db.paginate("SELECT * FROM users", per_page=0)
  with pytest.raises(ValueError, match="1-based"):
    db.paginate("SELECT * FROM users", page=0)
  assert db.paginate("SELECT * FROM users")["total"] == 1

#----------------------------------------------------------------------------------- automatic JSON

def dict_value_is_stored_as_json_and_parsed_back(db):
  db.insert("users", {"name": "Jan", "meta": {"role": "admin", "tags": [1, 2]}})
  # Stored as JSON text...
  stored = db.get_value("SELECT meta FROM users WHERE name = ?", "Jan")
  assert stored == '{"role": "admin", "tags": [1, 2]}'
  # ...and revived to a real dict when the column is marked json
  revived = db.find_one("users", json=["meta"], name="Jan")["meta"]
  assert revived == {"role": "admin", "tags": [1, 2]}

#-------------------------------------------------------------------------------------------- dates

def a_date_string_is_stored_as_given(db):
  """A string is never read as a date, so what went in is what comes back and what matches."""
  db.exec("CREATE TABLE ev (day TEXT, note TEXT)")
  db.insert("ev", {"day": "2025-03-01", "note": "2024-12-31T23:59:00Z"})
  assert db.get_rows("SELECT day, note FROM ev") == [["2025-03-01", "2024-12-31T23:59:00Z"]]
  assert db.find_one("ev", day="2025-03-01") is not None

def a_datetime_is_stored_as_iso_text_without_the_retired_adapter(db, recwarn):
  db.exec("CREATE TABLE ev (at TEXT)")
  db.insert("ev", {"at": datetime(2025, 3, 1, 12, 30)})
  assert db.get_value("SELECT at FROM ev") == "2025-03-01 12:30:00"
  assert not [w for w in recwarn.list if issubclass(w.category, DeprecationWarning)]

def foreign_keys_are_enforced_as_on_the_other_backends(db):
  db.exec("CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id))")
  with pytest.raises(DatabaseError):
    db.insert("orders", {"user_id": 999})

#------------------------------------------------------------------------------------- transactions

def transaction_commits_on_success(db):
  with db.transaction():
    db.insert("users", {"name": "Jan"})
    db.insert("users", {"name": "Ada"})
  assert db.count("users") == 2

def transaction_rolls_back_on_exception(db):
  db.insert("users", {"name": "keep"})
  with pytest.raises(RuntimeError):
    with db.transaction():
      db.insert("users", {"name": "discard"})
      raise RuntimeError("boom")
  assert db.count("users") == 1 # the in-transaction insert was rolled back

def nested_transaction_is_rejected(db):
  with db.transaction():
    with pytest.raises(RuntimeError):
      with db.transaction():
        pass

#------------------------------------------------------------------------------------------- upsert

def upsert_inserts_then_updates_on_conflict(db):
  db.exec("CREATE TABLE kv (k TEXT PRIMARY KEY, v INTEGER)")
  db.upsert("kv", {"k": "hits", "v": 1}, on="k")
  db.upsert("kv", {"k": "hits", "v": 99}, on="k") # same key → update, not a second row
  assert db.count("kv") == 1
  assert db.get_value("SELECT v FROM kv WHERE k = ?", "hits") == 99

def upsert_of_key_columns_alone_keeps_the_row(db):
  """Nothing but the key to set: an empty SET would be a syntax error."""
  db.exec("CREATE TABLE tags (name TEXT PRIMARY KEY)")
  db.upsert("tags", {"name": "a"}, on="name")
  db.upsert("tags", {"name": "a"}, on="name")
  assert db.count("tags") == 1

#----------------------------------------------------------------------------------- batch & schema

def exec_batch_runs_a_semicolon_string(db):
  rows = db.exec_batch(
    "INSERT INTO users (name) VALUES ('a'); INSERT INTO users (name) VALUES ('b')",
  )
  assert rows == 2
  assert db.count("users") == 2

def exec_batch_runs_a_list_of_sql_with_params(db):
  rows = db.exec_batch([
    ("INSERT INTO users (name) VALUES (?)", "a"),
    ("INSERT INTO users (name) VALUES (?)", "b"),
  ])
  assert rows == 2

def exec_batch_runs_a_list_of_plain_statements(db):
  rows = db.exec_batch([
    "INSERT INTO users (name) VALUES ('a')",
    "INSERT INTO users (name) VALUES ('b')",
  ])
  assert rows == 2

def schema_introspection_and_drop(db):
  assert db.has_table("users") is True
  assert "users" in db.tables()
  db.drop_table("users")
  assert db.has_table("users") is False

def drop_table_accepts_several_names(db):
  db.exec("CREATE TABLE a (x)")
  db.exec("CREATE TABLE b (x)")
  db.drop_table("users", "a", "b")
  assert db.tables() == []

def repr_and_transaction_flag(db):
  assert "SqliteDatabase" in repr(db)
  assert db.in_transaction() is False
  with db.transaction():
    assert db.in_transaction() is True

#------------------------------------------------------------------------------- database file mgmt

def database_file_create_and_drop(tmp_path):
  db = Database("sqlite", str(tmp_path / "fresh.db"))
  assert db.has_database() is False
  assert db.create_database() is True
  assert db.has_database() is True
  assert db.create_database() is False # already there
  assert db.drop_database() is True
  assert db.drop_database() is False # already gone

#----------------------------------------------------------------------------------- KeyValue store

@pytest.fixture
def kv(db):
  return KeyValue(db, table="cfg")

def kv_round_trips_json_values(kv):
  kv.set("flag", True)
  kv.set("limits", {"max": 100, "min": 1})
  kv.set("tags", ["a", "b"])
  assert kv.get("flag") is True
  assert kv.get("limits") == {"max": 100, "min": 1}
  assert kv.get("tags") == ["a", "b"]

def kv_keeps_the_key_order_it_was_given(kv):
  kv.set("bucket", {"name": "x", "size": 5, "files": {"z": 1, "a": 2}})
  got = kv.get("bucket")
  assert list(got) == ["name", "size", "files"] and list(got["files"]) == ["z", "a"]

def kv_creates_its_table_lazily(db, kv):
  assert db.has_table("cfg") is False # nothing written yet
  kv.set("x", 1)
  assert db.has_table("cfg") is True

def kv_distinguishes_stored_none_from_missing(kv):
  kv.set("nothing", None)
  assert kv.has("nothing") is True and kv.get("nothing") is None
  assert kv.has("missing") is False and kv.get("missing", "default") == "default"

def kv_meta_carries_integer_timestamps(kv):
  kv.set("x", 42)
  meta = kv.meta("x")
  assert meta["value"] == 42
  assert isinstance(meta["created_at"], int) and isinstance(meta["updated_at"], int)

def kv_created_at_stays_with_the_first_write(kv, monkeypatch):
  """An overwrite moves `updated_at` only; a key set again after `delete` starts over."""
  monkeypatch.setattr("xaeian.db.kv.now_ms", lambda: 1000)
  kv.set("x", "a")
  monkeypatch.setattr("xaeian.db.kv.now_ms", lambda: 2000)
  kv.set("x", "b")
  assert kv.meta("x") == {"value": "b", "created_at": 1000, "updated_at": 2000}
  kv.delete("x")
  monkeypatch.setattr("xaeian.db.kv.now_ms", lambda: 3000)
  kv.set("x", "c")
  assert kv.read_all_meta() == {"x": {"value": "c", "created_at": 3000, "updated_at": 3000}}

def kv_set_overwrites_and_delete_removes(kv):
  kv.set("x", 1)
  kv.set("x", 2) # overwrite, not duplicate
  assert kv.get("x") == 2
  assert kv.delete("x") is True
  assert kv.has("x") is False
  assert kv.delete("x") is False # already gone

def kv_read_all_returns_whole_table(kv):
  kv.set("a", 1)
  kv.set("b", {"nested": True})
  assert kv.read_all() == {"a": 1, "b": {"nested": True}}

def kv_read_all_meta_includes_timestamps(kv):
  kv.set("a", 1)
  kv.set("b", 2)
  meta = kv.read_all_meta()
  assert set(meta) == {"a", "b"}
  assert meta["a"]["value"] == 1
  assert all(isinstance(e["created_at"], int) for e in meta.values())
  assert all(isinstance(e["updated_at"], int) for e in meta.values())

def kv_rejects_invalid_keys(kv):
  with pytest.raises(ValueError):
    kv.get("")
  with pytest.raises(TypeError):
    kv.set(123, "v")

def kv_keeps_a_key_shaped_like_a_date(kv):
  kv.set("2025-03-01", {"limit": 5})
  assert kv.read_all() == {"2025-03-01": {"limit": 5}}
