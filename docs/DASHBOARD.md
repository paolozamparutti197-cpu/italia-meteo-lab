# Dashboard offline

La dashboard `data/exports/dashboard.html` è un singolo file autosufficiente:
non carica librerie, font o dati da servizi esterni. Può quindi essere aperta
anche senza connessione.

## Contenuti

- indicatori sintetici per stazioni, valori temporali, climatologie ed eventi;
- mappa nazionale delle sole stazioni dotate di coordinate reali;
- ricerca per nome e filtro regionale;
- selezione delle variabili disponibili per la singola stazione;
- periodi: intera serie, ultimo anno, 5 anni, 30 anni o normale climatica;
- serie osservata, media 1991-2020 e fascia fra 10° e 90° percentile;
- grafico delle anomalie rispetto alla media climatologica mensile;
- classifica Climate Detective filtrabile per regione, variabile, livello e data;
- distribuzione degli eventi e stato di aggiornamento delle fonti.

Le righe della classifica sono cliccabili e aprono direttamente la stazione
corrispondente. La tabella visualizza al massimo 500 righe simultaneamente per
non rallentare il browser, ma il contatore e il grafico considerano tutti gli
eventi filtrati.

## Prestazioni

Le serie sono incorporate in una struttura indicizzata per stazione e variabile,
invece che come una grande tabella con campi ripetuti. Con l'archivio corrente
questo ha ridotto il file da circa 68 MB a circa 23,5 MB senza rimuovere dati.

## Coordinate mancanti

Alcuni indicatori SCIA non contengono coordinate nel file storico distribuito.
Le relative stazioni sono disponibili nei selettori, nelle serie e negli eventi,
ma non vengono collocate artificialmente sulla mappa.

## Rigenerazione

```powershell
.venv\Scripts\python.exe -m italiameteolab dashboard
```

Il comando sovrascrive solo la dashboard generata, non i dati grezzi o validati.
