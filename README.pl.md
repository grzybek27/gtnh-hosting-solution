🇬🇧 [English](README.md) | 🇵🇱 Polski

# GTNH na Proxmox — serwer GregTech: New Horizons w kontenerze LXC

Instalator w stylu [Proxmox VE Helper Scripts](https://community-scripts.github.io/ProxmoxVE/) plus narzędzie `gtnh` do zarządzania serwerem: aktualizacje jednym poleceniem, mody i configi, które przetrwają aktualizacje, backupy oraz strojona JVM.

**[▶ Wypróbuj demo panelu WWW](https://grzybek27.github.io/gtnh-hosting-solution/demo/)**: działa w przeglądarce na udawanych danych (po angielsku), nic nie trzeba instalować.

## Instalacja

Na hoście Proxmox, jako root:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/grzybek27/gtnh-hosting-solution/main/ct/gtnh.sh)"
```

Skrypty są zbudowane na silniku [community-scripts](https://github.com/community-scripts/ProxmoxVE) (`build.func` z `community-scripts/core`), więc wyglądają i działają jak każdy helper script: menu *Default / Advanced / User Defaults*, wybór storage, sieci, ID kontenera, zapisywanie domyślnych ustawień i tryb nienadzorowany.

Skrypt tworzy nieuprzywilejowany kontener Debian 13 z menedżerem `gtnh`, usługami systemd i panelem WWW. Na końcu wypisuje adres panelu i jednorazowy **kod konfiguracji**.

Otwórz panel i wpisz kod, a uruchomi się **kreator pierwszej konfiguracji**. Nie da się go pominąć i serwer nie wystartuje, dopóki nie zostanie ukończony. Kreator przeprowadza przez:

- konto admina;
- EULA Minecrafta;
- wersję GTNH (stabilne albo, na życzenie, bety);
- RAM;
- nazwę serwera, MOTD, limit graczy, tryb gry i port;
- świat: seed i typ świata albo import istniejącego świata dowolnej wielkości;
- whitelistę i operatorów;
- adres publiczny;
- backupy, automatyczne aktualizacje i RCON.

Potem pobiera paczkę, instaluje Eclipse Temurin (najnowsze LTS wspierane przez paczkę, dla 2.9.x jest to Java 25) i uruchamia serwer. Zgubiony kod? `gtnh setup code` w kontenerze wypisuje nowy.

- **Domyślne ustawienia:** 4 rdzenie, 12 GB RAM, 40 GB dysku, DHCP, tagi `gaming;minecraft`.
- **Bez pytań** (np. z automatyzacji): `mode=default var_ctid=130 var_container_storage=STORAGE var_ram=16384 bash ct/gtnh.sh`. Serwer konfiguruje się potem w kreatorze w panelu.
- **Aktualizacja:** wewnątrz kontenera polecenie `update` (standard community-scripts) wywołuje `gtnh self-update`, `gtnh update` i `gtnh java update`.

Po instalacji: `pct enter <CTID>`, a potem `gtnh`, które otwiera menu.

> GTNH ma domyślnie włączoną whitelistę: `gtnh cmd whitelist add <nick>`.

Silnik pobiera `install/gtnh-install.sh` i `src/` z adresu w `COMMUNITY_SCRIPTS_URL`. `ct/gtnh.sh` ustawia go domyślnie na to repozytorium.

## Zrzuty ekranu

Panel w wersji angielskiej (język przełączasz w panelu bocznym).

| Przegląd | Konsola |
|---|---|
| ![Przegląd](docs/img/overview.png) | ![Konsola](docs/img/console.png) |
| **Mody i configi** | **Paczka klienta** |
| ![Mody i configi](docs/img/mods.png) | ![Paczka klienta](docs/img/client-pack.png) |
| **Aktualizacje** | **Backupy** |
| ![Aktualizacje](docs/img/updates.png) | ![Backupy](docs/img/backups.png) |

**Na telefonie**: wszystkie strony działają od 360 px, a panel instaluje się jak aplikacja (PWA).

![Panel na telefonie: przegląd, konsola i menu](docs/img/mobile.png)

Więcej w [docs/img](docs/img): konfiguracja, pliki, system, użytkownicy i strona logowania.

## Jak to działa

```
/opt/gtnh/
├── releases/<wersja>/   nietknięta paczka serwerowa GTNH (tylko do odczytu)
├── overlay/             ← TWOJE zmiany, nakładane przy każdej przebudowie
│   ├── mods/              dodatkowe mody (.jar)
│   ├── mods-disabled.txt  mody z paczki do wyłączenia (wzorce glob)
│   ├── config/            pliki nadpisujące config/ (cały plik)
│   ├── config-set.txt     pojedyncze klucze: plik|klucz|wartość
│   └── root/              pliki do katalogu głównego (np. server-icon.png)
├── server/              działający serwer: świat, gracze, configi
├── java/<N>/            Temurin JRE per wersja główna
├── backups/             backupy .tar.zst
└── state/               wersja, lista plików zarządzanych, punkt odniesienia configów
```

**Złożenie instancji** (`gtnh update` / `gtnh rebuild`) przebiega według oficjalnej procedury aktualizacji GTNH:

1. Usuwa z `server/` wszystko, co poprzednio pochodziło z paczki (`config`, `mods`, `libraries`, `journeymap`, jary, skrypty startowe…).
2. Kopiuje świeżą paczkę. Pliki graczy (`server.properties`, `ops.json`, `whitelist.json`, `serverutilities/`…) są tworzone tylko wtedy, gdy jeszcze ich nie ma.
3. Nakłada overlay w kolejności: wyłączone mody → dodatkowe mody → `config/` → `root/` → `config-set.txt` → hooki (tylko roota, z `/etc/gtnh/hooks/post-build.d`).
4. Zachowuje `config/JourneyMapServer` (wymóg z wiki GTNH).

Świat i dane graczy nigdy nie są nadpisywane.

## Codzienne zarządzanie

| Polecenie | Co robi |
|---|---|
| `gtnh` | menu interaktywne |
| `gtnh status` / `gtnh doctor` | stan serwera / diagnostyka (RAM, CPU, THP, dysk, swap) |
| `gtnh start` / `stop` / `restart` | stop i restart ostrzegają graczy odliczaniem (`--now` pomija odliczanie) |
| `gtnh console` | konsola serwera na żywo |
| `gtnh cmd <komenda>` | pojedyncza komenda z odpowiedzią, np. `gtnh cmd list` |
| `gtnh logs -f` | logi na żywo |

## Panel WWW

Instalator włącza panel pod adresem `http://<ip-kontenera>:8080`. Na nowej instalacji panel otwiera się kreatorem pierwszej konfiguracji: tam zakładasz konto admina kodem z instalatora (`gtnh setup code` wypisuje nowy). Panel jest po polsku i po angielsku (przełącznik w panelu bocznym). Zawiera:

- **przegląd:** stan serwera, TPS i czas ticku (także dla każdego wymiaru), gracze, CPU i pamięć Javy, wykresy z ostatniej godziny,
- **konsolę:** log na żywo z filtrem i wysyłanie komend (odpowiedzi przez RCON, który panel włącza jednym kliknięciem),
- **pliki:** przeglądarkę `server/` i `overlay/` z edytorem, wysyłaniem i pobieraniem,
- **graczy:** listę online i whitelistę,
- **konfigurację:** `server.properties`, Javę i argumenty JVM (z paczki GTNH, strojone przez gtnh albo ręczne), RCON, ustawienia panelu,
- **mody i configi:** wyłączanie modów z paczki, mody manualne i configi manualne, które przetrwają aktualizacje,
- **backupy:** backupy świata ServerUtilities (przywracanie, pobieranie, ustawienia), automatyczny restart i pełne kopie gtnh,
- **system:** aktualizacje, przebudowa, diagnostyka,
- **użytkowników i dziennik zdarzeń** (tylko administrator).

Konta mają jedną z trzech ról, sprawdzanych przez serwer przy każdym żądaniu:

| Rola | Może |
|---|---|
| `viewer` (podgląd) | oglądać stan, wykresy, konsolę, listy graczy, modów i backupów |
| `operator` | to co podgląd oraz wysyłać komendy, uruchamiać, zatrzymywać i restartować serwer, zarządzać whitelistą, wyrzucać graczy, robić backup |
| `admin` | wszystko: pliki, konfiguracja, mody, aktualizacje, przywracanie backupów, konta |

```bash
gtnh web                                   # adres, liczba kont
gtnh web users                             # lista kont
gtnh web user add ania --role operator     # nowe konto, wypisze losowe hasło
gtnh web user passwd ania                  # nowe losowe hasło (albo --password-stdin)
gtnh web user role ania admin
gtnh web user disable | enable | del ania
gtnh web disable | enable
gtnh set WEB_PORT 8081 && systemctl restart gtnh-web
```

Hasła są zapisane wyłącznie jako hashe PBKDF2 w `/etc/gtnh/web/users.json`. Po kilku nieudanych próbach logowanie blokuje się na coraz dłużej. Zmiana hasła, roli albo blokada konta od razu wylogowuje jego sesje. Każda zmiana z panelu trafia do dziennika (`journalctl -u gtnh-web | grep audit`).

Panel działa jako osobny użytkownik `gtnh-web`, nie jako root. Operacje wymagające roota (start, aktualizacja, przywracanie…) przechodzą przez `gtnh-priv`, który przyjmuje tylko zamkniętą listę poleceń.

Panel działa po zwykłym HTTP. Nie wystawiaj go do internetu: używaj go w sieci lokalnej albo przez VPN lub reverse proxy z HTTPS.

### HTTPS przez reverse proxy (np. Nginx Proxy Manager)

Certyfikaty obsługuje proxy, a panel zostaje na HTTP w sieci wewnętrznej.

1. W NPM dodaj *Proxy Host*:
   - Forward: `http://<IP kontenera GTNH>:8080`;
   - włącz *Block Common Exploits* (WebSockety nie są potrzebne);
   - na karcie SSL ustaw certyfikat Let's Encrypt oraz *Force SSL* i *HTTP/2*.
2. Na karcie *Advanced* zwiększ limit wysyłanych plików (mody, pliki serwera) i czas odpowiedzi dla długich operacji:
   ```nginx
   client_max_body_size 512m;
   proxy_read_timeout 600s;
   proxy_send_timeout 600s;
   ```
3. W kontenerze GTNH ustaw panelowi zaufanie tylko do adresu proxy. Dzięki temu w audycie i blokadzie logowania widać prawdziwe IP klientów, a ciasteczko sesji dostaje flagę `Secure`:
   ```bash
   gtnh set WEB_TRUST_PROXY yes
   gtnh set WEB_PROXY_FROM "192.168.8.104"   # IP kontenera z NPM; kilka adresów rozdziel spacją
   systemctl restart gtnh-web
   ```
4. Opcjonalnie zamknij bezpośredni dostęp: zaporą Proxmox na kontenerze GTNH otwórz port 8080 tylko dla IP proxy. (`gtnh set WEB_BIND 127.0.0.1` działa tylko wtedy, gdy proxy jest w tym samym kontenerze: każdy LXC ma własną sieć.)

Te same dwa ustawienia są w panelu w **Konfiguracja → Panel** (działają od razu, bez restartu). Gdy panel widzi żądania od proxy, któremu nie ufa, pokazuje adminowi ostrzeżenie z przyciskiem **Ufaj temu proxy**, który dopisuje adres tego proxy.

Bez `WEB_TRUST_PROXY=yes` panel ignoruje nagłówki `X-Forwarded-*`, więc nikt nie może podszyć się pod inny adres IP.

Przekieruj cały host, nie tylko `/api/`. Launchery graczy pobierają paczkę klienta z `/client/` i `/prism/`. Jeśli włączysz publiczne pobieranie paczki, ustaw `WEB_TRUST_PROXY=yes`, żeby limit zapytań liczył prawdziwe IP graczy, a nie adres proxy.

### Paczka klienta dla graczy (Prism Launcher)

Strona **Paczka klienta** w panelu buduje instancję Prism Launchera dla graczy. Składa się z:
- oficjalnego klienta GTNH w tej samej wersji co serwer;
- Twoich dodatków tylko dla klienta: modów, configów, resource packów i shaderów.

Dodatki leżą w `overlay/client/` i nigdy nie trafiają na serwer. Mody serwera (`overlay/mods`) nigdy nie trafiają do paczki klienta. Mod potrzebny po obu stronach wgraj na obu stronach. Mod klienta o tej samej nazwie co mod z oficjalnej paczki zastępuje go, np. JourneyMap *unlimited* zamiast *fairplay*.

Jak gracze ją dostają:
1. Pobierają z panelu mały zip instancji i raz importują go w Prism (*Dodaj instancję → Importuj*).
2. Przy każdym starcie Prism synchronizuje mody z panelem przez [packwiz](https://packwiz.infra.link/). Dodane, usunięte i podmienione mody oraz aktualizacje GTNH dochodzą same. Własne `options.txt` i lista serwerów graczy zostają.
3. Ponowny import jest potrzebny tylko wtedy, gdy panel pokaże, że zmieniła się baza instancji. To rzadkie.

Dostęp:
- zalogowani użytkownicy panelu zawsze mogą pobrać paczkę;
- link z tokenem działa bez logowania i można go unieważnić;
- opcjonalny przełącznik dodaje przycisk **Pobierz** na stronie logowania, więc paczkę pobierze każdy, kto otworzy panel.

W *Publiczny adres panelu* wpisz adres, którego używają gracze (np. `https://mc.example.pl`). Trafia do wszystkich linków i do ich instancji. Jeśli zostawisz go pustym, panel użyje adresu, pod którym go otworzyłeś; za zaufanym reverse proxy (`WEB_TRUST_PROXY=yes`) to adres `https://` z proxy, nigdy IP kontenera. Adres serwera w instancji to sama domena bez portu, gdy adres jest HTTPS albo gra działa na porcie 25565, więc rekord SRV w DNS może wskazać graczom właściwy port.

**Przebudowa automatyczna:** po aktualizacji GTNH (ręcznej albo automatycznej) panel sam przebudowuje paczkę klienta w tle, więc gracze przy następnym starcie dostają pasującego klienta. Wyłączysz to na stronie **Aktualizacje**. Zmiany modów i configów klienta dalej czekają na *Zbuduj teraz*, żeby paczka nie budowała się po każdym wgranym pliku. Nieudana automatyczna budowa nie jest ponawiana aż do kolejnej wersji albo ręcznej budowy.

Zanim włączysz publiczne pobieranie, sprawdź licencje dodanych modów: część autorów nie pozwala na ich rozpowszechnianie.

### Bezpieczeństwo panelu

- Panel działa jako nieuprzywilejowany użytkownik `gtnh-web` (grupa `gtnh`) w piaskownicy systemd.
- Operacje wymagające roota (start/stop, aktualizacje, backupy, ustawienia) przechodzą przez `sudo /opt/gtnh/bin/gtnh-priv`. Ten skrypt przepuszcza tylko ustaloną listę poleceń i sprawdza każdy argument.
- Każde wywołanie (także odrzucone) trafia do dziennika: `journalctl -t gtnh-priv`.

## Aktualizacje

```bash
gtnh check          # czy jest nowa wersja GTNH / Javy / gtnh
gtnh update --dry-run   # plan aktualizacji: co się zmieni i co wymaga uwagi (nic nie zmienia)
gtnh update         # najnowsza stabilna (albo: gtnh update 2.9.3 | URL | plik.zip)
gtnh update --reinstall   # wgraj ponownie bieżącą wersję (np. po zablokowanej automatycznej aktualizacji)
gtnh rollback       # powrót do poprzedniej wersji wraz ze światem sprzed aktualizacji
gtnh java update    # aktualizacja Javy (poprawki bezpieczeństwa)
gtnh self-update    # aktualizacja samego narzędzia
```

`gtnh update` wykonuje kolejno:

1. Pobiera paczkę i weryfikuje archiwum. Serwer na razie działa dalej.
2. Pokazuje **plan aktualizacji** i dopiero potem pyta o zgodę (`--dry-run` kończy w tym miejscu):
   - mody dodane i usunięte w paczce, liczba zaktualizowanych; pełna lista trafia do `/opt/gtnh/state/update-plan-*.txt`;
   - Twoje mody z `overlay/mods`, które nowa paczka zawiera już sama (dwie wersje moda kończą się crashem);
   - wzorce z `mods-disabled.txt`, które nie pasują już do żadnego moda;
   - pliki w `overlay/config`, które paczka zmieniła lub usunęła (Twoja kopia nadpisałaby nowe ustawienia);
   - klucze z `config-set.txt`, których już nie ma;
   - zmiana wersji Javy, nowe mody z changelogu paczki i miejsce na dysku.
3. Wykrywa configi zmienione ręcznie od ostatniego startu i proponuje zapisanie ich do overlay.
4. Ostrzega graczy i zatrzymuje serwer.
5. Robi backup.
6. Składa nową wersję.
7. Pierwszy start uruchamia z `-Dfml.queryResult=confirm`, który automatycznie zatwierdza zmiany ID bloków (zgodnie z wiki GTNH).

**Przeskok wersji głównych** (np. 2.7 → 2.9): GTNH nie wspiera pomijania wersji, bo każda migruje świat. `gtnh update` sam znajduje ostatnie wydanie każdej pominiętej wersji (tu 2.8.4) i przechodzi przez nie kolejno. Na każdej wersji pośredniej serwer uruchamia się raz, a potem zatrzymuje. Backup powstaje raz, przed pierwszym krokiem, więc `gtnh rollback` przywraca stan sprzed całej aktualizacji, także po nieudanym kroku. `--no-steps` wyłącza to zachowanie.

**Kanał beta:** przed wydaniem GTNH publikuje bety i kandydatów na wydanie następnej wersji (np. `2.9.0-beta-2`, `2.9.0-RC-1`). `gtnh update beta` instaluje najnowsze z nich: najnowszy RC, a jeśli go nie ma, najnowszą betę. Gdy nie ma żadnego, instaluje najnowszą wersję stabilną. `gtnh set PACK_CHANNEL beta` sprawia, że `gtnh update` i `gtnh check` stale śledzą bety; `stable` (domyślnie) nigdy ich nie proponuje. Można też podać konkretną: `gtnh update 2.9.0-RC-1`. Wydania testowe mogą mieć błędy. Najpierw powstaje zwykły backup aktualizacji, a `gtnh rollback` przywraca poprzednią wersję razem ze światem.

**Automatyczna aktualizacja (opcjonalna):** `gtnh schedule update '*-*-* 04:00'` (`off` wyłącza; dowolny kalendarz systemd, np. `Mon *-*-* 05:00`). Przy każdym zaplanowanym uruchomieniu sprawdza nową paczkę i instaluje ją tylko, gdy spełnione są oba warunki:
- nowa wersja jest w tej samej linii (2.9.2 → 2.9.3; na kanale beta także 2.9.0-beta-1 → 2.9.0-RC-1). Nowa linia wersji (2.9 → 2.10) migruje świat, więc tylko ją zgłasza i zostawia Tobie;
- serwer działa.

Gracze dostają zwykłe ostrzeżenia o restarcie. Najpierw powstaje backup aktualizacji. Potem serwer musi zgłosić gotowość w czasie `START_TIMEOUT`. Jeśli tego nie zrobi, aktualizacja jest wycofywana z tego backupu, a serwer startuje na starej wersji. Tej wersji nie próbuje ponownie, dopóki nie zaktualizujesz ręcznie. Błąd pobierania jest po prostu ponawiany przy kolejnym zaplanowanym uruchomieniu. Wyniki: `journalctl -u gtnh-update`. Zaplanowane backupy i restarty czekają na trwającą aktualizację.

**Downgrade jest zablokowany**, gdy istnieje świat: świat zapisany przez nowszą paczkę zwykle nie wczyta się w starszej (mapy ID bloków i przedmiotów), a FML potrafi uznać go za „utterly corrupted”. Użyj `gtnh rollback`, który przywraca świat sprzed aktualizacji. Blokadę omija `--force`, ale panel WWW nigdy go nie przekaże.

**Ponowna instalacja i historia:** `gtnh update --reinstall [WERSJA]` wgrywa wersję ponownie, nawet jeśli jest już zainstalowana, i zdejmuje blokadę po nieudanej automatycznej próbie. Nigdy nie pozwala na downgrade. Każda aktualizacja, nieudana automatyczna próba i cofnięcie trafia do `/opt/gtnh/state/update-history`: czas, wersje, wynik i czy ręcznie, czy automatycznie. Panel pokazuje tę historię na stronie **Aktualizacje**.

### Próba aktualizacji na klonie

Przed dużą aktualizacją możesz ją sprawdzić na kopii kontenera. Na hoście Proxmox uruchom:

```bash
bash misc/gtnh-update-test.sh <CTID> [wersja] [--keep]
```

Skrypt zapisuje świat, robi migawkę i pełny klon kontenera, aktualizuje tylko klon i czeka, aż serwer wystartuje na nowej wersji. Raportuje czas, TPS i najczęstsze błędy z logu, a potem usuwa klon. Z `--keep` klon zostaje i możesz się na niego zalogować. Produkcja działa przez cały czas. Wymaga magazynu z migawkami (ZFS, LVM-thin, Ceph).

## Mody i konfiguracja

```bash
gtnh mods add https://…/SomeMod-1.0.jar   # dodaj mod (trafia do overlay/mods)
gtnh mods disable 'journeymap*'           # wyłącz mod z paczki (wielkość liter bez znaczenia)
gtnh mods enable  'journeymap*'
gtnh mods search gregtech
gtnh rebuild                              # zastosuj zmiany (restartuje serwer, jeśli działa)

gtnh config set config/GregTech/GregTech.cfg <klucz> <wartość>   # jeden klucz, przetrwa aktualizacje
gtnh config edit GregTech/GregTech.cfg    # edycja całego pliku w overlay
gtnh config changes                       # co zmieniłeś od startu tej wersji
gtnh config capture --all                 # zapisz te zmiany do overlay
gtnh config diff GregTech/GregTech.cfg    # różnica względem paczki
gtnh prop set view-distance 10            # server.properties
```

**`config set` czy `config edit`?** `config set` zmienia tylko wskazany klucz, więc nowa wersja GTNH może dalej zmieniać pozostałe wartości w tym pliku. Tej opcji używaj domyślnie. `config edit` zamraża cały plik, co przydaje się przy dużych zmianach, ale przy aktualizacji warto wtedy przejrzeć `gtnh config diff`.

Klucze rozpoznawane są w formacie Forge (`I:nazwa=`, `B:"nazwa z spacjami"=`) oraz `klucz=wartość`. Listy (`S:x <…>`) zmieniaj przez `config edit`.

## Backupy

```bash
gtnh backup                   # backup teraz (save-off → save-all → tar.zst → save-on)
gtnh backup list
gtnh backup restore latest    # albo nazwa pliku; obecny stan trafia do server.pre-restore-*
gtnh schedule backup '*-*-* 05:00'    # codziennie o 5:00, trzyma 14 ostatnich (domyślnie wyłączone; można włączyć w kreatorze)
gtnh schedule restart '*-*-* 04:30'   # opcjonalny codzienny restart z ostrzeżeniem
gtnh schedule update '*-*-* 04:00'    # opcjonalna automatyczna aktualizacja GTNH wg harmonogramu, z wycofaniem (zob. Aktualizacje)
```

Backup pomija mody i biblioteki, bo odtwarza się je z paczki i overlay. Dzięki temu jest mały i szybki. Działa z niskim priorytetem CPU/IO, żeby nie zabierać zasobów serwerowi.

Każdy backup zawiera też kopię `overlay/` (Twoje mody, configi i dodatki paczki klienta). Zwykłe przywrócenie odtwarza tylko świat i pliki serwera, a obecny overlay zostaje. Po utracie kontenera użyj `gtnh backup restore PLIK --overlay`, żeby odtworzyć także overlay (obecny trafi do `overlay.pre-restore-*`).

`BACKUP_HOOK` w configu pozwala wysłać backup dalej, np. `gtnh set BACKUP_HOOK 'rclone copy "$1" remote:gtnh/'`.

Paczka GTNH zawiera ServerUtilities z własnymi backupami. `gtnh doctor` podpowie, czy warto je wyłączyć, żeby nie dublować zapisu na dysk.

## Wydajność

Domyślne ustawienia:

- **LXC zamiast VM:** brak narzutu wirtualizacji. Java widzi limity kontenera.
- **Java:** najnowsze LTS wspierane przez paczkę (25), Eclipse Temurin z sumami kontrolnymi.
- **Heap (`HEAP=auto`):** RAM kontenera minus zapas na narzut JVM, system, backupy i panel (1,5 GB + 1/8 RAM, przy ZGC 1/4 RAM), limit 16 GB. Przykłady: 8 GB → 5,5 GB, 12 GB → 9 GB (G1), 16 GB → 12 GB (ZGC). `Xms = Xmx`.
- **Argumenty JVM (`JVM_MODE`):**
  - `pack` (domyślnie): dokładnie argumenty ze skryptu startowego paczki GTNH (`java9args.txt`), tylko heap z `HEAP`. To konfiguracja, którą testują twórcy GTNH.
  - `tuned`: argumenty paczki bez jej flag GC plus strojenie gtnh: G1 pod Minecraft (flagi w stylu Aikara) przy heapie poniżej 12 GB, generacyjny ZGC powyżej (`GC=auto` albo `gtnh set GC zgc|g1|shenandoah`), `AlwaysPreTouch` (tylko przy 16 GB RAM lub więcej), Compact Object Headers na Javie 25+ (około 10–20% mniej heapu) i Transparent Huge Pages, jeśli host je udostępnia.
  - `custom`: własne argumenty z `overlay/jvm-custom.args`, jeden na linię.
  - Przełączanie: `gtnh set JVM_MODE tuned`. `GC`, `COMPACT_HEADERS` i `HUGEPAGES` działają tylko w trybie `tuned`.
  - **Który wybrać?** Pomiar na kontenerze 12 GB (GTNH 2.9.3, Java 25, bez graczy): każdy tryb trzymał 20 TPS przy ok. 1,2–1,6 ms na tick. `pack` zajmował 6–7 GB RAM i miał pauzy young GC ok. 110 ms; `tuned` (G1) nie miał pauz young, ale z pre-touch zajmował ok. 10 GB. Zostań przy `pack`; przejdź na `tuned`, gdy pod obciążeniem widzisz przycięcia GC i masz 2–3 GB RAM ponad heap. ZGC przy 16 GB lub więcej.

Pełną linię uruchomienia pokazuje `gtnh jvm`. Własne flagi dodasz przez `gtnh set JVM_EXTRA '…'`.

**Wskazówki dla hosta Proxmox:**

- **Dysk:** SSD/NVMe. Na ZFS rozważ `recordsize=16K` lub `32K` dla datasetu kontenera (pliki regionów MC).
- **CPU:** taktowanie ważniejsze niż liczba rdzeni, bo tick serwera jest jednowątkowy. 4–6 rdzeni w zupełności wystarczy.
- **Pamięć:** nie przydzielaj kontenerowi więcej RAM, niż host faktycznie ma wolnego, bo swap na hoście zabija TPS.
- **Świat:** pre-generacja terenu wokół spawnu znacząco zmniejsza lagi przy eksploracji.
- **Wyłączanie hosta:** instalator ustawia kontenerowi `startup: down=300`, czyli 5 minut na zapis świata przy restarcie Proxmoxa, zanim kontener zostanie zabity.

### Szukanie lagów (spark)

GTNH 2.9.3 i nowsze zawierają profiler spark (sparkNH). Serwer musi działać:

```bash
gtnh profile health        # TPS, czasy ticków, CPU, pamięć, dysk
gtnh profile 120           # profil przez 120 s (10–1800, domyślnie 60) i link spark.lucko.me
gtnh profile 120 --local   # wynik zostaje na serwerze (server/spark/dumps/*.sparkprofile)
gtnh profile cancel        # zatrzymaj działający profiler
```

Gracze mogą w tym czasie grać. Bez `--local` spark wysyła profil na spark.lucko.me. Link jest niepubliczny, ale otworzy go każdy, kto go ma. Lokalny plik `.sparkprofile` można później otworzyć, wgrywając go na spark.lucko.me.

## Ustawienia

Plik `/etc/gtnh/gtnh.conf`. Zmieniasz go przez `gtnh set KLUCZ wartość` albo przez menu → Ustawienia. Najważniejsze klucze:

| Klucz | Domyślnie | Opis |
|---|---|---|
| `JAVA_VERSION` | `auto` | np. `21`, `25` |
| `HEAP` | `auto` | np. `10G` |
| `GC` | `auto` | `g1` / `zgc` / `shenandoah` / `pack` |
| `JVM_MODE` | `pack` | `pack` / `tuned` / `custom` (zob. Wydajność) |
| `PACK_CHANNEL` | `stable` | `stable` / `beta` (bety i RC następnej wersji GTNH) |
| `JVM_EXTRA` | — | dodatkowe flagi JVM |
| `FML_AUTO_CONFIRM` | `no` | zawsze auto-zatwierdzaj brakujące ID bloków |
| `BACKUP_KEEP` | `14` | ile backupów automatycznych trzymać |
| `RESTART_WARN` | `300 60 30 10 5` | sekundy ostrzeżeń przed restartem |

## Publikacja własnej kopii

Narzędzie pobiera pliki z repozytorium Git. Po wrzuceniu projektu na GitHub uruchom `misc/prepare-publish.sh WŁAŚCICIEL/REPO minisign.pub` — podmieni wszystkie `CHANGE_ME` i wstawi klucz podpisu. Szczegóły: [RELEASING.md](RELEASING.md) (po angielsku).

Test bez GitHuba: na hoście, w katalogu repozytorium, uruchom `python3 -m http.server 8765` i w drugim terminalu `COMMUNITY_SCRIPTS_URL=http://<ip-hosta>:8765 bash ct/gtnh.sh`.

Zgłoszenie do community-scripts/ProxmoxVE: usuń linię `export COMMUNITY_SCRIPTS_URL=…` z `ct/gtnh.sh`, a `src/gtnh` hostuj jako osobny projekt. Instalator ma już awaryjne pobieranie z `GTNH_HOME_REPO`.

### Podpisane wydania

`gtnh self-update` instaluje tylko podpisane wydania (kanał `stable`):

- pobiera z najnowszego wydania na GitHubie plik `SHA256SUMS` i jego podpis minisign, po czym sprawdza podpis kluczem `SIGN_PUBKEY` wbudowanym w `src/gtnh`;
- każdy plik musi zgadzać się z sumą kontrolną, zanim cokolwiek zostanie podmienione;
- starsze wydanie nigdy nie zostanie zainstalowane jako „najnowsze”, więc nikt nie cofnie Cię do starej, wciąż poprawnie podpisanej wersji;
- `gtnh self-update --channel main` bierze stan gałęzi main bez podpisu (tylko do rozwoju). `UPDATE_CHANNEL=main` w `/etc/gtnh/gtnh.conf` ustawia ten kanał jako domyślny.

Jednorazowa konfiguracja dla opiekuna projektu, na zaufanej maszynie:

```bash
minisign -G -W -p gtnh.pub -s gtnh.key   # -W: bez hasła, żeby CI mogło podpisywać
```

1. Wklej drugą linię `gtnh.pub` do `SIGN_PUBKEY="…"` w `src/gtnh`.
2. Całą zawartość `gtnh.key` zapisz jako sekret repozytorium `MINISIGN_SECRET_KEY`.
3. Trzymaj kopię `gtnh.key` offline i nigdy jej nie commituj.

Wydanie: ustaw `GTNH_CLI_VERSION` w `src/gtnh`, zrób commit i wypchnij tag `vX.Y.Z`. [release.yml](.github/workflows/release.yml) sprawdza zgodność tagu, uruchamia testy, podpisuje `SHA256SUMS` i publikuje wydanie. Tagi z przyrostkiem (`v1.0.0-beta.1`) stają się wydaniami testowymi (pre-release), które `self-update` pomija.

## Rozwój i testy

Każdy push i pull request przechodzi przez CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)):

- **Lint:** `bash -n`, ShellCheck, składnia panelu (Python) i kontrola końców linii (tylko LF).
- **Testy bash** ([tests/bats](tests/bats)):
  - logika `gtnh`: dobór heap/GC/Javy, rozpoznawanie paczek, `config-set`, filtr zmian w configach, bezpieczny zapis `gtnh.conf`, maskowanie danych w `support-bundle`, argumenty JVM z paczki;
  - whitelist `gtnh-priv`: każde dozwolone wywołanie przechodzi, a każde niedozwolone dostaje odmowę.
- **Testy panelu** (`tests/python`) na Pythonie 3.11 (Debian 12) i 3.13 (Debian 13).

Lokalnie (Debian/Ubuntu: `apt install shellcheck bats python3 make`) uruchamiasz je tak:

```bash
make          # lint + wszystkie testy
make test     # tylko testy
```

Raz w tygodniu [canary](.github/workflows/canary.yml) sprawdza zależności zewnętrzne:

- czy strona pobierania GTNH nadal podaje paczkę serwerową;
- czy API Adoptium zwraca Javę z sumami kontrolnymi;
- czy silnik community-scripts ma funkcje, których używa instalator.

Gdy coś się zmieni, canary otwiera issue, zanim problem trafi do nowych użytkowników.

## Licencja / EULA

Kod projektu jest na licencji [MIT](LICENSE). Uruchomienie serwera wymaga akceptacji [Minecraft EULA](https://aka.ms/MinecraftEULA). Projekt nie jest powiązany z zespołem GT New Horizons.
