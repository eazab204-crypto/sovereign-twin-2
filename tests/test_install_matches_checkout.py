"""The suite must exercise the code in this checkout, not an older install.

The second Windows run after the repairs reported four failures in the new
tests. All four were the pre-repair code: the assertions were new, the imported
package was not, because the environment held an install made from an earlier
commit. A run against a stale install is evidence about the wrong tree, so it is
made a failure of its own rather than a puzzle to solve from assertion text.
"""

from __future__ import annotations

from pathlib import Path

import sovereign_twin


def test_the_imported_package_is_the_one_in_this_checkout():
    imported = Path(sovereign_twin.__file__).resolve()
    checkout = Path(__file__).resolve().parents[1] / "src"
    assert checkout in imported.parents, (
        f"the tests imported {imported}, which is not under {checkout}; "
        "reinstall with `python -m pip install -e .` before trusting this run"
    )
