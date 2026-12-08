# Morgenblatt – Redaktions-Anleitung (05:00 Uhr Automation)

## Ablauf pro Ausgabe
1. **Rohdaten sammeln (0 Tokens):**
   `powershell -ExecutionPolicy Bypass -File c:\Antigravity\morgenblatt\scripts\fetch-sources.ps1`
   Ergebnis liegt in `staging/latest_raw.json` (inkl. **Reddit Top-Posts + Reddit-Bildern**, GitHub, Hacker News, Heise, The Verge, TechCrunch, ORF, OÖN, Handelsblatt, Tagesschau).
   **Pflicht-Ergänzung für X (Twitter) & virale Reddit-Diskussionen:**
   Führe zusätzlich 2–3 kurze `search_web`-Abfragen nach den wichtigsten **X (Twitter)-Tech/KI-Diskussionen und Ankündigungen der letzten 24 Stunden** aus (z. B. `site:x.com AI OR LLM OR OpenAI OR Nvidia OR launch today` / aktuelle virale X-Tech-Threads). **Reddit und X haben höchste Priorität** im Tech-Teil!
2. **Konfig & Gedächtnis laden:**
   - `config.json` (Ressorts, Länge, `user_note_for_next_edition`)
   - `memory/covered.json` (bereits berichtete Artikel/Fakten → **keine Duplikate!**)
   - `memory/dossiers.json` (laufende Themen → neue Entwicklungen auf die **Updates**-Seite; beendete Themen auf `concluded` setzen)
3. **Ausgabe planen (Blattplanung):**
   - **Sprache:** Deutsch, seriöser moderner Zeitungsstil.
   - **Reihenfolge:**
     1. Titelseite + Themenweiser „Heute im Blatt“ (besondere Themen `underlined: true`, **kein** „HIGHLIGHT“-Label)
     2. **Tech** (Hauptteil: KI, Produkt-Launches, GitHub, Reddit, Hacker News)
     3. **Updates & Dossiers** (nur echte Neuigkeiten + 1 Satz *Bisher*, Status `active` oder `concluded`)
     4. **Österreich** (wichtige Landes-News)
     5. **Welt & Wirtschaft** (zum Abschluss, Fokus auf Wirtschaft & Märkte)
   - **Spannungsbogen:** Die besten/coolsten Themen **nicht** direkt aneinanderpacken, sondern über die Seiten verteilen!
   - **Umfang:** Ausführlich (genug Lesestoff für den ganzen Tag).
4. **Echte Bilder sichern:**
   - Für Artikel mit echten Produktfotos, Reddit-Bildern, GitHub-Previews oder Pressefotos das Bild lokal laden:
     `powershell -ExecutionPolicy Bypass -File c:\Antigravity\morgenblatt\scripts\download-image.ps1 -Url "<URL>" -OutFile "c:\Antigravity\morgenblatt\public\editions\YYYY-MM-DD\images\<id>.jpg"`
   - Hat ein Artikel kein echtes Bild, `image` einfach weglassen.
5. **Speichern & Archiv aktualisieren:**
   - Ausgabe nach `public/editions/YYYY-MM-DD/edition.json` (Format wie `schema/edition-format.json`).
   - `public/editions/index.json` aktualisieren (`latest` + neuen Eintrag oben anfügen).
   - Neue Fakten in `memory/covered.json` und Änderungen in `memory/dossiers.json` eintragen.
   - Falls `user_note_for_next_edition` gesetzt war, danach wieder leeren.
6. **In den Online-Briefkasten pushen:**
   `cd c:\Antigravity\morgenblatt; git add .; git commit -m "Ausgabe YYYY-MM-DD"; git push`
   GitHub Actions deployt die neue Ausgabe in ~30 Sekunden automatisch auf `https://sleepingcat10309-stack.github.io/Morgenblatt/`.
