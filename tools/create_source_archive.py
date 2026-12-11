"""Archive Git-tracked files from a commit, excluding Python bytecode.

This is a source snapshot, not a portable runtime distribution. Tracked native
binaries (including .pyd) are preserved; ignored runtime files are not included.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import zipfile


def create_source_archive(root: Path, output: Path, *, commit: str = "HEAD") -> int:
    root, output = root.resolve(), output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    excludes = [f":(exclude,glob)**/{pattern}" for pattern in ("__pycache__/**", "*.pyc", "*.pyo")]
    # Exclusive creation preserves any existing archive if the caller reuses its name.
    with output.open("xb") as stream:
        try:
            subprocess.run(
                ["git", "archive", "--format=zip", commit, "--", ".", *excludes],
                cwd=root, stdout=stream, check=True,
            )
        except BaseException:
            stream.close()
            output.unlink()
            raise
    with zipfile.ZipFile(output) as archive:
        return sum(not member.is_dir() for member in archive.infolist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    print(f"Archived {create_source_archive(args.root, args.output)} tracked files")
