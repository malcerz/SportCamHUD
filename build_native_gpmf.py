import os
import sys
import subprocess
from pathlib import Path
import pybind11

def build(out_dir=None, experimental_gpsfix_filter=False):
    """Build telem_gpmf_native.pyd from src/native/common/gpmf into OUT_DIR.

    OUT_DIR defaults to build/native_gpmf (never the runtime tree): copy the verified binary to
    runtime/common/telemetry/gpmf and update runtime/runtime_manifest.json as a separate, explicit step.

    The standard build has the production speed logic (speed3d, else speed2d; no GPSFix filter).
    ``experimental_gpsfix_filter=True`` (CLI: ``--experimental-gpsfix-filter``) defines
    TELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER for an unvalidated test module; it goes to
    build/native_gpmf_gpsfix_experimental by default and may never be written below runtime/.
    """
    root = Path(__file__).resolve().parent
    default_dir = "native_gpmf_gpsfix_experimental" if experimental_gpsfix_filter else "native_gpmf"
    out_dir = Path(out_dir).resolve() if out_dir else root / "build" / default_dir
    if experimental_gpsfix_filter and (root / "runtime").resolve() in (out_dir, *out_dir.parents):
        raise SystemExit("Refusing to write the experimental GPSFix module into the runtime tree: " + str(out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    src_dir = root / "src" / "native" / "common" / "gpmf"
    vcvars = r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
    if not os.path.exists(vcvars):
        # Check standard Community/Professional locations
        for edition in ["BuildTools", "Community", "Professional", "Enterprise"]:
            p = rf"C:\Program Files\Microsoft Visual Studio\2022\{edition}\VC\Auxiliary\Build\vcvars64.bat"
            if os.path.exists(p):
                vcvars = p
                break

    py_inc = os.path.join(sys.base_prefix, "Include")
    py_lib = os.path.join(sys.base_prefix, "libs")
    pybind_inc = pybind11.get_include()
    gpmf_inc = str(root / "third_party" / "gpmf-parser")

    out_pyd = str(out_dir / "telem_gpmf_native.pyd")
    src_bindings = str(src_dir / "gpmf_bindings.cpp")
    src_extractor = str(src_dir / "gpmf_extractor.cpp")
    src_parser = str(root / "third_party" / "gpmf-parser" / "GPMF_parser.c")
    src_utils = str(root / "third_party" / "gpmf-parser" / "GPMF_utils.c")
    src_mp4reader = str(root / "third_party" / "gpmf-parser" / "demo" / "GPMF_mp4reader.c")

    define_flag = "/DTELEM_GPMF_EXPERIMENTAL_GPSFIX_FILTER " if experimental_gpsfix_filter else ""
    cmd = (
        f'"{vcvars}" && cl /O2 /std:c++17 /EHsc /MD /LD {define_flag}'
        f'/I"{gpmf_inc}" /I"{py_inc}" /I"{pybind_inc}" '
        f'/Fe"{out_pyd}" /Fo"{out_dir}\\\\" '
        f'"{src_bindings}" "{src_extractor}" "{src_parser}" "{src_utils}" "{src_mp4reader}" '
        f'/link /LIBPATH:"{py_lib}"'
    )
    print(f"Building {out_pyd}...")
    res = subprocess.run(f'cmd.exe /c "{cmd}"', shell=True, capture_output=True, text=True, cwd=str(out_dir))
    print("STDOUT:\n", res.stdout)
    if res.stderr:
        print("STDERR:\n", res.stderr)
    if res.returncode != 0:
        raise RuntimeError(f"Compilation failed with exit code {res.returncode}")
    print("Build successful!")

if __name__ == "__main__":
    _args = sys.argv[1:]
    _experimental = "--experimental-gpsfix-filter" in _args
    _paths = [a for a in _args if a != "--experimental-gpsfix-filter"]
    build(_paths[0] if _paths else None, experimental_gpsfix_filter=_experimental)
