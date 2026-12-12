# Trenniradar

Live: https://laruut.github.io/trenniradar/ · Deslop-diff: https://laruut.github.io/trenniradar/deslop/ · Telegram: https://t.me/trenniradar

Iseuuenev spordi-dashboard Tallinna jooksjale ja HYROX-i sportlasele. AI Dads ülesanne nr 7.

Leht annab iga päev vastuse küsimusele: kas täna saab õues joosta, millal on nädala parim aeg pikaks jooksuks ja kui palju jäänud on peaeesmärgini (Tallinna Maraton, september 2027).

## Mis siin on

- `fetch.py` kogub avalikke andmeid ja kirjutab need faili `data/latest.json`. Allikad:
  - Open-Meteo prognoos ja arhiiv (API);
  - Terviseameti nädalaülevaade (register, PDF);
  - jooks.ee osalustasud (kraabitud leht);
  - varustuse hinnad hinnavaatlus.ee-st ja varuste.net-ist (kraabitud lehed, `tools/prices.py`);
  - võistluste ametlikud lehed: korra päevas kontrollitakse, kas leht vastab ja kuupäev on lehel kirjas.
- `.github/workflows/update.yml` + `tools/loop.sh` uuendavad andmeid iga tunni 5. minutil ja salvestavad muudatused reposse. Käsitsi ei kopeerita midagi.
- `index.html` on leht, mis loeb faili `data/latest.json` (GitHub Pages).
- `config.json` sisaldab starte, võistlusi, varustust ja reegleid. Andmeid muuda ainult siin.
- Telegram: iga uus „Mis muutus eilsest“ rida saadetakse ühe korra.

## Seadistus

1. Lisa repo saladused `TELEGRAM_BOT_TOKEN` ja `TELEGRAM_CHAT_ID` (Settings → Secrets and variables → Actions).
2. Lülita sisse Pages (Settings → Pages → Deploy from a branch → main / root).
3. Käivita Actions → „Uuenda andmeid“ → Run workflow, märgi linnuke „Saada Telegrami proovisõnum“.

## Telegram

- Iga päev pärast kella 05:00 tuleb esimese jooksuga hommikune kokkuvõte: tänane jooksuaken, pika jooksu parim aeg, päevi peaeesmärgini ja „Mis muutus eilsest“.
- Päeva jooksul tulevad uued muutused eraldi sõnumina, igaüks ainult üks kord.

## Kuidas tunnine uuendus töötab

GitHubi ajastatud töövoog (`schedule`) jätab käivitusi vahele (8.–9.12 käis 21 tunni jooksul ainult üks kord), seepärast see ainult taaskäivitab ahelat.

1. Töövoog käivitab `tools/loop.sh`, mis uuendab andmeid kohe ja seejärel iga tunni 5. minutil.
2. Umbes 5,5 tunni pärast käivitab skript sama töövoo uuesti (`gh workflow run`, GITHUB_TOKEN, õigus `actions: write`). Nii jookseb ahel ööpäevaringselt.
3. Kui ahel peaks katkema, käivitab `schedule` (minutitel 17 ja 47) selle uuesti. `concurrency` hoolitseb, et korraga käib ainult üks.
4. Lehel on „Uuendatud HH:MM · uueneb ise iga tund“. Kui andmed on üle 2,5 tunni vanad, näitab leht hoiatust.

Avalikus repos on GitHub Actions tasuta.

### Lisaäratus (valikuline)

Väline äratus, näiteks cron-job.org, ei ole vajalik, aga ei sega:

1. GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token. Repository access: ainult `trenniradar`. Permissions: Actions → Read and write.
2. cron-job.org → Create cronjob:
   - URL: `https://api.github.com/repos/laruut/trenniradar/actions/workflows/update.yml/dispatches`
   - Schedule: iga tund (nt minutil 5)
   - Advanced → Request method: POST
   - Headers: `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`
   - Request body: `{"ref":"main"}`

## Kohalik test

```
python3 tools/make_fixtures.py
python3 fetch.py --offline --now 2026-12-08T12:44
python3 tools/build.py
```

Lehel kasutatakse ainult avalikku infot. Eraisikute andmeid ei koguta.
