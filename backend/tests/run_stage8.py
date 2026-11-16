"""Load local secrets without echoing them, then run the requested verification suite.

Usage: backend/.venv/bin/python backend/tests/run_stage8.py [pytest arguments]
Set RUN_DB_TESTS=1 for local PostgreSQL/Redis. Set RUN_PAYPAL_LIVE=1 for live API calls.
"""
import os
import sys
from pathlib import Path
from dotenv import dotenv_values

root=Path(__file__).resolve().parents[2]
for key,value in dotenv_values(root/'.env').items():
    if value is not None:
        os.environ.setdefault(key,value)
os.chdir(root/'backend')
sys.path.insert(0,str(root/'backend'))
import pytest
raise SystemExit(pytest.main(sys.argv[1:] or ['-q','--tb=short']))
