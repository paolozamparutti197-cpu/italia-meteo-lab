# Fonti regionali dirette

## ARPAE Emilia-Romagna

- Catalogo: <https://dati.arpae.it/dataset/dati-dalle-stazioni-meteo-locali-della-rete-idrometeorologica-regionale>
- Flusso: <https://dati-simc.arpae.it/opendata/osservati/meteo/realtime/realtime.jsonl>
- Plugin: `arpae_realtime`
- Frequenza tipica: 15 minuti.

Il formato DB-All.e può contenere più aggregazioni della stessa grandezza. Il
plugin usa l'incremento di pioggia a 15 minuti, il valore istantaneo per
temperatura e umidità e mantiene minime e massime separate.

## ARPA FVG / OSMER

- Archivio: <https://www.osmer.fvg.it/archivio.php?ln=&p=dati>
- Plugin: `osmer_fvg`
- Frequenza: giornaliera.

Le stazioni sono scoperte dal catalogo ufficiale a ogni esecuzione. Sono escluse
per impostazione predefinita le serie marcate come cessate o interrotte. Un
errore su una stazione non interrompe le altre acquisizioni.

## Provincia autonoma di Bolzano

- Servizio: <https://daten.buergernetz.bz.it/services/weather/station>
- Plugin: `bolzano_realtime`
- Frequenza: realtime.

La pioggia pubblicata dal servizio è un accumulo dalla mezzanotte e non va
interpretata come incremento del singolo intervallo. Gli identificativi sono
prefissati con `bolzano:` per evitare collisioni tra reti.

## Limiti

Le integrazioni ampliano la copertura diretta, ma non costituiscono ancora un
archivio storico nazionale omogeneo. Validazione definitiva, licenze e tempi di
pubblicazione restano quelli dichiarati dagli enti titolari.
