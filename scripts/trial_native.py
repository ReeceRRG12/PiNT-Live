"""Native evidence for the isolated three-host build trial."""

import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys


def observe():
    """Inline this function in the disposable smoke build. Keep paths local."""
    import ctypes
    import hashlib
    from pathlib import Path
    import platform
    import re
    import ssl
    import struct
    import subprocess
    import sys
    import _hashlib
    import _ssl
    from cryptography.hazmat.backends.openssl.backend import backend
    from cryptography.hazmat.bindings import _rust

    windows = sys.platform == "win32"

    def windows_file(handle):
        buf = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetModuleFileNameW(ctypes.c_void_p(handle), buf, len(buf))
        if not 0 < length < len(buf):
            raise RuntimeError("Cannot identify the loaded DLL")
        return Path(buf.value).resolve(strict=True)

    def python_library():
        if windows:
            return windows_file(sys.dllhandle)
        # dladdr gives the image defining Py_GetVersion, even in a frozen app.
        class Image(ctypes.Structure):
            _fields_ = [("path", ctypes.c_char_p), ("base", ctypes.c_void_p),
                        ("symbol", ctypes.c_char_p), ("address", ctypes.c_void_p)]
        image = Image()
        dladdr = ctypes.CDLL(None).dladdr
        dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(Image)]
        dladdr.restype = ctypes.c_int
        if not dladdr(ctypes.pythonapi.Py_GetVersion, ctypes.byref(image)) or not image.path:
            raise RuntimeError("Cannot identify the Python runtime image")
        return Path(image.path.decode()).resolve(strict=True)

    def pe_imports(data):
        # PE32+ x64 regular and delay import tables. No executable code is run.
        def word(pos):
            return struct.unpack_from("<I", data, pos)[0]

        pe = word(60)
        if data[pe:pe+6] != b"PE\0\0d\x86" or data[pe+24:pe+26] != b"\x0b\x02":
            raise ValueError("Expected Windows x64 PE32+")
        count = struct.unpack_from("<H", data, pe+6)[0]
        if not 0 < count < 100:
            raise ValueError("Invalid section count")
        start = pe + 24 + struct.unpack_from("<H", data, pe+20)[0]
        sections = [struct.unpack_from("<III", data, start+40*i+12) for i in range(count)]

        def offset(rva):
            for first, size, pos in sections:
                if first <= rva < first + size:
                    return pos + rva - first
            raise ValueError("Unmapped import address")

        for index, stride, field in [(1, 20, 12), (13, 32, 4)]:
            if word(pe+24+108) <= index:
                continue
            address = word(pe + 24 + 112 + 8*index)
            if not address:
                continue
            table = offset(address)
            for n in range(512):
                row = table + stride*n
                name = word(row + field)
                if not name:
                    break
                if index == 13 and word(row) != 1:
                    raise ValueError("Unsupported delay import")
                pos = offset(name)
                yield data[pos:data.index(b"\0", pos, pos+256)].decode("ascii")
            else:
                raise ValueError("Unterminated import table")

    def describe(path):
        if not re.fullmatch(r"[A-Za-z0-9_.+-]+", path.name):
            raise RuntimeError("Unexpected native filename")
        data = path.read_bytes()
        if windows:
            imports = pe_imports(data)
        else:
            lines = subprocess.check_output(
                ["/usr/bin/otool", "-L", str(path)], text=True,
                stderr=subprocess.DEVNULL, timeout=15
            ).splitlines()
            imports = (Path(s.strip().split(" (compatibility")[0]).name
                       for s in lines if s.startswith("\t"))
        related = {s for s in imports if re.fullmatch(
            r"lib(?:ssl|crypto)[-._A-Za-z0-9]*\.(?:dll|dylib)", s, re.I)}
        markers = set(re.findall(rb"OpenSSL \d+\.\d+\.\d+[a-z]* +\d{1,2} [A-Za-z]{3} \d{4}", data))
        return {"file": path.name, "sha256": hashlib.sha256(data).hexdigest(),
                "openssl_imports": sorted(related), "dated_text": sorted(s.decode() for s in markers)}

    library = describe(python_library())
    native = {}
    for name, module in [("_ssl", _ssl), ("_hashlib", _hashlib), ("_rust", _rust)]:
        builtin = name in sys.builtin_module_names
        identity = library if builtin else describe(Path(module.__file__).resolve(strict=True))
        native[name] = dict(identity, builtin=builtin)

    loaded = {}
    if windows:
        lookup = ctypes.windll.kernel32.GetModuleHandleW
        lookup.argtypes = [ctypes.c_wchar_p]
        lookup.restype = ctypes.c_void_p
        for name in sorted({d for row in native.values() for d in row["openssl_imports"]}):
            handle = lookup(name)
            loaded[name] = describe(windows_file(handle)) if handle else None
    return {
        "python": platform.python_version(), "arch": platform.machine(),
        "frozen": bool(getattr(sys, "frozen", False)), "libpython": library,
        "ssl": {"text": ssl.OPENSSL_VERSION, "number": hex(ssl.OPENSSL_VERSION_NUMBER)},
        "cryptography": {"text": backend.openssl_version_text(),
                         "number": hex(backend.openssl_version_number())},
        "native": native, "loaded_openssl_dlls": loaded,
    }


def _version(pattern, *args):
    """Return just a version string when the optional host tool exists."""
    try:
        call = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace", timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(pattern, call.stdout)
    return match[1] if match else None


def _sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _toolchain():
    tools = {"python_compiler": platform.python_compiler().strip(),
             "python_executable_sha256": _sha(Path(sys.executable)),
             "host_os": platform.system(), "host_release": platform.release()}
    if sys.platform == "win32":
        # Discover MSVC even when the runner shell is outside a developer prompt.
        tools["windows_version"] = platform.version()
        where = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft Visual Studio/Installer/vswhere.exe"
        vc = None
        if where.is_file():
            try:
                vs = subprocess.check_output(
                    [str(where), "-latest", "-products", "*", "-requires",
                     "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                    timeout=15, stderr=subprocess.DEVNULL, text=True).strip()
                if vs:
                    root = Path(vs) / "VC"
                    version = (root / "Auxiliary/Build/Microsoft.VCToolsVersion.default.txt").read_text().strip()
                    if re.fullmatch(r"[\d.]+", version):
                        tools["msvc_toolset"] = version
                        vc = root / "Tools/MSVC" / version / "bin/Hostx64/x64"
            except (OSError, UnicodeError, subprocess.SubprocessError):
                pass
        for name in ("cl.exe", "link.exe"):
            command = (vc / name) if vc else shutil.which(name)
            tools[name] = _version(r"Version\s+(\d+(?:\.\d+)+)", str(command), "/?") if command else None
    else:
        tools.update(
            macos=platform.mac_ver()[0],
            os_build=_version(r"([0-9A-Za-z]+)", "sw_vers", "-buildVersion"),
            sdk=_version(r"([\d.]+)", "xcrun", "--show-sdk-version"),
            sdk_build=_version(r"([0-9A-Za-z]+)", "xcrun", "--sdk", "macosx", "--show-sdk-build-version"),
            clang=_version(r"clang version ([\d.]+)", "clang", "--version"),
            linker=_version(r"PROJECT:ld-([\d.]+)", "ld", "-v"),
        )
        if platform.machine() == "x86_64":
            tools["rustc"] = _version(r"rustc ([\d.]+)", "rustc", "--version")
            tools["cargo"] = _version(r"cargo ([\d.]+)", "cargo", "--version")
            prefix = os.environ.get("OPENSSL_DIR")
            if not prefix:
                prefix = subprocess.check_output(["brew", "--prefix", "openssl@3"], text=True,
                                                 stderr=subprocess.DEVNULL, timeout=20).strip()
            root = Path(prefix)
            tools["openssl_archives"] = {n: _sha(root / "lib" / n) for n in ("libssl.a", "libcrypto.a")}
            tools["openssl_prefix_version"] = _version(
                r"OpenSSL ([\d.]+[a-z]?)", str(root / "bin/openssl"), "version")
    return tools


def collect(before, after):
    """Compare probe APIs. Native hashes can change during bundling and signing."""
    if before["frozen"] or not after["frozen"]:
        raise ValueError("Expected an installed and a frozen observation")
    for key in ("python", "arch", "ssl", "cryptography"):
        if not before[key] or before[key] != after[key]:
            raise ValueError("Unexpected change in " + key)
    same = {k: v["sha256"] == after["native"][k]["sha256"] for k, v in before["native"].items()}
    return {"before": before, "after": after, "toolchain": _toolchain(),
            "matching_extension_hashes": same}
