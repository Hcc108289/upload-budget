"""Local startup and optional per-folder setup. --check never installs or downloads."""
from __future__ import annotations
import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
# Embeddable CPython's ._pth intentionally omits the script directory.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
ENV = ROOT / ".upload-env"
LOCAL = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
MINIMUM = {"Pillow": ((12, 1), (14, 0)), "pypdf": ((6, 21), (7, 0))}
CORE = ("Pillow==13.0.0", "pypdf==6.21.4")
OPTIONAL = "pypdfium2==5.13.0"


def requirements():
    missing = []
    for package, (lo, hi) in MINIMUM.items():
        try:
            version = metadata.version(package)
            numbers = tuple(map(int, version.split(".")[:2]))
            if not lo <= numbers < hi:
                raise ValueError(version)
            if package == "Pillow":
                from PIL import Image, ImageOps
                Image.new("RGB", (8, 8)).save(io.BytesIO(), "JPEG")
            else:
                from pypdf import PdfReader, PdfWriter
            print(f"[OK] {package} {version}")
        except (ImportError, OSError, ValueError, metadata.PackageNotFoundError):
            print(f"[缺失或不兼容] {package}")
            missing.append(package)
    return missing


def configure(core_missing):
    if not LOCAL.exists():
        if ENV.exists():
            raise RuntimeError(".upload-env 已存在但不可用。请将压缩包另外完整解压到新文件夹。")
        print("正在建立本文件夹专用环境，不改系统 Python。", flush=True)
        subprocess.run([sys.executable, "-B", "-m", "venv", str(ENV)], check=True)
    pip = [str(LOCAL), "-m", "pip", "--isolated", "--disable-pip-version-check",
           "install", "--no-user", "--no-input", "--no-cache-dir", "--only-binary=:all:",
           "--index-url", "https://pypi.org/simple"]
    # A newly created venv has no access to dependencies from the parent interpreter.
    if core_missing or not same_env():
        subprocess.run(pip + list(CORE), check=True)
    if not shutil.which("pdftoppm"):
        if subprocess.run(pip + [OPTIONAL]).returncode:
            print("未能配置可选 PDF 预览，体积检查与压缩仍可使用。")
    return subprocess.call([str(LOCAL), "-X", "utf8", "-B", str(ROOT/"start.py"), "--run"])


def same_env():
    return Path(sys.prefix).resolve() == ENV.resolve()


def smoke():
    # No web access, no input paths, no virtual environment changes.
    import launcher
    from pypdf import PdfReader
    from http.server import ThreadingHTTPServer
    with ThreadingHTTPServer(("127.0.0.1", 0), launcher.Handler):
        print("[OK] 本机端口可用")
    samples = ROOT/"qa"/"samples"
    files = [{"name":p.name, "data":p.read_bytes()} for p in sorted(samples.glob("*")) if p.suffix.lower() in (".pdf",".jpg")]
    if len(files) != 3:
        raise RuntimeError("请完整解压，包括 qa/samples 下的三份合成样例。")
    with tempfile.TemporaryDirectory(prefix="upload-check-") as td:
        r = launcher.solve(files, 2_000_000, 3_000_000, Path(td))
        if not r.get("ok") or not r.get("verified"):
            raise RuntimeError("三件样例未能达到预算。请核对版本或重新解压。")
        zipped = next(Path(td).glob("*/materials.zip"))
        with ZipFile(zipped) as z:
            if z.testzip() or z.namelist() != [i["name"] for i in files]:
                raise RuntimeError("导出 ZIP 校验失败。")
            out = [z.read(i["name"]) for i in files]
            if sum(map(len,out)) > 3_000_000 or max(map(len,out)) > 2_000_000 or out[0]!=files[0]["data"] or out[2]!=files[2]["data"]:
                raise RuntimeError("材料字节检查不通过。")
            if len(PdfReader(io.BytesIO(out[1])).pages) != 2:
                raise RuntimeError("证书页数异常。")
        print(f'[OK] 三份样例 → {sum(map(len,out)):,} 字节，ZIP 复核通过；简历与照片逐字节不变。')
        if r["files"][1].get("preview"):
            print("[OK] PDF 预览可用")
        else:
            print("[提示] 无 PDF 对照图。请自行打开导出件检查细节。")
        too_small = launcher.solve(files[:1], 1_000, 1_000, Path(td))
        if too_small.get("ok") or too_small.get("zip"):
            raise RuntimeError("未拒绝无法达成的预算。")
        print("[OK] 不可达预算拒绝导出")
        launcher.JOBS.clear()
    print("[PASS] 自检通过。双击 Start.cmd 开始使用。")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shared", action="store_true", help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ready", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--check", action="store_true", help="offline diagnostics only")
    mode.add_argument("--no-open", action="store_true", help="start without opening a browser or installing")
    mode.add_argument("--setup", action="store_true", help="ask before a per-folder dependency install")
    mode.add_argument("--run", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if sys.version_info < (3, 11):
        print("需要 Python 3.11 或更新版本。https://www.python.org/downloads/windows/")
        return 2
    if not options.shared and LOCAL.exists() and not same_env():
        return subprocess.call([str(LOCAL), "-X", "utf8", "-B", str(ROOT/"start.py"), *sys.argv[1:]])
    for f in ["local-ui.html","launcher.py","pdf_core.py","image_core.py","budget_core.py","preview_pdf.py"]:
        if not (ROOT/f).is_file():
            print(f"缺少 {f}，请先完整解压。")
            return 2
    print(f"上传材料体积检查器 v0.1.1 | Python {sys.version.split()[0]}")
    missing = requirements()
    from importlib.util import find_spec
    preview = bool(shutil.which("pdftoppm") or find_spec("pypdfium2"))
    if options.ready:
        if not missing:
            import launcher, image_core, budget_core, pdf_core
        return 2 if missing else 0
    if options.setup and not options.shared and (missing or not preview):
        if missing:
            print("首次使用需要本机安装 Pillow 和 pypdf。可选 PDF 预览由 pypdfium2 提供。")
        else:
            print("核心依赖已具备。可选安装 PDF 对照图；跳过仍能检查和压缩。")
        print("确认后才会从 PyPI 下载依赖，写入解压目录下的 .upload-env，不改系统设置。")
        if input("现在配置吗？输入 Y 再回车确认，其他键跳过 [y/N]：").strip().lower() in ("y","yes"):
            return configure(bool(missing))
    if missing:
        print("尚不能运行，请双击 Start.cmd 按提示配置，或参照 README 手动安装。")
        return 2
    if options.check:
        return smoke()
    if not preview:
        print("未启用 PDF 预览，请下载后打开 PDF 检查。")
    print("浏览器打开后保留该窗口；下载后按 Ctrl+C 退出。", flush=True)
    import launcher
    sys.argv = ["launcher.py"] + (["--no-open"] if options.no_open else [])
    launcher.main()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (RuntimeError, OSError, EOFError, ImportError, subprocess.SubprocessError, StopIteration) as error:
        print(f"未完成：{error}\n请完整解压到可写目录，检查 Python 与依赖。详见 README.md。")
        sys.exit(2)
