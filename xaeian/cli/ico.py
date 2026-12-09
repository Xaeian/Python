# xaeian/cli/ico.py

"""`xn ico`: convert an image to a multi-size .ico."""

import os, sys
from ..log import Print
from ..colors import grey, fmt_path
from ..extras import MissingExtra
from .args import make_parser, add_help, missing
from .palette import fmt_name, fmt_value

p = Print()

EXAMPLES = """
examples:
  xn ico logo.png - sizes picked from the source → logo.ico
  xn ico logo.png -o favicon.ico - custom output path
  xn ico photo.jpg --fit crop - center-crop to square
  xn ico logo.png --sizes 16,32,48 - only these sizes
  xn ico logo.png --upscale - include sizes larger than the source
"""

def main() -> None:
  parser = make_parser("Convert image to multi-size .ico (auto-picks sizes from source)",
    EXAMPLES)
  parser.add_argument("src", help="Input image path")
  parser.add_argument("-o", "--output", dest="dst", default=None, metavar="PATH",
    help="Output .ico path (default: <name>.ico)")
  parser.add_argument("--fit", choices=["pad", "crop"], default="pad",
    help="Non-square handling (default: pad)")
  parser.add_argument("--sizes", default=None, metavar="LIST",
    help="Comma-separated sizes (default: auto)")
  parser.add_argument("--upscale", action="store_true",
    help="Allow upscaling beyond source size")
  add_help(parser)
  args = parser.parse_args()
  try:
    from ..media.ico import img_to_ico, pick_sizes, source_side
  except MissingExtra as e:
    missing(e)
  sizes = None
  if args.sizes:
    try:
      sizes = [int(s.strip()) for s in args.sizes.split(",")]
    except ValueError:
      p.err(f"Invalid sizes {fmt_name(args.sizes)} "
        f"{grey('(expected comma-separated integers)')}")
      sys.exit(1)
  try:
    result = img_to_ico(args.src, args.dst, sizes, args.fit, args.upscale)
  except FileNotFoundError:
    p.err(f"File {fmt_path(args.src)} not found")
    sys.exit(1)
  except ValueError as e:
    p.err(f"Cannot process {fmt_path(args.src)} | {e}")
    sys.exit(1)
  except Exception as e:
    p.err(f"Failed to convert {fmt_path(args.src)} | {e}")
    sys.exit(1)
  src_w, src_h, side = source_side(args.src, args.fit)
  icon_sizes = pick_sizes(side, sizes, args.upscale)
  sizes_str = ", ".join(fmt_value(f"{s}px") for s in icon_sizes)
  file_kB = os.path.getsize(result) / 1024
  p.ok(f"Converted {fmt_path(args.src)} → {fmt_path(result)} "
    f"{grey(f'({file_kB:.1f}kB)')}")
  p.gap(f"Source: {fmt_value(f'{src_w}×{src_h}px')}, fit: {fmt_name(args.fit)}, "
    f"sizes: {sizes_str}")

if __name__ == "__main__":
  main()
