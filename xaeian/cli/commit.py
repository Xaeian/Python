# xaeian/cli/commit.py

"""
`xn commit`: everything changed on the active branch, committed and pushed.

A branch tracking no remote one keeps its commit local.
Signed when git signs commits anyway (`commit.gpgsign`), as a plain `git commit` would be.
"""

import fnmatch, os
from ..log import Print
from ..colors import grey, fmt_cmd, fmt_path
from .args import make_parser, add_help
from ._git import CommandError, git, sha, branch, fail, github
from .palette import fmt_branch, fmt_sha, fmt_change

p = Print()

EXAMPLES = """
examples:
  xn commit -m "fix: Timeout" - add, commit and push everything changed on this branch
"""

SECRETS = (".env*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*")
SIZE_MAX_MB = 5
REPOSITORY = "a repository of its own" # added, a link to a commit no clone has

# Marker in the git directory of each operation that can be left half done
BUSY = (
  ("merge", "MERGE_HEAD"),
  ("rebase", "rebase-merge"),
  ("rebase", "rebase-apply"),
  ("cherry-pick", "CHERRY_PICK_HEAD"),
  ("revert", "REVERT_HEAD"),
)

#------------------------------------------------------------------------------------------- Checks

def preflight() -> str:
  """Active branch, once a commit may go on it; any refusal exits."""
  github()
  name = branch()
  if name is None: fail("Detached HEAD: switch to a branch first")
  for operation, mark in BUSY:
    if os.path.exists(git("rev-parse", "--git-path", mark)):
      fail(f"{operation.capitalize()} in progress: finish or abort it first")
  if git("diff", "--name-only", "--diff-filter=U"): fail("Unmerged paths: resolve them first")
  return name

def changes() -> list[tuple[str, str]]:
  """
  Status `XY` and path of each change, staged or not, new files included.

  `-z` gives every path as git stores it, unquoted.
  Without renames a move is a removal and an addition, each path with a status of its own.
  """
  fields = git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
  return [(field[:2], field[3:]) for field in fields.split("\0") if field]

def refused(entries:list[tuple[str, str]]) -> dict[tuple[str, str], str]:
  """
  The changes no commit takes, each with why: a secret by its name, a file over `SIZE_MAX_MB`
  or a repository of its own.
  A removal always passes, as taking a secret out is the fix, even with its file left on disk.
  """
  out = {}
  for status, path in entries:
    if "D" in status: continue
    if path.endswith("/"): # a folder `git status` does not enter
      if os.path.exists(path + ".git"): out[status, path] = REPOSITORY
      continue
    if not os.path.isfile(path): continue
    name = os.path.basename(path).lower() # same answer on every system
    if name != ".env.example" and any(fnmatch.fnmatchcase(name, s) for s in SECRETS):
      out[status, path] = "a secret"
    elif os.path.getsize(path) > SIZE_MAX_MB * 1024**2:
      out[status, path] = f"over {SIZE_MAX_MB}MB"
  return out

def ahead() -> bool:
  """Commits of the active branch its upstream lacks."""
  return git("rev-list", "--count", "@{upstream}..HEAD") != "0"

def label(status:str) -> str:
  """`deleted`, `new` or `changed`: the word for an `XY` code of `git status`."""
  if "D" in status: return "deleted"
  if "?" in status or "A" in status: return "new"
  return "changed"

#------------------------------------------------------------------------------------------- Commit

def push(name:str) -> None:
  """Push the branch to the one it tracks; a refusal keeps the commit local."""
  try:
    git("-c", "push.default=upstream", "push") # `simple` refuses a tracked branch of another name
  except CommandError as e:
    fail(f"Push of {fmt_branch(name)} rejected, commit kept locally | {e}",
      f"Pull first, then push: {fmt_cmd('git pull --rebase && git push')}")
  p.ok(f"Pushed {fmt_branch(name)}")

def idle(name:str, tracked:bool) -> None:
  """Nothing to commit: commits waiting on a tracking branch still go out."""
  if tracked and ahead(): push(name)
  else: p.inf(f"Nothing to commit on {fmt_branch(name)}")

def unstage(paths:list[str]) -> None:
  """
  Take `paths` out of the index, their files left as they are.
  Before a first commit no `HEAD` restores them: `rm --cached` drops each entry,
  `-f` one whose file changed since it was staged.
  """
  listing = "\0".join(paths).encode("utf-8", "surrogateescape")
  verb = (["restore", "--staged"] if sha("HEAD")
    else ["rm", "--cached", "-f", "-q", "--ignore-unmatch"])
  git("--literal-pathspecs", *verb, "--pathspec-from-file=-", "--pathspec-file-nul", data=listing)

def left_out(out:dict[tuple[str, str], str]) -> None:
  """The changes no commit takes, each with why, and the way to take one all the same."""
  if not out: return
  p.wrn("Left out of the commit")
  for (_, path), why in out.items(): p.dot(f"{fmt_path(path)} {grey(f'({why})')}")
  reasons = set(out.values())
  if reasons - {REPOSITORY}: p.tip(f"Commit one anyway: {fmt_cmd('git add <path> && git commit')}")
  if REPOSITORY in reasons:
    p.tip(f"Add a repository as a submodule: {fmt_cmd('git submodule add <url> <path>')}")

def commit(message:str) -> None:
  """
  Stage what changed, commit, then push when the branch tracks a remote one.

  With nothing changed, commits waiting on a tracking branch go out.
  A secret, a file over `SIZE_MAX_MB` or a repository of its own stays out, and the rest goes in.
  """
  name = preflight()
  tracked = sha("@{upstream}") is not None
  entries = changes()
  out = refused(entries)
  # A refused change staged by hand would go in all the same
  staged = [path for status, path in out if status[0] not in " ?"]
  if staged: unstage(staged)
  entries = [entry for entry in entries if entry not in out]
  for status, path in entries: p.dot(f"{fmt_path(path)} {fmt_change(label(status))}")
  # Exactly the paths checked: a file that appeared since stays out, one gone since is skipped,
  # as a lock file of an editor comes and goes, and one missing path fails `git add` whole.
  # A staged path is in already, and a staged removal is no path `git add` can match.
  # No `-A`: with an empty list it would take the whole tree.
  todo = [path for status, path in entries
    if status[1] != " " and (status != "??" or os.path.lexists(path))]
  if todo:
    listing = "\0".join(todo).encode("utf-8", "surrogateescape")
    # `-f`: without it git stages a tracked file under a path `.gitignore` names, then fails.
    # `git status` lists no ignored new file, so nothing else comes in.
    git("--literal-pathspecs", "add", "-f", "--pathspec-from-file=-", "--pathspec-file-nul",
      data=listing)
  # Nothing staged: nothing changed, or line ends alone, undone as `core.autocrlf` stages them
  if not git("diff", "--cached", "--name-only"):
    left_out(out)
    idle(name, tracked)
    return
  git("commit", "-F", "-", data=message.encode("utf-8"))
  head = git("rev-parse", "HEAD")
  p.ok(f"Committed {fmt_sha(head)} on {fmt_branch(name)}")
  left_out(out)
  if tracked: push(name)
  else: p.inf(f"Branch {fmt_branch(name)} has no remote branch, commit kept locally")

#--------------------------------------------------------------------------------------------- Main

def main() -> None:
  parser = make_parser("Commit everything changed on the active branch, then push it", EXAMPLES)
  parser.add_argument("-m", "--message", required=True, metavar="TEXT", help="Commit message")
  add_help(parser)
  args = parser.parse_args()
  try:
    os.chdir(git("rev-parse", "--show-toplevel")) # paths of `git status` count from repo root
    commit(args.message)
  except CommandError as e:
    fail(str(e))

if __name__ == "__main__":
  main()
