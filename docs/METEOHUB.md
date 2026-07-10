# Integrazione MeteoHub

MeteoHub è la piattaforma di Agenzia ItaliaMeteo per dati meteorologici nazionali. Il dataset “Osservazioni idro-meteo stazioni al suolo” comprende reti regionali utilizzate nel monitoraggio operativo. I dati realtime sono informativi e non necessariamente validati dal rispettivo provider.

## Configurazione sicura

Creare un account su `https://meteohub.agenziaitaliameteo.it/app/register`, copiare `.env.example` in `.env` e inserire:

```dotenv
METEOHUB_USERNAME=indirizzo@example.it
METEOHUB_PASSWORD=password-personale
```

Non inviare le credenziali in chat e non versionare `.env`. È supportato anche `METEOHUB_TOKEN`, ma il token ottenuto dal login è temporaneo; per l'aggiornamento automatico sono normalmente più pratiche le credenziali conservate soltanto nel computer locale.

Attivare quindi la sorgente:

```yaml
- id: meteohub_nazionale
  plugin: meteohub
  enabled: true
```

Disabilitare `esempio_locale` quando la prima importazione reale è riuscita.

## Funzionamento

1. `GET /api/datasets`: scoperta delle reti pubbliche con categoria `OBS`;
2. `POST /auth/login`: acquisizione del Bearer token;
3. `POST /api/data`: invio di una o più reti e dell'intervallo UTC;
4. `GET /api/requests`: polling fino alla presenza di `fileoutput`;
5. `GET /api/data/{filename}`: download del risultato;
6. snapshot immutabile in `data/raw/` e parsing JSON Lines;
7. importazione DuckDB e controllo qualità.

I dataset osservativi vengono selezionati con i pattern `dpcn-*`, `open-*` e `sir-*`, evitando reti non istituzionali. Per selezionare esplicitamente alcune reti:

```yaml
dataset_ids:
  - dpcn-lazio
  - dpcn-lombardia
  - sir-toscana
```

Gli identificativi non sono codificati nel programma: vengono scoperti dal catalogo ufficiale, così nuove reti possono essere aggiunte senza aggiornare il codice.

## Aggiornamenti e correzioni

MeteoHub specifica che osservazioni e correzioni possono arrivare dopo la prima pubblicazione. La configurazione operativa usa finestre e replay da sei ore (`0.25` giorni), perché una richiesta nazionale di tre giorni può avvicinarsi al limite di 1 GB. Un valore identico mantiene lo stesso hash e non viene reinserito; un valore corretto ottiene un nuovo hash. Il raw conserva entrambe le versioni, mentre il livello validato utilizza l'ultima acquisita. Recuperi più profondi vanno eseguiti per singola rete o con un importatore a blocchi dedicato.

## Limiti operativi

- il limite standard documentato è dieci richieste per ora;
- una richiesta può produrre al massimo 1 GB con la configurazione predefinita del servizio;
- l'accesso allo storico dipende dai permessi dell'account;
- `only_reliable: true` esclude i valori marcati inaffidabili da MeteoHub, ma non equivale a validazione climatologica;
- le precipitazioni e il relativo intervallo di accumulo devono essere interpretati insieme ai metadati BUFR;
- se il formato remoto cambia, il file raw resta disponibile per aggiornare il parser senza perdere il dato ricevuto.

Le credenziali errate, un rate limit o una richiesta scaduta vengono registrati come errore della singola sorgente senza interrompere le altre pipeline.
