# Documentation conventions

## A document names the commits that changed code, not the current head

A document that says "the head is `abc1234`" is wrong the moment anything is
committed, and every later document inherits the error. Phase documents therefore
name the facts that do not move, in one line, in this form:

    Product code and tests last changed at `fb1b67b` and `bb559d3` - the
    command-duration clock and the host responsiveness probe, merged into main at
    `1cdb9c0` and `ef95e5e`; every commit after `ef95e5e` changes documentation
    only.

- **product code**: the commits that changed anything under `src/`;
- **tests**: the commits that changed anything under `tests/`;
- **documentation**: not a commit but a range - every commit after the last code
  commit. Naming a documentation commit would go stale with the next one, which is
  the recursion this rule exists to stop.

A document that needs only one of the three names that one and says which it is.
"the last commit that changes code" is no longer used, because it is ambiguous the
moment product code and tests move in different commits.

The line names every code commit that is still recent, not only the newest, when
more than one landed. Two remediations landed on 2026-12-31 - `fb1b67b`, the
command-duration clock, and `bb559d3`, the host responsiveness probe - and they
cannot be collapsed into one "last" commit: `fb1b67b` is the later commit by date
and reached main first (at `1cdb9c0`), while `bb559d3` reached main later (at
`ef95e5e`). A line naming only one of them would hide a change to `src/` that a
reader is entitled to know about.

The earlier form is kept here because documents written before these two commits
still quote it: "Product code last changed at `4321ea9`; tests at `cda8fa2`; every
commit after `cda8fa2` changes documentation only". `4321ea9` closed the three
review findings in `src/`, and `cda8fa2` repaired two defects in the tests those
findings added. Both are history now; the two remediations above are the current
ones, and `phase2-final-remediation-report.md` section E records them.

The consequence is the point: a documentation-only commit never makes a document
stale, so bringing the documents up to date does not recurse.

Rules that follow from it:

1. Counts, run identifiers and results are always stated with the commit that
   produced them. A run is evidence for the tree it imported, not for a later
   tree that happens to be checked out.
2. A document that quotes a number it did not measure is wrong even when the
   number is plausible. Every number in the Phase 2 documents was produced by a
   command named beside it.
3. When a document is corrected, the correction lands in the same commit as the
   text it corrects. A commit that adds a document and a commit that fixes it are
   one commit that was never finished.
4. A commit that changes code gets its own evidence. A commit that changes only
   documentation says so, and its CI run is reported as documentation-only.
