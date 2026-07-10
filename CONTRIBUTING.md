# Contribuire

Aprire una issue prima di aggiungere una nuova fonte, indicando titolare, licenza, documentazione e un campione anonimizzato della risposta. Ogni modifica di parsing deve includere fixture e test per risposta valida, vuota e malformata.

Prima di una pull request:

```powershell
python -m pip install -e ".[dev]"
python -m pytest
ruff check src tests
```

Non includere dati grezzi, token, `.env`, database o materiale la cui licenza vieta la redistribuzione. Le modifiche ai metodi statistici devono aggiornare `docs/METHODS.md` e dichiarare assunzioni e limiti.

