#!/usr/bin/env python3
"""Buduje wydanie aplikacji: wersję instalowaną (Setup.exe), przenośną (ZIP), listę plików i aplikacja.json.

    python tools/build_release.py --out ../wydanie --notes OPIS.txt
    python tools/build_release.py --out ../wydanie --skip-nuitka      (ponownie pakuje ostatni build)

Wymaga: requirements.txt, nuitka oraz Inno Setup 6.3 lub nowszego (ISCC.exe).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = "WWM-Spolszczenie"
sys.path.insert(0, str(ROOT))

# Qt dokłada moduły i wtyczki, których aplikacja nie używa (sieć idzie przez requests, rysujemy sami).
UNUSED = (
    "qt6network.dll", "qt6svg.dll", "PySide6/QtNetwork.pyd",
    "PySide6/qt-plugins/tls", "PySide6/qt-plugins/imageformats", "PySide6/qt-plugins/iconengines",
    "PySide6/qt-plugins/styles", "PySide6/qt-plugins/platforms/qdirect2d.dll",
    "PySide6/qt-plugins/platforms/qminimal.dll", "PySide6/qt-plugins/platforms/qoffscreen.dll",
)


def app_version() -> str:
    text = (ROOT / "wwmpl" / "app.py").read_text(encoding="utf-8")
    return re.search(r'^APP_VERSION = "(\d+\.\d+\.\d+)"', text, re.MULTILINE).group(1)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def find_iscc() -> str:
    candidates = [shutil.which("iscc")]
    for base in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("ProgramFiles", "")):
        candidates.append(str(Path(base) / "Inno Setup 6" / "ISCC.exe"))
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise SystemExit("Nie znaleziono Inno Setup 6 (ISCC.exe). Instalacja: winget install JRSoftware.InnoSetup")


def nuitka(version: str, build: Path) -> None:
    # z PYTHONUTF8 Nuitka wywraca się na znakach spoza ASCII w ścieżce projektu (czyta wyjście narzędzi jako UTF-8)
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    subprocess.run([
        sys.executable, "-m", "nuitka", "--standalone", "--assume-yes-for-downloads", "--enable-plugin=pyside6",
        "--windows-console-mode=disable", r"--windows-icon-from-ico=assets\ikona.ico", "--company-name=Arima",
        "--product-name=Where Winds Meet - Instalator spolszczenia",
        "--file-description=Instalator polskiego tlumaczenia Where Winds Meet",
        f"--file-version={version}.0", f"--product-version={version}.0", "--include-package=wwmpl",
        "--nofollow-import-to=pytest,tkinter,unittest,PIL,PySide6.QtNetwork", f"--output-dir={build}",
        f"--output-filename={APP}.exe", "main.py",
    ], cwd=ROOT, env=env, check=True)


def assemble(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    for name in UNUSED:
        path = target / name
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "wydanie")
    parser.add_argument("--notes", type=Path, help="krótki opis zmian pokazywany przy aktualizacji")
    parser.add_argument("--skip-nuitka", action="store_true")
    args = parser.parse_args()

    from wwmpl.updates import HOSTING_URL, PORTABLE, SETUP, compare_files, setup_name

    version = app_version()
    build, out = ROOT / "build", args.out.resolve()
    stamp = build / "wersja.txt"      # z jakiej wersji kodu powstał build\main.dist
    if not args.skip_nuitka:
        stamp.unlink(missing_ok=True)
        nuitka(version, build)
        stamp.write_text(version, encoding="ascii")
    elif not stamp.is_file() or stamp.read_text(encoding="ascii") != version:
        raise SystemExit(f"Ostatni build to nie {version} - uruchom bez --skip-nuitka")
    folder = build / APP
    assemble(build / "main.dist", folder)
    out.mkdir(parents=True, exist_ok=True)

    files = {p.relative_to(folder).as_posix(): sha256(p) for p in sorted(folder.rglob("*")) if p.is_file()}
    listing = out / f"pliki-{version}.json"
    listing.write_text(json.dumps({"wersja": version, "pliki": files}, indent=1), encoding="utf-8")
    assert not compare_files(folder, files)

    portable = out / f"{APP}-Przenosna-{version}.zip"
    with zipfile.ZipFile(portable, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for name in files:
            bundle.write(folder / name, f"{APP}/{name}")

    marker = build / "zainstalowana.txt"
    marker.write_text(f"Wersja instalowana {version}\n", encoding="utf-8")
    subprocess.run([find_iscc(), "/Qp", f"/DAppVersion={version}", f"/DSourceDir={folder}", f"/DOutputDir={out}",
                    f"/DMarkerFile={marker}", str(ROOT / "installer.iss")], cwd=ROOT, check=True)
    setup = out / setup_name(version)

    notes = args.notes.read_text(encoding="utf-8-sig").strip() if args.notes else ""
    entries = {kind: {"nazwa": path.name, "sha256": sha256(path), "rozmiar": path.stat().st_size,
                      "url": HOSTING_URL + path.name}
               for kind, path in ((SETUP, setup), (PORTABLE, portable))}
    info = json.dumps({"wersja": version, "zmiany": notes, "pliki": entries}, ensure_ascii=False, indent=2)
    for name in ("aplikacja.json", f"aplikacja-{version}.json"):    # druga kopia zostaje dla naprawy tej wersji
        (out / name).write_text(info, encoding="utf-8")
    (out / "SHA256.txt").write_text("".join(f"{sha256(p)}  {p.name}\n" for p in (setup, portable, listing)),
                                    encoding="ascii")
    size = sum((folder / n).stat().st_size for n in files) / 1024 / 1024
    print(f"Gotowe {version}: {len(files)} plikow ({size:.0f} MB) w {out}")
    for path in (setup, portable, listing):
        print(f"  {path.name}  {path.stat().st_size / 1024 / 1024:.1f} MB  {sha256(path)}")


if __name__ == "__main__":
    main()
