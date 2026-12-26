# xaeian/plot.py

"""
Minimal fluent matplotlib wrapper for CLI time-series plotting.

Traces are stored as dicts, the figure is built on `show()`/`save()`.
Stacked panels share the x-axis and datetime axes format themselves.
A line of more samples than pixels draws, on every view, the band each pixel column covers.
Labels carry their unit: `"Voltage [V]"` or `("Voltage", "V")`.
`columns()` turns a table into a waveform, one panel per unit: headers may be `vout_V`.
`.fig`/`.axes` escape to raw matplotlib.

Requires: `pip install xaeian[plot]`

Example:
  >>> (Plot(theme="dark")
  ...   .line(t, temp, "Temperature [°C]")
  ...   .panel(height=0.5)
  ...   .line(t, volt, "Voltage [V]")
  ...   .title("Sensor Dashboard")
  ...   .save("dashboard.png"))
"""

from __future__ import annotations

__extras__ = ("plot", ["matplotlib", "numpy"])

import os, re
from datetime import datetime, date
from typing import Any
from .extras import MissingExtra, absent

try:
  import matplotlib
  import matplotlib.pyplot as plt
  import matplotlib.dates as mdates
  import matplotlib.lines
  import matplotlib.ticker
  import numpy as np
except ModuleNotFoundError as e:
  if not absent(e, "matplotlib", "numpy", "PIL"): raise # matplotlib hard-requires Pillow
  raise MissingExtra("Install with: pip install xaeian[plot]") from e

#------------------------------------------------------------------------------------------ Helpers

# Paul Tol colorblind-safe: bright (1-7), vibrant (8-10), muted (11-20)
PALETTE = [
  "#4477AA", "#EE6677", "#228833", "#CCBB44", "#66CCEE",
  "#AA3377", "#BBBBBB", "#332288", "#882255", "#117733",
  "#44AA99", "#EE8866", "#CC6677", "#DDCC77", "#999933",
  "#6699CC", "#661100", "#004488", "#AA4499", "#EEDD88",
]

# Trace kinds that draw data: each takes a palette color and can name the y axis
_SERIES = ("line", "scatter", "step", "fill", "bar")

# A `name_unit` suffix counts only as a known unit, so `sensor_id` or `temp_max` stay names
_UNIT = re.compile(r"[pnuµmkMG]?(V|A|W|Wh|Hz|s|Ohm|Ω|F|H|m|g|Pa|J)|°C|C|K|dB|dBm|%|rpm|ppm")

def _parse_label(label:str|tuple|None) -> tuple[str, str]:
  """Parse `"Name [unit]"` or `("Name", "unit")` → `(name, unit)`."""
  if label is None: return ("", "")
  if isinstance(label, (list, tuple)):
    if not label: return ("", "")
    return (str(label[0]), str(label[1]) if len(label) > 1 else "")
  s = str(label)
  i = s.rfind("[")
  if i > 0 and s.endswith("]"): return (s[:i].strip(), s[i+1:-1].strip())
  return (s, "")

def _parse_column(header:str|None) -> tuple[str, str]:
  """A table header: `"Name [unit]"` or `"name_unit"` → `(name, unit)`."""
  name, unit = _parse_label(header)
  if unit: return (name, unit)
  base, _, suffix = name.rpartition("_")
  return (base, suffix) if base and _UNIT.fullmatch(suffix) else (name, "")

def _fmt_label(name:str, unit:str) -> str:
  """`"Temperature"` + `"°C"` → `"Temperature [°C]"`."""
  return f"{name} [{unit}]" if unit else name

def _is_datetime(x) -> bool:
  """`True` for datetime-like scalars, sequences and ndarrays."""
  if x is None: return False
  if isinstance(x, (datetime, date, np.datetime64)): return True
  if isinstance(x, np.ndarray): return np.issubdtype(x.dtype, np.datetime64)
  if not hasattr(x, "__len__") or not len(x): return False
  v = x[0] if hasattr(x, "__getitem__") else next(iter(x), None)
  return isinstance(v, (datetime, date, np.datetime64))

#----------------------------------------------------------------------------------- Date formatter

class _SmartDateFormatter(matplotlib.ticker.Formatter):
  """
  Tick format chosen from the visible time span.

  < 10s → `16:30:15.250`
  < 10min → `16:30:15`
  < 24h → `16:30`
  1-60d → `16:30`, with `25-03-01` on a second line under the first tick of each day
  60d-2y → `25-03-01`
  > 2y → `2025-03`
  """
  def __call__(self, x:float, pos:int|None=None) -> str:
    dt = mdates.num2date(x)
    span = abs(self.axis.get_view_interval()[1]
      - self.axis.get_view_interval()[0]) # span in days
    if span >= 365 * 2: return dt.strftime("%Y-%m")
    if span >= 60: return dt.strftime("%y-%m-%d")
    if span < 10 / 86400: return dt.strftime("%H:%M:%S.%f")[:-3]
    if span < 10 / 60 / 24: return dt.strftime("%H:%M:%S")
    if span < 1.0: return dt.strftime("%H:%M")
    locs = self.axis.get_majorticklocs()
    is_first = (pos == 0) or (len(locs) < 2)
    prev_date = None
    if not is_first and pos and pos <= len(locs):
      prev_date = mdates.num2date(locs[pos - 1]).date()
    if is_first or prev_date != dt.date(): return dt.strftime("%H:%M\n%y-%m-%d")
    return dt.strftime("%H:%M")

  def format_data_short(self, value:float) -> str:
    """Cursor readout in the window toolbar: the full timestamp, not the tick's rounding."""
    return mdates.num2date(value).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

def _setup_date_axis(ax):
  loc = mdates.AutoDateLocator()
  ax.xaxis.set_major_locator(loc)
  ax.xaxis.set_major_formatter(_SmartDateFormatter())

#--------------------------------------------------------------------------------------- Dense line

# Past this many samples a line draws what its view needs: Agg takes seconds over every sample
# and runs out of cells zoomed in on noise
_DENSE = 10_000

class _DenseLine(matplotlib.lines.Line2D):
  """
  A line of more samples than pixels, drawn from the samples its view needs.

  Each pixel column keeps its first and last sample, and where its lowest and its highest
  value begin and end, in their order: a dense stretch is the band it covers,
  a spike of one sample stands out, and a level held keeps both its corners.
  A view of six samples a column or fewer, an X that turns back or a log X draw whole.
  """
  def __init__(self, ax:plt.Axes, x, y, **kw):
    ax.xaxis.update_units(x)
    ax.yaxis.update_units(y)
    # Every sample, apart from `_x` and `_y`, where `Line2D` keeps the ones it draws
    self._sample_x = np.asarray(ax.xaxis.convert_units(x), float)
    self._sample_y = np.asarray(ax.yaxis.convert_units(y), float)
    self._gaps = np.cumsum(np.isnan(self._sample_y)) # empty cells up to each sample
    self._rising = bool(np.all(self._sample_x[1:] >= self._sample_x[:-1]))
    self._shown: tuple|None = None # view and width the drawn samples were taken for, or all
    super().__init__(self._sample_x, self._sample_y, **kw)

  def draw(self, renderer):
    """Draw, after taking the samples anew when the view, its width or its scale changed."""
    ax = self.axes
    shown = None
    if self._rising and ax.get_xscale() == "linear":
      shown = (*sorted(ax.get_xlim()), max(1, round(ax.bbox.width)))
    if shown != self._shown:
      self._shown = shown
      self.set_data(*(self._view(*shown) if shown else (self._sample_x, self._sample_y)))
    super().draw(renderer)

  def _view(self, lo:float, hi:float, width:int) -> tuple[np.ndarray, np.ndarray]:
    """Samples from `lo` to `hi` that `width` pixel columns show, a NaN where the line breaks."""
    xs = self._sample_x
    i0 = max(int(np.searchsorted(xs, lo)) - 1, 0) # the line comes in from the one before
    i1 = min(int(np.searchsorted(xs, hi, "right")) + 1, len(xs)) # and goes on to the next
    x, y = xs[i0:i1], self._sample_y[i0:i1]
    if len(y) <= 6 * width: return x, y
    column = np.clip(np.floor((x - lo) * (width / (hi - lo))), -1, width)
    starts = np.flatnonzero(np.diff(column, prepend=-2)) # first sample of each column
    count = np.diff(starts, append=len(y))
    at = np.arange(len(y))
    none = len(y) # index of no sample
    # First and last sample of each column where `mask` holds
    def ends(mask:np.ndarray) -> tuple[np.ndarray, np.ndarray]:
      return (np.minimum.reduceat(np.where(mask, at, none), starts),
        np.maximum.reduceat(np.where(mask, at, -1), starts))
    low = np.repeat(np.fmin.reduceat(y, starts), count)
    high = np.repeat(np.fmax.reduceat(y, starts), count)
    keep = np.concatenate([*ends(~np.isnan(y)), *ends(y == low), *ends(y == high)])
    keep = np.unique(keep[(keep >= 0) & (keep < none)])
    gaps = np.flatnonzero(np.diff(self._gaps[i0 + keep])) + 1 # empty cells between two kept
    return np.insert(x[keep], gaps, np.nan), np.insert(y[keep], gaps, np.nan)

#------------------------------------------------------------------------------------------- Themes

_COMMON = {
  "axes.grid": True,
  "axes.spines.top": False,
  "axes.spines.right": False,
  "legend.loc": "upper right", # "best" searches all the data again on every pan and zoom
  "legend.frameon": True,
  "legend.fancybox": True,
  "legend.framealpha": 0.88, # data peeks through
  "legend.fontsize": 9,
  "axes.labelsize": 10,
  "axes.labelpad": 6, # ylabel ↔ axis gap (pt)
  "axes.titlesize": 11,
  "xtick.labelsize": 9,
  "ytick.labelsize": 9,
  "xtick.major.pad": 4, # tick label ↔ axis gap (pt)
  "ytick.major.pad": 4,
  "lines.linewidth": 1.5,
  "savefig.bbox": "tight",
  "savefig.pad_inches": 0.05,
  "pdf.fonttype": 42, # TrueType in PDFs (journals require it)
  "axes.prop_cycle": plt.cycler("color", PALETTE),
}

THEMES = {
  "clean": {**_COMMON,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "axes.edgecolor": "#cccccc",
    "grid.color": "#e0e0e0", "grid.alpha": 0.7, "grid.linewidth": 0.6,
    "legend.edgecolor": "#cccccc",
    "xtick.color": "#555555", "ytick.color": "#555555",
    "axes.labelcolor": "#333333", "text.color": "#333333",
  },
  "dark": {**_COMMON,
    "figure.facecolor": "#1e1e1e",
    "axes.facecolor": "#252525",
    "axes.edgecolor": "#444444",
    "grid.color": "#333333", "grid.alpha": 0.8, "grid.linewidth": 0.5,
    "legend.edgecolor": "#555555",
    "xtick.color": "#aaaaaa", "ytick.color": "#aaaaaa",
    "axes.labelcolor": "#cccccc", "text.color": "#cccccc",
    "savefig.facecolor": "#1e1e1e",
  },
}

# Look of `hline` and `vline`, every key overridable per call
_REF_LINE = {"ls": "--", "alpha": 0.7, "lw": 1.0}

#--------------------------------------------------------------------------------------------- Plot

class Plot:
  """
  Fluent matplotlib wrapper with deferred rendering.

  Args:
    theme: `"clean"` or `"dark"`.
    size: `(width, height)` in inches.
    dpi: display only, save DPI comes from `save(dpi=)`.
  """
  def __init__(self, theme:str="clean", size:tuple=(14, 7), dpi:int=100) -> None:
    self._theme = theme
    self._size = size
    self._dpi = dpi
    self._title: str|None = None
    self._xlabel: str|None = None
    self._panels: list[dict] = []
    self._cur: dict = self._empty_panel()
    self._fig: plt.Figure|None = None
    self._axes: list[plt.Axes] = []
    self._rendered = False

  #------------------------------------------------------------------------------- Panel management

  @staticmethod
  def _empty_panel() -> dict[str, Any]:
    return {
      "traces": [], "ylabel": None, "height": 1.0,
      "xlim": None, "ylim": None,
      "logx": False, "logy": False,
      "grid": None, "legend": None,
      "twin": None, # when set: dict of traces/ylabel/ylim/logy
    }

  @property
  def _target(self) -> dict[str, Any]:
    """Twin if active, else the main panel."""
    return self._cur["twin"] if self._cur["twin"] is not None else self._cur

  def panel(self, height:float=1.0) -> Plot:
    """Finalize current panel, start new subplot below. `height` is a ratio between panels."""
    self._panels.append(self._cur)
    self._cur = self._empty_panel()
    self._cur["height"] = height
    return self

  def twinx(self) -> Plot:
    """Start twin Y axis on current panel. Subsequent traces go to twin."""
    if self._cur["twin"] is None:
      self._cur["twin"] = {
        "traces": [], "ylabel": None, "ylim": None, "logy": False,
      }
    return self

  #---------------------------------------------------------------------------------- Trace methods

  def _add(self, kind:str, x, y, label, kw:dict, panel:dict|None=None, **extra) -> Plot:
    """
    Store one trace spec, on the twin while one is active.

    Reference lines and text pass `panel=self._cur`: they stay on the main axis under a twin.
    """
    if panel is None: panel = self._target
    name, unit = _parse_label(label)
    trace = {"kind": kind, "x": x, "y": y, "name": name, "unit": unit, "kw": kw, **extra}
    panel["traces"].append(trace)
    return self

  def line(self, x, y, label:str|tuple|None=None, **kw) -> Plot:
    """Line trace. `**kw` → `ax.plot()`."""
    return self._add("line", x, y, label, kw)

  def scatter(self, x, y, label:str|tuple|None=None, **kw) -> Plot:
    """Scatter trace. `**kw` → `ax.scatter()`."""
    return self._add("scatter", x, y, label, kw)

  def step(self, x, y, label:str|tuple|None=None, where:str="post", **kw) -> Plot:
    """Step trace: digital signals, FSM states."""
    kw["where"] = where
    return self._add("step", x, y, label, kw)

  def bar(self, x, y, label:str|tuple|None=None, **kw) -> Plot:
    """Bar trace. `**kw` → `ax.bar()`."""
    return self._add("bar", x, y, label, kw)

  def fill(self, x, y1, y2=0, label:str|tuple|None=None, alpha:float=0.3, **kw) -> Plot:
    """Filled region between y1 and y2: confidence bands, envelopes."""
    kw["alpha"] = alpha
    return self._add("fill", x, y1, label, kw, y2=y2)

  def family(self, data:dict, x:str, y:str, fmt:str="{key}", **kw) -> Plot:
    """
    Plot family of curves from sweep/parametric results.

    Args:
      data: label → dict of column arrays, as returned by `Simulation.sweep()`.
      x, y: column keys inside each result dict.
      fmt: label template, `{key}` is the outer dict key.

    Example:
      >>> results = sim.sweep(RLOAD=["1k", "2.2k", "4.7k"])
      >>> Plot().family(results, "TIME", "V(OUT)", "R={key}").show()
    """
    for key, d in data.items():
      self.line(d[x], d[y], fmt.format(key=key), **kw)
    return self

  def columns(self, data:dict, x:str|None=None, **kw) -> Plot:
    """
    Waveform from a table: column `x`, the first by default, against every other.

    `data` maps column → values, the shape `Simulation.run()` returns.
    A header names its unit as `"Name [unit]"` or as a `"name_unit"` suffix that is a known unit.
    Columns sharing a unit share a panel, so `vin_V` and `vout_V` overlay
    while `load_mA` stacks below; a column without a unit gets a panel of its own.
    A letter that names no unit, as in `phase_B`, makes `phase_A` and `phase_C` names too.
    `**kw` → every `line()`.

    Example:
      >>> Plot().columns({"time_s": t, "vin_V": vin, "vout_V": vout, "load_mA": i}).show()
    """
    if x is None: x = next(iter(data), None)
    labels = {name: _parse_column(name) for name in data if name != x}
    lettered = {name[:-2] for name, (_, unit) in labels.items() if name[-2:-1] == "_" and not unit}
    for name in labels:
      if name[-2:-1] == "_" and name[:-2] in lettered: labels[name] = (name, "")
    groups: dict[str, list[str]] = {} # unit → columns, a unit-less column keyed by its name
    for name, (_, unit) in labels.items(): groups.setdefault(unit or name, []).append(name)
    for i, names in enumerate(groups.values()):
      if i: self.panel()
      for name in names: self.line(data[x], data[name], labels[name], **kw)
    if self._xlabel is None: self.xlabel(_fmt_label(*_parse_column(x)))
    return self

  def hline(self, y:float, label:str|None=None, **kw) -> Plot:
    """Horizontal reference line: threshold, alarm level."""
    return self._add("hline", None, y, label, {**_REF_LINE, **kw}, panel=self._cur)

  def vline(self, x, label:str|None=None, **kw) -> Plot:
    """Vertical reference line: event marker, timestamp."""
    return self._add("vline", x, None, label, {**_REF_LINE, **kw}, panel=self._cur)

  def text(self, x, y, s:str, **kw) -> Plot:
    """Text annotation at `(x, y)`."""
    return self._add("text", x, y, (s, ""), {"fontsize": 9, **kw}, panel=self._cur)

  #---------------------------------------------------------------------------------- Configuration

  def title(self, text:str) -> Plot:
    """Figure suptitle (above all panels)."""
    self._title = text
    return self

  def xlabel(self, text:str) -> Plot:
    """X-axis label (applied to bottom panel only)."""
    self._xlabel = text
    return self

  def ylabel(self, text:str) -> Plot:
    """Y-axis label for current panel (or twin if active)."""
    self._target["ylabel"] = text
    return self

  def xlim(self, lo=None, hi=None) -> Plot:
    """X-axis range. Pass `None` for auto on either end."""
    self._cur["xlim"] = (lo, hi)
    return self

  def ylim(self, lo=None, hi=None) -> Plot:
    """Y-axis range for current panel (or twin)."""
    self._target["ylim"] = (lo, hi)
    return self

  def logx(self) -> Plot:
    """Log scale on x-axis."""
    self._cur["logx"] = True
    return self

  def logy(self) -> Plot:
    """Log scale on y-axis (or twin)."""
    self._target["logy"] = True
    return self

  def grid(self, show:bool=True) -> Plot:
    """Override grid visibility for current panel."""
    self._cur["grid"] = show
    return self

  def legend(self, show:bool=True, **kw) -> Plot:
    """Override legend. `**kw` → `ax.legend()`."""
    self._cur["legend"] = (show, kw)
    return self

  def size(self, w:float, h:float) -> Plot:
    """Override figure size in inches."""
    self._size = (w, h)
    return self

  #-------------------------------------------------------------------------------------- Rendering

  def _finalize_panels(self) -> list[dict[str, Any]]:
    """Panels holding traces, the unfinished current one included."""
    panels = self._panels + [self._cur]
    return [p for p in panels if p["traces"] or (p["twin"] and p["twin"]["traces"])]

  def _render(self):
    """Build the figure from stored specs, once, on `show()`/`save()`/`.fig`/`.axes`."""
    if self._rendered: return
    panels = self._finalize_panels() or [self._cur] # nothing traced: one empty axes
    n = len(panels)
    ratios = [p["height"] for p in panels]
    style = THEMES.get(self._theme, THEMES["clean"])
    with plt.rc_context(style):
      fig, axarr = plt.subplots(
        n, 1, figsize=self._size, dpi=self._dpi,
        sharex=(n > 1), squeeze=False,
        gridspec_kw={"height_ratios": ratios, "hspace": 0.06 if n > 1 else 0.2},
        layout="constrained",
      )
      # `w_pad` and `h_pad` in inches, so /72 reads as points
      fig.get_layout_engine().set(
        w_pad=7/72, h_pad=7/72, wspace=0.02, hspace=0.06,
      )
      axes = [axarr[i, 0] for i in range(n)]
      color_idx = 0
      for pi, (panel, ax) in enumerate(zip(panels, axes)):
        is_last = (pi == n - 1)
        color_idx = self._draw_traces(ax, panel, color_idx)
        if panel["twin"] and panel["twin"]["traces"]:
          tax = ax.twinx()
          tax.spines["right"].set_visible(True) # theme hides it
          color_idx = self._draw_traces(tax, panel["twin"], color_idx)
          self._apply_axis(tax, panel["twin"], is_twin=True)
          # The twin draws on top, so the merged legend has to live on it
          self._apply_legend(ax, panel, merge_from=tax)
        else:
          self._apply_legend(ax, panel)
        self._apply_axis(ax, panel)
        if panel["grid"] is not None: ax.grid(panel["grid"])
        all_traces = panel["traces"]
        if panel["twin"]:
          all_traces = all_traces + panel["twin"]["traces"]
        for tr in all_traces:
          if tr["x"] is not None and _is_datetime(tr["x"]):
            _setup_date_axis(ax)
            break
        # Shared x: the upper panels would repeat the bottom panel's labels
        if not is_last and n > 1:
          ax.tick_params(labelbottom=False)
          ax.set_xlabel("")
      if self._xlabel: axes[-1].set_xlabel(self._xlabel)
      if self._title: fig.suptitle(self._title, fontsize=12, fontweight="bold")
      if n > 1: fig.align_ylabels(axes)
    self._fig, self._axes, self._rendered = fig, axes, True

  def _apply_legend(self, ax, panel:dict, merge_from=None):
    """Place legend on axis. With `merge_from`: one legend for both, on the twin."""
    show, lkw = panel["legend"] or (True, {})
    handles, labels = ax.get_legend_handles_labels()
    if merge_from:
      twin_handles, twin_labels = merge_from.get_legend_handles_labels()
      if show and (handles or twin_handles):
        merge_from.legend(handles + twin_handles, labels + twin_labels, **lkw)
    elif show and handles: ax.legend(**lkw)

  def _draw_traces(self, ax:plt.Axes, panel:dict, color_idx:int) -> int:
    """Draw traces, return the palette index to continue from."""
    for tr in panel["traces"]:
      kind = tr["kind"]
      kw = tr["kw"].copy()
      label = _fmt_label(tr["name"], tr["unit"]) if tr["name"] else None
      if label: kw["label"] = label
      if kind in _SERIES:
        if "color" not in kw and "c" not in kw:
          kw["color"] = PALETTE[color_idx % len(PALETTE)]
          tr["kw"]["color"] = kw["color"] # persist for `_apply_axis`
        color_idx += 1
      if kind == "line" and len(tr["y"]) > _DENSE:
        ax.add_line(_DenseLine(ax, tr["x"], tr["y"], **kw))
        ax.autoscale_view()
      elif kind == "line": ax.plot(tr["x"], tr["y"], **kw)
      elif kind == "scatter":
        c = kw.pop("color", None)
        if c: kw["c"] = c # scatter uses `c` not `color`
        ax.scatter(tr["x"], tr["y"], **kw)
      elif kind == "step":
        ax.step(tr["x"], tr["y"], where=kw.pop("where", "post"), **kw)
      elif kind == "bar": ax.bar(tr["x"], tr["y"], **kw)
      elif kind == "fill": ax.fill_between(tr["x"], tr["y"], tr.get("y2", 0), **kw)
      elif kind == "hline": ax.axhline(tr["y"], **kw)
      elif kind == "vline": ax.axvline(tr["x"], **kw)
      elif kind == "text":
        kw.pop("label", None)
        ax.annotate(tr["name"], (tr["x"], tr["y"]), **kw)
    return color_idx

  def _apply_axis(self, ax:plt.Axes, panel:dict, is_twin:bool=False):
    """
    Set ylabel, limits and log scale. `is_twin` skips x config: the twin shares that axis.

    Without an explicit ylabel, one named series lends its label and color,
    several sharing a unit get `[unit]`.
    """
    ylabel = panel.get("ylabel")
    series = [t for t in panel["traces"] if t["name"] and t["kind"] in _SERIES]
    units = {t["unit"] for t in series}
    if ylabel is None and len(series) == 1:
      t = series[0]
      ylabel = _fmt_label(t["name"], t["unit"])
      color = t["kw"].get("color") or t["kw"].get("c")
      if color:
        ax.set_ylabel(ylabel, color=color)
        ax.tick_params(axis="y", colors=color)
        ylabel = None # already set with color
    elif ylabel is None and len(units) == 1 and "" not in units:
      ylabel = f"[{units.pop()}]"
    if ylabel: ax.set_ylabel(ylabel)
    if panel.get("ylim"): ax.set_ylim(*panel["ylim"]) # `None` keeps that end
    if not is_twin and panel.get("xlim"): ax.set_xlim(*panel["xlim"])
    if panel.get("logy"): ax.set_yscale("log")
    if not is_twin and panel.get("logx"): ax.set_xscale("log")

  #-------------------------------------------------------------------------------------- Terminals

  def show(self) -> Plot:
    """Render and display in a window named after the title, blocks until it is closed."""
    manager = self.fig.canvas.manager
    if manager and self._title: manager.set_window_title(self._title)
    plt.show()
    return self

  def save(self, path:str, dpi:int=150, **kw) -> Plot:
    """Save to file; parent dirs created, DPI ignored for vector formats (.pdf, .svg, .eps)."""
    self._render()
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".pdf", ".svg", ".eps"): kw.setdefault("dpi", dpi)
    kw.setdefault("bbox_inches", "tight")
    kw.setdefault("facecolor", self._fig.get_facecolor())
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    self._fig.savefig(path, **kw)
    return self

  def close(self) -> None:
    """Close the figure and free its memory. Idempotent."""
    if self._fig:
      plt.close(self._fig)
      self._fig = None
      self._axes = []
      self._rendered = False

  #--------------------------------------------------------------------------------- Escape hatches

  @property
  def fig(self) -> plt.Figure:
    """Raw matplotlib Figure, renders on first access."""
    self._render()
    return self._fig

  @property
  def axes(self) -> list[plt.Axes]:
    """One raw matplotlib Axes per panel, top to bottom."""
    self._render()
    return self._axes

  #---------------------------------------------------------------------------------------- Special

  def __repr__(self) -> str:
    panels = self._finalize_panels()
    n = sum(len(p["traces"]) + (len(p["twin"]["traces"]) if p.get("twin") else 0)
      for p in panels)
    return f"<Plot {len(panels)} panels, {n} traces>"

  def __del__(self) -> None:
    self.close()

#-------------------------------------------------------------------------------------- Convenience

def quick(x, y, label:str|tuple|None=None, **kw) -> Plot:
  """Single-trace shortcut: `quick(x, y, "Data [V]").show()`."""
  return Plot().line(x, y, label, **kw)

#--------------------------------------------------------------------------------------------- Demo

def _demo() -> None:
  """Stacked sensor dashboard: alarm, twinx, multi-series, datetime."""
  t = np.arange("2025-03-01", "2025-03-02", dtype="datetime64[5m]")
  n = len(t)
  hours = np.arange(n) / 12
  temp = 21 + 4 * np.sin(hours * 2 * np.pi / 24) + 0.3 * np.random.randn(n)
  hum = 55 + 20 * np.cos(hours * 2 * np.pi / 24) + np.random.randn(n)
  v33 = 3.3 + 0.05 * np.random.randn(n)
  v50 = 5.0 + 0.08 * np.random.randn(n)
  v12 = 12.0 + 0.15 * np.random.randn(n)
  sig = -70 + 10 * np.sin(hours * 2 * np.pi / 12) + 2 * np.random.randn(n)
  (Plot(theme="dark", size=(14, 9))
    .line(t, temp, "Temperature [°C]")
    .fill(t, temp + 1, temp - 1, alpha=0.12)
    .hline(25, label="Alarm", color="#EE6677", ls="--")
    .panel()
    .line(t, hum, "Humidity [%]")
    .twinx()
    .line(t, sig, "Signal [dBm]")
    .panel(height=0.7)
    .line(t, v33, "3.3V [V]")
    .line(t, v50, "5.0V [V]")
    .line(t, v12, "12V [V]")
    .ylabel("Voltage [V]")
    .title("Sensor Dashboard: 24h")
    .show())

def _demo_family() -> None:
  """Family of curves: simulated parametric sweep."""
  t = np.linspace(0, 1e-3, 200)
  # The same shape `Simulation.sweep()` returns
  results = {}
  for r in ["1k", "2.2k", "4.7k", "10k"]:
    rv = float(r.replace("k", "")) * 1e3
    tau = rv * 100e-9
    results[r] = {
      "TIME": t,
      "V(OUT)": 5.0 * (1 - np.exp(-t / tau)),
    }
  (Plot(theme="dark")
    .family(results, "TIME", "V(OUT)", "R = {key}")
    .hline(3.3, label="Logic high", color="#EE6677", ls="--")
    .xlabel("Time [s]")
    .ylabel("Output [V]")
    .title("RC Step Response: Parametric Sweep")
    .show())

if __name__ == "__main__":
  import sys
  if "family" in sys.argv:
    _demo_family()
  else:
    _demo()
