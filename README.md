# Where Winds Meet – Instalator spolszczenia (wersja 2.0)

## Instalator 2.5.0

Pobierz ze strony [instalator.jianghu.pl](https://instalator.jianghu.pl/) albo z [wydań na GitHubie](https://github.com/arimacold/wwm-spolszczenie/releases/latest) jedną z dwóch wersji:

- **Instalowana** – `WWM-Spolszczenie-Setup-2.5.0.exe`: dla bieżącego użytkownika, bez uprawnień administratora, wybór folderu, skrót w menu Start, aktualizacja jednym przyciskiem. Ponownie uruchomiony instalator proponuje aktualizację, naprawę albo odinstalowanie.
- **Przenośna** – `WWM-Spolszczenie-Przenosna-2.5.0.zip`: rozpakuj i uruchom, bez instalowania.

Instalator nie jest podpisany cyfrowo, więc Windows może pokazać ostrzeżenie SmartScreen („Więcej informacji” → „Uruchom mimo to”).

**Zasobnik jest opcjonalny i domyślnie wyłączony.** Po włączeniu w ustawieniach (koło zębate) zamknięcie okna chowa aplikację przy zegarze, a ona przywraca tłumaczenie, gdy gra wgra z powrotem oryginalny plik – nigdy na nowszą wersję gry. Autostart z Windows to osobna zgoda.

Nową wersję aplikacji proponujemy tylko wtedy, gdy GitHub i nasz serwer podają te same pliki.

## Epic / Launcher (NetEase)

Zamknij grę, wybierz **Epic / Launcher**, wskaż folder gry (np. `wwm_standard`) i kliknij **Zainstaluj**. Wybierz wariant pełny lub fabularny i w grze ustaw ten język, który zastępujesz (**English** albo **Deutsch**).

Instalator zapisuje plik główny i plik `_diff` przed startem gry. Uwzględnia kopie w `LocalData/Patch/HD/oversea/v2/locale` i `Package/HD/oversea/v2/locale`. Oryginały zachowuje do przywrócenia. Po aktualizacji gry instalator ponownie sprawdza pliki. Jeśli pokazuje „Wymaga ponownej instalacji”, zamknij grę i powtórz instalację.

Grę możesz uruchomić ze swojej platformy. Przycisk **Uruchom grę (PL)** otwiera Epic lub rozpoznany launcher NetEase. Jeśli instalator nie znajdzie launchera, poprosi o ręczny start.


Przebudowany instalator: ta sama logika wersji co wcześniej (`version.txt` w repo, `polish_version.txt`
w grze), ale z zabezpieczeniami, kopiami zapasowymi i całkowicie nowym interfejsem (PySide6).



python tools/make_manifest.py --version 1.2.0 --files files --originals files/orginal
```

Skrypt liczy sumy, waliduje manifest tym samym kodem co instalator i zapisuje `files/manifest.json` oraz
`version.txt` (zawsze zgodne). Pliki > 100 MB: dodaj `--split-mb 90`, a wgraj części (`*.part001`…).
**Oryginały muszą pochodzić z czystej instalacji gry** – ich sumy są wzorcem, po którym instalator poznaje,
że plik gry jest nietknięty.

Po aktualizacji gry hash oryginału się zmienia: wygeneruj manifest ponownie z nowymi oryginałami.
Do tego czasu instalator odmówi pracy na „nieznanej wersji" zamiast psuć pliki.



## Uwagi

- Przy grze w `C:\Program Files` może być potrzebne uruchomienie jako administrator (instalator nie wymusza go sam).
- Instalator zamknięty w trakcie pracy anuluje operację i cofa zmiany.
- Zminimalizowane okno wstrzymuje animacje (zero obciążenia procesora).

## Układ okna i bohater

- Domyślnie okno jest **pionowe (600×830)**. Przycisk w pasku tytułu przełącza na **poziome (880×720)** i z powrotem;
  wybór zapamiętuje `%LOCALAPPDATA%\WWM-Spolszczenie\settings.json`. Na niskim ekranie (wolne miejsce < 870 px)
  instalator sam wybiera układ poziomy. Przełączanie jest zablokowane w trakcie instalacji.
- Samuraj nosi biało-czerwoną flagę: macha nią, kręci, kłania się i tnie mieczem podczas postoju na napisie,
  a po udanej instalacji wbija ją w koniec paska postępu.
- Podgląd klatek bohatera: `python tests/hero_sheet.py /tmp/hero.png`.
