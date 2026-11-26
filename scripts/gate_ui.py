"""Gate check 6: the UI check of the phase screens (spec section 13.4)."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time

from gate_common import BENCH, REPO, REPORTS, SITE, run, tail


def port_open(port):
	with socket.socket() as s:
		s.settimeout(1)
		return s.connect_ex(("127.0.0.1", port)) == 0


def start(cmd, log, env=None):
	with open(os.path.join(BENCH, "logs", log), "a") as out:
		subprocess.Popen(
			cmd,
			cwd=BENCH,
			env={**os.environ, **(env or {})},
			stdout=out,
			stderr=subprocess.STDOUT,
			start_new_session=True,
		)


def ensure_server():
	"""Start the web server (with DEV_SERVER, L-001) and socket.io when they do not run."""
	with open(os.path.join(BENCH, "sites", "common_site_config.json")) as fh:
		conf = json.load(fh)
	web, sio = conf["webserver_port"], conf["socketio_port"]
	if not port_open(web):
		start(["bench", "serve", "--port", str(web)], "gate-web.log", {"DEV_SERVER": "1"})
	if not port_open(sio):
		start(["node", "apps/frappe/socketio.js"], "gate-socketio.log")
	for _ in range(60):
		if port_open(web):
			return f"http://{SITE}:{web}"
		time.sleep(1)
	raise RuntimeError("the web server did not start")


def check_ui(check, phase_name, phase):
	screens = phase.get("ui", [])
	if not screens:
		check.fail("the phase lists no screen")
		return
	code, out = run(["bench", "--site", SITE, "execute", "usa_compliance.tests.ui_fixtures.make_ui_fixtures"])
	if code != 0:
		check.fail("UI fixtures failed", out)
		return
	base_url = ensure_server()
	out_dir = os.path.join(REPORTS, "screenshots", phase_name)
	shutil.rmtree(out_dir, ignore_errors=True)
	os.makedirs(out_dir, exist_ok=True)
	with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
		json.dump(screens, tmp)
	script = os.path.join(REPO, "usa_compliance", "tests", "ui", "ui_check.py")
	cmd = ["uv", "run", "--no-project", "--with", "playwright", "python", "-I", script]
	code, out = run([*cmd, "--base-url", base_url, "--screens", tmp.name, "--out", out_dir], cwd=REPO)
	os.unlink(tmp.name)
	last = out.strip().splitlines()[-1] if out.strip() else "no output"
	if code != 0:
		check.fail(last, tail(out, 80))
	else:
		check.detail = last
