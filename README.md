# Italia Meteo Lab

Suite Python locale e pubblicabile per acquisire, conservare, validare, analizzare e visualizzare osservazioni meteorologiche italiane. Il progetto mantiene il dato originale, usa DuckDB, aggiorna le sorgenti in modo incrementale e genera una dashboard HTML completamente offline.

> **Stato:** base operativa `0.1.0`. Il CSV incluso è solo dimostrativo e ogni riga è marcata `DEMO`; non rappresenta misure ufficiali. Gli eventi automatici non sono allerte meteo e devono essere verificati presso la fonte titolare.

## Funzioni disponibili

- plugin sostituibili per sorgenti, con import CSV reale e stub ARPA documentato;
- plugin realtime ufficiale per l'Open Data della Provincia autonoma di Bolzano, disabilitato per default;
- plugin nazionale MeteoHub con scoperta automatica delle reti regionali, API asincrona e replay delle correzioni;
- snapshot immutabili in `data/raw/` e deduplicazione SHA-256;
- tabelle DuckDB per stazioni, dati raw/validati, riepiloghi, climatologie, estremi, eventi e log;
- controlli fisici, temporali, duplicati, buchi e salti improvvisi;
- dew point, heat index e wind chill derivati senza alterare il grezzo;
- indici termici e pluviometrici, estremi assoluti, aggregazioni giornaliere/mensili/annuali;
- climatologie personalizzabili, percentili, anomalie, z-score, trend lineare, Mann–Kendall e Sen;
- Climate Detective per code percentile, record potenziali, sequenze termiche e accumuli 2/3/5/7/10/30 giorni;
- soglie del Detective ancorate alla normale configurata e nessun allarme con campione storico insufficiente;
- dashboard offline responsiva con mappa cliccabile, ricerca stazioni, serie,
  fascia climatologica, anomalie, classifica nazionale e stato delle fonti;
- CSV, JSON, GeoJSON, Markdown, HTML e grafici Plotly;
- sync Git locale o GitHub Git Database API, con token solo da ambiente e scansione preventiva dei segreti;
- anteprima GitHub predefinita, manifest pubblico controllato e commit API atomico.

## Installazione Windows

Richiede Python 3.11 o successivo.

```powershell
cd "E:\meteo\test 56\italia-meteo-lab"
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m italiameteolab full-run
```

In alternativa fare doppio clic su `avvia_italia_meteo_lab.bat`: crea l'ambiente al primo avvio e poi esegue sempre l'intera pipeline.

La dashboard viene scritta in `data/exports/dashboard.html`. È autosufficiente e non richiede Internet.

## CLI

```text
python -m italiameteolab update
python -m italiameteolab analyze
python -m italiameteolab dashboard
python -m italiameteolab detect-events
python -m italiameteolab export
python -m italiameteolab github-sync
python -m italiameteolab full-run
python -m italiameteolab status
```

Senza comando viene eseguita `full-run`. Usare `--config percorso.yaml` per una configurazione alternativa e `--no-charts` per saltare i grafici separati.

## Importare un CSV

Il formato lungo minimo è:

```csv
station_id;timestamp;variable;value
udine;2026-07-09 12:00;temperature_max;34,2
```

Sono supportati alias italiani per colonne e variabili, separatore configurabile, virgola decimale e timestamp localizzati con gestione ora solare/legale. Metadati consigliati: `station_name`, `network`, `region`, `latitude`, `longitude`, `elevation_m`, `unit`, `source_quality`.

Aggiornare `sources` in `config/default.yaml`. Le sorgenti semplici leggono i record successivi all'ultimo timestamp; MeteoHub rilegge intenzionalmente gli ultimi giorni per acquisire correzioni tardive. Il vincolo `observation_id` impedisce di duplicare un valore identico, mentre una correzione viene conservata come nuova versione raw.

## Fonti regionali ufficiali dirette

La configurazione include tre canali indipendenti da MeteoHub: ARPAE
Emilia-Romagna (realtime a 15 minuti), ARPA FVG/OSMER (dati giornalieri) e
Provincia autonoma di Bolzano (realtime Open Data). Le risposte originali sono
conservate in `data/raw` e un guasto regionale non interrompe le altre fonti.
Dettagli e limiti sono in [docs/FONTI_REGIONALI.md](docs/FONTI_REGIONALI.md).

## Storico nazionale e climatologie

Il plugin `scia_archive` importa 442.950 indicatori mensili storici di 671
stazioni SCIA/ISPRA, dal 1920 al 2022. La copia usata è stata pubblicata su
Zenodo con il permesso di ISPRA e licenza CC BY 4.0. Le medie mensili di
temperatura, delle massime e delle minime sono conservate come variabili
distinte: non vengono presentate come falsi estremi giornalieri.

Il portale interattivo SCIA rimane la fonte primaria, ma il relativo servizio
storico può essere temporaneamente indisponibile. Dettagli, attribuzione e
avvertenze sono in [docs/SCIA_STORICO.md](docs/SCIA_STORICO.md).

## Dati nazionali MeteoHub

Il plugin `meteohub` implementa il flusso API ufficiale completo: catalogo delle reti OBS, login, invio delle estrazioni, polling, download JSON Lines e normalizzazione dei descrittori BUFR. È disabilitato finché non viene configurato un account.

1. Registrarsi su [MeteoHub](https://meteohub.agenziaitaliameteo.it/app/register).
2. Copiare `.env.example` in `.env` e compilare `METEOHUB_USERNAME` e `METEOHUB_PASSWORD`; in alternativa usare un `METEOHUB_TOKEN` temporaneo.
3. In `config/default.yaml`, impostare `enabled: true` per `meteohub_nazionale`.
4. Disabilitare `esempio_locale` se non si vogliono più visualizzare i dati dimostrativi.
5. Eseguire `python -m italiameteolab update`, poi `full-run`.

Per impostazione predefinita vengono scoperte dal catalogo pubblico le reti `dpcn-*`, `open-*` e `sir-*`. È possibile restringerle con `dataset_ids` oppure modificare `dataset_patterns`. Il plugin usa finestre nazionali da sei ore, scarica direttamente su disco e rifiuta output oltre 250 MB per proteggere la memoria. Vedere [docs/METEOHUB.md](docs/METEOHUB.md).

## Configurazione

Tutte le opzioni operative sono in YAML: percorsi, timezone, sorgenti, range QC, periodo climatologico, soglie del Detective, output e GitHub. Copiare `.env.example` in `.env` solo se serve la modalità API. `.env` è escluso da Git.

Periodi climatologici comuni:

```yaml
climatology:
  start_year: 1991
  end_year: 2020
```

Si possono impostare 1961–1990, 1971–2000, 1981–2010, 1992–2025 o qualsiasi coppia di anni, purché la copertura sia sufficiente.

## Pubblicazione GitHub

Prima di qualsiasi pubblicazione eseguire:

```powershell
.venv\Scripts\python.exe -m italiameteolab github-sync --dry-run
```

Il push reale richiede una destinazione configurata e l'opzione `--publish`.
Vedere [docs/GITHUB.md](docs/GITHUB.md) per modalità locale, API, permessi e
protezioni.

## GitHub

La sincronizzazione è disabilitata per impostazione predefinita. In modalità `local`, indicare un repository Git esistente. In modalità `api`, valorizzare `GITHUB_TOKEN`, `GITHUB_REPOSITORY` e facoltativamente `GITHUB_BRANCH` nel file `.env`. Il token necessita soltanto dei permessi sul repository richiesto.

Il software non pubblica `.env`, blocca file fuori dal progetto e cerca pattern tipici di credenziali prima dell'upload. La configurazione API aggiorna soltanto i file elencati in `api_files`.

## Struttura

Il codice vive in `src/italiameteolab`; ogni dominio ha un modulo autonomo. `data/raw`, `validated` ed `exports` restano separati. Lo schema è descritto in [docs/DATABASE.md](docs/DATABASE.md), i metodi in [docs/METHODS.md](docs/METHODS.md) e l'estensione delle fonti in [docs/ADDING_A_SOURCE.md](docs/ADDING_A_SOURCE.md).

## Test

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest
```

Per abilitare anche PNG, SVG e PDF installare l'extra `static-export`; l'HTML offline non richiede componenti aggiuntivi:

```powershell
.venv\Scripts\python.exe -m pip install -e ".[static-export]"
```

## Licenza

MIT. I dati importati mantengono licenza e condizioni della rispettiva fonte: chi pubblica un repository deve verificare attribuzione, riuso e redistribuzione per ciascuna rete.
