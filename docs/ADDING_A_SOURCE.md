# Aggiungere una sorgente

Non inserire URL presunti. Prima di sviluppare un plugin verificare sul portale ufficiale:

- titolare, licenza e obblighi di attribuzione;
- endpoint/documentazione e stabilità del formato;
- identificativi, coordinate, quota e storia delle stazioni;
- timezone, frequenza, unità, codici qualità e valori mancanti;
- limiti, rate limit e condizioni di redistribuzione.

Creare una classe in `src/italiameteolab/sources/` che estende `DataSource` e implementa `fetch(since) -> FetchResult`. Il DataFrame deve avere almeno `station_id`, `timestamp`, `variable`, `value`; sono raccomandati tutti i metadati accettati dal CSV. Il plugin deve restituire i file raw creati e non deve scrivere direttamente in DuckDB.

Registrare il nome in `sources/registry.py`, aggiungere una sezione YAML disabilitata per default e testare: parsing, timeout, risposta vuota, formato cambiato, retry/rate limit, aggiornamento incrementale e valori mancanti.

Lo stub ARPA presente è intenzionale: le ARPA italiane non espongono un'interfaccia uniforme e licenze/formati differiscono. Va sostituito regione per regione soltanto dopo verifica della fonte reale.

## Plugin reale incluso

`bolzano_realtime` usa il webservice del portale Open Data della Provincia autonoma di Bolzano (`daten.buergernetz.bz.it`), catalogato con licenza CC0. Legge stazioni di valle e montagna, conserva il JSON ricevuto e normalizza temperatura, accumulo di pioggia dalla mezzanotte, vento, raffica, direzione, umidità e pressione. È disabilitato per default. I dati sono realtime e vanno considerati non validati.

`meteohub` interroga il catalogo pubblico di Agenzia ItaliaMeteo e seleziona le reti osservative regionali configurate. L'estrazione dati è autenticata e asincrona. Il plugin conserva ogni file scaricato, interpreta JSON e JSON Lines anche compressi, normalizza i principali descrittori BUFR e rilegge una finestra recente per ricevere rettifiche.
