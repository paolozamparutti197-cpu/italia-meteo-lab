# Pubblicazione GitHub

La sincronizzazione è disabilitata per impostazione predefinita. Il comando
sicuro da eseguire per primo è sempre:

```powershell
.venv\Scripts\python.exe -m italiameteolab github-sync --dry-run
```

L'anteprima non crea file, commit o richieste di rete. Mostra repository di
destinazione, branch, numero e peso dei file, esclusioni e blocchi di sicurezza.

## Manifest pubblico

`github_sync.publish_files` accetta file e pattern glob. La configurazione
predefinita include:

- codice, test, configurazione, documentazione e file di progetto;
- dashboard, climatologie, eventi, GeoJSON, stato e report;
- nessun database, file raw, file validato completo, log o `.env`.

Il limite predefinito è 25 MB per file. Un file oltre soglia viene riportato
come `skipped`; un segreto sospetto o un percorso privato produce invece
`status: blocked` e impedisce la pubblicazione.

## Modalità locale

Richiede una cartella che sia già un repository Git valido con remoto `origin`:

```yaml
github_sync:
  enabled: true
  mode: local
  local_repository: E:/repository/italia-meteo-lab
  remote: origin
  branch: main
  auto_publish: false
```

Anteprima:

```powershell
python -m italiameteolab github-sync
```

Pubblicazione esplicita:

```powershell
python -m italiameteolab github-sync --publish
```

Se `local_repository` è una cartella diversa dal progetto, vengono copiati solo
i file del manifest. Un piccolo file `.italia-meteo-lab-publish.json` registra i
file gestiti e permette di eliminare in sicurezza soltanto elementi obsoleti
precedentemente creati dalla suite.

Il commit usa la forma:

```text
Meteo update AAAA-MM-GG HH:MM: N stazioni, N nuovi dati, N eventi
```

Il push è `git push <remote> HEAD:<branch>`: non dipende dal nome del branch
locale. Se il push fallisce, l'errore viene restituito e il commit locale resta
disponibile per il controllo manuale.

## Modalità GitHub API

Configurazione YAML:

```yaml
github_sync:
  enabled: true
  mode: api
  branch: main
  auto_publish: false
```

Credenziali esclusivamente in `.env`:

```dotenv
GITHUB_TOKEN=
GITHUB_REPOSITORY=utente/repository
GITHUB_BRANCH=main
```

Il repository remoto deve avere già almeno un commit e il branch indicato. La
suite legge l'albero Git corrente, carica solo i blob modificati, crea un unico
nuovo albero e un unico commit, quindi aggiorna il branch senza `force`.

Il token consigliato è un fine-grained personal access token limitato al solo
repository e con permesso `Contents: Read and write`. Non usare permessi
amministrativi.

## Pubblicazione automatica

`auto_publish: true` consente a `full-run` di eseguire realmente il push. Va
attivato solo dopo una prova manuale riuscita. Con `auto_publish: false`, anche
una sincronizzazione abilitata rimane in anteprima finché non viene passato
`--publish`.

## Protezioni

- `.env` non può entrare nel manifest;
- database, raw, validati completi, ambienti virtuali e bytecode sono bloccati;
- ogni file selezionato viene sottoposto a scansione locale dei segreti;
- gli errori API non riportano token o contenuti delle risposte;
- la modalità API non usa `force` e produce un singolo commit;
- la modalità locale passa sempre argomenti Git strutturati, senza shell.
