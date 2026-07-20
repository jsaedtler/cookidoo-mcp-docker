# Feature: Rezeptfotos fuer Custom Recipes

Status: Implementiert, unkommittiert (2026-07-20); der e2e-Lauf auf cookidoo.de
(partieller PATCH, Device-View) steht noch aus. Ausloeser: Rezept aus PDF angelegt,
Foto aus dem PDF fehlte auf Cookidoo.

## Antwort auf die Ausgangsfrage

Ja, Cookidoo kann Fotos ueber die API verarbeiten. Der Upload-Flow ist von zwei
unabhaengigen Projekten reverse-engineered und einer davon hat ihn Ende-zu-Ende
mit echten Netzwerk-Captures bewiesen (Stand 19.07.2026):

- gaspareu/recipe-hug `docs/COOKIDOO-CONTRAT.md` - detailliertes Contract-Dokument
  mit Konfidenz-Markern, Flow "integralement prouve de bout en bout"
- kzarzycki/cookidoo-recipes `src/cookidoo_mcp/client.py` - funktionierende
  Python/aiohttp-Implementierung auf Basis derselben cookidoo-api-Session wie unsere

## Der Upload-Flow (3 Schritte)

```
1) POST {base}/created-recipes/{lang}/image/signature
   Body: {"source": "uw", "timestamp": <unix-sekunden>}     -> {"signature": "..."}
   (authentifizierte Cookidoo-Session, wie unsere anderen created-recipes-Calls)

2) POST https://api-eu.cloudinary.com/v1_1/vorwerk-users-gc/image/upload   (multipart)
   Felder: file=<binaer>, api_key=993585863591145, timestamp, source=uw,
           upload_preset=prod-customer-recipe-signed, signature
   -> {"public_id": "prod/img/customer-recipe/<zufall>", "format": "jpg", ...}
   (api_key und upload_preset sind oeffentlich sichtbar im Browser-Widget, keine Secrets)

3) PATCH {base}/created-recipes/{lang}/{id}
   {"image": "<public_id>.<format>", "isImageOwnedByUser": true}
```

Fakten aus dem Contract-Dokument:

- `image`-Feld im Rezeptdokument validiert gegen Pattern
  `^((prod|nonprod)/img/customer-recipe/)?[A-Za-z0-9-_]{1,}.(bmp|jpe|jpeg|jpg|png)$`
- Beim Lesen wird `image` zur CDN-URL mit literalem `{transformation}`-Platzhalter
  (`https://ugc.assets.tmecosys.com/image/upload/{transformation}/prod/img/customer-recipe/x.jpg`);
  Cookidoo ergaenzt zusaetzlich `descriptiveAssets` (square/portrait/landscape)
- Schreibfeld heisst `isImageOwnedByUser`, Lesefeld `isImageCopyrightOwned`
- Rate limit ca. 10 Requests/Minute beobachtet

## Wichtige Nebenfunde (unabhaengig vom Bild-Feature)

1. **Full-View-Header**: `GET /created-recipes/{lang}/{id}` mit
   `Accept: application/vnd.vorwerk.customer-recipe.full+json` liefert das komplette
   Dokument INKLUSIVE Annotationen. Unsere bisherige Annahme "Annotations-Persistenz
   ist per API nicht verifizierbar" (CLAUDE.md) ist damit ueberholt - der einfache
   GET liefert nur die vereinfachte schema.org-Sicht.
2. **Device-View**: `GET /created-recipes/{lang}/device/recipes/{id}` liefert das
   Rezept so, wie der TM7 es empfaengt (`Type: "CustomerAnnotations"` = gefuehrter
   Schritt, `"CustomerText"` = degradiert). Das ist der Validierungs-Orakel fuer
   unseren offenen Punkt "TTS-Annotationen am Geraet verifizieren" - ganz ohne TM7.
3. **Partieller PATCH funktioniert** (auf cookidoo.fr per Sonde bewiesen): ein PATCH
   mit nur `{name}` oder `{image, isImageOwnedByUser}` laesst die uebrigen Felder
   unangetastet. Widerspricht unserer bisherigen "PATCH braucht das komplette
   Dokument"-Annahme; vor Verlass darauf einmal live auf cookidoo.de verifizieren
   (e2e), sonst Fallback: Full-View lesen und komplettes Dokument zurueckschreiben.

## Entscheidungen (2026-07-20 mit Joerg geklaert)

- [x] Bildquelle: **beides** - `image_url` (Server laedt herunter) oder `image_base64`
      (PDF-Fall in claude.ai; Claude verkleinert vorher auf ~800px JPEG).
- [x] Tool-Zuschnitt: **beides** - eigenes Tool `set_recipe_image(recipe_id, ...)`
      fuer bestehende Rezepte plus optionale `image_url`/`image_base64`-Parameter in
      `upload_recipe` (intern derselbe Client-Pfad).
- [x] Nebenfunde: **mitnehmen** - `get_custom_recipe` nutzt die Full-View
      (Annotationen sichtbar), Device-View dient als e2e-Orakel fuer Annotationen.
- [x] `isImageOwnedByUser`: fest `false` (Fotos stammen typischerweise aus PDFs oder
      von Websites; Anzeige ist laut recipe-hug-Sonde in beiden Faellen identisch).
- [x] SSRF-Schutz bei URL-Quelle: https-only (in der Umsetzung auch nach
      Redirects erzwungen, da aiohttp sonst einem Downgrade auf http folgt),
      Groessenlimit 10 MB (streamend geprueft). Statt des urspruenglich
      geplanten Content-Type-Checks prueft die Umsetzung die Magic Bytes
      (nur JPEG/PNG) - Header fremder Hosts sind nicht vertrauenswuerdig.
      Keine Host-Allowlist (Single-User, OAuth-geschuetzt, beliebige
      Rezept-Websites sind der Anwendungsfall).

## Umsetzungsplan (TDD)

1. e2e zuerst (`tests/test_e2e.py`, skip ohne Credentials, finally-Cleanup):
   a) Bild-Roundtrip: Testrezept anlegen, Mini-JPEG per Base64 hochladen, Full-View-GET
      prueft `image` gesetzt; verifiziert nebenbei, ob partieller PATCH auf cookidoo.de
      funktioniert (sonst Fallback: Full-View lesen, komplettes Dokument schreiben).
   b) Annotations-Orakel: Rezept mit TTS-Schritt hochladen, Device-View-GET prueft
      `Type: "CustomerAnnotations"` (nicht `CustomerText`) - schliesst den offenen
      Verifikations-Punkt aus v1.
2. Integrationstests mit aioresponses (`tests/test_cookidoo_client.py`):
   Signatur-Endpoint, Cloudinary-POST (multipart), partieller PATCH; Fehlerfaelle
   (Signatur-Response ohne signature, Cloudinary 4xx, Download liefert kein image/*).
3. Server-Tests (`tests/test_server.py`, in-memory Client): neues Tool sichtbar,
   Parameter-Validierung (genau eine Quelle: url XOR base64), Delegation an Client.
4. Unit-Tests: Base64-Decode, Groessenlimit, Formaterkennung (JPEG/PNG-Magic-Bytes).
5. Implementierung:
   - `cookidoo_client.py`: `set_recipe_image(recipe_id, ...)` mit 3-Schritt-Flow,
     Full-View-Accept fuer `get_custom_recipe`, Device-View-Getter (nur e2e/intern)
   - `server.py`: Tool `set_recipe_image`, optionale Bild-Parameter in `upload_recipe`
   - `guidance.py`: Foto-Faehigkeit dokumentieren, Hinweis an Clients: Bild vor
     Base64-Einbettung auf ~800px verkleinern (JPEG, Qualitaet ~70)
   - `CLAUDE.md`: ueberholten Fakt "Annotations-Persistenz nicht per API pruefbar"
     durch Full-View/Device-View-Wissen ersetzen, Bild-Flow ergaenzen

## Log

- 2026-07-20: Recherche abgeschlossen. Upload-Flow gefunden (recipe-hug Contract-Doku
  + kzarzycki Python-Implementierung), Nebenfunde Full-View/Device-View/partieller
  PATCH dokumentiert. Scope-Fragen an Joerg.
- 2026-07-20: Entscheidungen geklaert (beide Bildquellen, eigenes Tool + upload_recipe-
  Parameter, Nebenfunde mitnehmen). Umsetzungsplan steht, warte auf Freigabe.
- 2026-07-20: Umsetzung abgeschlossen (unkommittiert): 3-Schritt-Flow in
  `cookidoo_client.set_recipe_image`, Tool `set_recipe_image` plus
  `image_url`/`image_base64` in `upload_recipe` (Bildfehler dort nur als
  `image_warning`), Full-View-GET fuer `get_custom_recipe`, Device-View-Getter,
  Guidance/README/CLAUDE.md aktualisiert. SSRF-Entscheidung praezisiert:
  Magic-Byte-Erkennung (JPEG/PNG) ersetzt den Content-Type-Check, https-only
  gilt auch nach Redirects. Review-Fixes: Fehler fremder Hosts (Bild-Host,
  Cloudinary) werden nicht mehr ueber den 401-sensitiven `_raise_for_status`
  als Cookidoo-Session-Ablauf fehlklassifiziert, Fehler-Bodies fremder Hosts
  werden auf 4 KiB begrenzt gelesen, oversized `image_base64` wird vor dem
  Decodieren abgewiesen, e2e prueft nach dem Bild-PATCH auch den Erhalt von
  Name/Schritten/Zutaten und pausiert zwischen den Tests (Rate-Limit).
  Offen: e2e-Lauf auf cookidoo.de (partieller PATCH, Device-View).
- 2026-07-20: e2e-Lauf auf cookidoo.de bestanden (alle 4 Tests). Live-Befunde:
  (1) Partieller PATCH mit nur `{image, isImageOwnedByUser}` funktioniert auch
  auf cookidoo.de - Name, Schritte und Zutaten bleiben erhalten, kein Fallback
  auf das Vollschreibdokument noetig. (2) Device-View liefert
  `Type: "CustomerAnnotations"` fuer den TTS-Schritt - Annotations-Orakel
  bestanden, offener v1-Punkt geschlossen. (3) Cloudinary lehnt Bilder unter
  80x80 Pixel ab ("minimum pixel resolution for aws_rek moderation") und
  transkodiert PNG-Uploads serverseitig zu jpg; der e2e-Test erzeugt deshalb
  ein 100x100-PNG programmatisch (struct+zlib) und akzeptiert jede bekannte
  Bild-Extension im Ergebnis.
- 2026-07-20: Nachtrag 80x80-Minimum: Dimensionscheck aus PNG/JPEG-Headern
  (ohne neue Dependency, permissiver Fallback bei unparsebaren Headern) mit
  klarer Fehlermeldung vor jedem Netzwerk-Call; Minimum in Tool-Docstrings,
  Guidance und README dokumentiert.
- 2026-07-20: Feedback Christina (Zutaten fehlen zum Abhaken am Schritt):
  Live-Diagnose zeigte, dass INGREDIENT-Annotationen nur bei exaktem
  Namens-Match entstehen - qualifizierte Zutatennamen ("Cashewkerne
  (natur, ungeroestet)", "Olivenoel (optional)") matchten den blanken
  Namen im Schritttext nicht. Fix: Matcher probiert zusaetzlich den Namen
  ohne Klammer-/Komma-Qualifizierer (mit Ueberlappungsschutz), description
  wird jetzt vertragskonform als String geschrieben (Lese-Form ist das
  Objekt), Guidance erklaert die Verknuepfungsregel. Devices zeigen
  IngredientNotation inkl. Menge - verifiziert per Device-View-Vergleich
  mit einem Cookidoo-annotierten Referenzrezept.
- 2026-07-20: Matcher erweitert nach Test am Mohn-Pudding-Kuchen: jede Zutat
  verlinkt nur einmal pro Rezept in Schrittreihenfolge (loest doppelte Kerne
  wie "Zucker (fuer den Teig)"/"Zucker (fuer die Fuellung)"), "X oder Y"-
  Alternativen werden einzeln probiert, zweiter Durchgang matcht deutsche
  Komposita ueber Wortendungen (min. 6 Zeichen, laeuft erst nach allen
  exakten Matches). Dry-Run gegen beide Live-Rezepte: alle Zutaten verlinken
  im richtigen Schritt.
