"""Pilnowanie plików w zasobniku: gdy gra albo launcher przywróci oryginał, wraca zainstalowane tłumaczenie.

Zasada bezpieczeństwa: zapisujemy WYŁĄCZNIE wtedy, gdy plik gry jest bajt w bajt oryginałem, z którego powstało
zainstalowane tłumaczenie. Plik o jakiejkolwiek innej sumie (np. po aktualizacji gry) zostaje nietknięty.
"""
from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import logs
from .core import (LANGUAGES, FileSpec, Journal, OperationError, atomic_copy, data_path, file_hash, game_lock,
                   is_valid_game_path, load_local_manifest, make_writable, matches, payload_path, save_original)

HOLD_FILE = "wstrzymane"       # po „Przywróć” nie nakładamy tłumaczenia z powrotem (do następnej instalacji)

RESTORED = "restored"          # przywróciliśmy tłumaczenie
REINSTALL = "reinstall"        # gra przywróciła oryginał, a nie mamy kopii tłumaczenia
CHANGED = "changed"            # gra ma inną wersję pliku – nic nie robimy


def hold(data: Path) -> None:
    try:
        data.mkdir(parents=True, exist_ok=True)
        (data / HOLD_FILE).write_text("przywrócono oryginał\n", encoding="utf-8")
    except OSError:
        pass


def release(data: Path) -> None:
    try:
        (data / HOLD_FILE).unlink(missing_ok=True)
    except OSError:
        pass


@dataclass(frozen=True)
class Event:
    kind: str
    root: str
    name: str


class Guard:
    STABLE_SECONDS = 3.0      # plik musi tyle „leżeć spokojnie” – nie wchodzimy w trwające pobieranie
    TEMP_SUFFIX = ".wwmpl-nowy"

    def __init__(self):
        self._seen: dict = {}      # ścieżka -> [sygnatura, od kiedy taka, sygnatura już obsłużona]
        self._told: set = set()    # zdarzenia bez zapisu zgłaszamy raz na daną wersję pliku
        self.log = logs.get()

    @staticmethod
    def _signature(target: Path) -> Optional[tuple]:
        try:
            info = target.stat()
        except OSError:
            return None
        return info.st_size, info.st_mtime_ns

    @staticmethod
    def _tracked(root: Path, data: Path, language: str) -> list:
        """[(plik gry, spec, „oryginał” tej instalacji)]."""
        manifest = load_local_manifest(data, language)
        if manifest is None:
            return []
        published = manifest.published or {}
        if manifest.launcher_files is not None:
            return [(root / key, manifest.files[Path(key).name], original, published.get(Path(key).name))
                    for key, original in manifest.launcher_files.items()]
        return [(spec.target(root), spec, spec.original, published.get(spec.name))
                for spec in manifest.files.values()]

    def tick(self, roots, now: Optional[float] = None, stop=None) -> list:
        now = time.monotonic() if now is None else now
        events: list = []
        for root in {Path(r) for r in roots if r and is_valid_game_path(r)}:
            for language in LANGUAGES:
                data = data_path(root, language)
                if not (data / "manifest.json").is_file() or (data / HOLD_FILE).exists():
                    continue
                try:
                    events += self._check(root, data, language, now, stop)
                except (OSError, OperationError) as error:   # plik zajęty albo trwa inna operacja – spróbujemy później
                    self.log.debug("Pilnowanie (%s): %s", root, error)
        return events

    def _due(self, root: Path, data: Path, language: str, now: float) -> list:
        due = []
        for target, spec, original, published in self._tracked(root, data, language):
            signature = self._signature(target)
            if signature is None:
                self._seen.pop(target, None)     # brak pliku: gra pobierze go sama
                continue
            seen = self._seen.get(target)
            if seen is None or seen[0] != signature:
                self._seen[target] = seen = [signature, now, None]
            if seen[2] != signature and now - seen[1] >= self.STABLE_SECONDS:
                due.append((target, spec, original, published, signature))
        return due

    def _check(self, root: Path, data: Path, language: str, now: float, stop) -> list:
        if not self._due(root, data, language, now):
            return []
        events = []
        with game_lock(root):
            # pod blokadą jeszcze raz: druga kopia programu mogła właśnie przywrócić oryginał
            if Journal(root).pending.exists() or (data / HOLD_FILE).exists():
                return []                        # przerwana operacja – najpierw odzyskiwanie w oknie instalatora
            for target, spec, original, published, signature in self._due(root, data, language, now):
                if stop is not None and stop.is_set():
                    break
                event = self._handle(root, data, target, spec, original, published, stop)
                self._seen[target][2] = signature
                if event is None:
                    continue
                events.append(event)
                if event.kind == RESTORED:
                    done = self._signature(target)
                    self._seen[target] = [done, now, done]
        return events

    def _handle(self, root: Path, data: Path, target: Path, spec: FileSpec, original: Optional[str],
                published: Optional[str], stop) -> Optional[Event]:
        digest = file_hash(target)
        payload = payload_path(data, spec)
        if digest == spec.sha256:
            if not matches(payload, spec.sha256):
                atomic_copy(target, payload)     # kopia tłumaczenia na wypadek przywrócenia oryginału
            return None
        # Zapis wyłącznie na oryginał opublikowany dla tego tłumaczenia. Plik zaakceptowany przez „użyj mimo to”
        # (nowsza gra) i instalacje sprzed 2.5.0 (bez tej sumy) tylko zgłaszamy.
        if published is not None and digest == published and matches(payload, spec.sha256):
            save_original(data, target, digest)
            if not self._replace(payload, target, digest, spec.sha256, stop):
                return None
            self.log.info("Pilnowanie: %s wrócił do oryginału – przywrócono tłumaczenie", target)
            return Event(RESTORED, str(root), spec.name)
        known = {value for value in (original, spec.original, published) if value is not None}
        return self._once(REINSTALL if digest in known else CHANGED, root, spec, digest)

    def _replace(self, payload: Path, target: Path, expected: str, sha: str, stop) -> bool:
        """Kopia przygotowana obok, a tuż przed podmianą jeszcze raz sprawdzamy, że plik gry się nie zmienił."""
        temporary = target.with_name(target.name + self.TEMP_SUFFIX)
        try:
            shutil.copyfile(payload, temporary)
            if not matches(temporary, sha):
                return False
            before = self._signature(target)
            if file_hash(target) != expected or self._signature(target) != before \
                    or (stop is not None and stop.is_set()):
                return False
            make_writable(target)
            temporary.replace(target)
            return True
        finally:
            temporary.unlink(missing_ok=True)

    def _once(self, kind: str, root: Path, spec: FileSpec, digest: Optional[str]) -> Optional[Event]:
        key = (kind, str(root), spec.name, digest)
        if key in self._told:
            return None
        self._told.add(key)
        self.log.info("Pilnowanie: %s w %s – %s (bez zmian w plikach)", spec.name, root, kind)
        return Event(kind, str(root), spec.name)
