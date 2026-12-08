# Trenniradar

Iseuuenev spordi-dashboard Tallinna jooksjale ja HYROX-i sportlasele. AI Dads ülesanne nr 7.

Leht annab iga päev vastuse küsimusele: kas täna saab õues joosta, millal on nädala parim aeg pikaks jooksuks ja kui palju jäänud on peaeesmärgini (Tallinna Maraton, september 2027).

## Mis siin on

- `fetch.py` kogub avalikke andmeid ja kirjutab need faili `data/latest.json`. Allikad on Open-Meteo prognoos ja arhiiv (API) ning Terviseameti nädalaülevaade (PDF).
- `.github/workflows/update.yml` käivitab `fetch.py` iga tund ja salvestab muudatused reposse.
- `index.html` on leht, mis loeb faili `data/latest.json` (GitHub Pages).
- `config.json` sisaldab starte, võistlusi, varustust ja reegleid. Andmeid muuda ainult siin.
- Telegram: iga uus „Mis muutus eilsest“ rida saadetakse ühe korra.

## Seadistus

1. Lisa repo saladused `TELEGRAM_BOT_TOKEN` ja `TELEGRAM_CHAT_ID` (Settings → Secrets and variables → Actions).
2. Lülita sisse Pages (Settings → Pages → Deploy from a branch → main / root).
3. Käivita Actions → „Uuenda andmeid“ → Run workflow, märgi linnuke „Saada Telegrami proovisõnum“.

## Kohalik test

```
python3 tools/make_fixtures.py
python3 fetch.py --offline --now 2026-12-08T12:44
python3 tools/build.py
```

Lehel kasutatakse ainult avalikku infot. Eraisikute andmeid ei koguta.
