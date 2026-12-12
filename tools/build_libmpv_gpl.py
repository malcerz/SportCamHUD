"""Build a self-contained Windows x64 libmpv candidate from pinned archives."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path


HERE = Path(__file__).resolve().parent
LOCK = HERE / "libmpv_gpl_sources.lock.json"
REQUIRED_API = """
mpv_client_api_version mpv_create mpv_create_client mpv_create_weak_client
mpv_client_name mpv_initialize mpv_destroy mpv_terminate_destroy mpv_load_config_file
mpv_get_time_us mpv_set_option mpv_set_option_string mpv_command mpv_command_string
mpv_command_async mpv_command_node mpv_command_node_async mpv_abort_async_command
mpv_set_property mpv_set_property_string mpv_set_property_async mpv_get_property
mpv_get_property_string mpv_get_property_osd_string mpv_get_property_async
mpv_observe_property mpv_unobserve_property mpv_event_name mpv_event_to_node
mpv_error_string mpv_request_event mpv_request_log_messages mpv_wait_event mpv_wakeup
mpv_set_wakeup_callback mpv_stream_cb_add_ro mpv_free mpv_free_node_contents
mpv_render_context_create mpv_render_context_set_parameter mpv_render_context_get_info
mpv_render_context_set_update_callback mpv_render_context_update mpv_render_context_render
mpv_render_context_report_swap mpv_render_context_free
""".split()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, data) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


class Build:
    def __init__(self, args):
        self.args = args
        self.root = args.work.resolve()
        if self.root.drive.upper() == os.environ.get("SystemDrive", "C:").upper():
            raise ValueError("Choose a build directory on a separate disk")
        if HERE.parent == self.root or HERE.parent in self.root.parents:
            raise ValueError("Choose a build directory outside the repository")
        self.pins = json.loads(LOCK.read_bytes())
        self.root.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.root).free < 8 * 1024**3:
            raise ValueError("At least 8 GiB of free space is required")
        for folder in ("archives", "src", "logs", "tmp", "build", "state", "prefix/lib/pkgconfig"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.prefix = self.root / "prefix"
        self.pc = self.prefix / "lib/pkgconfig"
        self.stage = ""
        self.env = os.environ.copy()
        for name in ("CC", "CXX", "CFLAGS", "CPPFLAGS", "CXXFLAGS", "LDFLAGS", "PKG_CONFIG_PATH",
                     "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH",
                     "PYTHONPATH", "PYTHONHOME"):
            self.env.pop(name, None)
        self.env.update({key: str(self.root / "tmp") for key in ("TMP", "TEMP", "TMPDIR")})
        self.env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
                        SOURCE_DATE_EPOCH="1786154400", PKG_CONFIG_LIBDIR=self.msys_path(self.pc))

    @staticmethod
    def msys_path(path: Path) -> str:
        return f"/{path.drive[0].lower()}{path.as_posix()[2:]}"

    def run(self, *command, cwd=None, env=None) -> None:
        argv = [str(arg) for arg in command]
        if not self.stage:
            subprocess.run(argv, cwd=cwd, env=env or self.env, check=True)
            return
        log = self.root / "logs" / f"{self.stage}.log"
        with log.open("ab", buffering=0) as stream:
            stream.write((json.dumps({"cwd": str(cwd), "argv": argv}) + "\n").encode())
            subprocess.run(argv, cwd=cwd, env=env or self.env, check=True,
                           stdout=stream, stderr=subprocess.STDOUT)

    def archive(self, pin) -> Path:
        name = pin["archive"]
        local = self.root / "archives" / name
        for path in (local, *(directory / name for directory in self.args.archives)):
            if path.is_file():
                if digest(path) != pin["sha256"]:
                    raise ValueError(f"SHA-256 mismatch: {path}")
                return path
        if self.args.offline:
            raise FileNotFoundError(f"Missing offline archive: {name}")
        temporary = local.with_suffix(".download")
        with urllib.request.urlopen(pin["url"], timeout=120) as response, temporary.open("wb") as stream:
            shutil.copyfileobj(response, stream)
        if digest(temporary) != pin["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {pin['url']}")
        temporary.replace(local)
        return local

    def unpack(self, key: str) -> Path:
        pin = self.pins["components"][key]
        marker = self.root / "src" / f".{key}.sha256"
        src = self.root / "src" / pin["dir"]
        archive = self.archive(pin)
        if not src.is_dir() or not marker.is_file() or marker.read_text() != pin["sha256"]:
            self.run(Path(self.env["SYSTEMROOT"]) / "System32/tar.exe",
                     "-xf", archive, "-C", self.root / "src")
            if not src.is_dir():
                raise ValueError(f"Missing extracted directory: {src}")
            marker.write_text(pin["sha256"], encoding="ascii")
        return src

    def prepare_tools(self) -> None:
        base = self.args.l3_tools or self.root / "toolchain"
        if self.args.l3_tools:
            for key, pin in self.pins["tools"].items():
                self.archive(pin)
                if key in {"llvm", "nasm", "meson", "ninja"}:
                    marker = base / pin["dir"] / ".extracted_from"
                    if marker.read_text().strip() != pin["sha256"]:
                        raise ValueError(f"Unexpected L3 tool provenance: {marker}")
        else:
            base.mkdir(exist_ok=True)
            for key, pin in self.pins["tools"].items():
                archive = self.archive(pin)
                marker = base / f".{key}.sha256"
                if marker.exists() and marker.read_text() == pin["sha256"]:
                    continue
                destination = base / pin["unpack"] if pin.get("unpack") else base
                destination.mkdir(exist_ok=True)
                members = []
                if key == "meson":
                    # The upstream test suite contains Unix-only symlinks. The build tool
                    # requires only its Python entry point and module tree.
                    members = [f"{pin['dir']}/meson.py", f"{pin['dir']}/mesonbuild"]
                self.run(Path(self.env["SYSTEMROOT"]) / "System32/tar.exe",
                         "-xf", archive, "-C", destination, *members)
                marker.write_text(pin["sha256"], encoding="ascii")
        self.llvm = base / "llvm-mingw-20261006-ucrt-x86_64/bin"
        self.cc = self.llvm / "x86_64-w64-mingw32-clang.exe"
        self.cxx = self.llvm / "x86_64-w64-mingw32-clang++.exe"
        self.msys = base / "msys64/usr/bin"
        ninja_dir = self.pins["tools"]["ninja"]["dir"] if self.args.l3_tools else "ninja"
        self.ninja = base / ninja_dir / "ninja.exe"
        self.cmake = base / "cmake-4.4.2-windows-x86_64/bin/cmake.exe"
        self.meson = (sys.executable, base / self.pins["tools"]["meson"]["dir"] / "meson.py")
        self.env["PATH"] = os.pathsep.join(map(str, (
            self.llvm, self.ninja.parent, base / self.pins["tools"]["nasm"]["dir"], Path(sys.executable).parent,
            Path(self.env["SYSTEMROOT"]) / "System32", self.env["SYSTEMROOT"],
        )))
        self.native = self.root / "native.ini"
        binaries = {
            "c": self.cc, "cpp": self.cxx, "ar": self.llvm / "llvm-ar.exe",
            "strip": self.llvm / "llvm-strip.exe", "windres": self.llvm / "llvm-windres.exe",
            "pkg-config": self.msys / "pkgconf.exe", "python": Path(sys.executable),
        }
        config = "[binaries]\n" + "".join(f"{key} = '{path.as_posix()}'\n" for key, path in binaries.items())
        config += "\n[built-in options]\nprefer_static = true\n"
        if not self.native.exists() or self.native.read_text() != config:
            self.native.write_text(config, encoding="utf-8")

    def perform(self, name, output, action, *, recipe=None) -> None:
        # A completed stage is valid only for this exact input lock and output.
        checkpoint = self.root / "state" / f"{name}.json"
        state = json.loads(checkpoint.read_bytes()) if checkpoint.exists() else None
        signature = {"lock": digest(LOCK), "output": str(output), "sha256": None}
        if recipe is not None:
            signature["recipe"] = recipe
        if output.is_file():
            signature["sha256"] = digest(output)
            if state == signature:
                print(f"{name}: cached", flush=True)
                return
        self.stage = name
        write_json(checkpoint, {"status": "running"})
        print(f"{name}: building", flush=True)
        try:
            action()
            signature["sha256"] = digest(output)
        except Exception as exc:
            write_json(checkpoint, {"status": "failed", "error": str(exc)})
            raise
        write_json(checkpoint, signature)
        self.stage = ""

    def meson_project(self, key, src, options, *, shared=False):
        build = self.root / "build" / key
        reconfigure = ["--reconfigure"] if (build / "build.ninja").exists() else []
        self.run(*self.meson, "setup", *reconfigure, build, src, "--native-file", self.native,
                 "--prefix", self.prefix, "--libdir", "lib", "--wrap-mode", "nodownload",
                 "--buildtype", "release", "-Dauto_features=disabled",
                 "-Ddefault_library=" + ("shared" if shared else "static"), *options)
        if shared:
            with (self.root / "logs" / "mpv-meson-options.json").open("wb") as stream:
                subprocess.run([*self.meson, "introspect", "--buildoptions", str(build)],
                               env=self.env, stdout=stream, check=True)
        self.run(self.ninja, "-C", build, "-j", self.args.jobs)
        self.run(*self.meson, "install", "-C", build, "--no-rebuild")

    def cmake_project(self, key, src, options):
        build = self.root / "build" / key
        self.run(self.cmake, "-S", src, "-B", build, "-G", "Ninja",
                 f"-DCMAKE_MAKE_PROGRAM={self.ninja.as_posix()}",
                 f"-DCMAKE_C_COMPILER={self.cc.as_posix()}",
                 f"-DCMAKE_CXX_COMPILER={self.cxx.as_posix()}",
                 f"-DCMAKE_INSTALL_PREFIX={self.prefix.as_posix()}", "-DCMAKE_INSTALL_LIBDIR=lib",
                 f"-DPython3_EXECUTABLE={Path(sys.executable).as_posix()}",
                 "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", *options)
        self.run(self.cmake, "--build", build, "-j", self.args.jobs)
        self.run(self.cmake, "--install", build)

    def headers(self, key, source, target, template):
        src = self.unpack(key)
        shutil.copytree(src / source, self.prefix / "include" / target, dirs_exist_ok=True)
        raw = (src / template).read_text(encoding="utf-8")
        text = raw.replace("@@PREFIX@@", self.prefix.as_posix()).replace("@PREFIX@", self.prefix.as_posix())
        (self.pc / template.removesuffix(".in")).write_text(text, encoding="utf-8")

    def ffmpeg(self):
        src = self.unpack("ffmpeg")
        build = self.root / "build/ffmpeg"
        build.mkdir(exist_ok=True)
        env = self.env | {"PATH": self.env["PATH"] + os.pathsep + str(self.msys)}
        self.run(self.msys / "bash.exe", self.msys_path(src / "configure"),
                 f"--prefix={self.prefix.as_posix()}", "--target-os=mingw32", "--arch=x86_64",
                 "--enable-cross-compile", f"--cc={self.cc.as_posix()}", f"--cxx={self.cxx.as_posix()}",
                 "--ar=llvm-ar", "--ranlib=llvm-ranlib", "--nm=llvm-nm", "--strip=llvm-strip",
                 "--pkg-config=pkgconf", "--pkg-config-flags=--static", "--disable-autodetect",
                 "--enable-gpl", "--enable-version3", "--enable-static", "--disable-shared",
                 "--disable-programs", "--disable-doc", "--disable-avdevice", "--disable-network",
                 "--disable-everything", "--enable-protocol=file,pipe",
                 "--enable-demuxer=mov,matroska,avi,mpegts,h264,hevc,av1,obu,aac,wav,mp3,flac",
                 "--enable-decoder=h264,hevc,av1,libdav1d,mpeg4,mpeg2video,mjpeg,prores,dnxhd,vp9,"
                 "h264_cuvid,hevc_cuvid,av1_cuvid,aac,aac_latm,ac3,eac3,alac,flac,opus,mp3,mp2,"
                 "pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_s32be,pcm_f32le,pcm_f32be,"
                 "pcm_f64le,pcm_f64be,pcm_s8,pcm_u8,ass,mov_text",
                 "--enable-parser=h264,hevc,av1,vp9,mpeg4video,mpegvideo,aac,aac_latm,ac3,mpegaudio,opus,flac",
                 "--enable-hwaccel=h264_d3d11va,h264_d3d11va2,h264_dxva2,h264_nvdec,"
                 "hevc_d3d11va,hevc_d3d11va2,hevc_dxva2,hevc_nvdec,"
                 "av1_d3d11va,av1_d3d11va2,av1_dxva2,av1_nvdec",
                 "--enable-bsf=h264_mp4toannexb,hevc_mp4toannexb,av1_frame_merge,vp9_superframe_split,"
                 "aac_adtstoasc,extract_extradata",
                 "--enable-filter=abuffer,abuffersink,buffer,buffersink,aformat,format,aresample,atempo,"
                 "volume,pan,scale,crop,transpose,rotate,hflip,vflip,setsar,setpts,asetpts,"
                 "yadif,bwdif,hwupload,hwdownload,fps,tonemap",
                 "--enable-encoder=png,mjpeg,rawvideo,pcm_s16le,wrapped_avframe",
                 "--enable-muxer=image2,rawvideo,wav,null",
                 "--enable-d3d11va", "--enable-dxva2", "--enable-ffnvcodec", "--enable-cuda",
                 "--enable-cuvid", "--enable-nvdec", "--enable-libdav1d", "--enable-zlib",
                 cwd=build, env=env)
        settings = (build / "ffbuild/config.mak").read_text(encoding="utf-8")
        for component in ("AVFILTER", "MOV_DEMUXER", "AAC_DECODER", "LIBDAV1D_DECODER",
                          "H264_D3D11VA2_HWACCEL", "HEVC_D3D11VA2_HWACCEL", "AV1_D3D11VA2_HWACCEL",
                          "H264_DXVA2_HWACCEL", "HEVC_DXVA2_HWACCEL", "H264_NVDEC_HWACCEL",
                          "HEVC_NVDEC_HWACCEL", "AV1_NVDEC_HWACCEL"):
            if f"CONFIG_{component}=yes\n" not in settings:
                raise ValueError(f"FFmpeg did not enable {component}")
        self.run(self.msys / "make.exe", f"-j{self.args.jobs}", "install", cwd=build, env=env)

    def zlib(self):
        self.cmake_project("zlib", self.unpack("zlib"), [
            "-DZLIB_BUILD_EXAMPLES=OFF", f"-DINSTALL_PKGCONFIG_DIR={self.pc.as_posix()}",
        ])
        shutil.copyfile(self.prefix / "lib/libzlibstatic.a", self.prefix / "lib/libz.a")
        (self.prefix / "lib/libzlib.dll.a").unlink(missing_ok=True)
        (self.prefix / "bin/libzlib.dll").unlink(missing_ok=True)

    def vendor_sources(self, src, directory, dependencies):
        for key, name in dependencies.items():
            shutil.copytree(self.unpack(key), src / directory / name, dirs_exist_ok=True)

    def shaderc(self):
        src = self.unpack("shaderc")
        self.vendor_sources(src, "third_party", {
            "glslang": "glslang", "SPIRV-Tools": "spirv-tools", "SPIRV-Headers": "spirv-headers",
        })
        self.cmake_project("shaderc", src, [
            "-DSHADERC_SKIP_TESTS=ON", "-DSHADERC_SKIP_EXAMPLES=ON",
            "-DSHADERC_SKIP_EXECUTABLES=ON", "-DSHADERC_SKIP_COPYRIGHT_CHECK=ON",
            "-DSHADERC_ENABLE_WERROR_COMPILE=OFF", "-DSPIRV_SKIP_EXECUTABLES=ON",
            "-DENABLE_GLSLANG_BINARIES=OFF",
        ])
        text = (self.pc / "shaderc_combined.pc").read_text(encoding="utf-8")
        text = text.replace("-lshaderc_combined", "-lshaderc_combined -lc++ -lc++abi -lunwind")
        (self.pc / "shaderc.pc").write_text(text, encoding="utf-8")

    def spirv_cross(self):
        self.cmake_project("spirv-cross", self.unpack("SPIRV-Cross"), [
            "-DSPIRV_CROSS_SHARED=OFF", "-DSPIRV_CROSS_CLI=OFF", "-DSPIRV_CROSS_ENABLE_TESTS=OFF",
            "-DSPIRV_CROSS_ENABLE_MSL=OFF", "-DSPIRV_CROSS_ENABLE_CPP=OFF",
            "-DSPIRV_CROSS_ENABLE_REFLECT=OFF",
        ])
        text = (self.pc / "spirv-cross-c.pc").read_text(encoding="utf-8")
        text = text.replace("-lspirv-cross-c", "-lspirv-cross-c -lspirv-cross-hlsl "
                            "-lspirv-cross-glsl -lspirv-cross-core -lc++ -lc++abi -lunwind")
        (self.pc / "spirv-cross-c-shared.pc").write_text(text, encoding="utf-8")

    def placebo(self):
        src = self.unpack("libplacebo")
        self.vendor_sources(src, "3rdparty", {
            "glad": "glad", "jinja": "jinja", "markupsafe": "markupsafe", "fast_float": "fast_float",
            "Vulkan-Headers": "Vulkan-Headers",
        })
        self.meson_project("libplacebo", src, [
            "-Dd3d11=enabled", "-Dopengl=enabled", "-Dshaderc=enabled", "-Ddemos=false",
        ])

    def mpv(self):
        src = self.unpack("mpv")
        version_file = src / "MPV_VERSION"
        version = self.mpv_version() + "\n"
        if version_file.read_text(encoding="ascii") != version:
            version_file.write_text(version, encoding="ascii")
        self.meson_project("mpv", src, [
            "-Dgpl=true", "-Dcplayer=false", "-Dlibmpv=true", "-Dbuild-date=false",
            "-Dd3d11=enabled", "-Dshaderc=enabled", "-Dspirv-cross=enabled",
            "-Dd3d-hwaccel=enabled", "-Dd3d9-hwaccel=enabled", "-Dwasapi=enabled",
            "-Dgl=enabled", "-Dgl-win32=enabled", "-Dplain-gl=enabled",
            "-Dcuda-hwaccel=enabled", "-Dcuda-interop=enabled", "-Dwin32-threads=enabled",
            "-Dzlib=enabled", "-Dgl-dxinterop=enabled", "-Dgl-dxinterop-d3d9=enabled",
        ], shared=True)

    def mpv_version(self):
        revision = self.pins["components"]["mpv"]["commit"]
        return f"0.41.0-920-g{revision[:9]}"

    def build(self):
        self.prepare_tools()
        if self.args.shaders_only:
            self.build_shaders()
            return
        if self.args.fonts_only:
            self.build_fonts()
            return
        lib = self.prefix / "lib"
        self.perform("dav1d", lib / "libdav1d.a", lambda: self.meson_project(
            "dav1d", self.unpack("dav1d"), ["-Denable_tools=false", "-Denable_tests=false"]))
        self.perform("zlib", lib / "libz.a", self.zlib)
        self.perform("ffnvcodec", self.pc / "ffnvcodec.pc", lambda: self.headers(
            "ffnvcodec", "include/ffnvcodec", "ffnvcodec", "ffnvcodec.pc.in"))
        self.perform("ffmpeg", lib / "libavfilter.a", self.ffmpeg)
        if not self.args.ffmpeg_only:
            self.build_fonts()
            self.build_player()

    def build_fonts(self):
        lib = self.prefix / "lib"
        font_projects = [
            ("freetype", lib / "libfreetype.a", ["-Dzlib=system", "-Dharfbuzz=disabled"]),
            ("fribidi", lib / "libfribidi.a", ["-Dbin=false", "-Ddocs=false", "-Dtests=false"]),
            ("harfbuzz", lib / "libharfbuzz.a", [
                "-Dfreetype=enabled", "-Dtests=disabled", "-Dutilities=disabled",
            ]),
            ("libass", lib / "libass.a", ["-Ddirectwrite=enabled", "-Dasm=enabled"]),
        ]
        for key, output, options in font_projects:
            self.perform(key, output, lambda: self.meson_project(key, self.unpack(key), options))

    def build_shaders(self):
        self.perform("spirv-cross", self.pc / "spirv-cross-c-shared.pc", self.spirv_cross)
        self.perform("shaderc", self.pc / "shaderc.pc", self.shaderc)

    def build_player(self):
        self.build_shaders()
        self.perform("libplacebo", self.prefix / "lib/libplacebo.a", self.placebo)
        dll = self.prefix / "bin/libmpv-2.dll"
        self.perform("mpv", dll, self.mpv, recipe=self.mpv_version())
        self.package(dll)

    def audit(self, dll):
        readobj = self.llvm / "llvm-readobj.exe"
        pe = subprocess.check_output(
            [readobj, "--file-headers", "--coff-imports", "--coff-exports", dll],
            env=self.env, text=True, encoding="utf-8",
        )
        (self.root / "logs" / "mpv-pe.txt").write_text(pe, encoding="utf-8")
        exports = set(re.findall(r"^  Name: (mpv_\w+)$", pe, re.MULTILINE))
        missing = set(REQUIRED_API) - exports
        if "IMAGE_FILE_MACHINE_AMD64" not in pe or missing:
            raise ValueError(f"Incorrect PE architecture or missing exports: {sorted(missing)}")
        imports = set(re.findall(r"^  Name: ([\w.-]+\.dll)$", pe, re.MULTILINE | re.IGNORECASE))
        system = Path(self.env["SYSTEMROOT"]) / "System32"
        unknown = {name for name in imports if not (
            name.lower().startswith(("api-ms-win-", "ext-ms-win-")) or (system / name).is_file()
        )}
        if unknown or not imports:
            raise ValueError(f"Unexpected PE imports: {sorted(unknown)}")
        # LOAD_LIBRARY_SEARCH_SYSTEM32 keeps imports out of the app directory and PATH.
        lib = ctypes.CDLL(str(dll), winmode=0x800)
        lib.mpv_client_api_version.restype = ctypes.c_ulong
        api = lib.mpv_client_api_version()
        if api >> 16 != 2:
            raise ValueError(f"Unexpected libmpv API major: {api >> 16}")
        return {"sha256": digest(dll), "bytes": dll.stat().st_size, "client_api": [api >> 16, api & 65535],
                "exports": sorted(exports), "imports": sorted(imports)}

    def package(self, dll):
        out = self.root / "dist"
        out.mkdir(exist_ok=True)
        info = self.audit(dll)
        info["mpv_version"] = "v" + self.mpv_version()
        info["sources_lock_sha256"] = digest(LOCK)
        info["components"] = {key: pin.get("commit", pin.get("version")) for key, pin
                              in self.pins["components"].items()}
        write_json(out / "BUILDINFO.json", info)
        targets = {
            "libmpv-gpl-win64-runtime.zip": [(dll, dll.name)],
            "libmpv-gpl-win64-corresponding-source.zip": [
                (self.archive(pin), "archives/" + pin["archive"])
                for pin in (*self.pins["components"].values(), *self.pins["tools"].values(),
                            *self.pins["toolchain_runtime_sources"])
            ] + [(path, "tools/" + path.name) for path in (Path(__file__), LOCK)]
            + [(self.native, self.native.name)]
            + [(path, "logs/" + path.name) for path in sorted((self.root / "logs").glob("*"))]
            + [(self.root / "build" / path, "configuration/" + path.as_posix()) for path in (
                Path("ffmpeg/ffbuild/config.mak"), Path("ffmpeg/config.h"),
                Path("ffmpeg/config_components.h"), Path("mpv/config.h"),
                Path("mpv/meson-info/intro-buildoptions.json"),
            )],
        }
        licenses = [(self.unpack("mpv") / "LICENSE.GPL", "licenses/mpv-GPL.txt"),
                    (self.unpack("ffmpeg") / "COPYING.GPLv3", "licenses/GPL-3.0.txt")]
        for name, files in targets.items():
            target = out / name
            temporary = target.with_suffix(".tmp")
            with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
                for path, dest in [*files, *licenses,
                                   (out / "BUILDINFO.json", "BUILDINFO.json")]:
                    compression = zipfile.ZIP_STORED if dest.startswith("archives/") else zipfile.ZIP_DEFLATED
                    archive.write(path, dest, compress_type=compression)
                archive.writestr("REBUILD.txt", "Use 64-bit Python 3.11+ on Windows. Extract the "
                                 "entire source archive and run from its root:\n"
                                 "  python tools/build_libmpv_gpl.py --work F:/libmpv-build "
                                 "--archives archives --offline\n")
            temporary.replace(target)
        (out / "SHA256SUMS.txt").write_text(
            "".join(f"{digest(out / name)}  {name}\n" for name in targets), encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--archives", action="append", type=Path, default=[])
    parser.add_argument("--l3-tools", type=Path, help="Reuse the tool installations prepared by L3")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--jobs", type=int, default=min(12, os.cpu_count() or 1))
    part = parser.add_mutually_exclusive_group()
    part.add_argument("--ffmpeg-only", action="store_true")
    part.add_argument("--shaders-only", action="store_true")
    part.add_argument("--fonts-only", action="store_true")
    args = parser.parse_args()
    Build(args).build()


if __name__ == "__main__":
    main()
