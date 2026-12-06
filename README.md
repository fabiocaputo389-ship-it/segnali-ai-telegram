# NEXUS BITGET QUANT TERMINAL v16.0

Terminale quantitativo multi-asset per **Bitget** con motore di scansione live, rilevazione della carica pre-spinta della candela (**Auto-Thrust Impulse Engine**), protezione anti-falsi segnali e rotture a 9 livelli (**OMEGA-GUARD**), calcolo dell'**Exact Profit Timeframe** (`TP1`, `TP2`, `Time-Stop`), **Cervello Neurale CORTEX-4K** auto-apprendente, gestione **Spot 1x / Perpetuals** e switch sincronizzato **Ordini Automatici / Ordini Manuali**.

> **Avvertenza sul rischio**: Il trading su criptovalute, derivati/perpetual, azioni, indici, materie prime e forex comporta un rischio elevato di perdita del capitale. Usa prima la simulazione/sandbox e verifica sempre i permessi API (senza prelievi).

## File del progetto

- `nexus_scanner.html`: interfaccia completa del terminale e motori quantitativi lato client.
- `app.py`: server web Flask con `/healthz` e endpoint `/api/bitget/tickers`.
- `requirements.txt`: dipendenze Python (`flask`, `gunicorn`, `requests`).
- `render.yaml`: configurazione Blueprint per il deploy su Render.
- `.gitignore`: esclusione file temporanei e segreti locali.

## Deploy su Render

1. Carica tutti i file (`nexus_scanner.html`, `app.py`, `requirements.txt`, `render.yaml`, `.gitignore`) sul tuo repository GitHub.
2. Su Render crea un **Web Service** o **Blueprint** collegato al repository.
3. Imposta **Build Command**: `pip install -r requirements.txt` e **Start Command**: `gunicorn app:app --bind 0.0.0.0:$PORT`.
4. Imposta eventuali variabili d'ambiente nella sezione **Environment** e apri l'URL `https://<nome-servizio>.onrender.com`.
