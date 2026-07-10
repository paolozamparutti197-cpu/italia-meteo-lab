# Architettura

La pipeline segue un flusso a livelli che impedisce modifiche retroattive del dato originale:

1. `sources`: legge la fonte e restituisce un DataFrame normalizzato;
2. `ingestion`: crea lo snapshot raw, calcola l'identificatore stabile e inserisce solo novità;
3. `quality_control`: applica regole e scrive una copia validata con flags e punteggio;
4. `statistics` e `climatology`: materializzano aggregati, indici, estremi e riferimenti;
5. `detection`: confronta i dati con la storia locale e produce eventi spiegabili;
6. `dashboard`, `visualization` ed `export`: leggono soltanto tabelle elaborate;
7. `github_sync`: pubblica esclusivamente output esplicitamente configurati.

DuckDB è incapsulato in `Database`. Le query sono concentrate nei moduli di dominio; una futura migrazione PostgreSQL richiede un adapter con le stesse operazioni, la sostituzione di alcune funzioni SQL analitiche e migrazioni versionate.

Gli errori delle singole sorgenti vengono registrati in `source_metadata` e `update_log`: le altre sorgenti continuano. Il database usa retry esponenziale per blocchi temporanei.

