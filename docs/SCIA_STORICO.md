# Storico nazionale SCIA/ISPRA

## Fonte importata

Il plugin `scia_archive` usa il file `observation_scia.tar` del record Zenodo
<https://doi.org/10.5281/zenodo.10014915>, pubblicato con il permesso di ISPRA e
licenza CC BY 4.0. L'archivio contiene indicatori SCIA scaricati nel 2022:

- temperatura media mensile;
- media mensile delle temperature massime giornaliere;
- media mensile delle temperature minime giornaliere.

Copertura della copia: 1920-2022, 671 stazioni, 15 reti. Dopo la rimozione dei
duplicati presenti nei file originali risultano 442.950 indicatori.

Attribuzione richiesta dalla pubblicazione:

> SCIA by ISPRA - Area Climatologia operativa - Via V. Brancati 48, 00144 Roma.

## Perché viene usata una copia versionata

Il portale SCIA consente ufficialmente di scaricare serie temporali e metadati,
ma la vecchia applicazione `servertsdailyutm` può risultare indisponibile. La
copia Zenodo è immutabile, verificabile tramite MD5 e utilizzabile senza
automatizzare in modo fragile la mappa interattiva.

L'archivio locale è salvato in `data/raw/scia_archive` ed è escluso da Git.
L'esecuzione successiva è idempotente e non rilegge l'archivio già acquisito.

## Semantica delle variabili

Le variabili importate sono:

- `temperature_mean_monthly`;
- `temperature_max_monthly_mean`;
- `temperature_min_monthly_mean`.

Il suffisso è intenzionale. Per esempio, `temperature_max_monthly_mean` è la
media delle massime giornaliere del mese, non la massima assoluta del mese. In
questo modo gli indicatori SCIA alimentano normali, percentili e trend mensili,
ma non alterano i conteggi di giorni tropicali, gelo o record giornalieri.

## Limiti metodologici

- La copia arriva al 2022 e non sostituisce futuri aggiornamenti ufficiali.
- Le coordinate non sono incluse nei CSV della copia; le stazioni restano
  consultabili negli elenchi e nei grafici, ma non vengono inventate coordinate.
- Le serie non devono essere considerate omogeneizzate automaticamente. Prima
  di attribuire un trend al cambiamento climatico vanno controllati spostamenti,
  strumenti, orari di osservazione e significatività statistica.
- Quando si combinano reti diverse possono cambiare frequenza e tempo di media.

## Configurazione

```yaml
- id: scia_storico_nazionale
  plugin: scia_archive
  enabled: true
  start_year: 1920
  end_year: 2022
```

Il periodo climatologico effettivo resta configurato separatamente nella
sezione `climatology`, per esempio `1991-2020`.
