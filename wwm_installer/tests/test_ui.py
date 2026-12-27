"""Testy dymne okna (Qt offscreen): przepływ instalacji, zmiana nastroju, zamknięcie w trakcie pracy."""
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QWidget

import wwmpl.app as appmod

ORIGINAL_OFFER = appmod.MainWindow.offer_auto_close
import wwmpl.core as core
import wwmpl.operations as operations


@pytest.fixture(scope="session")
def qapp():
    application = QApplication.instance() or QApplication([])
    # Windows offscreen can start with an empty font database.
    if os.name == "nt" and not QFontDatabase.families():
        fonts = Path(os.environ["SystemRoot"]) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf"):
            QFontDatabase.addApplicationFont(str(fonts / name))
        application.setFont(QFont("Segoe UI", 9))
    return application


def pump(cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


@pytest.fixture
def window(qapp, world, server, monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(appmod, "SCREEN_MARGIN", -200)   # wirtualny ekran testowy ma 800 px — udajemy wysoki monitor
    world.publish()
    world.install_game_files("en")
    world.install_game_files("de")
    monkeypatch.setattr(appmod, "find_game_path", lambda platform: str(world.game))
    monkeypatch.setattr(appmod.MainWindow, "show_message", lambda self, *a, **k: None)  # bez blokujących dialogów
    monkeypatch.setattr(appmod.MainWindow, "ask_use_anyway", lambda self, names: False)
    monkeypatch.setattr(appmod.MainWindow, "confirm_story_variant", lambda self: True)
    monkeypatch.setattr(appmod.MainWindow, "offer_auto_close", lambda self: None)
    monkeypatch.setattr(appmod.updates, "check_update", lambda *a, **k: appmod.updates.Update("current"))
    w = appmod.MainWindow(base_url=server)
    w.show()
    assert pump(lambda: w.status is not None)
    yield w
    w.busy = False
    w.closing = False
    w.scene.timer.stop()
    w.hide()
    w.deleteLater()


def test_initial_status_and_buttons(window):
    assert window.status.state == "none"
    assert window.btn_install.isEnabled()
    assert not window.btn_launch.isEnabled() and not window.btn_restore.isEnabled()


def test_german_selection_switches_language(window, world):
    window.seg_language.set_value("de")
    assert window.language == window.seg_language.value == "de"
    assert window.scene.mood.name == "night"
    assert pump(lambda: window.status and window.status.state == "none")
    window.seg_language.set_value("en")
    assert window.scene.mood.name == "day"


def test_tray_is_opt_in_and_off_by_default(window):
    from wwmpl import settings
    assert window.tray is None and not settings.load().get("tray")
    window.request_close()
    assert pump(lambda: not window.isVisible(), 2)


def test_tray_hides_window_instead_of_quitting(window, monkeypatch):
    from wwmpl import settings
    monkeypatch.setattr(appmod.MainWindow, "tray_available", staticmethod(lambda: True))
    window.apply_tray(True)
    try:
        assert settings.load()["tray"] is True
        window.request_close()
        assert pump(lambda: not window.isVisible(), 2)
        window.show_from_tray()
        assert window.isVisible() and window.scene.timer.isActive()
        window.close()                                  # Alt+F4 też tylko chowa
        assert pump(lambda: not window.isVisible(), 2)
        window.leave_tray()
        assert window.tray is None and window.isVisible() and settings.load()["tray"] is False
    finally:
        window.apply_tray(False, save=False)


def test_install_then_restore_through_the_window(window, world):
    window.run_install()
    assert pump(lambda: not window.busy and window.status and window.status.state == "current")
    assert window.scene.mood.name == "dawn"          # po instalacji: świt
    assert window.scene.hero.mode == "celebrate"
    assert world.pkg("en").read_bytes() == world.translated("en", "main")
    assert window.btn_launch.isEnabled() and window.btn_restore.isEnabled()
    window.run_restore()
    assert pump(lambda: not window.busy and window.status and window.status.state == "none")
    assert world.pkg("en").read_bytes() == world.original("en", "main")


def test_closing_during_work_cancels_and_restores(window, world, monkeypatch):
    def slow_install(self, platform):
        self.progress(0.1, "powoli…")
        deadline = time.time() + 10
        while time.time() < deadline:
            self.check_cancelled()
            time.sleep(0.02)

    monkeypatch.setattr(operations.Engine, "install", slow_install)
    window.run_install()
    assert pump(lambda: window.busy and window.detail.text() == "powoli…")
    window.request_close()
    assert window.closing
    assert pump(lambda: not window.busy and not window.isVisible())
    assert world.pkg("en").read_bytes() == world.original("en", "main")


def test_error_path_keeps_window_usable(window, world):
    world.publish(tamper=world.name("en", "main"))       # uszkodzony plik na serwerze = prawdziwy błąd
    window.run_install()
    assert pump(lambda: not window.busy and window.detail.text() == "Operacja nie powiodła się.")
    assert window.btn_install.isEnabled()
    assert window.scene.hero.mode == "patrol"


def test_newer_game_asks_and_declining_cancels(window, world, monkeypatch):
    asked = []
    monkeypatch.setattr(appmod.MainWindow, "ask_use_anyway", lambda self, names: asked.append(names) or False)
    world.pkg("en").write_bytes(b"gra po aktualizacji")
    window.run_install()
    assert pump(lambda: not window.busy and window.detail.text() == "Anulowano operację.")
    assert asked == [[world.name("en", "main")]]
    assert world.pkg("en").read_bytes() == b"gra po aktualizacji"
    assert window.btn_install.isEnabled()


def test_newer_game_asks_and_accepting_installs(window, world, monkeypatch):
    monkeypatch.setattr(appmod.MainWindow, "ask_use_anyway", lambda self, names: True)
    world.pkg("en").write_bytes(b"gra po aktualizacji")
    window.run_install()
    assert pump(lambda: not window.busy and window.detail.text().startswith("Zainstalowano"))
    assert world.pkg("en").read_bytes() == world.translated("en", "main")


def _overlaps(window):
    """Widoczne elementy karty nie mogą na siebie nachodzić (pionowo, w tej samej kolumnie)."""
    ws = [window.lbl_variant, window.variant_picker, window.hint, window.pill, window.badge]
    ws = [w for w in ws if w.isVisible()]
    bad = []
    for a, b in zip(ws, ws[1:]):
        ya = a.mapTo(window, a.rect().bottomLeft()).y()
        yb = b.mapTo(window, b.rect().topLeft()).y()
        if ya > yb + 1:
            bad.append((type(a).__name__, type(b).__name__, ya, yb))
    card = window.badge.parentWidget()
    if window.badge.mapTo(card, window.badge.rect().bottomLeft()).y() > card.height():
        bad.append(("badge poza kartą",))
    return bad


def _inside(window):
    """Wszystkie widoczne widgety muszą mieścić się w oknie i nie wystawać poza kartę/okno."""
    outside = []
    for child in window.scene.findChildren(QWidget):
        if child is window.flyout or not child.isVisible():
            continue
        top_left = child.mapTo(window.scene, child.rect().topLeft())
        right, bottom = top_left.x() + child.width(), top_left.y() + child.height()
        if top_left.x() < 0 or top_left.y() < 0 or right > window.width() + 1 or bottom > window.height() + 1:
            outside.append((type(child).__name__, top_left.x(), top_left.y(), right, bottom))
    return outside


def test_layouts_switch_and_everything_fits(window):
    from wwmpl import settings
    assert window.layout_mode == "tall" and (window.width(), window.height()) == (600, 890) and not _inside(window)
    window.toggle_layout()
    pump(lambda: False, 0.3)
    assert window.layout_mode == "wide" and (window.width(), window.height()) == (880, 760)
    assert not _inside(window), _inside(window)
    assert not _overlaps(window), _overlaps(window)
    assert window.scene.width() == 880 and window.overlay.width() == 880
    rails = window.scene.hero.rails
    assert 0 < rails["title"][0] < rails["title"][1] < 880 and 0 < rails["bar"][0] < rails["bar"][1] < 880
    assert settings.load()["layout"] == "wide"          # wybór jest zapamiętany
    assert window.btn_install.y() == window.btn_launch.y()
    window.toggle_layout()
    pump(lambda: False, 0.3)
    # przyciski ułożone pionowo, pełna szerokość
    assert window.layout_mode == "tall" and window.btn_install.y() < window.btn_launch.y() < window.btn_restore.y()
    assert not _inside(window)
    assert not _overlaps(window), _overlaps(window)


def test_layout_is_restored_on_start(qapp, world, server, monkeypatch, tmp_path):
    from wwmpl import settings
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(appmod, "SCREEN_MARGIN", -200)
    settings.save(layout="wide")
    monkeypatch.setattr(appmod, "find_game_path", lambda platform: None)
    w = appmod.MainWindow(base_url=server)
    w.show()
    pump(lambda: False, 0.3)
    assert (w.width(), w.height()) == (880, 760) and not _inside(w)
    w.scene.timer.stop()
    w.hide()


def test_titlebar_buttons_take_the_press_and_close_works(window):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QPointingDevice
    started = []
    window.titlebar.mousePressEvent = lambda e: started.append(True)   # tak wygląda start przeciągania okna
    for button in (window.titlebar.btn_close, window.titlebar.btn_min, window.titlebar.btn_layout):
        press = QMouseEvent(QEvent.MouseButtonPress, QPointF(5, 5), button.mapToGlobal(QPointF(5, 5)),
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier, QPointingDevice.primaryPointingDevice())
        press.setAccepted(False)
        QApplication.sendEvent(button, press)
        assert press.isAccepted()
    assert not started
    from PySide6.QtTest import QTest
    QTest.mouseClick(window.titlebar.btn_close, Qt.LeftButton, pos=QPointF(8, 8).toPoint())
    assert pump(lambda: not window.isVisible(), 2)


def test_low_screen_falls_back_to_wide(qapp, monkeypatch, tmp_path):
    from wwmpl import settings
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata2"))
    monkeypatch.setattr(appmod, "SCREEN_MARGIN", -200)
    assert appmod.MainWindow.initial_layout() == "tall"                 # domyślnie pionowy
    monkeypatch.setattr(appmod, "SCREEN_MARGIN", 100_000)               # ekran „za niski"
    assert appmod.MainWindow.initial_layout() == "wide"
    settings.save(layout="tall")
    assert appmod.MainWindow.initial_layout() == "wide"                 # zapamiętany pion nie wymusza okna większego niż ekran


def test_hero_acts_and_planting_flag(qapp):
    from PySide6.QtGui import QImage, QPainter, QColor
    from wwmpl.character import CLIPS, Hero
    h = Hero()
    h.set_rails({"title": (20, 400, 100), "bar": (20, 400, 100)})
    img = QImage(300, 150, QImage.Format_ARGB32); img.fill(QColor("black"))
    p = QPainter(img)
    seen = set()
    for i in range(60 * 120):                     # 2 min patrolu: różne scenki, rysowanie bez wyjątków
        h.update(1 / 60)
        if h.act:
            seen.add(h.act)
        if i % 7 == 0:
            h.draw(p, QColor("#2f6f8f"), QColor("#d6403f"), winter=(i // 1800) % 2, summer=(i // 2400) % 2)
        if h.act is None:                         # poza scenką rekwizyty zawsze wracają na miejsce
            assert h.flag_slot == "hand" and h.sword_slot == "back" and h.gourd_slot == "hip"
    assert len(seen) >= 5
    for name in CLIPS:                            # każda scenka i faza skoku daje się narysować
        h._start_action(name)
        for _ in range(int(CLIPS[name].dur * 60) + 2):
            h.update(1 / 60)
            h.draw(p, QColor("#2f6f8f"), QColor("#d6403f"), 1.0, 1.0)
    h._reset_props()
    h.set_mode("celebrate"); h.set_progress(1.0)
    for _ in range(60 * 4):
        h.update(1 / 60)
    assert h.plant_progress() == 1.0 and h.flag_slot == "ground"
    p.end()
    h.set_mode("patrol")
    assert h.plant_progress() == 0.0               # po zmianie trybu flaga wraca do ręki
    for _ in range(60 * 3):
        h.update(1 / 60)
    assert h.flag_slot == "hand" and h.rail == "title"   # samuraj podniósł flagę i wrócił na napis


def test_hero_interrupted_kata_cleans_up_props(qapp):
    from wwmpl.character import Hero
    h = Hero()
    h.set_rails({"title": (20, 400, 100), "bar": (20, 400, 160)})
    h._start_action("kata")
    for _ in range(int(3.9 * 0.5 * 60)):          # w połowie: flaga w ziemi, miecz w dłoni
        h.update(1 / 60)
    assert h.flag_slot == "ground" and h.sword_slot == "hand"
    h.set_mode("bar")
    for _ in range(60 * 3):
        h.update(1 / 60)
    assert h.sword_slot == "back" and h.flag_slot == "hand" and h.rail == "bar"


def test_variant_picker_switches_status_and_is_saved(window, world, monkeypatch):
    from wwmpl import settings
    world.publish_story("0.3.0-beta")
    window.variant_picker.set_value("story")
    assert pump(lambda: window.status and window.status.server_version == "0.3.0-beta")
    assert settings.load()["variant"] == "story"
    assert "Tylko dialogi" in window.hint.text()
    window.run_install()
    assert pump(lambda: not window.busy and window.detail.text().startswith("Zainstalowano"))
    assert world.pkg("en").read_bytes() == world.story[("en", "main")]
    window.variant_picker.set_value("full")
    assert pump(lambda: window.status and window.status.state == "other_variant")
    assert window.btn_launch.isEnabled() and window.btn_install.isEnabled()


def test_story_warning_can_send_user_back_to_full(window, monkeypatch):
    from wwmpl import settings
    asked = []
    monkeypatch.setattr(appmod.MainWindow, "confirm_story_variant", lambda self: asked.append(1) or False)
    window.variant_picker.set_value("story")
    assert asked == [1]
    assert window.variant == "full" and window.variant_picker.value == "full"
    assert settings.load().get("variant") in (None, "full")
    assert "tylko dialogi" in window.variant_picker.tips["story"]


def test_story_variant_is_winter_and_launch_is_summer(window, world, monkeypatch):
    world.publish_story()
    window.variant_picker.set_value("story")
    assert window.scene.mood.name == "winter"
    window.seg_language.set_value("de")
    assert window.scene.mood.name == "winter_night"
    window.seg_language.set_value("en")
    window.variant_picker.set_value("full")
    assert window.scene.mood.name == "day"
    from wwmpl import operations
    monkeypatch.setattr(operations.Engine, "launch", lambda self, path, platform: "patched")
    window.run_launch()
    assert window.scene.mood.name == "summer"
    assert pump(lambda: not window.busy)


def test_farewell_countdown_strikes_and_closes(window, monkeypatch):
    monkeypatch.setattr(appmod.MainWindow, "COUNTDOWN", 1)
    monkeypatch.setattr(appmod.MainWindow, "offer_auto_close", ORIGINAL_OFFER)   # fixture ją wyłącza
    window.offer_auto_close()
    hero = window.scene.hero
    assert hero.mode == "farewell" and window._countdown.isVisible()
    assert "Zamykam za" in window._countdown.caption.text()
    assert pump(lambda: not window.isVisible(), 4)            # cięcie, rozsypanie i zamknięcie okna
    assert hero.fw_strike is not None and window.overlay.shards


def test_farewell_can_be_cancelled(window, monkeypatch):
    monkeypatch.setattr(appmod.MainWindow, "COUNTDOWN", 2)
    monkeypatch.setattr(appmod.MainWindow, "offer_auto_close", ORIGINAL_OFFER)
    window.offer_auto_close()
    window._countdown.btn_keep.clicked.emit()
    assert pump(lambda: window.scene.hero.mode == "patrol", 3)
    pump(lambda: False, 2.5)
    assert window.isVisible()                                 # „Nie zamykaj” – okno zostaje


def test_log_panel_slides_in_and_copies_report(window):
    from PySide6.QtWidgets import QApplication
    from wwmpl import logs
    logs.get().info("TEST-LINIA-123")
    window.toggle_logs()
    assert pump(lambda: window.log_panel.isVisible() and window.log_panel.y() <= window.log_panel.target.y() + 1, 2)
    assert "TEST-LINIA-123" in window.log_panel.view.toPlainText()
    logs.get().info("NOWA-LINIA-NA-ZYWO")
    assert pump(lambda: "NOWA-LINIA-NA-ZYWO" in window.log_panel.view.toPlainText(), 2)
    window.log_panel.copy()
    text = QApplication.clipboard().text()
    assert "Instalator: v" in text and "Folder gry:" in text and "TEST-LINIA-123" in text
    assert window.log_panel.btn_copy.text().startswith("Skopiowano")
    window.toggle_logs()
    assert pump(lambda: not window.log_panel.isVisible(), 2)
    assert not _inside(window)
