# xaeian/cli/min.py

"""`xn min`: compress PDFs and images."""

import os, sys
from ..log import Print
from ..colors import grey, fmt_count, fmt_path
from ..extras import MissingExtra
from ..files import PATH
from ..media.min import compress
from .args import make_parser, add_help, missing
from .palette import fmt_name, fmt_value

p = Print()

EXAMPLES = """
examples:
  xn min report.pdf - compress PDF (ebook preset)
  xn min report.pdf -s /screen - compress PDF for screen
  xn min photo.jpg - compress image → photo-min.jpg
  xn min photo.jpg -i - compress image in-place
  xn min photos/ - compress directory recursively
  xn min photos/ --max-px 1280 -q 70 - cap at 1280px, quality 70
  xn min hero.png -f webp - convert to WebP
  xn min photos/ --target-kb 200 - fit under 200kB
"""

def main() -> None:
  parser = make_parser("Compress PDFs and images: auto-detects by extension", EXAMPLES)
  parser.add_argument("src", help="Input file or directory")
  parser.add_argument("-o", "--output", dest="dst", default=None, metavar="PATH",
    help="Output path (default: <name>-min.<ext>)")
  parser.add_argument("-i", "--inplace", action="store_true", help="Overwrite source file")
  parser.add_argument("-s", "--pdf-settings", default="/ebook", metavar="PRESET",
    choices=["/screen", "/ebook", "/printer", "/prepress", "/default"],
    help="Ghostscript preset: /screen /ebook /printer /prepress")
  parser.add_argument("--pdf-level", default="1.7", metavar="VER",
    help="PDF compatibility level (default: 1.7)")
  parser.add_argument("--max-px", type=int, default=1920, metavar="PX",
    help="Max width/height in pixels (default: 1920)")
  parser.add_argument("-f", "--format", dest="img_format", default="keep", metavar="FMT",
    choices=["keep", "auto", "avif", "webp", "jpg", "png"],
    help="Format: keep auto avif webp jpg png (default: keep)")
  parser.add_argument("-q", "--quality", type=int, default=80, metavar="Q",
    help="Image quality 1-100 (default: 80)")
  parser.add_argument("--target-kb", type=int, default=None, metavar="KB",
    help="Target file size in kB (steps quality down)")
  parser.add_argument("--avif-speed", type=int, default=6, metavar="N",
    help="AVIF encoder speed 0-10 (default: 6)")
  parser.add_argument("--no-recursive", action="store_true",
    help="Don't walk subdirectories")
  add_help(parser)
  args = parser.parse_args()
  name = PATH.basename(args.src.rstrip("/\\")) or args.src
  ext = PATH.ext(name).lower()
  try:
    result = compress(
      args.src, args.dst, args.inplace,
      args.pdf_level, args.pdf_settings,
      max_px=args.max_px, img_format=args.img_format, quality=args.quality,
      target_kB=args.target_kb, avif_speed=args.avif_speed,
      recursive=not args.no_recursive,
    )
  except FileNotFoundError:
    p.err(f"File {fmt_path(args.src)} not found")
    sys.exit(1)
  except MissingExtra as e:
    missing(e)
  except ValueError:
    p.err(f"Format {fmt_name(ext)} not supported "
      f"{grey('(PDF, image, or directory expected)')}")
    sys.exit(1)
  except Exception as e:
    p.err(f"Failed to compress {fmt_path(args.src)} | {e}")
    sys.exit(1)
  if not result:
    p.wrn(f"Nothing compressed in {fmt_path(args.src)}")
    sys.exit(0)
  # A folder lists each file from the folder its files share and names the copies' folder once.
  # One file names its copy.
  if os.path.isdir(args.src):
    base = os.path.commonpath([os.path.dirname(r["src"]) for r in result])
    for r in result:
      ratio = (r["new_kB"] / r["orig_kB"] * 100) if r["orig_kB"] else 0
      sizes = f"{r['orig_kB']:.0f}→{r['new_kB']:.0f}kB"
      p.dot(f"{fmt_path(os.path.relpath(r['src'], base))} {fmt_value(sizes)} "
        f"{grey(f'({ratio:.0f}%)')}")
    into = os.path.commonpath([os.path.dirname(r["dst"]) for r in result]) + "/"
  else:
    into = result[0]["dst"]
  orig, new = sum(r["orig_kB"] for r in result), sum(r["new_kB"] for r in result)
  ratio = (new / orig * 100) if orig else 0
  p.ok(f"Compressed {fmt_count(len(result), 'file')} into {fmt_path(into)}, "
    f"{fmt_value(f'{orig:.0f}→{new:.0f}kB')} {grey(f'({ratio:.0f}%)')}")

if __name__ == "__main__":
  main()
