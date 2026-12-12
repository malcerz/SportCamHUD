"""Provision the pinned GPL libmpv-2.dll runtime (delegates to tools/provision_runtime.py).

Historical rolling third-party builds are no longer fetched because their corresponding
source archives are pruned upstream. SportCamHUD uses an in-house GPL build pinned in
tools/libmpv_gpl_sources.lock.json and verified by tools/provision_runtime.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))

import provision_runtime  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--vendors" not in args:
        args.extend(["--vendors", "app"])
    sys.argv = [str(ROOT / "tools" / "provision_runtime.py"), *args]
    return provision_runtime.main()


if __name__ == "__main__":
    raise SystemExit(main())
