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

## jwsvar – svar til Vagttårnsstudiet, direkte i appen

`jwsvar.py` henter ugens studieartikel fra wol.jw.org, lader Claude skrive korte forslag
til kommentarer (2-4 sætninger med skriftsted) og kan lægge dem ind i de gule svarfelter i JW Library.

**Sådan får du svarene ind i appen:**
1. JW Library: Indstillinger → Backup og gendannelse → **Lav en backup**, og gem filen.
2. Kør: `python3 jwsvar.py --backup UserDataBackup_....jwlibrary`
   Så får du en ny fil, der hedder `..._med_svar.jwlibrary`. Din gamle backup bliver ikke ændret.
3. Åbn den nye fil på telefonen og vælg JW Library → **Gendan**.

> Gendannelse erstatter alt i appen med indholdet af backuppen. Lav derfor backuppen lige før,
> og gem den gamle fil, til du har set at alt er i orden. Felter du selv har skrevet i,
> bliver ikke overskrevet (medmindre du bruger `--overskriv`).

```sh
pip install anthropic                     # én gang
export ANTHROPIC_API_KEY=din-nøgle        # fra console.anthropic.com
python3 jwsvar.py                         # vis svar for denne uge
python3 jwsvar.py --dato 2026-12-13 --backup min.jwlibrary
python3 jwsvar.py --ud svar.md            # gem som tekst (eller .json)
python3 jwsvar.py --kun-spørgsmål         # kun artiklen, uden AI og nøgle
python3 jwsvar.py --kun-spørgsmål --kilder  # + fodnoter, "Læs"-skriftsteder og henvisninger
python3 jwsvar.py --del arbejdshaefte     # midtugemødet (også: bibelstudie)
python3 jwsvar.py --svar-fil svar/2026-12-13.json --svar-fil svar/2026-12-13-bibelstudie.json \
                  --backup min.jwlibrary  # færdige svar, uden nøgle
```

Svarene er forslag. Læs paragraffen selv, og sig kommentaren med dine egne ord.

## Automatisk hver uge (uden API-nøgle)

Hver søndag aften laver en planlagt Claude-opgave svarene til den kommende uges møder og lægger
dem her i repoet (`.json` og en læsevenlig `.md`), opkaldt efter ugens søndag:
- `svar/2026-12-13.json`: Vagttårnsstudiet
- `svar/2026-12-13-arbejdshaefte.json`: Åndelige perler i arbejdshæftet
- `svar/2026-12-13-bibelstudie.json`: Menighedsbibelstudiet
På telefonen klarer én genvej resten.

**Opsætning på Android (én gang):**
1. Installér **Termux** og **Termux:Widget** fra F-Droid.
2. I Termux:
   ```sh
   pkg install python git
   termux-setup-storage
   git clone -b ccr-f7e16208-9zu7y8 https://github.com/aljoh20/aljoh20 ~/aljoh20
   mkdir -p ~/.shortcuts && cp ~/aljoh20/telefon/ugens-svar.sh ~/.shortcuts/"Ugens svar"
   ```
3. Tilføj widgetten **Termux:Widget** på hjemmeskærmen. Så får du knappen "Ugens svar".

**Hver uge:**
1. JW Library → Lav en backup → gem den i **Downloads**.
2. Tryk på **Ugens svar** på hjemmeskærmen.
3. JW Library åbner, og du vælger **Gendan**. Så står svarene i felterne.

## Tests
```sh
python3 -m unittest discover -s tests
```
