# Sicurezza

Non aprire issue pubbliche contenenti token, credenziali o dati riservati. Revocare immediatamente un segreto esposto e rimuoverlo anche dalla cronologia Git.

Italia Meteo Lab legge il token GitHub soltanto da `GITHUB_TOKEN`, non lo registra nei log e controlla i file prima della pubblicazione. La scansione inclusa è una difesa aggiuntiva, non sostituisce secret scanning e branch protection del repository remoto.

La sincronizzazione GitHub produce soltanto un'anteprima finché non viene usato
`--publish` o attivato esplicitamente `auto_publish`. Database, file raw,
osservazioni validate complete, `.env`, ambienti virtuali e file oltre il limite
configurato non fanno parte del manifest pubblico predefinito.

Per la modalità API usare un token fine-grained limitato al repository e al
permesso `Contents: Read and write`. Dopo l'esposizione accidentale di una
credenziale, revocarla immediatamente: rimuoverla dall'ultimo commit non basta se
è già entrata nella cronologia Git.
