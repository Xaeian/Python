# xaeian/cli/plot.py

"""`xn plot`: a CSV file drawn as a waveform, in a window to zoom and pan."""

import sys
from collections import Counter
from ..log import Print
from ..colors import grey, fmt_count, fmt_list, fmt_cmd, fmt_path
from ..extras import MissingExtra
from ..files import PATH, FILE
from ..xstring import ensure_suffix
from .args import make_parser, add_help, missing
from .palette import fmt_columns, fmt_name

p = Print()

EXAMPLES = """
examples:
  xn plot log.csv - every column against the first, one panel per unit
  xn plot log.csv -c vin_V,vout_V - only these columns
  xn plot sweep.csv -x vin_V - another column on the x axis
  xn plot log.csv -o log.png - save instead of opening a window (.png .svg .pdf)
  xn plot log.csv --dark - dark theme
"""

#--------------------------------------------------------------------------------------------- Main

def main() -> None:
  parser = make_parser("Plot a CSV as a waveform: first column on x, one panel per unit",
    EXAMPLES)
  parser.add_argument("src", help="CSV file, its header found below any lines describing it")
  parser.add_argument("-x", default=None, metavar="NAME",
    help="Column on the x axis (default: first, past a counter or text the first time column)")
  parser.add_argument("-c", "--columns", default=None, metavar="LIST",
    help="Comma-separated columns to draw (default: all)")
  parser.add_argument("-o", "--output", dest="dst", default=None, metavar="PATH",
    help="Save to .png .svg .pdf instead of opening a window")
  parser.add_argument("--dark", action="store_true", help="Dark theme")
  add_help(parser)
  args = parser.parse_args()
  try:
    from ..plot import Plot, PALETTE, _fmt_label, _parse_column
    from ._table import read_table, pick_x, split_by, run_name
  except MissingExtra as e:
    missing(e)
  path = ensure_suffix(args.src, ".csv")
  if not FILE.exists(path):
    p.err(f"File {fmt_path(path)} not found")
    sys.exit(1)
  p.run(f"Plot {fmt_path(path)}")
  try:
    columns = read_table(path)
  except Exception as e:
    p.err(f"Failed to read {fmt_path(path)} | {e}")
    sys.exit(1)
  if not columns:
    p.err(f"No rows in {fmt_path(path)}")
    sys.exit(1)
  # Read by name, the second of two would hide the first
  twice = [name for name, count in Counter(col.name for col in columns).items() if count > 1]
  if twice:
    p.err(f"Column {fmt_list(twice)} stands twice in {fmt_path(path)}")
    sys.exit(1)
  table = {col.name: col for col in columns}
  names = [col.strip() for col in args.columns.split(",")] if args.columns else list(table)
  unknown = [col for col in [args.x, *names] if col is not None and col not in table]
  if unknown:
    p.err(f"No column {fmt_list(unknown)} in {fmt_path(path)}")
    p.gap(f"Columns: {fmt_list(table)}")
    sys.exit(1)
  if args.x: x, others = table[args.x], [col for col in columns if col.name != args.x]
  else: x, others = pick_x(columns)
  if x.values.dtype.kind == "U":
    p.err(f"Column {fmt_name(x.name)} holds neither numbers nor times")
    p.tip(f"Pick another for the x axis: {fmt_cmd(f'xn plot {args.src} -x <name>')}")
    sys.exit(1)
  by = split_by(others, x.values)
  drawn = []
  for col in others:
    if col.name not in names or col is by: continue
    if col.values.dtype.kind != "f":
      p.wrn(f"Column {fmt_name(col.name)} skipped {grey('(no numbers)')}")
      continue
    if col.bad:
      p.wrn(f"Column {fmt_name(col.name)}: {fmt_count(col.bad, 'cell')} not numbers, left as gaps")
    drawn.append(col)
  if not drawn:
    p.err(f"Nothing to plot in {fmt_path(path)}")
    sys.exit(1)
  plot = Plot(theme="dark" if args.dark else "clean")
  if by is None:
    plot.columns({x.name: x.values, **{col.name: col.values for col in drawn}}, x=x.name)
  else:
    # A panel per column and a color per run, the same in every panel, so one legend names them
    runs = list(dict.fromkeys(by.values.tolist()))
    for i, col in enumerate(drawn):
      if i: plot.panel().legend(False)
      for k, key in enumerate(runs):
        rows = by.values == key
        plot.line(x.values[rows], col.values[rows], run_name(by.name, key),
          color=PALETTE[k % len(PALETTE)])
      plot.ylabel(_fmt_label(*_parse_column(col.name)))
    plot.xlabel(_fmt_label(*_parse_column(x.name)))
  plot.title(PATH.basename(path))
  p.inf(f"Plotted {fmt_columns(len(drawn))} of {fmt_count(len(x.values), 'row')} "
    f"against {fmt_name(x.name)}")
  if by is not None: p.gap(f"{fmt_count(len(runs), 'run')} by {fmt_name(by.name)}")
  if not args.dst:
    plot.show()
    return
  try:
    plot.save(args.dst)
  except Exception as e:
    p.err(f"Failed to save {fmt_path(args.dst)} | {e}")
    sys.exit(1)
  p.ok(f"Saved {fmt_path(args.dst)}")

if __name__ == "__main__":
  main()
