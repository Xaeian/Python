# tests/test_plot.py

"""
The fluent chain, rendered to a file.

The module's demo builds a stacked dashboard and opens a window.
The same chain runs here against a headless backend and has to produce a real image.
"""

import sys
import pytest

np = pytest.importorskip("numpy", reason="plot needs the [plot] extra")
matplotlib = pytest.importorskip("matplotlib", reason="plot needs the [plot] extra")
matplotlib.use("Agg")

import matplotlib.dates as mdates
from xaeian.plot import Plot, quick
from xaeian.cli import plot as xn_plot_cli

@pytest.fixture
def series():
  """Twelve hours of three sensors, the shape the demo used."""
  hours = np.arange(0, 12, 0.05)
  temp = 22 + 3 * np.sin(hours * 2 * np.pi / 24)
  hum = 55 + 8 * np.cos(hours * 2 * np.pi / 24)
  volts = 3.3 + 0.02 * np.sin(hours)
  return hours, temp, hum, volts

def a_single_trace_shortcut_renders(series, tmp_path):
  hours, temp, _, _ = series
  out = tmp_path / "quick.png"
  quick(hours, temp, "Temperature [°C]").save(str(out))
  assert out.exists() and out.stat().st_size > 1000

def the_stacked_dashboard_from_the_demo_renders(series, tmp_path):
  hours, temp, hum, volts = series
  out = tmp_path / "dashboard.png"
  (Plot(theme="dark", size=(14, 9))
    .line(hours, temp, "Temperature [°C]")
    .fill(hours, temp + 1, temp - 1, alpha=0.12)
    .hline(25, label="Alarm", color="#EE6677", ls="--")
    .panel()
    .line(hours, hum, "Humidity [%]")
    .twinx()
    .line(hours, volts, "Supply [V]")
    .panel(height=0.7)
    .line(hours, volts, "3.3V [V]")
    .title("Sensors")
    .save(str(out)))
  assert out.exists() and out.stat().st_size > 5000

def every_step_of_the_chain_returns_the_plot(series):
  """A fluent API that ever returns `None` breaks the next call in the chain."""
  hours, temp, _, _ = series
  plot = Plot()
  for step in (
    lambda p: p.line(hours, temp, "T"),
    lambda p: p.hline(25, label="Alarm"),
    lambda p: p.vline(6, label="Event"),
    lambda p: p.text(6, 25, "peak"),
    lambda p: p.fill(hours, temp + 1, temp - 1),
    lambda p: p.columns({"time_h": hours, "temp_C": temp}),
    lambda p: p.panel(),
    lambda p: p.twinx(),
    lambda p: p.title("Sensors"),
  ):
    assert step(plot) is plot

def an_unknown_theme_falls_back_instead_of_raising():
  """Recorded, not endorsed: a typo in a theme name is accepted silently."""
  assert Plot(theme="does-not-exist") is not None

def an_empty_plot_still_renders_one_axes():
  assert len(Plot().title("Nothing yet").axes) == 1

#------------------------------------------------------------------------------------------- Labels

@pytest.mark.parametrize("header, shown", [
  ("voltage_V", "voltage [V]"),
  ("load_mA", "load [mA]"),
  ("delay_ms", "delay [ms]"),
  ("supply_in_V", "supply_in [V]"),
  ("Time [s]", "Time [s]"),
  ("sensor_id", "sensor_id"),
  ("temp_max", "temp_max"),
  ("ch_1", "ch_1"),
])
def a_header_suffix_counts_only_when_it_is_a_unit(header, shown):
  assert Plot().columns({"t": [0, 1], header: [0, 1]}).axes[0].get_ylabel() == shown

def a_line_label_is_shown_as_written():
  """As suffixes, `A` and `C` are units and `B` is not: one set of phases would split two ways."""
  plot = Plot()
  for phase in "ABC": plot.line([0, 1], [0, 1], f"phase_{phase}")
  assert plot.axes[0].get_legend_handles_labels()[1] == ["phase_A", "phase_B", "phase_C"]

def a_reference_line_leaves_the_series_its_label(series):
  hours, temp, _, _ = series
  plot = Plot().line(hours, temp, "Temperature [°C]").hline(25, label="Alarm")
  assert plot.axes[0].get_ylabel() == "Temperature [°C]"

def text_is_drawn_verbatim():
  """A label splits off its unit, an annotation keeps every character."""
  plot = Plot().line([0, 1], [0, 1], "v [V]").text(0.5, 0.5, "peak [V]")
  assert plot.axes[0].texts[0].get_text() == "peak [V]"

def a_legend_takes_the_placement_it_is_given(series):
  """`loc` is the only placement matplotlib sees: a second, forced one would raise `TypeError`."""
  hours, temp, _, _ = series
  plot = Plot().line(hours, temp, "a").line(hours, temp + 1, "b").legend(loc="lower left")
  assert plot.axes[0].get_legend() is not None

#------------------------------------------------------------------------------------------ Columns

def columns_share_a_panel_per_unit(series):
  hours, temp, hum, volts = series
  table = {"time_s": hours, "vin_V": volts, "vout_V": volts - 0.1, "load_mA": hum, "U1": temp}
  axes = Plot().columns(table).axes
  assert [len(ax.get_lines()) for ax in axes] == [2, 1, 1]
  assert [ax.get_ylabel() for ax in axes] == ["[V]", "load [mA]", "U1"]
  assert axes[-1].get_xlabel() == "time [s]"

def phases_named_by_letters_keep_their_letters():
  """`phase_B` names no unit, so neither do `phase_A` and `phase_C`: no amperes, no coulombs."""
  table = {"t": [0, 1], "phase_A": [0, 1], "phase_B": [1, 2], "phase_C": [2, 3]}
  axes = Plot().columns(table).axes
  assert [ax.get_ylabel() for ax in axes] == ["phase_A", "phase_B", "phase_C"]

#---------------------------------------------------------------------------------------- Time axis

@pytest.fixture
def two_seconds():
  """Two seconds at 1kHz, where ticks rounded to whole seconds would repeat."""
  t = np.arange("2025-03-01T12:00:00", "2025-03-01T12:00:02", dtype="datetime64[ms]")
  return Plot().line(t, np.sin(np.arange(len(t)) / 50), "v_V"), t

def sub_second_ticks_do_not_repeat(two_seconds):
  plot, _ = two_seconds
  plot.fig.canvas.draw()
  labels = [tick.get_text() for tick in plot.axes[0].get_xticklabels()]
  assert len(labels) > 2
  assert len(set(labels)) == len(labels)

def the_cursor_reads_a_date_axis_to_the_millisecond(two_seconds):
  """The toolbar gives the full timestamp, not the tick's rounding to minutes or whole seconds."""
  plot, t = two_seconds
  readout = plot.axes[0].format_coord(mdates.date2num(t[1250]), 0)
  assert "2025-03-01 12:00:01.250" in readout

@pytest.mark.filterwarnings("ignore:.*non-interactive")
def the_window_is_named_after_the_title(series):
  hours, temp, _, _ = series
  plot = Plot().line(hours, temp, "T").title("Sensors").show()
  assert plot.fig.canvas.manager.get_window_title() == "Sensors"

#--------------------------------------------------------------------------------------- Dense line

@pytest.fixture
def noise():
  """Noise of 400 thousand samples: every one of them drawn, a zoom on it overflows Agg."""
  t = np.arange(400_000) * 0.1
  return t, np.random.default_rng(1).normal(0, 1, len(t))

def a_dense_line_zoomed_in_on_its_values_still_draws(noise):
  t, v = noise
  plot = Plot().columns({"time_ms": t, "v_V": v})
  plot.axes[0].set_ylim(-0.5, 0.5)
  plot.fig.canvas.draw()
  assert len(plot.axes[0].get_lines()[0].get_ydata()) < 20_000

def a_zoom_draws_from_every_sample_after_the_whole_view(noise):
  t, v = noise
  plot = Plot().columns({"time_ms": t, "v_V": v})
  ax = plot.axes[0]
  plot.fig.canvas.draw()
  ax.set_xlim(20_000, 20_050)
  plot.fig.canvas.draw()
  assert np.isin(t[(t >= 20_000) & (t <= 20_050)], ax.get_lines()[0].get_xdata()).all()

def a_spike_of_one_sample_and_a_gap_stay_drawn(noise):
  t, _ = noise
  v = np.zeros(len(t))
  v[1234] = 5
  v[300_000:300_100] = np.nan
  plot = Plot().columns({"time_ms": t, "v_V": v})
  plot.fig.canvas.draw()
  drawn = plot.axes[0].get_lines()[0].get_ydata()
  assert len(drawn) < 20_000 and 5 in drawn and np.isnan(drawn).any()

def a_log_x_after_a_linear_one_draws_every_sample(noise):
  t, v = noise
  plot = Plot().columns({"time_ms": t, "v_V": v})
  plot.fig.canvas.draw()
  plot.axes[0].set_xscale("log")
  plot.fig.canvas.draw()
  assert len(plot.axes[0].get_lines()[0].get_xdata()) == len(t)

def a_dense_line_in_time_keeps_its_date_axis():
  t = np.arange("2025-03-01T12:00:00", "2025-03-01T12:01:00", dtype="datetime64[ms]")
  plot = Plot().line(t, np.sin(np.arange(len(t)) / 500), "v_V")
  plot.fig.canvas.draw()
  ax = plot.axes[0]
  assert len(ax.get_lines()[0].get_ydata()) < len(t)
  assert "12:00:30" in [tick.get_text() for tick in ax.get_xticklabels()]

#------------------------------------------------------------------------------------------ xn plot

@pytest.fixture
def xn_plot(monkeypatch):
  """`xn plot` run in-process, answering its exit code."""
  def run(*argv:str) -> int:
    monkeypatch.setattr(sys, "argv", ["xn plot", *argv])
    try: xn_plot_cli.main()
    except SystemExit as e: return int(e.code or 0)
    return 0
  return run

@pytest.fixture
def log_csv(tmp_path):
  """A `Recorder` log as `CSV.add_row` writes it, with the junk a real log collects."""
  rows = ["time,vin_V,vout_V,load_mA,state"]
  for i in range(200):
    vout = "OL" if i == 100 else f"{3.3 + 0.01 * np.sin(i / 10):.4f}"
    rows.append(f"2025-03-01 12:00:{i // 10:02}.{i % 10}00000,5.0,{vout},{120 + i % 7},RUN")
  path = tmp_path / "log.csv"
  path.write_text("\n".join(rows) + "\n", encoding="utf-8")
  return path

def xn_plot_saves_a_log_as_a_waveform(xn_plot, log_csv, tmp_path):
  out = tmp_path / "log.png"
  assert xn_plot(str(log_csv), "-o", str(out)) == 0
  assert out.stat().st_size > 5000

@pytest.mark.filterwarnings("ignore:.*non-interactive")
def xn_plot_opens_a_window_without_output(xn_plot, log_csv):
  assert xn_plot(str(log_csv)) == 0

def xn_plot_reads_semicolons_and_decimal_commas(xn_plot, tmp_path):
  """What Excel writes in a comma-decimal locale; a misread column has nothing left to draw."""
  src = tmp_path / "excel.csv"
  src.write_text("czas_s;napiecie_V\n0,0;1,5\n0,1;1,6\n0,2;1,7\n", encoding="utf-8")
  assert xn_plot(str(src), "-o", str(tmp_path / "excel.png")) == 0

def xn_plot_refuses_what_it_cannot_draw(xn_plot, log_csv, tmp_path):
  assert xn_plot(str(tmp_path / "missing.csv")) == 1  # no such file
  assert xn_plot(str(log_csv), "-x", "nope") == 1     # no such column
  assert xn_plot(str(log_csv), "-x", "state") == 1    # text on the x axis
  assert xn_plot(str(log_csv), "-c", "state") == 1    # nothing numeric left to draw

#------------------------------------------------------------------------------------ xn plot input

class Drawn:
  """What `xn plot` put on the axes."""
  @staticmethod
  def labels(plot:Plot) -> list[str]:
    return [line.get_label() for ax in plot.axes for line in ax.get_lines()]

  @staticmethod
  def x(plot:Plot):
    return plot.axes[0].get_lines()[0].get_xdata()

@pytest.fixture
def drawn(xn_plot, tmp_path, monkeypatch):
  """`xn plot` on a file holding `text`, answering the plot it shows, `None` after a refusal."""
  shown: list[Plot] = []
  monkeypatch.setattr(Plot, "show", lambda self: shown.append(self) or self)
  def run(text:str, *argv:str, encoding:str="utf-8") -> Plot|None:
    src = tmp_path / "in.csv"
    src.write_bytes(text.encode(encoding))
    shown.clear()
    return shown[0] if xn_plot(str(src), *argv) == 0 else None
  return run

@pytest.mark.parametrize("encoding", ["cp1250", "utf-16"])
def a_file_from_excel_reads_in_its_own_encoding(drawn, encoding):
  plot = drawn("czas_s;napięcie_V\n0;3,0\n1;3,1\n", encoding=encoding)
  assert Drawn.labels(plot) == ["napięcie [V]"]

@pytest.mark.parametrize("top", [
  "\n",
  "Device: X1\nSerial: 1234\n\n",
  "# rate 10Hz\n# cell 3\n",
  "Record Length,7000\nSample Interval,1e-06\n",
])
def lines_above_the_header_are_passed_over(drawn, top):
  plot = drawn(top + "time_s,vin_V\n0,3.0\n1,3.1\n2,3.2\n")
  assert plot.axes[0].get_xlabel() == "time [s]"
  assert Drawn.labels(plot) == ["vin [V]"]

def a_header_opened_by_a_hash_names_the_columns(drawn):
  """As numpy and gnuplot write one, under notes opened the same way."""
  plot = drawn("# rate 10Hz\n# time_s vin_V\n0 3.0\n1 3.1\n2 3.2\n")
  assert plot.axes[0].get_xlabel() == "time [s]"
  assert Drawn.labels(plot) == ["vin [V]"]

def text_atop_a_column_of_numbers_leaves_the_header_in_place(drawn):
  """`THT-Tact` is no number while most packages are: the header is still the first row."""
  plot = drawn("ref,package,pos_mm\nBTN1,THT-Tact,60.6\nC1,0603,11.1\nC2,0402,12.6\n")
  assert Drawn.labels(plot) == ["package", "pos [mm]"]
  assert len(Drawn.x(plot)) == 3

def an_empty_cell_under_the_header_leaves_it_in_place(drawn):
  plot = drawn("event,vin_V\nstart,\nrun,3.0\nrun,3.1\n")
  assert Drawn.labels(plot) == ["vin [V]"]
  assert len(Drawn.x(plot)) == 3

def a_meter_overload_leaves_a_gap(drawn):
  plot = drawn("time_s,vin_V\n0,OL\n1,OL\n2,3.1\n3,3.2\n")
  assert len(Drawn.x(plot)) == 4
  assert np.isnan(plot.axes[0].get_lines()[0].get_ydata()[:2]).all()

def a_file_without_a_header_keeps_its_first_row(drawn):
  plot = drawn("0,3.0\n1,3.1\n2,3.2\n")
  assert list(plot.axes[0].get_lines()[0].get_ydata()) == [3.0, 3.1, 3.2]
  assert Drawn.labels(plot) == ["column 2"]

def a_row_of_units_under_the_header_lends_them(drawn):
  plot = drawn("time,vin,load\ns,V,mA\n0,3.0,20\n1,3.1,19\n")
  assert [ax.get_ylabel() for ax in plot.axes] == ["vin [V]", "load [mA]"]
  assert plot.axes[-1].get_xlabel() == "time [s]"

def blanks_part_the_columns_of_a_text_dump(drawn):
  plot = drawn("time_s   vin_V\n     0   3.000\n     1   3.100\n")
  assert Drawn.labels(plot) == ["vin [V]"]

def a_column_name_standing_twice_is_refused(drawn):
  """Read by name, the second `time_s` would hide the first and draw `a` against `b`'s time."""
  assert drawn("time_s,a_V,time_s,b_V\n0,1,100,2\n1,2,101,3\n") is None

def an_underscore_makes_no_number(drawn):
  """`2026_12_10` would be the number 20261210: Python reads digits set apart by `_`."""
  plot = drawn("time_s,tag,vin_V\n0,2026_12_10,3.0\n1,2026_12_11,3.1\n")
  assert Drawn.labels(plot) == ["vin [V]"]

def a_two_digit_year_belongs_to_this_century(drawn):
  plot = drawn("datetime,vin_V\n22-02-09 14:12:24,3.0\n22-02-09 14:12:25,3.1\n")
  assert str(Drawn.x(plot)[0]).startswith("2022-02-09T14:12:24")

@pytest.mark.filterwarnings("error")
def a_zone_is_left_out_so_the_time_shows_as_written(drawn):
  plot = drawn("time,vin_V\n2026-12-11T14:03:00+01:00,3.0\n2026-12-11T14:03:01+01:00,3.1\n")
  assert str(Drawn.x(plot)[0]).startswith("2026-12-11T14:03:00")

@pytest.mark.parametrize("first, second, step_s", [
  ("11.12.2026 14:03", "11.12.2026 14:04", 60),
  ("2026-12-11 14:03:22,250", "2026-12-11 14:03:22,500", 0.25),
  ("23:59:59", "00:00:01", 2),
])
def times_as_people_write_them_follow_on(drawn, first, second, step_s):
  x = Drawn.x(drawn(f"time;vin_V\n{first};3,0\n{second};3,1\n"))
  assert (x[1] - x[0]) / np.timedelta64(1, "s") == step_s

@pytest.mark.parametrize("head, cells", [("Lp", ["1", "2", "3"]), ("name", ["a", "b", "a"])])
def a_counter_or_text_first_gives_the_x_axis_to_the_time(drawn, head, cells):
  rows = "".join(f"{cell};{i},5;3,{i}\n" for i, cell in enumerate(cells))
  plot = drawn(f"{head};time_s;vin_V\n{rows}")
  assert plot.axes[-1].get_xlabel() == "time [s]"
  assert Drawn.labels(plot) == ["vin [V]"]

def an_unnamed_index_gives_the_x_axis_to_the_time(drawn):
  """pandas writes its index first, without a name."""
  plot = drawn(",time,vin_V\n0,2026-12-11 14:03:00,3.0\n1,2026-12-11 14:03:01,3.1\n")
  assert Drawn.x(plot).dtype.kind == "M"

def a_lone_column_draws_against_the_row_number(drawn):
  plot = drawn("vin_V\n3.0\n3.1\n3.2\n")
  assert plot.axes[0].get_xlabel() == "row number"

def axes_of_a_vibration_draw_against_the_row_number(drawn):
  """`ax` turns back every few rows: as the x axis it would tangle `ay` into a ball."""
  rows = "".join(f"{100 * np.sin(i):.0f},{90 * np.cos(i):.0f},{i % 7}\n" for i in range(200))
  plot = drawn("ax,ay,az\n" + rows)
  assert plot.axes[-1].get_xlabel() == "row number"
  assert Drawn.labels(plot) == ["ax", "ay", "az"]

def channels_taken_by_turns_draw_a_line_each(drawn):
  """A sweep that measures channel after channel at each frequency would draw one saw."""
  rows = "".join(f"{10 ** f},{ch},{f * ch}\n" for f in range(6, 0, -1) for ch in (1, 2, 3))
  plot = drawn("frequency_Hz,channel,z_Ohm\n" + rows)
  assert Drawn.labels(plot) == ["channel 1", "channel 2", "channel 3"]
  assert all(np.all(np.diff(line.get_xdata()) < 0) for line in plot.axes[0].get_lines())
  assert plot.axes[0].get_ylabel() == "z [Ohm]"

def runs_named_first_draw_against_the_column_after_them(drawn):
  """A file of runs in its order: `Series`, then x, then what was measured."""
  rows = "0.5C,0.0,4.15\n0.5C,1.5,3.72\n2C,0.0,4.02\n2C,1.5,3.51\n"
  plot = drawn("Series,Charge[Ah],Voltage[V]\n" + rows)
  assert plot.axes[-1].get_xlabel() == "Charge [Ah]"
  assert Drawn.labels(plot) == ["0.5C", "2C"]
