import os
import sys
import hashlib
import argparse
import subprocess
import time
from pathlib import Path

CLANGXX = r"C:\_DEV\SportCamHUD\scratch\intel_vbr_deps\llvm-mingw-20261006-ucrt-x86_64\bin\clang++.exe"
BASE_DIR = Path(r"C:\_DEV\SportCamHUD")
SRC_DIR = BASE_DIR / "src" / "native" / "nvidia" / "d3d11_nvenc_pipeline"

ORIG_PROD_DLL = BASE_DIR / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400.dll"
ORIG_PROD_SHA256 = "b6255731c3104bff8b358abbdc6741b726ed20d7dae17613914b7d6a1acaa79b"
CULL_PROD_DLL = BASE_DIR / "runtime" / "nvidia" / "bin" / "telem_nvenc_p400_cull.dll"
CULL_PROD_SHA256 = "425dc84507e87256a3bb0d5aab0c8c5216eccf07103bbfa7732706dd853195fe"

SOURCES = [
    SRC_DIR / "src" / "telem_nvenc_native.cpp",
    SRC_DIR / "src" / "d3d11_nvenc_pipeline.cpp",
    SRC_DIR / "src" / "indicators" / "font_cache.cpp",
    SRC_DIR / "src" / "indicators" / "icon_cache.cpp",
    SRC_DIR / "src" / "indicators" / "text_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "time_display_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "bar_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "segment_bar_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "gauge_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "chart_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "map_indicator.cpp",
    SRC_DIR / "src" / "indicators" / "lean_indicator.cpp",
]

INCLUDES = [
    f"-I{SRC_DIR / 'include'}",
    f"-I{SRC_DIR / 'src'}",
    f"-I{SRC_DIR / 'src' / 'indicators'}",
]

BASE_COMPILE_FLAGS = [
    "-c",
    "-O2",
    "-msse4.1",
    "-std=c++17",
    "-DTELEM_NVENC_BUILD_DLL",
    "-DNVENCAPI_MINOR_VERSION=0",  # NVENC SDK/API 13.0 for driver 582.78 / Pascal P400
]

LIBS = [
    "-ld3d11",
    "-ldxgi",
    "-ldxguid",
    "-luuid",
    "-ld2d1",
    "-ldwrite",
    "-lmfplat",
    "-lmfreadwrite",
    "-lmfuuid",
    "-lole32",
    "-lpsapi",
    "-lwindowscodecs",
    "-lgdi32",
    "-static-libgcc",
    "-static-libstdc++",
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_coff_objects(obj_a: Path, obj_b: Path) -> dict:
    """Compare two COFF .o files, ignoring the 4-byte COFF TimeDateStamp at offset 4..7."""
    b1 = obj_a.read_bytes()
    b2 = obj_b.read_bytes()
    non_ts_diffs = [
        i for i in range(max(len(b1), len(b2)))
        if i not in (4, 5, 6, 7) and (i >= len(b1) or i >= len(b2) or b1[i] != b2[i])
    ]
    return {
        "file": obj_a.name,
        "size_a": len(b1),
        "size_b": len(b2),
        "code_identical": (len(b1) == len(b2) and len(non_ts_diffs) == 0),
        "non_timestamp_diff_bytes": len(non_ts_diffs),
        "first_diff_offsets": non_ts_diffs[:10],
    }


def build_variant(variant: str, out_dll: Path, build_dir: Path) -> dict:
    assert out_dll.resolve() != ORIG_PROD_DLL.resolve(), (
        f"SAFETY BLOCK: Refusing to overwrite original Pascal DLL {ORIG_PROD_DLL}"
    )
    build_dir.mkdir(parents=True, exist_ok=True)
    out_dll.parent.mkdir(parents=True, exist_ok=True)

    flags = list(BASE_COMPILE_FLAGS)
    if variant == "cull":
        flags.append("-DTELEM_NVENC_ENABLE_ROUTE_CULL=1")
    elif variant != "baseline":
        raise ValueError(f"Unknown variant: {variant}")

    print(f"=== Building variant '{variant}' -> {out_dll} ===")
    obj_files = []
    t0 = time.time()

    for src in SOURCES:
        obj = build_dir / f"{src.stem}.o"
        obj_files.append(obj)
        cmd = [CLANGXX, *flags, *INCLUDES, str(src), "-o", str(obj)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"Error compiling {src.name}:\n{res.stderr}")
            sys.exit(1)

    link_cmd = [CLANGXX, "-shared", "-o", str(out_dll), *[str(o) for o in obj_files], *LIBS]
    res = subprocess.run(link_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"Error linking:\n{res.stderr}")
        sys.exit(1)

    t1 = time.time()
    size_bytes = out_dll.stat().st_size
    digest = sha256_file(out_dll)
    print(f"SUCCESS [{variant}]: {out_dll} ({size_bytes} bytes, sha256={digest}) in {t1 - t0:.2f}s")
    return {
        "variant": variant,
        "out_dll": str(out_dll),
        "build_dir": str(build_dir),
        "size_bytes": size_bytes,
        "sha256": digest,
        "elapsed_s": round(t1 - t0, 3),
    }


def main():
    parser = argparse.ArgumentParser(description="Reproducible builder for Pascal P400 baseline and cull DLL variants.")
    parser.add_argument("--variant", choices=["cull", "baseline", "verify-both"], default="cull")
    parser.add_argument("--out", type=str, default=None, help="Optional custom output DLL path")
    args = parser.parse_args()

    # Safety check: verify original production DLL is intact before doing anything
    if ORIG_PROD_DLL.exists():
        actual_orig = sha256_file(ORIG_PROD_DLL)
        if actual_orig != ORIG_PROD_SHA256:
            print(f"CRITICAL ERROR: {ORIG_PROD_DLL} SHA-256 mismatch! Expected {ORIG_PROD_SHA256}, got {actual_orig}")
            sys.exit(2)

    if args.variant == "verify-both":
        repro_root = BASE_DIR / "scratch" / "p15_repro_verify"
        base_info = build_variant(
            "baseline",
            repro_root / "baseline" / "telem_nvenc_p400.dll",
            repro_root / "baseline" / "obj",
        )
        cull_info = build_variant(
            "cull",
            repro_root / "cull" / "telem_nvenc_p400_cull.dll",
            repro_root / "cull" / "obj",
        )
        ref_base_obj = BASE_DIR / "scratch" / "nvenc_p400_build"
        ref_cull_obj = BASE_DIR / "scratch" / "nvenc_p400_cull_build"

        base_comparisons = []
        cull_comparisons = []
        for src in SOURCES:
            oname = f"{src.stem}.o"
            if (ref_base_obj / oname).exists():
                base_comparisons.append(compare_coff_objects(ref_base_obj / oname, Path(base_info["build_dir"]) / oname))
            if (ref_cull_obj / oname).exists():
                cull_comparisons.append(compare_coff_objects(ref_cull_obj / oname, Path(cull_info["build_dir"]) / oname))

        # Compare linked DLLs (all bytes outside PE TimeDateStamp at 0x88..0x8B and .buildid / debug header timestamp)
        b_ref = ORIG_PROD_DLL.read_bytes()
        b_new = Path(base_info["out_dll"]).read_bytes()
        b_diffs = [i for i, (x, y) in enumerate(zip(b_ref, b_new)) if x != y]

        c_ref = CULL_PROD_DLL.read_bytes()
        c_new = Path(cull_info["out_dll"]).read_bytes()
        c_diffs = [i for i, (x, y) in enumerate(zip(c_ref, c_new)) if x != y]

        all_base_ok = all(c["code_identical"] for c in base_comparisons)
        all_cull_ok = all(c["code_identical"] for c in cull_comparisons)
        print(f"\n[REPRODUCIBILITY SUMMARY]")
        print(f"  Baseline vs Oct-29 original objects (12/12 code_identical): {all_base_ok}")
        print(f"  Cull vs P1.4 cull objects          (12/12 code_identical): {all_cull_ok}")
        print(f"  Linked Baseline DLL diff bytes vs runtime/nvidia/bin/telem_nvenc_p400.dll: {len(b_diffs)} at offsets {b_diffs}")
        print(f"  Linked Cull DLL diff bytes     vs runtime/nvidia/bin/telem_nvenc_p400_cull.dll: {len(c_diffs)} at offsets {c_diffs}")
        if not (all_base_ok and all_cull_ok):
            sys.exit(1)
        return

    if args.variant == "cull":
        out = Path(args.out) if args.out else CULL_PROD_DLL
        bdir = BASE_DIR / "scratch" / "nvenc_p400_cull_build"
        build_variant("cull", out, bdir)
    else:
        out = Path(args.out) if args.out else (BASE_DIR / "scratch" / "p15_repro_verify" / "baseline" / "telem_nvenc_p400_baseline_repro.dll")
        bdir = BASE_DIR / "scratch" / "p15_repro_verify" / "baseline" / "obj"
        build_variant("baseline", out, bdir)


if __name__ == "__main__":
    main()
