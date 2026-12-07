# Impfpraxis NÖ Karte

Lädt die Impf-PDFs von https://www.arztnoe.at/impfpraxis-noe, liest die Ordinationen aus,
ergänzt Adresse, Telefon und Ordinationszeiten von den Detailseiten und erzeugt
`site/data.json` für die Karte in `site/index.html`.

Benötigt Python 3.9+ und `pdftotext`/`pdftoppm` (poppler).

    python impfliste.py               # baut site/data.json
    python impfliste.py --max-age 7   # Detailseiten älter als 7 Tage neu laden (Standard 30)
    ./publish.sh                      # bauen und auf Branch "pages" pushen

Detailseiten und Geokoordinaten (Nominatim) werden in `aerzte.sqlite` gecacht.
GitHub Pages: Settings -> Pages -> Branch `pages`, Ordner `/`.

Lokal ansehen: `python -m http.server -d site`

## Lizenz

Code unter MIT-Lizenz (siehe `LICENSE`). Die Daten stammen von der Ärztekammer für Niederösterreich, Kartendaten © OpenStreetMap-Mitwirkende.
