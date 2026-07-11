# ARPAV Veneto - dati recenti

Il connettore `arpav_veneto` usa le API richiamate dalla pagina ufficiale
**Dati meteo ultimi giorni** di ARPAV.

- catalogo per sensore: `https://api.arpa.veneto.it/REST/v1/meteo_60gg`;
- dati per stazione: `https://api.arpa.veneto.it/REST/v1/meteo_60gg_tabella`;
- copertura pubblicata: ultimi 60 giorni, valori giornalieri;
- aggiornamento dichiarato: due volte al giorno;
- qualità: dati automatici non sottoposti a validazione preventiva;
- licenza indicata dal portale XML ARPAV: CC BY 3.0.

La prova iniziale su cinque stazioni è stata completata senza errori. La
configurazione operativa usa ora l'intera rete (`station_codes: []` e
`station_limit: 0`), con una finestra mobile di dieci giorni e al massimo sei
richieste concorrenti.

Il catalogo unificato viene salvato in
`data/processed/arpav_veneto_stations.csv`. Le stazioni non vengono unite con
SCIA o con altre reti in base al solo nome: l'identificativo rimane
`arpav:<codice_stazione>`.

Per aggiornare soltanto ARPAV senza eseguire le altre fonti:

```powershell
.venv\Scripts\python.exe scripts\import_arpav.py
.venv\Scripts\python.exe scripts\analyze_arpav.py
```

Il secondo comando valida in modo incrementale soltanto le stazioni ARPAV e
ricostruisce le aggregazioni, senza rielaborare inutilmente l'intero archivio
storico SCIA.
