# SCM CRM

Schlankes CRM für Speed Care Mineral als Frappe-App für ERPNext v16. Gemeinsame Kontaktquelle
für alle internen Mitarbeiter, mit Schnellerfassung von Messekontakten (Visitenkarte + Sprachnotiz).

Stand: Phase 1 in Arbeit (Ziel: WHX Dubai, 25.–28.01.2027). Die Oberfläche unter `/kontakte`
folgt; dieses Dokument beschreibt den Stand des Backends.

## Datenmodell

Es gibt keine Kopie der Stammdaten. Das CRM nutzt die vorhandenen ERPNext-Typen:

| Im CRM | Gespeichert als |
|---|---|
| Distributor, Kunde | **Customer** (Typ = Kundengruppe) |
| Lieferant | **Supplier** |
| Interessent | **SCM Interessent** (neu) |
| Person | **Contact**, verknüpft über die Tabelle `links` |
| Adresse | **Address**, verknüpft wie Contact |
| Aktivität | **SCM Aktivitaet** (neu, angezeigt als „SCM Aktivität“) |
| Wiedervorlage | **ToDo** |
| Messe | **SCM Messe** (neu) |
| Erfassung vom Handy | **SCM Erfassung** (neu: Fotos, Audio, erkannte Daten, Prüfstatus) |
| Einstellungen | **SCM CRM Settings** (Single) |

Custom Fields an Customer und Supplier liegen im Reiter **CRM** und beginnen mit `scm_`.
Als „Zuständig“ nutzt der Customer das vorhandene ERPNext-Feld *Account Manager*.

Gespeicherte Auswahlwerte sind englisch (z. B. Status `Dormant`); die Benutzer sehen die deutsche
Übersetzung aus `scm_crm/translations/de.csv`.

## Installation

Die App wird wie die anderen Apps über `apps.json` ins Custom Image gebaut:

```json
{ "url": "https://github.com/dstepputat-scm/scm-crm", "branch": "main" }
```

Danach auf der Site (zuerst Test):

```bash
bench --site test.speedcaremineral.com install-app scm_crm
bench --site test.speedcaremineral.com migrate
```

Bei der Installation und bei jedem `migrate` passiert automatisch:

- Rolle **CRM User** („CRM-Benutzer“) und die Custom Fields werden aus den Fixtures angelegt.
- Die Rolle bekommt Rechte an Customer, Supplier (lesen, schreiben), Contact, Address (lesen,
  schreiben, anlegen) sowie Leserechte an Kunden-/Lieferantengruppe, Territory und Währung.

Hinweis zu den Rechten: Für Customer, Supplier, Contact, Address, Customer Group, Supplier Group,
Territory und Currency legt die App *Custom DocPerm*-Einträge an. Frappe übernimmt dabei zuerst alle
vorhandenen Standardrechte (wie beim Rollenberechtigungs-Manager), andere Rollen behalten also ihre
Rechte. Ab dann gelten für diese Doctypes die Custom-Einträge; spätere Änderungen an den
Standardrechten durch ERPNext-Updates greifen dort nicht mehr automatisch.

## Einstellungen (SCM CRM Settings)

| Feld | Bedeutung |
|---|---|
| Anthropic-API-Schlüssel | Schlüssel aus der Console-Organisation (Passwortfeld, nur auf der Site) |
| Modell / Aufwand Visitenkarten | Standard `claude-opus-5-5`, Aufwand `medium` |
| Modell / Aufwand Sprachnotizen | Standard `claude-opus-5-5`, Aufwand `low` |
| Whisper-URL | z. B. `http://whisper:8000` (interner Dienst, siehe unten) |
| Whisper-Modell | `Systran/faster-whisper-small` oder `Systran/faster-whisper-medium` |
| „Ruhend“ vorschlagen nach | Monate ohne Aktivität (Standard 12) |
| Standard-Telefonregion | Ländercode für Nummern ohne Vorwahl (Standard `DE`) |
| Standard-Wiedervorlage | Tage bis zur Fälligkeit, wenn nichts anderes angegeben ist (Standard 7) |

Bei Claude Opus 5.5 und Sonnet 5.5 ist die serverseitige Ausweichlösung für abgelehnte Anfragen
eingeschaltet (`fallbacks: "default"`): Lehnt ein Sicherheitsfilter eine Anfrage ab, beantwortet sie
die API mit einem anderen Modell, statt nichts zu liefern.

## Transkriptionsdienst (Whisper)

`deploy/whisper/docker-compose.whisper.yml` enthält den Block für den Portainer-Stack
(speaches mit faster-whisper, nur CPU, nur intern erreichbar). Nach dem Start einmalig das Modell
laden (aus einem Container des Stacks, z. B. backend):

```bash
curl -X POST http://whisper:8000/v1/models/Systran/faster-whisper-small
```

`deploy/whisper/benchmark.sh <aufnahme.m4a>` misst die Dauer für small und medium.

## Schnellerfassung (Ablauf im Backend)

1. Das Handy lädt eine Erfassung hoch (`scm_crm.api.capture.submit`): Fotos, Audio, Herkunft.
   Die ID erzeugt das Gerät; wiederholtes Hochladen nach Netzabbruch legt nichts doppelt an.
2. Die Kartenerkennung läuft im Hintergrund (Claude API, strenges JSON-Schema). Danach steht die
   Erfassung auf „Zu prüfen“.
3. Der Benutzer prüft die Felder; die Dublettenprüfung (`scm_crm.api.capture.duplicates`) läuft
   live. Beim Speichern (`scm_crm.api.capture.save`) entstehen in einer Transaktion Interessent
   (oder Anhängen an Vorhandenes), Contact, Address und eine Aktivität „Messegespräch“ mit
   Kartenfoto und Audio.
4. Die Sprachnotiz wird danach im Hintergrund abgeschrieben und zusammengefasst; vorgeschlagene
   Aufgaben erscheinen an der Aktivität und werden per Tipp zur Wiedervorlage.

Mindestangaben bei der Schnellerfassung: Name und Firma oder E-Mail. Die übrigen Pflichtfelder
(Typ, Land, Zuständig, Herkunft) prüft das CRM beim Wechsel auf „In Kontakt“.

Telefonnummern, die ERPNext nicht speichern kann, werden nicht verworfen, sondern im Text der
Aktivität vermerkt.

## Dublettenprüfung

Geprüft werden Customer, Supplier, SCM Interessent und Contact über

- E-Mail (exakt, ohne Groß-/Kleinschreibung),
- Telefon (normalisiert auf E.164),
- Firmenname (unscharf, ohne Rechtsformen wie GmbH, Ltd, LLC, FZE),
- E-Mail-Domain bzw. Website (ohne Freemail-Anbieter wie gmail.com).

## Tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app scm_crm
```
