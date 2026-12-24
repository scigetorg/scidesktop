"""Build step: prepares the upstream mritogetherthon-pipeline examples for mrseqdesktop.

- Binds Python notebooks to the image's locked `mrseq` kernel and Julia
  notebooks to `julia-1.14`, so opening them in JupyterLab does not fall back
  to the base conda environment or an unavailable Julia 1.10 kernel.
- Connects the simulation notebook's KomaUI window to its Jupyter proxy.
"""

from __future__ import annotations

import json
import pathlib
import sys

PYTHON_KERNELSPEC = {
    "display_name": "MR Sequence Development (Python 3.12)",
    "language": "python",
    "name": "mrseq",
}

JULIA_KERNELSPEC = {
    "display_name": "Julia 1.14",
    "language": "julia",
    "name": "julia-1.14",
}


def patch_notebooks(root: pathlib.Path) -> None:
    notebooks = sorted(root.rglob("*.ipynb"))
    assert notebooks, f"no notebooks found under {root}"
    python_count = 0
    julia_count = 0
    for path in notebooks:
        nb = json.loads(path.read_text(encoding="utf-8"))
        meta = nb.setdefault("metadata", {})
        ks = meta.get("kernelspec") or {}
        name = str(ks.get("name", ""))
        lang = str(ks.get("language", ""))
        if lang == "julia" or name.startswith("julia"):
            meta["kernelspec"] = dict(JULIA_KERNELSPEC)
            julia_count += 1
        else:
            meta["kernelspec"] = dict(PYTHON_KERNELSPEC)
            python_count += 1
        path.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    assert python_count >= 5 and julia_count >= 1, (python_count, julia_count)


def patch_setup_jl(root: pathlib.Path) -> None:
    setup = root / "day2" / "simulation" / "setup.jl"
    text = setup.read_text(encoding="utf-8")

    replacements = {
        'uiPort = 9384': 'uiPort = parse(Int, ENV["KOMAUI_NOTEBOOK_PORT"])',
        'uiHost = "0.0.0.0"': 'uiHost = "127.0.0.1"',
        'w = KomaUI(; return_window=true, browser=true, host=uiHost, port=uiPort)': (
            'include("/opt/julia/komaui.jl")\n'
            'proxy_prefix = ENV["SCIDESKTOP_BASE_URL"] * "komaui-notebook"\n'
            'w = scidesktop_komaui(uiPort, proxy_prefix, ENV["KOMAUI_NOTEBOOK_TOKEN"])'
        ),
        'ui_url = "http://localhost:$(uiPort)/"': 'ui_url = "$(proxy_prefix)/"',
    }
    for old, new in replacements.items():
        assert text.count(old) == 1, f"expected one {old!r} in {setup}"
        text = text.replace(old, new)
    setup.write_text(text, encoding="utf-8")


def main() -> None:
    root = pathlib.Path(sys.argv[1])
    patch_notebooks(root)
    patch_setup_jl(root)


if __name__ == "__main__":
    main()
