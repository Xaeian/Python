# xaeian/cli/host.py

"""SSH host keys recorded by `SFTP`: list them, or drop one after a server rebuild."""

import sys
from ..log import Print
from ..colors import grey, fmt_cmd, fmt_count
from ..extras import MissingExtra
from .args import make_parser, add_help, missing
from .palette import fmt_name

p = Print()

EXAMPLES = """
examples:
  xn host - list recorded hosts
  xn host 10.0.0.1 - show what is recorded for one host
  xn host 10.0.0.1 --drop - drop it, its key is recorded again on next connect
  xn host 10.0.0.1 --drop -p 2222 - drop an entry recorded on a non-default port
"""

#--------------------------------------------------------------------------------------------- List

def _list() -> int:
  from ..net.sftp import SFTP, _known_hosts
  hosts = SFTP.known()
  if not hosts:
    p.inf(f"No hosts recorded yet {grey(f'({_known_hosts()})')}")
    return 0
  p.inf(f"Recorded {fmt_count(len(hosts), 'host')} {grey(f'({_known_hosts()})')}")
  for host, kind in hosts:
    p.dot(f"{fmt_name(host)} {grey(kind)}")
  return 0

#--------------------------------------------------------------------------------------------- Show

def _show(host:str, port:int) -> int:
  """What the trust store holds for one host, and the command that takes it back out."""
  from ..net.sftp import SFTP
  kind = SFTP.recorded(host, port)
  if not kind:
    p.wrn(f"Host {fmt_name(host)} not recorded")
    return 1
  p.inf(f"Host {fmt_name(host)} recorded {grey(f'({kind})')}")
  entry = host if port == 22 else f"{host} -p {port}"
  p.tip(f"Drop it with: {fmt_cmd(f'xn host {entry} --drop')}")
  return 0

#----------------------------------------------------------------------------------------- Commands

def main() -> None:
  parser = make_parser("List or drop SSH host keys recorded by `SFTP`", EXAMPLES)
  parser.add_argument("host", nargs="?", default=None, help="Host to show (omit to list all)")
  parser.add_argument("--drop", action="store_true",
    help="Remove the host's recorded key, so the next connect records it anew")
  parser.add_argument("-p", "--port", type=int, default=22, metavar="N",
    help="Port the entry was recorded under (default: 22)")
  add_help(parser)
  args = parser.parse_args()
  try:
    from ..net.sftp import SFTP
  except MissingExtra as e:
    missing(e)
  if args.host is None:
    sys.exit(_list())
  if not args.drop:
    sys.exit(_show(args.host, args.port))
  if SFTP.forget(args.host, args.port):
    p.ok(f"Dropped {fmt_name(args.host)}, its key is recorded again on next connect")
    sys.exit(0)
  p.wrn(f"Host {fmt_name(args.host)} not recorded")
  sys.exit(1)

if __name__ == "__main__":
  main()
