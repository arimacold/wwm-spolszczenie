"""Aktualizacje i kontrola plików samej aplikacji – zawsze z dwóch niezależnych źródeł: GitHub i hosting.

Zasady:
* aktualizację proponujemy do pobrania i instalacji tylko, gdy oba źródła podają tę samą wersję i tę samą sumę,
* gdy się różnią – niczego nie pobieramy,
* gdy odpowiada tylko jedno źródło – zostaje ręczny link do wydań na GitHubie (stały, nie z pobranych danych).
Pliki tłumaczenia mają osobny mechanizm (core/operations) i nie zależą od tego modułu.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import requests

from . import logs
from .core import Cancelled, OperationError, sha256_file
from .operations import is_newer_version, parse_version

HOSTING_URL = "https://instalator.jianghu.pl/"
GITHUB_API = "https://api.github.com/repos/arimacold/wwm-spolszczenie/releases"
GITHUB_DOWNLOADS = "https://github.com/arimacold/wwm-spolszczenie/releases/download/"
MANUAL_PAGE = "https://github.com/arimacold/wwm-spolszczenie/releases/latest"

SETUP = "instalator"       # wersja instalowana
PORTABLE = "przenosna"     # ZIP do rozpakowania
MARKER = "zainstalowana.txt"   # kładzie go tylko instalator (Inno Setup)

_SHA = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
_MAX_SIZE = 300 * 1024 * 1024


@dataclass(frozen=True)
class Asset:
    name: str
    sha256: str
    size: int
    urls: tuple


@dataclass(frozen=True)
class Update:
    state: str                       # current | available | mismatch | unverified | offline
    version: Optional[str] = None
    asset: Optional[Asset] = None
    notes: str = ""


@dataclass
class Integrity:
    state: str                       # ok | changed | mismatch | offline | unpublished
    verified: bool = False           # porównano z obydwoma źródłami
    problems: list = field(default_factory=list)


def _get(session, url: str, timeout: float) -> Optional[requests.Response]:
    try:
        response = (session or requests).get(url, timeout=timeout, headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        return response
    except requests.RequestException as error:
        logs.get().info("Aktualizacje: %s niedostępne (%s)", url.split("?")[0], error)
        return None


def _github_release(session, url: str, timeout: float) -> Optional[dict]:
    """{tag, assets: {nazwa: (sha256, rozmiar, url)}} albo None."""
    response = _get(session, url, timeout)
    if response is None:
        return None
    try:
        data = response.json()
        tag = str(data["tag_name"]).strip()
        assets = {}
        for item in data.get("assets") or []:
            digest = str(item.get("digest") or "")
            if digest.startswith("sha256:") and _SHA.fullmatch(digest[7:]):
                assets[str(item["name"])] = (digest[7:], int(item["size"]), str(item["browser_download_url"]))
        return {"tag": tag, "assets": assets} if parse_version(tag) else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _hosting_info(session, url: str, timeout: float) -> Optional[dict]:
    response = _get(session, url, timeout)
    if response is None:
        return None
    try:
        data = response.json()
        if not parse_version(str(data["wersja"])) or not isinstance(data["pliki"], dict):
            return None
        return data
    except (ValueError, KeyError, TypeError):
        return None


def _agreed_asset(release: dict, info: dict, kind: str, version: str, hosting: str, downloads: str) -> Update:
    """Plik wydania tylko wtedy, gdy GitHub i hosting podają tę samą wersję, nazwę, rozmiar i sumę."""
    if parse_version(release["tag"]) != parse_version(str(info["wersja"])):
        return Update("mismatch", version, notes=f"GitHub: {release['tag']}, serwer: {info['wersja']}")
    try:
        entry = info["pliki"][kind]
        name, sha, size = str(entry["nazwa"]), str(entry["sha256"]).lower(), int(entry["rozmiar"])
        url = str(entry.get("url") or hosting + name)
    except (KeyError, TypeError, ValueError, AttributeError):
        return Update("mismatch", version, notes="Niepełne dane na serwerze")
    published = release["assets"].get(name)
    if not (_NAME.fullmatch(name) and _SHA.fullmatch(sha) and 0 < size <= _MAX_SIZE) or published is None \
            or published[:2] != (sha, size):
        return Update("mismatch", version, notes=f"Sumy pliku {name} na GitHubie i na serwerze są różne")
    urls = tuple(u for u, prefix in ((url, hosting), (published[2], downloads)) if u.startswith(prefix))
    if not urls:
        return Update("mismatch", version, notes="Nieoczekiwany adres pobierania")
    return Update("available", version, Asset(name, sha, size, urls), str(info.get("zmiany") or "")[:600])


def check_update(current: str, kind: str, session=None, hosting: str = HOSTING_URL, api: str = GITHUB_API,
                 downloads: str = GITHUB_DOWNLOADS, timeout: float = 8) -> Update:
    release = _github_release(session, api + "/latest", timeout)
    info = _hosting_info(session, hosting + "aplikacja.json", timeout)
    newer_git = release is not None and is_newer_version(release["tag"], current)
    newer_host = info is not None and is_newer_version(str(info["wersja"]), current)
    if not newer_git and not newer_host:
        return Update("offline" if release is None and info is None else "current")
    version = (release["tag"] if newer_git else str(info["wersja"])).lstrip("vV")
    if release is None or info is None:
        return Update("unverified", version)
    return _agreed_asset(release, info, kind, version, hosting, downloads)


def repair_asset(version: str, kind: str = SETUP, session=None, hosting: str = HOSTING_URL,
                 api: str = GITHUB_API, downloads: str = GITHUB_DOWNLOADS, timeout: float = 10) -> Optional[Asset]:
    """Instalator tej samej wersji do naprawy – również potwierdzony przez oba źródła."""
    release = _github_release(session, f"{api}/tags/{version}", timeout)
    info = _hosting_info(session, f"{hosting}aplikacja-{version}.json", timeout)
    if release is None or info is None or parse_version(release["tag"]) != parse_version(version):
        return None
    return _agreed_asset(release, info, kind, version, hosting, downloads).asset


def download(asset: Asset, folder: Path, progress: Callable[[float], None] = lambda value: None,
             cancelled=None, session=None) -> Path:
    """Pobiera plik (najpierw z hostingu, w razie kłopotu z GitHuba) do pliku tymczasowego i sprawdza go na dysku.
    Niczego, co już leży w folderze, nie nadpisuje ani nie usuwa."""
    folder.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=folder, suffix=".part")
    os.close(handle)
    part = Path(name)
    try:
        for url in asset.urls:
            size = 0
            try:
                with (session or requests).get(url, stream=True, timeout=30) as response:
                    response.raise_for_status()
                    with part.open("wb") as stream:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            if cancelled is not None and cancelled.is_set():
                                raise Cancelled()
                            size += len(chunk)
                            if size > asset.size:
                                break
                            stream.write(chunk)
                            progress(size / asset.size)
            except requests.RequestException as error:
                logs.get().warning("Aktualizacja: nie pobrano z %s (%s)", url, error)
                continue
            if size == asset.size and sha256_file(part) == asset.sha256:
                return _place(part, folder / asset.name, asset.sha256)
            logs.get().warning("Aktualizacja: plik z %s ma inną sumę niż opublikowana – odrzucam", url)
        raise OperationError("Nie udało się pobrać aktualizacji zgodnej z opublikowaną sumą kontrolną.")
    finally:
        part.unlink(missing_ok=True)


def _place(part: Path, target: Path, sha: str) -> Path:
    candidate = target
    for number in range(2, 100):
        if candidate.is_file() and sha256_file(candidate) == sha:
            return candidate
        if not candidate.exists():
            try:
                os.rename(part, candidate)      # na Windows nie nadpisze pliku, który właśnie ktoś utworzył
                return candidate
            except FileExistsError:
                pass
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
    raise OperationError(f"Nie udało się zapisać pliku {target.name} – w folderze jest za dużo jego kopii.")


def setup_name(version: str) -> str:
    return f"WWM-Spolszczenie-Setup-{version}.exe"


def compare_files(folder: Path, files: dict) -> list:
    """Pliki brakujące, zmienione i obce programy/biblioteki w folderze aplikacji."""
    problems = []
    for name, sha in sorted(files.items()):
        path = folder / name
        if not path.is_file():
            problems.append(f"brak: {name}")
        elif sha256_file(path) != sha:
            problems.append(f"zmieniony: {name}")
    known = {name.casefold() for name in files}
    if (folder / MARKER).is_file():          # deinstalator dokłada Inno Setup tylko w wersji instalowanej
        known.add("unins000.exe")
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder).as_posix()
        if path.suffix.lower() in (".exe", ".dll", ".pyd") and relative.casefold() not in known:
            problems.append(f"obcy plik: {relative}")
    return problems


def verify_app(folder: Path, version: str, session=None, hosting: str = HOSTING_URL, api: str = GITHUB_API,
               downloads: str = GITHUB_DOWNLOADS, timeout: float = 10) -> Integrity:
    """Porównuje pliki aplikacji z listą `pliki-<wersja>.json`, której sumę potwierdza wydanie na GitHubie."""
    name = f"pliki-{version}.json"
    release = _github_release(session, f"{api}/tags/{version}", timeout)
    published = release["assets"].get(name) if release else None
    response = _get(session, hosting + name, timeout)
    body = response.content if response is not None else None
    if published is not None and body is not None and hashlib.sha256(body).hexdigest() != published[0]:
        return Integrity("mismatch")
    if body is None and published is not None and published[2].startswith(downloads):
        fallback = _get(session, published[2], timeout)
        if fallback is not None and hashlib.sha256(fallback.content).hexdigest() == published[0]:
            body = fallback.content
    if body is None:     # rozróżniamy brak internetu od wersji bez opublikowanej listy
        return Integrity("unpublished" if release or _get(session, api, timeout) is not None else "offline")
    try:
        files = json.loads(body.decode("utf-8-sig"))["pliki"]
        if not files or not all(isinstance(v, str) and _SHA.fullmatch(v) and ".." not in k and ":" not in k
                                and not k.startswith(("/", "\\")) for k, v in files.items()):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return Integrity("unpublished")
    problems = compare_files(folder, files)
    verified = published is not None and response is not None
    return Integrity("changed" if problems else "ok", verified, problems)
