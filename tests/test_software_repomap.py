"""WP-12: the repository map.

The map has one job: put the files that matter in front of a planner, cut to a
budget, without inventing anything. These tests cover the five behaviours the
plan names, plus the sanity check on this repository that keeps the ranking from
being noise.

The sanity check deviates from the plan in one place, on purpose: the plan
suggested `policy/engine.py` would be in the top files, and it is not, because
few files in this repository refer to `PolicyEngine` by name - the policy object
is used through the runtime. Rather than tune the ranking until it produced the
answer the plan expected, the test asserts what the ranking actually has to be:
core modules above tests, and the executor in the map at a normal budget. The
deviation is recorded in `phase2-wp-12-repomap.md`.
"""

from __future__ import annotations

from pathlib import Path

from sovereign_twin.software import repomap


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_tags_are_extracted_for_python_and_for_a_second_language(tmp_path):
    _write(tmp_path, {
        "app.py": "import os\n\nclass Engine:\n    pass\n\ndef run():\n    return os.getcwd()\n",
        "web.js": "export function render() {}\nclass Panel {}\nimport x from './lib/panel';\n",
    })
    files, skipped = repomap.collect(tmp_path)
    by_path = {item.path: item for item in files}

    python = by_path["app.py"]
    assert {tag.name for tag in python.tags} >= {"Engine", "run"}
    assert all(tag.kind in {"class", "def"} for tag in python.tags)
    assert "os" in python.imports

    script = by_path["web.js"]
    assert {tag.name for tag in script.tags} >= {"render", "Panel"}
    assert any("panel" in module for module in script.imports)
    assert skipped == []


def test_ranking_puts_a_referenced_file_above_an_unreferenced_one(tmp_path):
    _write(tmp_path, {
        "core.py": "class Core:\n    pass\n",
        "user_a.py": "from core import Core\n\n\ndef a():\n    return Core()\n",
        "user_b.py": "from core import Core\n\n\ndef b():\n    return Core()\n",
        "lonely.py": "def nothing_uses_me():\n    pass\n",
    })
    files, _ = repomap.collect(tmp_path)
    repomap.rank(files)
    order = [item.path for item in files]
    assert order.index("core.py") < order.index("lonely.py")


def test_the_map_respects_a_token_budget(tmp_path):
    files = {f"module_{index}.py": f"def function_{index}():\n    pass\n" for index in range(60)}
    _write(tmp_path, files)
    small = repomap.build(tmp_path, max_tokens=120)
    large = repomap.build(tmp_path, max_tokens=800)
    assert small["tokens"] <= 120
    assert len(small["files"]) < len(large["files"])
    assert large["tokens"] <= 800


def test_a_file_that_does_not_parse_is_skipped_and_named(tmp_path):
    _write(tmp_path, {
        "good.py": "def fine():\n    pass\n",
        "broken.py": "def broken(:\n    pass\n",
    })
    files, skipped = repomap.collect(tmp_path)
    assert [item.path for item in files] == ["good.py"]
    assert any("broken.py" in reason for reason in skipped)
    # and the map still builds
    result = repomap.build(tmp_path, max_tokens=200)
    assert result["map"].startswith("good.py:")


def test_a_repository_with_no_recognised_language_falls_back_to_a_tree(tmp_path):
    _write(tmp_path, {"notes.txt": "hello\n", "data.csv": "a,b\n1,2\n"})
    result = repomap.build(tmp_path, max_tokens=200)
    assert result["fallback"] == "tree"
    assert "notes.txt" in result["map"]
    assert result["files"] == []


def test_the_map_of_this_repository_is_core_modules_not_noise():
    """The plan's sanity check, adjusted to what the ranking actually has to be."""
    root = Path(__file__).resolve().parents[1]
    result = repomap.build(root, max_tokens=1500)
    top = [path.split("src/sovereign_twin/")[-1] for path in result["files"]]
    production = [path for path in result["files"] if path.startswith("src/sovereign_twin/")]
    assert len(production) >= 8, result["files"]
    assert {"errors.py", "context.py", "tasks.py"} <= set(top), top
    # Core modules outrank the tests that exercise them, or the map is noise.
    assert result["files"].index("src/sovereign_twin/errors.py") < result["files"].index(
        "tests/test_host_guard.py")
    # The executor is in the map at a normal budget, even if not at the very top.
    bigger = repomap.build(root, max_tokens=3000)
    assert any(path.endswith("execution/executor.py") for path in bigger["files"]), bigger["files"]


def test_the_ranking_is_stable_across_runs():
    root = Path(__file__).resolve().parents[1]
    first = repomap.build(root, max_tokens=600)["files"]
    second = repomap.build(root, max_tokens=600)["files"]
    assert first == second
