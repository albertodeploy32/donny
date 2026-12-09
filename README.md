# ⚽ Donny v6.0

Modello statistico per il calcio: Poisson bivariato + Dixon-Coles, con rating attacco/difesa **separati casa/trasferta** e pick scelto con **divergenza KL** (non più lift).

### Perché la v6 è diversa dalla v5
- **v5**: sempre gli stessi pick (Over 1.5 / NO BET) perché il lift `(p-base)/(1-base)` favoriva i mercati facili e un solo rating per squadra appiattiva tutte le partite.
- **v6**: 18 mercati (1X2, Over/Under 1.5 / 2.5 / 3.5 / 4.5, GG/NG, combo), X pickabile, KL che confronta in modo equo mercati rari e frequenti, `RHO` corretto a +0.13, meno shrinkage.

### Come funziona
- `λ casa = μ · γ · att_casa · dif_trasferta`
- `λ trasferta = μ · att_trasferta · dif_casa`
- Peso esponenziale sulle partite recenti, shrinkage verso la media, vantaggio casalingo stimato dai dati.
- Pick = mercato con KL più alta, con edge minimo e probabilità minima. Se nessuno supera le soglie → NO BET.
- Backtest walk-forward nelle ultime 60 partite: rifitta il modello solo con i dati precedenti a ogni giornata.

### Avvio locale
```bash
pip install -r requirements.txt
cp env.example .env
# metti la tua chiave in .env
streamlit run app.py
```

### Deploy su Streamlit Cloud
1. Carica questi file su GitHub
2. Su https://share.streamlit.io → New app → seleziona repo, branch `main`, file `app.py`
3. In Settings → Secrets aggiungi:
```
FOOTBALL_DATA_KEY = "la_tua_chiave"
```

### File in questo repo
- `app.py` — app completa (logica + UI)
- `requirements.txt` — dipendenze
- `env.example` — esempio variabili d'ambiente
- `.devcontainer/devcontainer.json` — ambiente Codespaces

> MODELLO STATISTICO. NESSUNA GARANZIA DI VINCITA.
