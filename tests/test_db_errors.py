# tests/test_db_errors.py

"""
Every fault of a driver comes out as `DatabaseError`, whichever step it hit.

SQLite fails for real here. The servers are not needed:
what they would refuse is a connection, and that is refused in their place.
"""

import asyncio
import pytest
from xaeian.db import AsyncDatabase, Database, DatabaseError

# Checked at commit only, so the refusal comes from the commit itself
TABLES = """
CREATE TABLE p (id INTEGER PRIMARY KEY);
CREATE TABLE c (pid INTEGER REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED);
"""

#------------------------------------------------------------------------------------- transactions

def a_transaction_names_the_step_that_failed(tmp_path):
  with pytest.raises(DatabaseError) as nowhere:
    with Database("sqlite", str(tmp_path / "missing" / "app.db")).transaction(): pass
  assert nowhere.value.op == "connect"
  db = Database("sqlite", str(tmp_path / "app.db"))
  db.exec_batch(TABLES)
  with pytest.raises(DatabaseError) as refused:
    with db.transaction(): db.insert("c", {"pid": 7})
  assert refused.value.op == "commit"
  assert db.count("c") == 0 and not db.in_transaction()

@pytest.mark.parametrize("started", [False, True])
def an_async_transaction_names_it_too_and_leaves_the_connection_free(started, tmp_path):
  pytest.importorskip("aiosqlite")
  async def main():
    with pytest.raises(DatabaseError) as nowhere:
      async with AsyncDatabase("sqlite", str(tmp_path / "missing" / "app.db")).transaction(): pass
    assert nowhere.value.op == "connect"
    db = AsyncDatabase("sqlite", str(tmp_path / "app.db"))
    if started: await db.start()
    await db.exec_batch(TABLES)
    with pytest.raises(DatabaseError) as refused:
      async with db.transaction(): await db.insert("c", {"pid": 7})
    assert refused.value.op == "commit"
    async with db.transaction(): await db.insert("p", {"id": 1})
    assert await db.count("c") == 0 and await db.count("p") == 1
    await db.close()
  asyncio.run(main())

def an_error_of_the_caller_leaves_a_transaction_as_it_is(tmp_path):
  with pytest.raises(KeyError):
    with Database("sqlite", str(tmp_path / "app.db")).transaction(): raise KeyError("mine")

#-------------------------------------------------------------------------------------- connections

@pytest.mark.parametrize("backend", ["postgres", "mysql"])
def start_without_a_server_fails_as_a_query_does(backend, monkeypatch):
  db = AsyncDatabase(backend, "app")
  async def refuse(): raise ConnectionRefusedError("no server")
  monkeypatch.setattr(db, "_ensure_pool", refuse)
  async def enter():
    async with db: pass
  with pytest.raises(DatabaseError, match="connect: no server"):
    asyncio.run(enter())

def start_on_a_file_that_is_no_database_leaves_nothing_open(tmp_path):
  """An open connection holds a thread, and the program would not end."""
  pytest.importorskip("aiosqlite")
  path = tmp_path / "notes.txt"
  path.write_text("not a database " * 99, encoding="utf-8")
  async def main():
    db = AsyncDatabase("sqlite", str(path))
    try:
      with pytest.raises(DatabaseError): await db.start()
      assert db._persistent is None
    finally:
      await db.close()
  asyncio.run(main())

@pytest.mark.parametrize("backend, driver", [("postgres", "psycopg2"), ("mysql", "pymysql")])
def asking_for_a_database_without_a_server_fails_as_a_query_does(backend, driver, monkeypatch):
  error = pytest.importorskip(driver).OperationalError
  db = Database(backend, "app")
  def refuse(): raise error("no server")
  monkeypatch.setattr(db, "_admin_conn", refuse)
  for ask in (db.has_database, db.create_database, db.drop_database):
    with pytest.raises(DatabaseError, match="has_database: no server"):
      ask()
