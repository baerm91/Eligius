# Authentifizierter Editor-MCP

`/mcp/editor` ist ein eigener stateless Streamable-HTTP-Server unter ASGI.
`/mcp` behält seine fünf öffentlichen Lesetools. Der Editor stellt diese
Lesetools ebenfalls bereit und ergänzt interne Abfragen und begrenzte Änderungen.

## Aktivierung und Rechte

Im ASGI-Prozess `ELIGIUS_EDITOR_MCP_ENABLED=1` setzen und neu starten.
Standardmäßig aus, unabhängig von `ELIGIUS_MCP_ENABLED`. Wie beim Public-MCP
müssen `ELIGIUS_MCP_ALLOWED_HOSTS`, `ELIGIUS_MCP_ALLOWED_ORIGINS` und
`DJANGO_ALLOWED_HOSTS` zum Deployment passen. Remote über HTTPS; der Reverse
Proxy muss Authorization weiterreichen. WSGI/runserver bedienen den MCP nicht.

Authentifizierung mit vorhandenen DRF-Tokens:

```text
Authorization: Token <vorhandener DRF-Token>
Accept: application/json, text/event-stream
```

Alternativ Django-Session mit passendem `X-CSRFToken`-Header für POST.
Die bestehende CSRF-Origin-Prüfung bleibt aktiv. URL-Tokens werden nicht
akzeptiert. Clients müssen eigene Authentifizierungsheader oder Sessions unterstützen.

Für interne Abfragen genügen die jeweiligen Django-Rechte `slg.view_obj`,
`slg.view_muenztyp` und/oder `slg.view_paket`. Beide Objekttyp-Rechte sind für
gemeinsame Objekt- und Typstatistiken erforderlich. Jede Schreibaktion prüft
weiterhin das passende `change_*`-Recht. Die Modelrechte gelten global.

### Befristeter Lesezugang für Server-Integrationen

Ein aktives Django-Konto ohne Staff- oder Schreibrechte mit den passenden
`view_*`-Rechten anlegen. Ein zufälliges Geheimnis mit mindestens 32 Bytes
Entropie erzeugen und nur dem Server des Clients geben. In Eligius den
Kontonamen als `ELIGIUS_INTEGRATION_USERNAME`, den hexadezimalen SHA-256-Hash
des Geheimnisses als `ELIGIUS_INTEGRATION_TOKEN_SHA256` und den Ablauf als
`ELIGIUS_INTEGRATION_EXPIRES_AT` (ISO 8601 mit Zeitzone) konfigurieren.
Der Client schickt `Authorization: Bearer <Geheimnis>`. Der Zugang gilt für
freigegebene Katalog-Lesetools unter `/mcp/editor` und für
`POST /api/objekte/bulk/`. Der Bulk-Aufruf akzeptiert optional `Slg`
und `SlgTeil` als numerische IDs und meldet mehrdeutige Inventarnummern
separat unter `ambiguous_invnrs`.

`get_coin_types_status` liest bis zu 100 Typen mit Workflow, Zeitstempel
und separater Liste fehlender IDs. `list_packages` kann mit
`include_stats=true` Kontrollzahlen mitliefern. `get_package_objects`
liefert Paketmitglieder seitenweise und sammlungsbezogen.

## Tools

| Vorschau | Anwenden | Vorschauparameter |
| --- | --- | --- |
| preview_type_assignment | assign_coin_type | object_ids, type_id, optional Typ_unsicher |
| preview_type_removal | remove_coin_type | object_ids |
| preview_coin_type_update | apply_coin_type_update / update_coin_type | type_id, changes |
| preview_update_unidentified_object_data | update_unidentified_object_data | object_ids, changes |
| preview_update_unidentified_legend | update_unidentified_legend | object_ids, changes (avleg/rvleg) |
| preview_update_object_measurements | update_object_measurements | object_ids, changes (gewicht/durchmesser/stempelstellung) |
| preview_update_object_note | update_object_note | object_ids, changes (anmerkung) |
| preview_coin_type_legend | update_coin_type_legend | type_id, changes (avleg/rvleg) |
| preview_workflow_status | set_workflow_status | model (Obj/Muenztyp), record_ids, workflow_id |

Apply nimmt `preview_token` und `confirmed=true` entgegen; Workflow zusätzlich
das gewählte `model`. Ohne Bestätigung keine Änderung. Der Client muss die
Vorschau dem Benutzer vorlegen; der Server kann diese Benutzerinteraktion
nicht verifizieren.

`changes` akzeptiert ausschließlich die in der Toolbeschreibung genannten
Django-Feldnamen. Relationen nehmen IDs, `null` löscht einen Wert. ORM-Pfade
und fremde Felder werden abgelehnt. Django-Feldvalidierung, Dezimalpräzision,
Stempelstellungs-Choices, Datumsreihenfolge und nichtnegative Maße werden
geprüft. Maximal 100 unterschiedliche Objekt-IDs; genau ein Typ pro Typänderung.

Weitere Abfragen: `get_editor_object(object_id)` liefert `object_data` und
`coin_type` getrennt (change_obj erforderlich).
`search_coin_types(mint_id, nominal_id, page)` findet Typen, 25 pro Seite.
Die fünf bekannten Public-Lesetools bleiben verfügbar.

Beispiel für tools/call:

```json
{"name":"preview_type_assignment","arguments":{"object_ids":[123],"type_id":456}}
```

Nach Prüfung der alten/neuen Zuordnung und ausdrücklicher Bestätigung:

```json
{"name":"assign_coin_type","arguments":{"preview_token":"<aus Vorschau>","confirmed":true}}
```

Münzstätte eines Typs ändern:

```json
{"name":"preview_coin_type_update","arguments":{"type_id":456,"changes":{"Mzstaette":789}}}
```

Die Vorschau zeigt Model, alte/neue Werte und Anzahl zugeordneter Objekte.
Es wird ausschließlich Muenztyp geändert. Bei bestimmten Objekten lehnen
Unbestimmten-Tools neue direkte typbezogene Werte ab; erlaubt ist dort nur das
Leeren (`null`/`""`) gespeicherter Obj-Altangaben, da diese in Browse, Detail
und OAI Vorrang vor den Münztypangaben haben.

Auch `Muenztyp.link` ist über `preview_coin_type_update` bearbeitbar. Zum
Entfernen `changes: {"link": null}` (alternativ `{"link": ""}`) übergeben,
danach mit dem Vorschau-Token `apply_coin_type_update` ausführen. Neue Werte
unterliegen der bestehenden URL-Feldvalidierung. Für die Typen 2503, 12829,
12728, 11085, 13306 und 13305 wird jeweils eine eigene Vorschau und Bestätigung
benötigt. Die Freischaltung im Code ändert keine bestehenden Daten.

## Speicherung und Konflikte

### Beschreibender Titel und Prägeherren

`preview_coin_type_update(type_id, changes={"titel": "Neuer Titel"})` erlaubt
jetzt den beschreibenden `Muenztyp.titel` (maximal 200 Zeichen). Apply erfolgt
wie bisher über `apply_coin_type_update`. `muenztyptitel` (Katalogzitat) und
Obj-Titel bleiben unverändert; keine automatische Titelgenerierung.

Für Prägeherren (ausschließlich Funktion 1) gibt es separate Tools:

```json
{"name":"preview_coin_type_ruler","arguments":{"type_ids":[123,456],"person_id":2622,"side":"av","mode":"add"}}
```

Die IDs sind Beispiele. `mode="add"` ergänzt fehlende Zuordnungen, ohne
bisherige Prägeherren zu entfernen. `mode="replace"` entfernt dagegen alle
anderen Personen mit Funktion 1 auf der gewählten Seite und setzt dort die
angegebene Person als einzigen Prägeherrn. Die Vorschau zeigt die exakten
entfernten Relations-IDs sowie den vollständigen alten/neuen Relationsstand.
Die andere Seite und andere Rollen (auch 2, 6 und 7) bleiben erhalten.

```json
{"name":"assign_coin_type_ruler","arguments":{"preview_token":"<aus Vorschau>","confirmed":true}}
```

Erforderlich: `slg.change_muenztyp` und `slg.add_mztyp_person`, beim Ersetzen
zusätzlich `slg.delete_mztyp_person`. Bis zu 100 Typen pro atomarem Batch;
Audit, Konfliktprüfung und bestehende Anzeigeprojektion wie bei Dargestellten.
Titeländerungen erfolgen separat. Nicht zu ändernde Typen (z. B. bewusst
beibehaltene Divus-Typen) dürfen nicht in der vom Client übergebenen ID-Liste
stehen. Der Server leitet keine fachlichen Ausnahmen aus Titeltexten ab.

### Dargestellte Personen am Münztyp

Die Relation ist `Muenztyp → Mztyp_Person → Person`, mit
`idfk_PersonFunktion=2` (bestehende Browse-Semantik für Dargestellte).
`appears_on_rev=true` bedeutet Revers, `false` Avers. Sie hängt nicht an
`rv_bildtyp`. `Obj_Person` ist ein separater Objektkontext.

Für additive Zuweisungen gibt es zwei separate Tools:

```json
{"name":"preview_assign_depicted_person","arguments":{"type_ids":[123,456],"person_id":2622,"side":"rv"}}
```

Die Typ-IDs im Beispiel sind Platzhalter. Bis zu 100 unterschiedliche IDs
(also auch 30 Münztypen) können gemeinsam geprüft werden. Die Vorschau nennt
Person, Funktion, Seite, alte/neue Relationen, bereits vorhandene Zuordnungen
und die Zahl betroffener Objekte. Bestehende Personen auf beiden Seiten und
andere Rollen bleiben erhalten; es wird ausschließlich ergänzt.

```json
{"name":"assign_depicted_person","arguments":{"preview_token":"<aus Vorschau>","confirmed":true}}
```

Benötigt `slg.change_muenztyp` **und** `slg.add_mztyp_person` (die bestehenden
Parent-/Inline-Rechte im Django-Admin). Vorschau und Apply prüfen beide Rechte.
Der komplette Batch wird atomar mit Audit und bestehender MTOA-Projektion
ausgeführt. Der Typ erhält nur einen neuen modified_at-Zeitstempel; Obj,
Obj_Person, Bildtypen und andere Typfelder bleiben unverändert. Keine neuen
Tabellen oder Migrationen. Ist die Relation bereits vorhanden, bleibt der
entsprechende Typ unverändert, ohne doppelten Eintrag oder Audit einer Änderung.
Ein vollständig unveränderter No-op kann wiederholt werden.

Konfliktprüfung umfasst auch den bisherigen Relationsstand (Through-Änderungen
müssen modified_at nicht aktualisieren), die Person, Funktion und die
Objektzuordnungen. Das normale `preview_coin_type_update` akzeptiert weiterhin
keine frei benannten Personenfelder. Nach Deployment und ASGI-Neustart werden
30 Editor-Tools registriert (einschließlich der zwei Prägeherren-Tools). Bestehende Daten werden beim Deployment
nicht zugeordnet.

Keine neuen Models, Tabellen, Migrationen oder Preview-Datensätze.
Modellzuordnung: [EDITOR_MCP_PLAN.md](EDITOR_MCP_PLAN.md). Andere Personenrollen
als 1/2, frei wählbare Relationslöschungen und Offizinänderungen an bestimmten
Objekten gehören nicht zum Schreibumfang.

Signierte Vorschauen gelten zehn Minuten und binden Benutzer, Aktion und
geprüfte Daten. Apply vergleicht vollständige Hauptzeilen einschließlich
modified_at, bei Typzuweisung den Zieltyp und bei Typänderung die
Zuordnungsmenge. Manipulation, Ablauf, Rechteentzug oder Konflikt erfordern
eine neue Vorschau. Erfolgreiches Apply macht den bisherigen Token ungültig.

Änderung, LogEntry und bestehende MTOA-Projektion werden gemeinsam atomar
gespeichert. Das Audit enthält Benutzer, Zeitpunkt, Model/ID, Aktion und
alte/neue Werte. Die Projektion wird über die bestehende Funktion in Batches
aktualisiert, auch bei mehr als 500 Objekten. Keine Typdatenkopie in Obj.
Gezielte UPDATEs verhindern fachfremde Default-Ergänzungen aus Model.save;
geändert werden nur bestätigte Felder und modified_at. Fehler im Audit oder
Projektionsaufbau rollen alles zurück.

## Tests

```powershell
.venv/Scripts/python.exe manage.py test slg.test_editor_persons slg.test_editor_mcp slg.test_mcp slg.test_webmcp --settings=djangoproject.test_settings --noinput
```

Isolierte SQLite-Testdatenbank: echte HTTP-MCP-Aufrufe für Token-/Session-Auth,
CSRF und Preview/Apply; Service-Tests für Modellgrenzen, Audit, Konflikte,
Replay und Bulk-Rollback. Bestehende Public-/WebMCP-Tests laufen mit.
MySQL-spezifische parallele Transaktionen sind in der Deployment-Umgebung
gesondert zu prüfen. Die Tests verbinden sich nicht mit der Entwicklungsdatenbank.

Der zusätzliche vollständige Lauf (`test slg`) enthält sieben unabhängig
reproduzierbare Bestandsfehler in `slg.tests`: vier ObjSave-Testfixtures mit
fehlenden Standard-Fremdschlüsseln und drei RDF-Tests wegen des Query-Pfads
`obj_ref_set` statt `obj_ref`. Diese fachfremden Stellen wurden nicht geändert.
