"""Starts Cloudhop for a load test with throwaway settings: a fresh encryption key, a known admin token, no AI key, the
background job off, and one process on 127.0.0.1:8799, the same as the Docker default.

backend/.env is still read for anything not set here, so run this from a checkout without real keys in it.

Usage, from backend/: python scripts/loadtest/serve.py <database path from seed.py>
"""
import os
import secrets
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]

if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('Usage: python scripts/loadtest/serve.py <database path>')
    os.environ.update({
        'ENCRYPTION_KEY': secrets.token_hex(32),
        'ADMIN_TOKEN': 'load-admin-token',
        'PUBLIC_URL': 'http://localhost:8799',
        'DATABASE_PATH': sys.argv[1],
        'CLOUDHOP_SCHEDULER': 'off',
        'ANTHROPIC_API_KEY': '',
    })
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    import uvicorn

    uvicorn.run('cloudhop.main:app', host='127.0.0.1', port=8799, workers=1, log_level='warning')
