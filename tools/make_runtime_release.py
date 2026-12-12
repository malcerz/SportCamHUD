"""Build (and optionally publish) the pinned runtime release packages named by the manifests' download_url.

Every file listed by tools/provision_runtime.entries() that has a ``download_url`` is taken from this
checkout (or --from another installation), verified against its size/SHA-256 pin and written into the zip
named by that URL, together with ``manifest.json`` (schema ``sportcamhud_runtime_package_v1``: member path
-> size/SHA-256). Packages of other tags (the NVIDIA Native DLL releases) are written in their single-file
format so OUT is a complete local mirror for ``provision_runtime.py --release-dir OUT``.

    python tools/make_runtime_release.py --out dist/runtime-release [--from DIR]
    python tools/make_runtime_release.py --out dist/runtime-release --publish     # needs GH_TOKEN

--publish creates the release RUNTIME_RELEASE_TAG (if missing) and uploads the packages of that tag that are
not yet attached; an attached asset whose size differs is reported, never replaced. GitHub Release assets do
not expire (unlike Actions artifacts, retention-days: 90).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import provision_runtime as pr  # noqa: E402


def _source_file(entry: dict, source: Path | None) -> Path:
    for root in (pr.ROOT, source):
        if root is None:
            continue
        p = root / entry["path"]
        if p.is_file() and pr.matches(p, entry):
            return p
    raise RuntimeError(f"no verified copy of {entry['path']} (size/SHA-256 pin) in this checkout or --from")


def build(out: Path, source: Path | None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    groups: dict[str, list[dict]] = {}
    for e in pr.entries():
        if e.get("download_url"):
            groups.setdefault(e["download_url"], []).append(e)
    report = {}
    for url, members in sorted(groups.items()):
        tag, name = pr._split_release_url(url)
        dst = out / name
        part = dst.with_suffix(".zip.part")
        if len(members) == 1 and members[0]["vendor"] == "nvidia":        # NVIDIA single-file format
            e = members[0]
            fname = Path(e["path"]).name
            meta = {"file": fname, "size": e["size"], "sha256": e["sha256"],
                    **({"source_commit": e["source_commit"]} if e.get("source_commit") else {})}
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                zf.write(_source_file(e, source), fname)
                zf.writestr("manifest.json", json.dumps(meta, indent=2))
        else:
            files = {pr.package_member(e): {"size": e["size"], "sha256": e["sha256"]} for e in members}
            meta = {"schema": pr.PACKAGE_SCHEMA, "tag": tag, "asset": name, "files": files}
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                for e in members:
                    zf.write(_source_file(e, source), pr.package_member(e))
                zf.writestr("manifest.json", json.dumps(meta, indent=2))
        part.replace(dst)
        for e in members:                                             # round trip through the provisioner
            pr.extract_from_package(dst, e)
        report[name] = {"tag": tag, "size": dst.stat().st_size, "sha256": pr.sha256(dst),
                        "members": [pr.package_member(e) for e in members]}
    (out / "SHA256SUMS.txt").write_text(
        "".join(f"{v['sha256']}  {k}\n" for k, v in sorted(report.items()) if v["tag"] == pr.RUNTIME_RELEASE_TAG),
        encoding="utf-8")
    (out / "runtime_release.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _api(method: str, url: str, token: str, data: bytes | None = None, ctype: str = "application/json"):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Accept": "application/vnd.github+json", "Content-Type": ctype,
                                          "User-Agent": "SportCamHUD-release"})
    req.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.loads(r.read() or b"{}")


def publish(out: Path, report: dict, commit: str) -> None:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("--publish needs GH_TOKEN (or GITHUB_TOKEN) with contents:write on the repository")
    api = f"https://api.github.com/repos/{pr.GH_REPO}/releases"
    tag = pr.RUNTIME_RELEASE_TAG
    try:
        rel = _api("GET", f"{api}/tags/{tag}", token)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        body = {"tag_name": tag, "target_commitish": commit, "name": f"SportCamHUD runtime {tag}",
                "body": "Pinned runtime packages for tools/provision_runtime.py. SHA-256 in SHA256SUMS.txt; "
                        "every member is verified against runtime/*manifest*.json before it is written.",
                "draft": False, "prerelease": False}
        rel = _api("POST", api, token, json.dumps(body).encode())
    attached = {a["name"]: a for a in rel.get("assets", [])}
    upload = rel["upload_url"].split("{", 1)[0]
    for name in [*sorted(k for k, v in report.items() if v["tag"] == tag), "SHA256SUMS.txt"]:
        path = out / name
        if name in attached:
            state = "present" if attached[name]["size"] == path.stat().st_size else "PRESENT WITH DIFFERENT SIZE"
            print(f"{state:28} {name}")
            continue
        _api("POST", f"{upload}?name={urllib.parse.quote(name)}", token, path.read_bytes(),
             "application/zip" if name.endswith(".zip") else "text/plain")
        print(f"{'uploaded':28} {name}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--from", dest="source", default="")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--commit", default="", help="target commit of a newly created release tag")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    report = build(out, Path(args.source) if args.source else None)
    print(json.dumps(report, indent=2))
    if args.publish:
        import subprocess
        commit = args.commit or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=pr.ROOT, text=True).strip()
        publish(out, report, commit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
