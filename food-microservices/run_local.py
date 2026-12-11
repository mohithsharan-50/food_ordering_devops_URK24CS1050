"""Start the API gateway and all 8 microservices as separate local processes.

Usage:  pip install -r requirements.txt
        python run_local.py          # then open http://localhost:8000  (Ctrl+C stops everything)
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
SERVICES = ["user", "restaurant", "menu", "cart", "order", "payment", "delivery", "notification"]

env = dict(os.environ)
env.setdefault("SECRET_KEY", "dev-secret-change-me-in-production-32b")
env.setdefault("DATA_DIR", os.path.join(ROOT, ".data"))
os.makedirs(env["DATA_DIR"], exist_ok=True)

procs = []
try:
    for s in SERVICES:
        cwd = os.path.join(ROOT, "services", f"{s}-service")
        log = open(os.path.join(env["DATA_DIR"], f"{s}.log"), "w")
        procs.append(subprocess.Popen([sys.executable, "app.py"], cwd=cwd, env=env, stdout=log, stderr=log))
    time.sleep(1)
    log = open(os.path.join(env["DATA_DIR"], "gateway.log"), "w")
    procs.append(subprocess.Popen([sys.executable, "app.py"], cwd=os.path.join(ROOT, "gateway"),
                                  env=env, stdout=log, stderr=log))
    print(f"Gateway on http://localhost:8000  (logs in {env['DATA_DIR']}). Ctrl+C to stop.")
    while all(p.poll() is None for p in procs):
        time.sleep(1)
    print("A service exited - check the logs.")
except KeyboardInterrupt:
    pass
finally:
    for p in procs:
        p.terminate()
