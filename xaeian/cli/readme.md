# `xaeian.cli`

Command-line utility scripts. Run with `xn <name>`.

## `tree`: Directory tree

```sh
xn tree .
xn tree src/ -e .py .c
xn tree . -d 2 --size
xn tree . --dirs
xn tree . -o tree.json
```

## `dupes`: Duplicate file finder

```sh
xn dupes photos/
xn dupes docs/ --zips
xn dupes . --min-size 1024
xn dupes . --algo md5 -o report.json
```

## `wifi`: Saved Wi-Fi passwords

```sh
xn wifi
xn wifi -o wifi.json
```

Windows (`netsh`) and Linux (`nmcli` / NetworkManager files).

## `fonts`: Font file renamer

```sh
xn fonts web/fonts/
xn fonts web/fonts/ --css web/css/fonts.css
xn fonts web/fonts/ --dry-run
```

Rename font files to `{family}-{weight}[-italic].{ext}` convention.
Optionally generates `@font-face` CSS.

## `plot`: CSV waveform

```sh
xn plot log.csv
xn plot log.csv -c vin_V,vout_V
xn plot sweep.csv -x vin_V
xn plot log.csv -o log.png
xn plot log.csv --dark
```

The first column is x: numbers, or time as `CSV.add_row` and spreadsheets write it, `11.12.2026 14:03`.
Row counters and text pass x on to the first time column, else to row numbers.
A header carries its unit, `vout_V` or `Vout [V]`, and columns sharing a unit share a panel.
Notes may stand above the header, and units on a row below it.
Rows taking channels by turns draw one line per channel.
A first column `Series` names each row's run and passes x on to later columns.
Empty or garbled cells become gaps.
Spreadsheet exports read too: UTF-16 or Windows-1250, `;` with decimal comma.
Requires `pip install xaeian[plot]`.

## `commit`: Commit and push

```sh
xn commit -m "fix: Timeout"
```

Adds everything changed on the active branch, commits it and pushes it to the branch it tracks.
A branch tracking no remote one keeps the commit here.
The commit is signed when git signs commits anyway (`commit.gpgsign`).
With nothing changed, commits waiting on a tracking branch go out.

Left out of the commit, each with a tip, while the rest goes in:

- a secret by its name: `.env*` but `.env.example`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`
- a file over 5MB
- a repository of its own, which goes in as a submodule

A removal always goes in, since taking a secret out is the fix.

Refused before anything is staged: a merge, rebase, cherry-pick or revert in progress, or an unmerged path.
A tracked file goes in as any change does, even when `.gitignore` names its path.

Requires `gh`, logged in: git takes its github.com credentials from it.

## `release`: Merge, tag and publish

```sh
xn release
xn release 1.2.0
xn release -n note.md
xn release --dry-run
```

On `develop`, or any branch besides `main` and `master`, merges it into `main`, else `master`.
The merge is a commit built from refs, and one atomic push moves `main` and the tag.
On `main` or `master` itself, tags what the branch holds on origin, with no merge.
Then `gh` publishes the GitHub Release.
Tag and merge are signed when `user.signingkey` is set.
The working tree is never touched.

The version comes from the first entry of `changes.md`, else `changelog.md`, unless given.
Without either file the version has to be given.
Both files are read from the released commit, never from the working tree.
The release text is the first that exists:

1. the note given with `-n`, as written
2. the title and list of that first entry
3. nothing, with a warning

Checked before anything leaves the machine:

- the local branch matches origin, and its commit is not released yet
- when merging, `main` holds nothing the branch lacks: after a hotfix, merge `origin/main` into the branch first
- a given version matches the first entry of the changes file, with `v` or without
- `pyproject.toml`, when there is one, says the same version
- no tag of the version exists, and the version is above every earlier tag
- CI tests passed on the released commit, unless `--no-ci` or no workflow on it runs on push, both of which the record keeps

The release is named after the previous one: `Xaeian 1.1.1` → `Xaeian 1.2.0`.
`--name` gives the name the first time.

The signed tag carries the record, and so does the merge commit when there is one.
The record holds the text, the commits since the release before, and trailers.
The trailers name the checks, the CI test runs, the tool with a hash of its own code, and the approver.

> [!NOTE]
> Exit `2` means the release is on origin but the GitHub Release failed.
> The notes wait in `.git/xn-release.md`, with the command to finish printed.

Requires `gh`, logged in: git takes its github.com credentials from it.