#!/data/data/com.termux/files/usr/bin/bash
# Ét tryk: læg ugens svar ind i din nyeste JW Library-backup og åbn den i appen.
# Kræver: Termux (+ Termux:Widget for genvejen på hjemmeskærmen). Se README.
set -e
REPO="$HOME/aljoh20"
MAPPE="$HOME/storage/downloads"

cd "$REPO"
git pull -q || echo "(kunne ikke hente nyt fra GitHub – bruger det der allerede er hentet)"

# Søndagen i denne uge (mandag-søndag)
dag=$(date +%u)
soendag=$(date -d "+$((7 - dag)) days" +%F)
svar="svar/$soendag.json"
if [ ! -f "$svar" ]; then
  echo "Ugens svar ($svar) er ikke klar endnu. De laves hver onsdag aften."
  read -r -p "Tryk Enter for at lukke" _
  exit 1
fi

backup=$(ls -t "$MAPPE"/*.jwlibrary 2>/dev/null | grep -v '_med_svar' | head -n 1 || true)
if [ -z "$backup" ]; then
  echo "Fandt ingen backup i Downloads. Lav en backup i JW Library og gem den i Downloads."
  read -r -p "Tryk Enter for at lukke" _
  exit 1
fi
echo "Bruger backup: $(basename "$backup")"

ny="${backup%.jwlibrary}_med_svar.jwlibrary"
rm -f "$ny"
python jwsvar.py --svar-fil "$svar" --backup "$backup" --ny-backup "$ny"
echo "Åbner i JW Library – vælg Gendan."
termux-open "$ny"
