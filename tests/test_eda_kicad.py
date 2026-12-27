# tests/test_eda_kicad.py

"""
KiCad helpers without `kicad-cli`: the pure functions, and the instance over a bare board.

The exports themselves need the real CLI and a real project.
What is testable hermetically is the BOM/CPL arithmetic - filtering, merging, selector matching -
and the class's contract: it narrates through its own `log`
and raises instead of ending the host process.
"""

import io, zipfile
import pytest

pytest.importorskip("sexpdata", reason="eda needs the [eda] extra")

from xaeian.eda import kicad
from xaeian.log import Print

#----------------------------------------------------------------------------------- pure functions

def expand_flattens_tuple_keys():
  assert kicad._expand({("A", "B"): 90, "C": 180.0}) == {"A": 90.0, "B": 90.0, "C": 180.0}

def filter_dnp_trims_refs_and_recounts():
  rows = [{"Reference": "R1,R2,R3", "Count": 3}, {"Reference": "C1", "Count": 1}]
  out = kicad._filter_dnp(rows, ["R2"])
  assert out[0]["Reference"] == "R1,R3" and out[0]["Count"] == 2
  assert out[1]["Reference"] == "C1"

def filter_dnp_drops_a_row_left_empty():
  assert kicad._filter_dnp([{"Reference": "R1", "Count": 1}], ["R1"]) == []

def merge_rows_joins_rows_sharing_manufacturer_and_code():
  merged = kicad._merge_rows([
    {"Manufacturer": "TI", "Code": "X", "Count": 1, "Reference": "U1"},
    {"Manufacturer": "TI", "Code": "X", "Count": 2, "Reference": "U2"},
    {"Manufacturer": "TI", "Code": "Y", "Count": 1, "Reference": "U3"},
  ])
  assert merged[0]["Count"] == 3 and merged[0]["Reference"] == "U1,U2"
  assert len(merged) == 2

def as_names_flattens_and_rejects_non_strings():
  assert kicad._as_names(["a", ("b", ["c"])], "x") == ["a", "b", "c"]
  with pytest.raises(TypeError):
    kicad._as_names(42, "x")

def pkg_match_prefers_exact_over_substring():
  rows = [{"Package": "Lib:SOT23-3"}, {"Package": "SOT23-3W"}]
  assert kicad._pkg_match("sot23-3", rows) == [{"Package": "Lib:SOT23-3"}]
  assert len(kicad._pkg_match("sot23", rows)) == 2

def load_netlist_reads_components_and_the_dnp_property(tmp_path):
  net = tmp_path / "board.net"
  net.write_text("""(export (version "E")
  (components
    (comp (ref "R1") (value "10k") (footprint "R:0603")
      (property (name "Code") (value "RC0603FR-0710KL")))
    (comp (ref "R2") (value "10k") (footprint "R:0603")
      (property (name "dnp")))))""", encoding="utf-8")
  rows = kicad.load_netlist(str(net))
  assert [r["Reference"] for r in rows] == ["R1", "R2"]
  assert rows[0]["Code"] == "RC0603FR-0710KL" and rows[0]["DNP"] is False
  assert rows[1]["DNP"] is True

#----------------------------------------------------------------------------------------- instance

@pytest.fixture
def board(tmp_path):
  """A project holding one empty `.kicad_pcb`: enough for the class, nothing for the CLI."""
  (tmp_path / "board.kicad_pcb").touch()
  buf = io.StringIO()
  kc = kicad.KiCad(str(tmp_path), str(tmp_path / "produce"), log=Print(file=buf))
  return kc, buf

def the_project_is_recognised_without_a_schematic(board):
  kc, _ = board
  assert kc.name == "board" and kc.has_pcb and not kc.has_sch

def an_empty_board_has_no_inner_copper(board):
  kc, _ = board
  assert kc.inner_cu == []

FOUR_LAYER = """(kicad_pcb
  (layers (0 "F.Cu" signal) (6 "In2.Cu" power) (4 "In1.Cu" power) (2 "B.Cu" signal))
  (setup (stackup (layer "In1.Cu" (type "copper"))))
)"""

def inner_copper_is_read_off_the_board_in_stack_order(tmp_path):
  pcb = tmp_path / "four.kicad_pcb"
  pcb.write_text(FOUR_LAYER, encoding="utf-8")
  assert kicad._inner_layers(str(pcb)) == ["In1.Cu", "In2.Cu"]

def gerbers_carry_the_inner_copper(tmp_path, monkeypatch):
  (tmp_path / "four.kicad_pcb").write_text(FOUR_LAYER, encoding="utf-8")
  buf = io.StringIO()
  kc = kicad.KiCad(str(tmp_path), str(tmp_path / "produce"), log=Print(file=buf))
  assert "4 copper layers" in buf.getvalue()
  calls = []
  class Done:
    returncode = 0
    stderr = ""
    stdout = ""
  monkeypatch.setattr(kicad, "cmd_run", lambda args: calls.append(args) or Done())
  monkeypatch.setattr(kicad.DIR, "zip", lambda *a, **k: None)
  monkeypatch.setattr(kicad.DIR, "remove", lambda *a, **k: None)
  kc.gerber()
  layers = calls[0][calls[0].index("--layers") + 1]
  assert layers.startswith("F.Cu,In1.Cu,In2.Cu,B.Cu,")

def a_selector_that_hits_nothing_warns_and_contributes_nothing(board):
  kc, buf = board
  assert kc._match_refs(["R*", "C9"], {"R1", "R2"}, "DNP") == ["R1", "R2"]
  assert "no ref matches 'C9'" in buf.getvalue()

def a_failed_cli_call_raises_instead_of_exiting(board, monkeypatch):
  kc, buf = board
  class Failed:
    returncode = 1
    stderr = "boom\n"
    stdout = ""
  monkeypatch.setattr(kicad, "cmd_run", lambda args: Failed())
  with pytest.raises(RuntimeError, match="kicad-cli failed"):
    kc._execute(["kicad-cli", "pcb", "export"])
  assert "boom" in buf.getvalue()

#------------------------------------------------------------------------------------ what goes out

def a_bom_with_nothing_to_order_takes_the_last_one_along(board, tmp_path):
  """The file of an earlier revision would go out in the production ZIP."""
  kc, _ = board
  bom = tmp_path / "produce" / "board-jlcpcb-bom.csv"
  part = {"Manufacturer": "Yageo", "Code": "RC0603", "Count": 1, "Reference": "R1"}
  kc.has_sch, kc.components, kc.rows = True, [part], [part]
  kc.bom("JLCPCB")
  assert bom.exists()
  kc.bom("JLCPCB", dnp_ref=["R1"])
  assert not bom.exists()
  kc.bom("JLCPCB")
  kc.rows = [] # a revision with no `Code` left
  kc.bom("JLCPCB")
  assert not bom.exists()

def a_bom_written_by_hand_stays_where_there_is_no_schematic(board, tmp_path):
  kc, _ = board
  bom = tmp_path / "produce" / "board-bom.csv"
  bom.write_text("by hand", encoding="utf-8")
  kc.bom()
  assert bom.read_text(encoding="utf-8") == "by hand"

def a_release_zip_leaves_out_the_ones_before_it(board, tmp_path):
  kc, _ = board
  (tmp_path / "produce" / "board-bom.csv").write_text("Code", encoding="utf-8")
  for version in ("1.0", "1.1", "1.1"):
    kc.zip_prod(version)
    with zipfile.ZipFile(tmp_path / "produce" / f"board-produce-{version}.zip") as archive:
      assert archive.namelist() == ["board-bom.csv"]

#------------------------------------------------------------------------------ rotation by package

def a_package_rotation_that_matches_nothing_warns_through_the_log(board):
  """A miss warns through `self.log`, which a `@staticmethod` cannot reach."""
  kc, buf = board
  rows = [{"Ref": "U1", "Package": "SOT23"}]
  assert kc._rot_by_package(rows, {"NOSUCH": 90}) == {}
  assert "no footprint 'NOSUCH'" in buf.getvalue()
  assert kc._rot_by_package(rows, {"SOT23": 90}) == {"U1": 90.0}

def a_pan_reaches_kicad_cli_without_shell_quotes(board, monkeypatch):
  """The argv goes straight to the process: quotes a shell would eat arrive as characters."""
  kc, _ = board
  calls = []
  class Done:
    returncode = 0
    stderr = ""
    stdout = ""
  monkeypatch.setattr(kicad, "cmd_run", lambda args: calls.append(args) or Done())
  kc.view(pan=(1, 2, 3))
  assert "--pan=1,2,3" in calls[0]

#--------------------------------------------------------------------------------------- regulators

def regulator_dividers_follow_the_datasheet_ratio():
  from xaeian.eda.ee import LM317, LM337
  assert LM317(240, 720) == pytest.approx(5.0)
  assert LM337(240, 720) == pytest.approx(-5.0)
