#!/usr/bin/env python3
"""Patch ED_MRI so default results paths live in a user-writable folder.

Upstream ED_MRI writes optimisation/application outputs into
`<project_root>/results` beside its source tree. In scidesktop, /opt/mrseq-env
is root-owned and read-only (contract rule L5), and sessions may run under
arbitrary foreign UIDs on HPC. Redirecting RESULTS_PATH and default
`${paths.root}/results/...` config paths to `$EDMRI_RESULTS_PATH` (default
`~/.cache/edmri/results`) keeps the installed tree immutable while matching
`from edmri.paths import CONFIG_PATH, RESULTS_PATH` in user notebooks.
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])
paths_py = root / "edmri" / "paths.py"
cli_py = root / "edmri" / "cli.py"

paths_text = paths_py.read_text()
assert "RESULTS_PATH = PROJECT_ROOT / \"results\"" in paths_text, (
    f"unexpected edmri/paths.py:\n{paths_text}"
)
paths_py.write_text(
    'import os\n'
    'from pathlib import Path\n'
    '\n'
    'PROJECT_ROOT = Path(__file__).resolve().parent.parent\n'
    'RESULTS_PATH = Path(\n'
    '    os.environ.get("EDMRI_RESULTS_PATH")\n'
    '    or (Path.home() / ".cache" / "edmri" / "results")\n'
    ')\n'
    'EXAMPLE_DATA_PATH = PROJECT_ROOT / "examples" / "data"\n'
    'CONFIG_PATH = Path(__file__).resolve().parent / "conf"\n'
    'EXAMPLE_OPTIMISE_RESULTS_PATH = RESULTS_PATH / "optimisation" / "examples"\n'
    'EXAMPLE_APPLY_RESULTS_PATH = RESULTS_PATH / "application" / "examples"\n'
)

cli_text = cli_py.read_text()
needle = "from .helpers import get_config_hash"
assert needle in cli_text, f"unexpected edmri/cli.py (missing {needle!r})"
helper = '''from .helpers import get_config_hash
from .paths import RESULTS_PATH


def _redirect_results_path(value, project_root):
    if not value:
        return value
    p = Path(value)
    if not p.is_absolute():
        p = project_root / p
    default_results = project_root / "results"
    try:
        rel = p.relative_to(default_results)
    except ValueError:
        return value
    return str(RESULTS_PATH / rel)
'''
cli_text = cli_text.replace(needle, helper, 1)

target_block = '''    if config.paths.root is None:
        config.paths.root = str(project_root)'''
replacement_block = '''    if config.paths.root is None:
        config.paths.root = str(project_root)
    if config.get("output") and config.output.get("directory"):
        config.output.directory = _redirect_results_path(config.output.directory, project_root)
    if config.get("task_network"):
        config.task_network = _redirect_results_path(config.task_network, project_root)'''
assert cli_text.count(target_block) == 2, (
    f"expected 2 occurrences of root-setting block in edmri/cli.py, found {cli_text.count(target_block)}"
)
cli_text = cli_text.replace(target_block, replacement_block)
cli_py.write_text(cli_text)
print("Patched ED_MRI paths.py and cli.py cleanly.")
