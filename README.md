# Resilience Integrated Dashboard (Local)

## Run locally

```bash
cd /Users/sayansen/resilience_dashboard
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python backend/app.py
```

Open `http://127.0.0.1:8000` in your browser.

## Notes
- World Bank indicators load on demand and are cached under `backend/cache`.
- Live feeds use public endpoints (Yahoo Finance, YouTube RSS, Reddit, GDELT, Wikipedia, CoinGecko).
- Forecast window is 2019–2030 using BSTS (structural time series) + DFM (dynamic factor) and z-percentile normalization.
