#!/usr/bin/env python3
"""The till's print helper.

A browser is not allowed to see what printers a computer has, nor to print
without asking the person first. That rule is the whole reason this exists:
it is an ordinary program on the till, so it may do both, and the branch app
asks it to.

It listens on 127.0.0.1 only. Nothing on the shop wi-fi and nothing on the
internet can reach it — `localhost` means this machine and no other. It holds
no password and never talks to the server: the browser is already signed in,
fetches the document itself, and hands the finished bytes over.

Three things it answers:

    GET  /ping      is anybody home, and which version
    GET  /printers  the queues CUPS knows about on this till
    POST /print     print these bytes on this queue

A job is {queue, kind: "doc"|"raw", data: base64, title, copies}. Add
`dry_run: true` and nothing is printed: the bytes are written to a file and
the path comes back, which is how a printer is checked without paper.

Nothing outside the standard library, and CUPS is driven through `lp` and
`lpstat` rather than a binding, so a till needs no `pip install` at all.

    python3 a3_print_agent.py --origin https://phonexpert-a3retail.m.frappe.cloud
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0.0"
DEFAULT_PORT = 9101
MAX_BODY = 24 * 1024 * 1024          # a PDF far larger than any bill
QUEUE_OK = re.compile(r"^[A-Za-z0-9_.\-]{1,127}$")

log = logging.getLogger("a3-print-agent")


# ---------------------------------------------------------------- the printers


def printers() -> list[dict]:
	"""Every queue on this till, with the state CUPS reports for it.

	`lpstat -p` gives a line per printer that starts "printer NAME is ...";
	`lpstat -d` names the system default. Anything unparseable is skipped
	rather than guessed at — a half-read printer list is worse than a short
	one, because the counter would assign a type to a queue that is not there.
	"""
	default = ""
	out = _run(["lpstat", "-d"])
	if out and ":" in out:
		default = out.split(":", 1)[1].strip()

	found = []
	for line in (_run(["lpstat", "-p"]) or "").splitlines():
		if not line.startswith("printer "):
			continue
		rest = line[len("printer "):]
		name, _, tail = rest.partition(" ")
		if not QUEUE_OK.match(name):
			continue
		tail = tail.strip()
		if tail.startswith("is idle"):
			state = "idle"
		elif tail.startswith("now printing"):
			state = "printing"
		elif tail.startswith("disabled"):
			state = "disabled"
		else:
			state = "unknown"
		found.append({
			"queue": name,
			"state": state,
			"detail": tail.rstrip("."),
			"is_default": name == default,
		})
	return found


class PrinterStopped(RuntimeError):
	"""The queue is held, so a job would sit and wait rather than print."""


def keep(data: bytes, queue: str, title: str) -> str:
	"""Write the job to a file instead of printing it, and say where.

	A test that costs paper is a test nobody runs twice, and a printer set up
	with the wrong driver turns one test into a roll on the floor. So the
	screen checks a printer this way first: it proves the helper is there,
	that the queue exists and that the bytes arrived, and the only thing it
	does not prove is the driver.
	"""
	folder = os.path.join(tempfile.gettempdir(), "a3-print-preview")
	os.makedirs(folder, exist_ok=True)
	safe = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{queue}-{title or 'job'}")[:80]
	path = os.path.join(folder, f"{safe}.{_looks_like(data)}")
	with open(path, "wb") as f:
		f.write(data)
	return path


def _looks_like(data: bytes) -> str:
	if data[:4] == b"%PDF":
		return "pdf"
	if data[:2] in (b"^X", b"~D") or b"^XA" in data[:64]:
		return "zpl"
	return "txt"


def send(queue: str, data: bytes, kind: str, title: str, copies: int) -> str:
	"""Hand the bytes to CUPS and give back the job id.

	`kind` is "raw" for a printer's own language — ZPL for the label printer,
	which draws its own barcode and so comes out exact — or "doc" for a PDF or
	plain text, which the driver renders.
	"""
	here = {p["queue"]: p for p in printers()}
	if queue not in here:
		raise LookupError(f"no printer called {queue!r} on this till")
	if here[queue]["state"] == "disabled":
		# Queuing onto a stopped printer looks like success and is not: the
		# jobs pile up and all print at once the moment somebody starts it.
		raise PrinterStopped(
			f"{queue} is stopped ({here[queue]['detail']}). "
			"Nothing was queued.")

	args = ["lp", "-d", queue, "-n", str(copies)]
	if title:
		args += ["-t", title[:120]]
	if kind == "raw":
		args += ["-o", "raw"]
	with tempfile.NamedTemporaryFile(prefix="a3print-", suffix=".bin", delete=False) as f:
		path = f.name
		f.write(data)
	try:
		args.append(path)
		done = subprocess.run(args, capture_output=True, text=True, timeout=60)
		if done.returncode != 0:
			raise RuntimeError((done.stderr or done.stdout or "lp refused the job").strip())
		# lp says: request id is QUEUE-42 (1 file(s))
		said = (done.stdout or "").strip()
		return said.split("request id is", 1)[-1].split("(", 1)[0].strip() or said
	finally:
		try:
			os.unlink(path)
		except OSError:
			pass


def _run(args: list[str]) -> str:
	try:
		done = subprocess.run(args, capture_output=True, text=True, timeout=15)
	except (OSError, subprocess.SubprocessError) as exc:
		log.warning("%s failed: %s", args[0], exc)
		return ""
	return done.stdout or ""


# ------------------------------------------------------------------ the server


class Handler(BaseHTTPRequestHandler):
	server_version = f"a3-print-agent/{VERSION}"
	origins: set[str] = set()
	# Started with --no-paper, every job is kept as a file instead of printed.
	# It is how the whole chain gets tried — press Print on a real bill and a
	# PDF appears on disk — without a roll of paper riding on a driver that
	# might be wrong.
	no_paper: bool = False

	# ------------------------------------------------------------- plumbing
	def log_message(self, fmt, *args):
		log.info("%s %s", self.address_string(), fmt % args)

	def _allowed(self) -> str | None:
		"""The Origin header, if we are willing to answer it.

		A page served from somewhere else must not be able to drive the shop's
		printers, so only the sites named at startup are answered. A request
		with no Origin at all is a command-line one and is allowed, because it
		cannot have come from a web page.
		"""
		origin = self.headers.get("Origin")
		if not origin:
			return ""
		return origin if origin in self.origins else None

	def _cors(self, origin: str):
		if origin:
			self.send_header("Access-Control-Allow-Origin", origin)
			self.send_header("Vary", "Origin")
		# Chrome asks before letting a public page reach a private address.
		if self.headers.get("Access-Control-Request-Private-Network") == "true":
			self.send_header("Access-Control-Allow-Private-Network", "true")

	def _reply(self, code: int, body: dict, origin: str = ""):
		raw = json.dumps(body).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(raw)))
		self._cors(origin)
		self.end_headers()
		self.wfile.write(raw)

	# -------------------------------------------------------------- routes
	def do_OPTIONS(self):
		origin = self._allowed()
		if origin is None:
			return self._reply(403, {"error": "this site may not use this printer"})
		self.send_response(204)
		self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
		self.send_header("Access-Control-Allow-Headers", "Content-Type")
		self.send_header("Access-Control-Max-Age", "600")
		self._cors(origin)
		self.end_headers()

	def do_GET(self):
		origin = self._allowed()
		if origin is None:
			return self._reply(403, {"error": "this site may not use this printer"})
		path = self.path.split("?", 1)[0].rstrip("/") or "/"
		if path == "/ping":
			return self._reply(200, {"agent": "a3-print-agent", "version": VERSION,
			                         "host": os.uname().nodename}, origin)
		if path == "/printers":
			try:
				return self._reply(200, {"printers": printers()}, origin)
			except Exception as exc:                      # noqa: BLE001
				log.exception("listing printers failed")
				return self._reply(500, {"error": str(exc)}, origin)
		return self._reply(404, {"error": "no such thing here"}, origin)

	def do_POST(self):
		origin = self._allowed()
		if origin is None:
			return self._reply(403, {"error": "this site may not use this printer"})
		if self.path.split("?", 1)[0].rstrip("/") != "/print":
			return self._reply(404, {"error": "no such thing here"}, origin)

		length = int(self.headers.get("Content-Length") or 0)
		if length <= 0 or length > MAX_BODY:
			return self._reply(413, {"error": "nothing to print, or far too much"}, origin)
		try:
			ask = json.loads(self.rfile.read(length) or b"{}")
		except ValueError:
			return self._reply(400, {"error": "that was not readable"}, origin)

		queue = str(ask.get("queue") or "")
		kind = "raw" if ask.get("kind") == "raw" else "doc"
		title = str(ask.get("title") or "")
		try:
			copies = max(1, min(10, int(ask.get("copies") or 1)))
		except (TypeError, ValueError):
			copies = 1
		if not QUEUE_OK.match(queue):
			return self._reply(400, {"error": "that is not a printer name"}, origin)
		try:
			data = base64.b64decode(ask.get("data") or "", validate=True)
		except Exception:                                 # noqa: BLE001
			return self._reply(400, {"error": "the document did not arrive whole"}, origin)
		if not data:
			return self._reply(400, {"error": "there was nothing to print"}, origin)

		if ask.get("dry_run") or self.no_paper:
			try:
				path = keep(data, queue, title)
			except OSError as exc:
				return self._reply(500, {"error": str(exc)}, origin)
			why = "no-paper mode" if self.no_paper and not ask.get("dry_run") else "dry run"
			log.info("%s for %s: %s bytes kept at %s", why, queue, len(data), path)
			return self._reply(200, {"ok": True, "dry_run": True, "no_paper": self.no_paper,
			                         "file": path, "bytes": len(data),
			                         "queue": queue}, origin)

		try:
			job = send(queue, data, kind, title, copies)
		except PrinterStopped as exc:
			return self._reply(409, {"error": str(exc)}, origin)
		except LookupError as exc:
			return self._reply(404, {"error": str(exc)}, origin)
		except Exception as exc:                          # noqa: BLE001
			log.exception("printing failed")
			return self._reply(500, {"error": str(exc)}, origin)
		log.info("printed %s on %s as %s", title or "a document", queue, job)
		return self._reply(200, {"ok": True, "job": job, "queue": queue}, origin)


def main(argv=None):
	parser = argparse.ArgumentParser(description="A3 Retail till print helper")
	parser.add_argument("--origin", action="append", default=[],
	                    help="a site allowed to print here; repeatable")
	parser.add_argument("--port", type=int, default=DEFAULT_PORT)
	parser.add_argument("--host", default="127.0.0.1",
	                    help="leave as 127.0.0.1 unless you know why not")
	parser.add_argument("--no-paper", action="store_true",
	                    help="keep every job as a file instead of printing it, "
	                         "for trying the whole thing out safely")
	args = parser.parse_args(argv)

	logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
	if not shutil.which("lp") or not shutil.which("lpstat"):
		log.error("CUPS is not installed on this till — `lp` and `lpstat` are missing")
		return 2

	Handler.origins = {o.rstrip("/") for o in args.origin}
	Handler.no_paper = args.no_paper
	if args.no_paper:
		log.warning("--no-paper: nothing will be printed, every job is kept "
		            "in %s", os.path.join(tempfile.gettempdir(), "a3-print-preview"))
	if not Handler.origins:
		log.warning("no --origin given: only command-line requests will be answered")

	server = ThreadingHTTPServer((args.host, args.port), Handler)
	log.info("a3-print-agent %s listening on %s:%s for %s",
	         VERSION, args.host, args.port, ", ".join(sorted(Handler.origins)) or "nobody")
	for p in printers():
		log.info("  printer: %s (%s)%s", p["queue"], p["state"],
		         " — system default" if p["is_default"] else "")
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		log.info("stopping")
	return 0


if __name__ == "__main__":
	sys.exit(main())
