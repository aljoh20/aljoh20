# jwlib – JW Library-backup på kommandolinjen

Et lille værktøj, der læser en backup fra JW Library (`.jwlibrary`-fil) og lader dig
**se, søge i og eksportere** dine noter, understregninger, bogmærker og tags.

- Kun Python 3.8+ – ingen ekstra pakker
- Læser kun: backupfilen bliver aldrig ændret
- Virker på mobilen (Termux på Android, a-Shell/Pyto på iPhone) og på computeren

## 1. Lav en backup i JW Library

**Indstillinger → Backup og gendannelse → Lav en backup** – og gem/del filen, fx til
*Filer* eller *Downloads*. Filen hedder noget i retning af `UserDataBackup_2026-12-06_Telefon.jwlibrary`.

## 2. Installér på mobilen

**Android (Termux, fra F-Droid):**
```sh
pkg install python git
termux-setup-storage          # giver adgang til Downloads
git clone https://github.com/aljoh20/aljoh20 && cd aljoh20
python jwlib.py ~/storage/downloads/UserDataBackup*.jwlibrary info
```

**iPhone/iPad (a-Shell, gratis i App Store):** kopiér `jwlib.py` og backupfilen ind i
a-Shells mappe via *Filer*-appen, og kør:
```sh
python3 jwlib.py backup.jwlibrary info
```

## 3. Brug

```sh
python3 jwlib.py BACKUP info                       # overblik
python3 jwlib.py BACKUP noter                      # alle noter
python3 jwlib.py BACKUP noter --søg kærlighed      # fritekstsøgning
python3 jwlib.py BACKUP noter --tag Tale --kort    # noter med et bestemt tag
python3 jwlib.py BACKUP noter --bog joh -k 3       # noter i Johannes 3
python3 jwlib.py BACKUP noter -p w                 # noter i Vagttårnet
python3 jwlib.py BACKUP understregninger -f gul    # (eller: us)
python3 jwlib.py BACKUP bogmærker                  # (eller: bm)
python3 jwlib.py BACKUP tags
python3 jwlib.py BACKUP eksport noter.md           # Markdown
python3 jwlib.py BACKUP eksport noter.csv --tag Tale   # CSV (åbn i Excel/Sheets)
python3 jwlib.py BACKUP eksport noter.json
```

Bibelbøger kan skrives fuldt (`Johannes`), forkortet (`joh`, `1kor`, `åb`) eller som nummer (`43`).
Alle visningskommandoer tager `--json` og `-n ANTAL`. Kør `python3 jwlib.py BACKUP KOMMANDO -h` for hjælp.

**Tip:** lav et alias, så du bare kan skrive `jw noter …`:
```sh
echo "alias jw='python3 ~/aljoh20/jwlib.py ~/storage/downloads/UserDataBackup*.jwlibrary'" >> ~/.bashrc
```

## jwsvar – svar til Vagttårnsstudiet

`jwsvar.py` henter ugens studieartikel fra wol.jw.org (spørgsmål og paragraffer) og
lader Claude skrive korte forslag til kommentarer: 2-4 sætninger pr. spørgsmål med skriftsted.

```sh
pip install anthropic                     # én gang
export ANTHROPIC_API_KEY=din-nøgle        # fra console.anthropic.com
python3 jwsvar.py                         # denne uge
python3 jwsvar.py --dato 2026-12-13       # en anden uge
python3 jwsvar.py --ud svar.md            # gem i en fil
python3 jwsvar.py --kun-spørgsmål         # bare artiklen, ingen AI og ingen nøgle
```

Svarene er forslag. Læs paragraffen selv, og sig kommentaren med dine egne ord.
Færdige svar ligger i mappen `svar/`.

## Tests
```sh
python3 -m unittest discover -s tests
```
