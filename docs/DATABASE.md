# Database

| Tabella | Ruolo |
|---|---|
| `stations` | anagrafica e coordinate |
| `observations_raw` | osservazioni originali normalizzate, mai sovrascritte |
| `observations_validated` | valore, qualità, punteggio, flags e indicatore derivato |
| `daily_summary` | minimo, massimo, media, somma e numerosità giornalieri |
| `monthly_summary` / `annual_summary` | aggregazioni temporali |
| `climatologies` | riferimenti mensili e trend per periodo configurato |
| `extremes` | estremi assoluti con data |
| `climate_indices` | conteggi annuali standard |
| `detected_events` | output spiegabile del Climate Detective |
| `source_metadata` | salute e ultimo aggiornamento delle fonti |
| `update_log` | audit di ogni esecuzione |

`observation_id` è SHA-256 di sorgente, stazione, timestamp UTC, variabile, valore e unità. Un replay identico non crea duplicati; una correzione pubblicata successivamente genera invece una nuova versione raw. Il controllo qualità seleziona l'ultima versione della stessa chiave sorgente/stazione/istante/variabile senza cancellare le precedenti. La deduplicazione semantica tra sorgenti diverse viene segnalata, non eliminata: due reti possono legittimamente descrivere la stessa stazione.

I timestamp sono `TIMESTAMPTZ`; l'importatore converte la timezone configurata in UTC. Lo snapshot originale conserva comunque il testo ricevuto.
