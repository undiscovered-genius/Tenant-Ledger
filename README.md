Setup (Python 3.11+): `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`  
Create demo API keys: `python -m app.seed`  
Run: `uvicorn app.main:app --reload`, then open http://127.0.0.1:8000/docs  
Test: `pytest -q`
