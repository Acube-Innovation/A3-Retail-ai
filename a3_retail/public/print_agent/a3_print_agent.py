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
import platform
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


# ------------------------------------------------------------------ Windows
#
# The same three endpoints, driven through the Windows print spooler instead
# of CUPS. No pywin32 and no pip install: `winspool.drv` is called straight
# through ctypes, because a till that needs a Python package installed is a
# till somebody has to maintain.
#
# Two of the three things this shop prints are already in a printer's own
# language — ZPL for the sticker, ESC/POS for the thermal slip — and those go
# to the spooler as RAW, which is exactly what `lp -o raw` does on Linux. The
# A4 bill is a PDF, and Windows has no built-in way to render one to a named
# printer, so that path looks for SumatraPDF and says so plainly when it is
# not there rather than pretending the job went.

WIN = sys.platform.startswith("win")

# Where SumatraPDF usually is, if the till has it. It is a single portable
# executable: no installer, no service, nothing to keep updated.
SUMATRA = [
	r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
	r"C:\Program Files (x86)\SumatraPDF\SumatraPDF.exe",
	os.path.expandvars(r"%LOCALAPPDATA%\SumatraPDF\SumatraPDF.exe"),
	os.path.join(os.path.dirname(os.path.abspath(__file__)), "SumatraPDF.exe"),
]

# Printer status bits worth reporting. The spooler sets many; these are the
# ones that mean "this will not print until somebody does something".
_WIN_BAD = {
	0x00000001: "paused",
	0x00000002: "error",
	0x00000080: "paper jam",
	0x00000100: "out of paper",
	0x00000800: "offline",
	0x00400000: "door open",
	0x00000010: "out of toner",
}


def _win_api():
	"""The spooler entry points, typed. Imported late so a Linux till never
	touches any of this."""
	import ctypes
	from ctypes import wintypes

	winspool = ctypes.WinDLL("winspool.drv")

	class PRINTER_INFO_2(ctypes.Structure):
		_fields_ = [
			("pServerName", wintypes.LPWSTR), ("pPrinterName", wintypes.LPWSTR),
			("pShareName", wintypes.LPWSTR), ("pPortName", wintypes.LPWSTR),
			("pDriverName", wintypes.LPWSTR), ("pComment", wintypes.LPWSTR),
			("pLocation", wintypes.LPWSTR), ("pDevMode", ctypes.c_void_p),
			("pSepFile", wintypes.LPWSTR), ("pPrintProcessor", wintypes.LPWSTR),
			("pDatatype", wintypes.LPWSTR), ("pParameters", wintypes.LPWSTR),
			("pSecurityDescriptor", ctypes.c_void_p), ("Attributes", wintypes.DWORD),
			("Priority", wintypes.DWORD), ("DefaultPriority", wintypes.DWORD),
			("StartTime", wintypes.DWORD), ("UntilTime", wintypes.DWORD),
			("Status", wintypes.DWORD), ("cJobs", wintypes.DWORD),
			("AveragePPM", wintypes.DWORD),
		]

	class DOC_INFO_1(ctypes.Structure):
		_fields_ = [("pDocName", wintypes.LPWSTR),
		            ("pOutputFile", wintypes.LPWSTR),
		            ("pDatatype", wintypes.LPWSTR)]

	return ctypes, wintypes, winspool, PRINTER_INFO_2, DOC_INFO_1


def _win_printers() -> list[dict]:
	ctypes, wintypes, winspool, INFO2, _ = _win_api()

	# EnumPrinters is asked twice: once to be told how much room it wants,
	# then again with that much.
	flags = 0x00000002 | 0x00000004          # LOCAL | CONNECTIONS
	needed = wintypes.DWORD(0)
	returned = wintypes.DWORD(0)
	winspool.EnumPrintersW(flags, None, 2, None, 0,
	                       ctypes.byref(needed), ctypes.byref(returned))
	if not needed.value:
		return []
	buf = ctypes.create_string_buffer(needed.value)
	if not winspool.EnumPrintersW(flags, None, 2, buf, needed.value,
	                              ctypes.byref(needed), ctypes.byref(returned)):
		raise RuntimeError("the Windows spooler refused to list the printers")

	info = ctypes.cast(buf, ctypes.POINTER(INFO2))
	default = _win_default()
	out = []
	for i in range(returned.value):
		row = info[i]
		name = row.pPrinterName or ""
		if not name:
			continue
		trouble = [word for bit, word in _WIN_BAD.items() if row.Status & bit]
		out.append({
			"queue": name,
			"state": "disabled" if trouble else "idle",
			"detail": ", ".join(trouble) or "ready",
			"is_default": name == default,
			"jobs": row.cJobs,
		})
	return sorted(out, key=lambda p: p["queue"].lower())


def _win_default() -> str:
	ctypes, wintypes, winspool, _, _ = _win_api()
	size = wintypes.DWORD(0)
	winspool.GetDefaultPrinterW(None, ctypes.byref(size))
	if not size.value:
		return ""
	buf = ctypes.create_unicode_buffer(size.value)
	if not winspool.GetDefaultPrinterW(buf, ctypes.byref(size)):
		return ""
	return buf.value or ""


def _win_send_raw(queue: str, data: bytes, title: str, copies: int) -> str:
	"""Straight to the spooler, bytes untouched.

	This is the path that matters most: a ZPL label and an ESC/POS slip are
	the printer's own language, and anything that "renders" them would ruin
	them. RAW is the same promise `lp -o raw` makes.
	"""
	return _win_send_typed(queue, data, title, copies, "RAW")


def _win_send_typed(queue: str, data: bytes, title: str, copies: int,
                    datatype: str) -> str:
	"""The spooler call itself. `datatype` is RAW for a printer's own
	language, or TEXT to let the driver lay plain text out as a page."""
	ctypes, wintypes, winspool, _, DOC_INFO_1 = _win_api()

	handle = wintypes.HANDLE()
	if not winspool.OpenPrinterW(queue, ctypes.byref(handle), None):
		raise LookupError(f"no printer called {queue!r} on this till")
	try:
		doc = DOC_INFO_1(title[:120] or "A3 Retail", None, datatype)
		job = winspool.StartDocPrinterW(handle, 1, ctypes.byref(doc))
		if not job:
			raise RuntimeError("the spooler would not start the job")
		try:
			for _ in range(max(1, copies)):
				if not winspool.StartPagePrinter(handle):
					raise RuntimeError("the spooler would not start the page")
				written = wintypes.DWORD(0)
				if not winspool.WritePrinter(handle, data, len(data),
				                             ctypes.byref(written)):
					raise RuntimeError("the spooler rejected the bytes")
				if written.value != len(data):
					raise RuntimeError(
						f"only {written.value} of {len(data)} bytes reached the spooler")
				winspool.EndPagePrinter(handle)
		finally:
			winspool.EndDocPrinter(handle)
		return f"{queue}-{job}"
	finally:
		winspool.ClosePrinter(handle)


def _sumatra() -> str | None:
	found = shutil.which("SumatraPDF") or shutil.which("SumatraPDF.exe")
	if found:
		return found
	for path in SUMATRA:
		if path and os.path.exists(path):
			return path
	return None


def _win_send_doc(queue: str, data: bytes, title: str, copies: int) -> str:
	"""A document to a named printer — text through the driver, PDF via
	SumatraPDF.

	**Plain text needs nothing extra.** The spooler has always been able to
	render text through whatever driver the printer has: hand it datatype
	TEXT and the driver does the page, the font and the margins. So an A4
	bill sent as text prints silently on any printer Windows can see, with
	no second program on the till.

	A PDF is the other case, and Windows genuinely has no built-in way to
	send one to a *named* printer — the shell's "print" verb opens whatever
	application owns the file, usually with a window. SumatraPDF is the
	usual answer there: one portable executable, no installer.

	Either way nothing is guessed at. A PDF with no renderer is refused
	rather than sent somewhere else, and the screen falls back to the
	ordinary dialogue for that one document.
	"""
	if data[:4] != b"%PDF":
		# Text, which the driver can lay out on its own.
		return _win_send_typed(queue, data, title, copies, "TEXT")

	exe = _sumatra()
	if not exe:
		raise RuntimeError(
			"This till can print labels and thermal slips on its own, but an "
			"A4 bill is a PDF and Windows cannot send one to a named printer "
			"by itself. Put SumatraPDF.exe beside the agent (it needs no "
			"installer) and A4 goes silently too.")

	with tempfile.NamedTemporaryFile(prefix="a3print-", suffix=".pdf",
	                                 delete=False) as f:
		path = f.name
		f.write(data)
	try:
		args = [exe, "-print-to", queue, "-silent",
		        "-print-settings", f"{max(1, copies)}x", path]
		done = subprocess.run(args, capture_output=True, text=True, timeout=120)
		if done.returncode != 0:
			raise RuntimeError(
				(done.stderr or done.stdout or "SumatraPDF refused the job").strip())
		return f"{queue}-sumatra"
	finally:
		try:
			os.unlink(path)
		except OSError:
			pass


# ---------------------------------------------------------------- the printers


def _cups_printers() -> list[dict]:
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


def _cups_send(queue: str, data: bytes, kind: str, title: str,
               copies: int) -> str:
	"""Hand the bytes to CUPS and give back the job id.

	`kind` is "raw" for a printer's own language — ZPL for the label printer,
	which draws its own barcode and so comes out exact — or "doc" for a PDF or
	plain text, which the driver renders.
	"""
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



# ------------------------------------------------------------- either way


def printers() -> list[dict]:
	"""Every queue this till can print to, however the machine lists them."""
	return _win_printers() if WIN else _cups_printers()


def send(queue: str, data: bytes, kind: str, title: str, copies: int) -> str:
	"""Hand the bytes to the spooler and give back the job id.

	`kind` is "raw" for a printer's own language — ZPL for the label printer,
	which draws its own barcode and so comes out exact, and ESC/POS for the
	thermal slip — or "doc" for a PDF, which the driver renders.
	"""
	here = {p["queue"]: p for p in printers()}
	if queue not in here:
		raise LookupError(f"no printer called {queue!r} on this till")
	if here[queue]["state"] == "disabled":
		# Queuing onto a stopped printer looks like success and is not: the
		# jobs pile up and all print at once the moment somebody starts it.
		raise PrinterStopped(
			f"{queue} is stopped ({here[queue]['detail']}). Nothing was queued.")

	if not WIN:
		return _cups_send(queue, data, kind, title, copies)
	if kind == "raw":
		return _win_send_raw(queue, data, title, copies)
	return _win_send_doc(queue, data, title, copies)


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
			# `os.uname` is Unix-only and would make /ping throw on Windows,
			# which is the first thing the screen calls.
			return self._reply(200, {"agent": "a3-print-agent", "version": VERSION,
			                         "host": platform.node()}, origin)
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
	if WIN:
		# Nothing to check for: the spooler is part of Windows. Say what the
		# till can do, because A4 is the one that needs a hand.
		if not _sumatra():
			log.warning("SumatraPDF was not found. Labels, thermal slips and "
			            "anything sent as plain text print silently anyway — "
			            "only a PDF needs it. Put SumatraPDF.exe beside this "
			            "file if you want the designed A4 sheet.")
	elif not shutil.which("lp") or not shutil.which("lpstat"):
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
