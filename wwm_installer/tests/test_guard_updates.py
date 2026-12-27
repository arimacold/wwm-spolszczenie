"""Pilnowanie plików w zasobniku oraz sprawdzanie aktualizacji z dwóch źródeł."""
import functools
import http.server
import json
import threading

import pytest

from wwmpl import updates
from wwmpl.core import OperationError, data_path, payload_path
from wwmpl.guard import CHANGED, HOLD_FILE, REINSTALL, RESTORED, Guard
from wwmpl.operations import Engine

from conftest import sha


def engine(world, server, session, language="en"):
    return Engine(world.game, language, lambda *a: None, base_url=server, session=session)


def settle(guard, world, start=0.0):
    """Dwa przebiegi oddalone o więcej niż czas stabilizacji pliku."""
    first = guard.tick([world.game], now=start)
    return first + guard.tick([world.game], now=start + Guard.STABLE_SECONDS + 1)


def test_guard_restores_only_the_exact_original(world, server, session):
    world.publish()
    world.install_game_files("en")
    engine(world, server, session).install("steam")
    guard = Guard()
    assert settle(guard, world) == []                                   # nasze pliki: tylko kopia zapasowa
    assert world.pkg("en").read_bytes() == world.translated("en", "main")
    world.pkg("en").write_bytes(world.original("en", "main"))           # np. weryfikacja plików gry
    assert guard.tick([world.game], now=100) == []                      # świeża zmiana: czekamy na spokój
    events = guard.tick([world.game], now=110)
    assert [e.kind for e in events] == [RESTORED]
    assert world.pkg("en").read_bytes() == world.translated("en", "main")


def test_guard_never_touches_a_newer_game_file(world, server, session):
    world.publish()
    world.install_game_files("en")
    engine(world, server, session).install("steam")
    guard = Guard()
    settle(guard, world)
    world.pkg("en").write_bytes(b"nowa wersja gry")
    assert [e.kind for e in settle(guard, world, 100)] == [CHANGED]
    assert world.pkg("en").read_bytes() == b"nowa wersja gry"
    assert settle(guard, world, 200) == []                              # zgłaszamy raz


def test_guard_without_copy_asks_to_reinstall(world, server, session):
    world.publish()
    world.install_game_files("en")
    engine(world, server, session).install("steam")
    world.pkg("en").write_bytes(world.original("en", "main"))           # zanim pilnowanie zrobiło kopię
    assert [e.kind for e in settle(Guard(), world)] == [REINSTALL]
    assert world.pkg("en").read_bytes() == world.original("en", "main")


def test_guard_respects_restore_until_next_install(world, server, session):
    world.publish()
    world.install_game_files("en")
    engine(world, server, session).install("steam")
    guard = Guard()
    settle(guard, world)
    assert engine(world, server, session).restore() == []
    assert settle(guard, world, 100) == []
    assert world.pkg("en").read_bytes() == world.original("en", "main")
    engine(world, server, session).install("steam")
    assert not (data_path(world.game, "en") / HOLD_FILE).exists()


def test_guard_stays_off_after_incomplete_restore(world, server, session):
    world.publish()
    world.install_game_files("en")
    applied = engine(world, server, session).install("steam")
    guard = Guard()
    settle(guard, world)
    world.pkg("en").write_bytes(b"zmienione przez gre")
    assert engine(world, server, session).restore()                     # niekompletne: manifest zostaje
    world.pkg("en").write_bytes(world.original("en", "main"))
    assert settle(guard, world, 100) == []
    assert world.pkg("en").read_bytes() == world.original("en", "main")
    assert payload_path(data_path(world.game, "en"), applied.files[world.name("en", "main")]).exists()


def test_guard_restores_launcher_copies(lworld, lserver, session):
    lworld.publish()
    lworld.pkg("en").write_bytes(lworld.original("en", "main"))
    engine(lworld, lserver, session).install("launcher")
    guard = Guard()
    settle(guard, lworld)
    lworld.pkg("en").write_bytes(lworld.original("en", "main"))         # launcher przywrócił oryginał
    assert [e.kind for e in settle(guard, lworld, 100)] == [RESTORED]
    assert lworld.pkg("en").read_bytes() == lworld.translated("en", "main")


# ---------------------------------------------------------------- aktualizacje

class Site:
    """Udaje hosting (/pobierz/) i GitHuba (/api/, /dl/) z jednego katalogu."""

    def __init__(self, root, url):
        self.root, self.url = root, url
        self.hosting, self.api, self.downloads = url + "pobierz/", url + "api", url + "dl/"

    def write(self, path, data: bytes):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def release(self, where, tag, files: dict):
        assets = [{"name": n, "size": len(d), "digest": "sha256:" + sha(d), "browser_download_url": self.downloads + n}
                  for n, d in files.items()]
        self.write(f"api/{where}", json.dumps({"tag_name": tag, "assets": assets}).encode())
        for name, data in files.items():
            self.write(f"dl/{name}", data)

    def host(self, version, name, data: bytes, announced=None):
        self.write(f"pobierz/{name}", data)
        entry = {"nazwa": name, "sha256": announced or sha(data), "rozmiar": len(data), "url": self.hosting + name}
        self.write("pobierz/aplikacja.json", json.dumps({"wersja": version, "pliki": {updates.SETUP: entry}}).encode())

    def check(self, current="2.5.0"):
        return updates.check_update(current, updates.SETUP, hosting=self.hosting, api=self.api,
                                    downloads=self.downloads)

    def verify(self, folder):
        return updates.verify_app(folder, "2.5.0", hosting=self.hosting, api=self.api, downloads=self.downloads)


@pytest.fixture
def site(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a, **k: None
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield Site(root, f"http://127.0.0.1:{httpd.server_address[1]}/")
    httpd.shutdown()


SETUP = "WWM-Spolszczenie-Setup-2.6.0.exe"


def test_update_offered_only_when_both_sources_agree(site, tmp_path):
    assert site.check().state == "offline"
    site.release("latest", "2.6.0", {SETUP: b"nowy instalator"})
    assert site.check().state == "unverified"
    site.host("2.6.0", SETUP, b"nowy instalator")
    result = site.check()
    assert result.state == "available" and result.version == "2.6.0"
    path = updates.download(result.asset, tmp_path / "pobrane")
    assert path.read_bytes() == b"nowy instalator"
    assert site.check("2.6.0").state == "current"


@pytest.mark.parametrize("version,content,announced", [
    ("2.7.0", b"nowy instalator", None),                 # inna wersja na serwerze
    ("2.6.0", b"podmieniony!!!!", None),                 # inny plik na serwerze
    ("2.6.0", b"nowy instalator", "0" * 64),             # inna suma na serwerze
])
def test_update_refused_when_sources_differ(site, version, content, announced):
    site.release("latest", "2.6.0", {SETUP: b"nowy instalator"})
    site.host(version, SETUP, content, announced)
    result = site.check()
    assert result.state == "mismatch" and result.asset is None


def test_download_rejects_swapped_file_and_falls_back(site, tmp_path):
    site.release("latest", "2.6.0", {SETUP: b"nowy instalator"})
    site.host("2.6.0", SETUP, b"nowy instalator")
    asset = site.check().asset
    site.write(f"pobierz/{SETUP}", b"podmieniony plik")          # po ogłoszeniu sum
    assert updates.download(asset, tmp_path / "a").read_bytes() == b"nowy instalator"
    site.write(f"dl/{SETUP}", b"takze zly")
    with pytest.raises(Exception, match="sumą kontrolną"):
        updates.download(asset, tmp_path / "b")
    assert not (tmp_path / "b" / SETUP).exists()


def test_verify_app_files(site, tmp_path):
    app = tmp_path / "app"
    (app / "lib").mkdir(parents=True)
    (app / "a.exe").write_bytes(b"A")
    (app / "lib" / "b.dll").write_bytes(b"B")
    listing = json.dumps({"wersja": "2.5.0", "pliki": {"a.exe": sha(b"A"), "lib/b.dll": sha(b"B")}}).encode()
    assert site.verify(app).state == "offline"
    site.release("tags/2.5.0", "2.5.0", {"pliki-2.5.0.json": listing})
    site.write("pobierz/pliki-2.5.0.json", listing)
    (app / "zainstalowana.txt").write_text("x")
    (app / "unins000.exe").write_bytes(b"u")
    result = site.verify(app)
    assert (result.state, result.verified, result.problems) == ("ok", True, [])
    (app / "lib" / "b.dll").write_bytes(b"podmiana")
    (app / "version.dll").write_bytes(b"obcy")
    result = site.verify(app)
    assert result.state == "changed" and result.problems == ["zmieniony: lib/b.dll", "obcy plik: version.dll"]
    site.write("pobierz/pliki-2.5.0.json", listing.replace(sha(b"B").encode(), sha(b"podmiana").encode()))
    assert site.verify(app).state == "mismatch"
    (app / "lib" / "b.dll").write_bytes(b"B")
    (app / "version.dll").unlink()
    site.write("pobierz/pliki-2.5.0.json", listing)
    (app / "unins001.exe").write_bytes(b"u")
    assert site.verify(app).problems == ["obcy plik: unins001.exe"]
    (app / "zainstalowana.txt").unlink()                                  # przenośna nie ma deinstalatora
    assert site.verify(app).problems == ["obcy plik: unins000.exe", "obcy plik: unins001.exe"]


def test_repair_needs_both_sources(site):
    name = "WWM-Spolszczenie-Setup-2.5.0.exe"

    def repair():
        return updates.repair_asset("2.5.0", hosting=site.hosting, api=site.api, downloads=site.downloads)

    site.release("tags/2.5.0", "2.5.0", {name: b"instalator"})
    assert repair() is None                                               # sam GitHub nie wystarcza
    entry = {"nazwa": name, "sha256": sha(b"inny"), "rozmiar": 4}
    site.write("pobierz/aplikacja-2.5.0.json", json.dumps({"wersja": "2.5.0", "pliki": {updates.SETUP: entry}}).encode())
    assert repair() is None
    entry.update(sha256=sha(b"instalator"), rozmiar=len(b"instalator"))
    site.write("pobierz/aplikacja-2.5.0.json", json.dumps({"wersja": "2.5.0", "pliki": {updates.SETUP: entry}}).encode())
    assert repair().sha256 == sha(b"instalator")


def test_failed_download_keeps_existing_file(site, tmp_path):
    folder = tmp_path / "Pobrane"
    folder.mkdir()
    (folder / SETUP).write_bytes(b"plik uzytkownika")
    broken = updates.Asset(SETUP, "0" * 64, 5, (site.url + "nie-ma",))
    with pytest.raises(Exception):
        updates.download(broken, folder)
    assert [p.name for p in folder.iterdir()] == [SETUP]
    site.write("dl/nowy", b"nowy instalator")
    good = updates.Asset(SETUP, sha(b"nowy instalator"), 15, (site.downloads + "nowy",))
    path = updates.download(good, folder)
    assert path.name != SETUP and path.read_bytes() == b"nowy instalator"
    assert (folder / SETUP).read_bytes() == b"plik uzytkownika"


def test_guard_leaves_accepted_newer_file_alone(world, server, session):
    world.publish()
    world.install_game_files("en")
    world.pkg("en").write_bytes(b"nowsza gra")                            # użytkownik wybiera „Użyj mimo to”
    Engine(world.game, "en", lambda *a: None, base_url=server, session=session, confirm=lambda names: True).install("steam")
    guard = Guard()
    settle(guard, world)
    world.pkg("en").write_bytes(b"nowsza gra")
    assert [e.kind for e in settle(guard, world, 100)] == [REINSTALL]
    assert world.pkg("en").read_bytes() == b"nowsza gra"


def test_second_language_is_not_treated_as_legacy_install(world, server, session):
    world.publish()
    world.install_game_files("en")
    world.install_game_files("de")
    engine(world, server, session).install("steam")
    engine(world, server, session, "de").install("steam")
    engine(world, server, session, "de").restore()
    world.pkg("de").write_bytes(b"nowsza gra DE")
    with pytest.raises(OperationError):
        engine(world, server, session, "de").install("steam")
    assert world.pkg("de").read_bytes() == b"nowsza gra DE"
