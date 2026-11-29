# PicView

**FastStone Image Viewer stílusú képnézegető és -kezelő macOS-re**, Pythonban, PySide6 (Qt) és Pillow alapokon.

Gyors mappaböngésző bélyegképekkel, előnézettel, teljes képernyős nézegetővel, diavetítéssel, képösszehasonlítással és egyszerű beépített képszerkesztővel – egyetlen forrásfájlban (`picview.py`).

[Letöltés macOS-re (.dmg)](https://github.com/benedeksebok/picview/releases/)

<p align="center">
  <img src="screenshots/PicView%20screenshot.png" alt="PicView főablak" width="49%"><br>
  <img src="screenshots/PicView%20ke%CC%81pszerkeszto%CC%8B%20screenshot.png" alt="PicView képszerkesztő" width="49%">
</p>

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![PySide6](https://img.shields.io/badge/GUI-PySide6-41cd52)
![Platform](https://img.shields.io/badge/platform-macOS-lightgrey)

---

## Tartalomjegyzék

- [Funkciók](#funkciók)
- [Követelmények](#követelmények)
- [Telepítés](#telepítés)
- [Indítás](#indítás)
- [Használat](#használat)
- [Gyorsbillentyűk](#gyorsbillentyűk)
- [Beállítások](#beállítások)
- [Működés röviden](#működés-röviden)
- [Az alkalmazás felépítése](#az-alkalmazás-felépítése)
- [Alkalmazásikon](#alkalmazásikon)
- [Ismert korlátok](#ismert-korlátok)
- [Közreműködés](#közreműködés)
- [Licenc](#licenc)

---

## Funkciók

**Böngészés**
- Hárompaneles főablak: mappafa, bélyegképrács és előnézet, átméretezhető elválasztókkal.
- Az aktív mappa ikonja okkersárgán kiemelve a mappafában.
- Állítható bélyegképméret (80–300 px), a képek kis adagokban töltődnek be, így a felület nem akad.
- Almappák az indexképek elején, dupla kattintással vagy Enterrel megnyithatók.
- Automatikus frissítés, ha a mappa tartalma kívülről megváltozik.
- A panelek mérete, az ablak helye és mérete újraindítás után is megmarad.

**Megjelenítés**
- Teljes képernyős nézegető lebegő eszköztárral, amely automatikusan elrejtőzik.
- Nagyítás görgővel az egérkurzor körül, húzással pásztázás, dupla kattintás az illesztés és a 100% között vált.
- Forgatás 90°-os lépésekben.
- Infósor: fájlnév, felbontás, fájlméret, EXIF-adatok (kamera, rekesz, záridő, ISO), sorszám.
- Az előnézet kitölthető a teljes ablakot, navigációs sávval.

**Diavetítés**
- Állítható időköz (1–60 mp), ismétlés és véletlen sorrend.

**Összehasonlítás**
- Két kép egymás mellett, összekapcsolható nagyítással és mozgatással.

**Képszerkesztő**
- Forgatás, vízszintes/függőleges tükrözés, kivágás egérrel kijelölt területtel.
- Fényerő, kontraszt, telítettség csúszkákkal.
- Visszavonás (legfeljebb 8 lépés), alaphelyzet.
- Mentés másként vagy az eredeti felülírása (megerősítéssel).

**Fájlkezelés**
- Másolás, kivágás, beillesztés (fájlok és mappák), a vágólapra egyetlen kép esetén képadat is kerül.
- Átnevezés: egy kép, több kép közös névvel és sorszámmal, valamint mappa.
- Új mappa létrehozása.
- Törlés a Kukába (macOS-en szükség esetén a Finderen keresztül).

**Integráció**
- Egypéldányos működés: a parancssorból vagy a Finderből („Megnyitás ezzel”) indított kérés a már futó ablakban nyílik meg.
- `--new` kapcsolóval vagy a *Új ablak* paranccsal önálló új példány indítható.
- Sötét téma.

## Követelmények

| Összetevő | Verzió |
|---|---|
| Python | 3.10 vagy újabb |
| [PySide6](https://pypi.org/project/PySide6/) | a `requirements.txt` fájlban rögzített verzió |
| [Pillow](https://pypi.org/project/Pillow/) | a `requirements.txt` fájlban rögzített verzió |
| Operációs rendszer | macOS; a csomagoló szkript macOS-eszközöket használ |

## Telepítés

```bash
git clone <GitHub repository URL> PicView
cd PicView

python3 -m venv .venv
source .venv/bin/activate

python -m pip install -r requirements.txt
```

Futtatási függőségeket a `requirements.txt` tartalmazza. A pontos verziók rögzítése megismételhető környezet telepítését teszi lehetővé.

## macOS-alkalmazás és DMG készítése

A forrásból futtatáshoz nincs szükség PyInstallerre. A macOS `.app` és `.dmg` csomag előállításához szükséges további build-függőség a `requirements-build.txt` fájlban található.

Előfeltételek:

- macOS a parancssori fejlesztői eszközökkel (`sips`, `iconutil`, `codesign`, `hdiutil` és `security`).
- A build során használt helyi Python-környezet `.venv` néven.
- A Keychainben elérhető kódaláíró identitás. A szkript alapértelmezés szerint a `PicView Local Signing` nevű identitást keresi.

Build lépések:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
./build_macos.sh
```

Ha másik, Keychainben elérhető aláíró identitást használsz:

```bash
CODESIGN_IDENTITY="A tanúsítvány pontos neve" ./build_macos.sh
```

A szkript az ikonkészletből előállítja a macOS `.icns` ikont, PyInstallerrel elkészíti az alkalmazást, beállítja a Finderhez szükséges `Info.plist` mezőket, aláírja és ellenőrzi az alkalmazást, majd létrehozza a lemezképet. Az aktuális gép architektúrája szerinti DMG a `dist/PicView-macOS-<architektúra>.dmg` útvonalra kerül; az alkalmazás build-kimenete a `build/macos/dist/PicView.app`.

Ez a folyamat helyi kódaláírást végez; Apple Developer ID-aláírást és notarizálást nem végez. Nyilvános terjesztés előtt a megfelelő Apple-aláírást és notarizálást külön kell beállítani.

## Indítás

```bash
python3 picview.py [mappa vagy kép] [--new]
```

| Argumentum | Hatás |
|---|---|
| *(nincs)* | A beállított indulási mappa, ennek hiányában az utoljára megnyitott mappa, végül a `~/Pictures` nyílik meg. |
| `mappa` | A megadott mappa nyílik meg. |
| `kép` | A kép mappája nyílik meg, és a kép azonnal megjelenik a nézegetőben. |
| `--new` | Akkor is új példányt indít, ha már fut egy PicView. |

Ha már fut egy példány és nem adsz meg `--new` kapcsolót, az útvonalat a futó ablak kapja meg, az új folyamat pedig kilép.

## Használat

1. Válassz mappát a mappafában, vagy a **Mappa…** gombbal (`Cmd+O`).
2. Kattints egy indexképre az előnézethez. Több kép kijelöléséhez használd a `Cmd+kattintás` vagy `Shift+kattintás` kombinációt.
3. `Enter` vagy dupla kattintás: a teljes képernyős nézegető megnyitása.
4. A jobb kattintásos menü a képeknél a nézegetőt, szerkesztőt, vágólap-, átnevezési, törlési és új mappa műveleteket kínálja.
5. A **Súgó** gomb az összes gyorsbillentyűt megjeleníti az alkalmazáson belül.

Az **Összehasonlítás** két kijelölt képet igényel (az első kettőt használja).

## Gyorsbillentyűk

A Qt macOS-en a `Ctrl` jelölésű szekvenciákat a `Cmd` billentyűre képezi le.

### Főablak

| Művelet | Billentyű |
|---|---|
| Mappa megnyitása | `Cmd+O` |
| Nézegető megnyitása | `Enter` |
| Diavetítés | `F5` |
| Összehasonlítás | `Cmd+K` |
| Képszerkesztő | `Cmd+E` |
| Átnevezés | `F2`, `Cmd+R` |
| Másolás / kivágás / beillesztés | `Cmd+C` / `Cmd+X` / `Cmd+V` |
| Törlés (Kukába) | `Delete`, `Cmd+Backspace` |
| Beállítások | `Cmd+,` |
| Új ablak | `Cmd+N` |
| Új mappa | `Cmd+Shift+N` |
| Váltás a panelek között | `Tab` / `Shift+Tab` |
| Teljes képernyő | `P` |
| Mappafa ki/be | `Cmd+1` |
| Indexképek ki/be | `Cmd+2` |
| Előnézet teljes ablakban | `F` |
| Navigációs panel (teljes ablakos előnézetben) | `W` |
| Előnézet visszaállítása | `Esc` |

Teljes ablakos előnézetben a `←` `↑` `PageUp` `Backspace` az előző, a `→` `↓` `PageDown` `Space` a következő képre lép.

### Nézegető

| Művelet | Billentyű |
|---|---|
| Előző kép | `←` `↑` `PageUp` `Backspace` |
| Következő kép | `→` `↓` `PageDown` `Space` |
| Nagyítás / kicsinyítés | `+` (vagy `=`) / `-` |
| Illesztés / 100% | `0` / `1` |
| Forgatás jobbra / balra | `R` / `Shift+R` |
| Diavetítés ki/be | `S` |
| Teljes képernyő ki/be | `F` |
| Bezárás | `Esc` |

### Egér a képen

| Művelet | Hatás |
|---|---|
| Görgő | Nagyítás az egérkurzor körül |
| Húzás (bal gomb) | Pásztázás |
| Dupla kattintás | Illesztés és 100% közötti váltás |
| Középső gomb | Illesztés |

## Beállítások

A **Beállítások** ablak (`Cmd+,`) és a diavetítés-indító ablak az alábbi értékeket kezeli.

| Beállítás | Leírás | Alapérték |
|---|---|---|
| Nézegető háttérszíne | A nézegető és az összehasonlító háttere | `#0e0e10` |
| Teljes képernyős nézegető | A nézegető teljes képernyőn vagy ablakban nyíljon | bekapcsolva |
| Kis képeket ne nagyítsa fel illesztéskor | Illesztésnél a kis kép nem nő 100% fölé | bekapcsolva |
| Indulási mappa | Ha üres, az utoljára megnyitott mappa | üres |
| Képek közti idő (diavetítés) | 1–60 másodperc | 3 mp |
| Ismétlés a végén újra | A diavetítés körbefordul | bekapcsolva |
| Véletlen sorrend | A diavetítés véletlen képet választ | kikapcsolva |

### Tárolt értékek (QSettings)

A beállítások a Qt `QSettings` mechanizmusával (`PicView` / `PicView`) tárolódnak; macOS-en ez a felhasználó `Library/Preferences` mappájában lévő plist fájl.

| Kulcs | Tartalom |
|---|---|
| `bg`, `fs`, `noupscale`, `start` | Általános beállítások |
| `ss_sec`, `ss_loop`, `ss_random` | Diavetítés beállításai |
| `last` | Utoljára megnyitott mappa |
| `thumb` | Bélyegképméret |
| `ui/tree_on`, `ui/list_on` | Mappafa és indexkép panel láthatósága |
| `ui/sz_v`, `ui/sz_h` | Panelméretek (függőleges és vízszintes elválasztó) |
| `ui/win`, `ui/max` | Ablakgeometria és maximalizált állapot |

## Működés röviden

- **Támogatott formátumok:** JPG/JPEG, PNG, GIF, BMP, WebP, TIF/TIFF. A rejtett fájlok (ponttal kezdődő nevek) kimaradnak.
- **Rendezés:** fájlnév szerint, kis- és nagybetűk megkülönböztetése nélkül; az almappák a képek előtt jelennek meg.
- **EXIF-forgatás:** a megjelenítés és a szerkesztő is figyelembe veszi a képek tájolási adatát.
- **Bélyegképek:** a program a kért méret kétszeresére kicsinyítve olvassa be a képeket, kis adagokban, a háttérben.
- **Szerkesztő:** az előnézet legfeljebb 1600×1600 képpontos másolaton dolgozik, a mentés az eredeti felbontású képből történik. JPEG mentésnél a minőség 95. Az átlátszóság (alfa csatorna) a PNG, WebP és TIFF formátumoknál megmarad.
- **Beillesztés:** ha a célmappában már van azonos nevű elem, a program „… kópia” utótagot fűz a névhez. Mappa nem másolható saját magába vagy saját almappájába.
- **Törlés:** a fájlok a Kukába kerülnek. Ha a Qt ezt nem tudja végrehajtani (például felhőszinkronizált mappában), macOS-en a Finder végzi el a törlést.
- **Fájlfigyelés:** a megnyitott mappa és képei figyelve vannak; változás esetén a lista rövid késleltetéssel frissül.
- **Egypéldányos működés:** a futó példány helyi socketen (`picview-open`) figyeli a más indításokból érkező útvonalakat; ha a figyelő példány kilép, egy másik átveszi a szerepét.

## Az alkalmazás felépítése

A teljes program az egyetlen `picview.py` fájlban található. A kód minden függvényénél és osztályánál egysoros magyar komment áll.

| Fájl | Szerep |
|---|---|
| `picview.py` | Az alkalmazás forráskódja |
| `requirements.txt` | Futtatási függőségek rögzített verziókkal |
| `requirements-build.txt` | A futtatási függőségek és a PyInstaller a csomagoláshoz |
| `PicView.spec` | A PyInstaller alkalmazás- és macOS-bundle-beállításai |
| `build_macos.sh` | Ikongenerálás, build, aláírás és DMG-készítés |
| `picview.icon/` | Az alkalmazás ikonforrásai |
| `README.md` | Telepítési, használati és build-dokumentáció |

| Elem | Szerep |
|---|---|
| `cfg`, `parse_ints` | Beállítás-olvasás és beállításszöveg feldolgozása |
| `trash`, `images_in`, `dirs_in`, `unique_path` | Fájlrendszeri segédfüggvények |
| `load_pixmap`, `pil_to_qimage`, `exif_text` | Képbetöltés, konverzió, EXIF-kiolvasás |
| `Canvas` | Kép megjelenítése nagyítással és pásztázással |
| `CropCanvas` | `Canvas` kivágás-kijelöléssel |
| `Viewer` | Teljes képernyős nézegető és diavetítés |
| `Compare` | Két kép összekapcsolt összehasonlítása |
| `Editor` | Képszerkesztő |
| `SlideSettings`, `Settings` | Beállító ablakok |
| `ThumbDelegate`, `ThumbList` | Bélyegképrács rajzolása és kezelése |
| `DirModel` | Mappafa-modell az aktív mappa kiemelésével |
| `Main` | Főablak, műveletek, menük, fájlkezelés |
| `OpenServer`, `forward_to_running` | Egypéldányos működés helyi socketen |
| `App` | `QApplication` a Finder-megnyitási események kezelésével |
| `main` | Belépési pont |

## Alkalmazásikon

Az ikont a program a `picview.icon/Assets/PicView.png` útvonalról tölti be, a `picview.py` melletti mappából. Ha a fájl hiányzik, az alkalmazás ikon nélkül is elindul.

A forráskódban található `ICON_SVG` egy korábbi ikonterv, amelyet a program jelenleg nem használ.

## Ismert korlátok

- Elsődlegesen macOS-re készült (Finder-integráció, Kuka-kezelés, `Cmd` alapú billentyűk); más rendszeren nem tesztelt.
- A mappafa csak mappákat mutat, a fájlok az indexkép-rácsban jelennek meg.
- A szerkesztő visszavonási előzménye 8 lépésre korlátozott.
- Az összehasonlítás mindig a kijelölés első két képét használja.

## Közreműködés

Hibajelentést és javaslatot az Issues fülön várunk. Pull request előtt kérjük, ellenőrizd, hogy a program elindul (`python3 picview.py`), és az érintett funkció a fenti gyorsbillentyűkkel és menükkel elérhető marad.

## Licenc

A projekt MIT licenc alatt érhető el.
