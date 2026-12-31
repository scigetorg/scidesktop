"""Pre-compile startup-imported bytecode under /opt/notebook-intelligence/lib."""

from pathlib import Path
import py_compile
import sys

import litellm  # noqa: F401
import notebook_intelligence  # noqa: F401
import notebook_intelligence.extension  # noqa: F401


def main() -> None:
    build_root = Path("/out/opt/notebook-intelligence/lib").resolve()
    runtime_root = Path("/opt/notebook-intelligence/lib")
    mode = py_compile.PycInvalidationMode.UNCHECKED_HASH
    seen: set[Path] = set()
    for mod in list(sys.modules.values()):
        src = getattr(mod, "__file__", None)
        if src and src.endswith(".py"):
            path = Path(src).resolve()
            if path.is_relative_to(build_root) and path.is_file():
                seen.add(path)
    for path in sorted(seen):
        py_compile.compile(
            str(path),
            dfile=str(runtime_root / path.relative_to(build_root)),
            doraise=True,
            invalidation_mode=mode,
        )
    print(f"pre-compiled {len(seen)} startup .pyc files in /opt/notebook-intelligence/lib")
    assert len(seen) >= 80, len(seen)


if __name__ == "__main__":
    main()
