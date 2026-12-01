# The till print helper

> **This helper runs on Linux only.** It drives CUPS through `lp` and
> `lpstat`, and installs itself as a systemd service. PhoneXpert's shop tills
> are Windows, so **none of this runs there yet** — see *On Windows* below for
> what works today and what a Windows build would need.

A browser is not allowed to see what printers a computer has, nor to print
without asking the person first. Every billing package hits the same wall:
myBillBook's web app shows you the print dialogue, and the only reason their
desktop app does not is that it is an Electron shell — a browser they control.

This is the small version of that idea. It is an ordinary program on the till,
so it may do both things a web page may not, and the branch app asks it to.

```
branch app (Chrome)  ──►  this helper on 127.0.0.1  ──►  CUPS  ──►  printer
```

## Installing it on a till

```bash
./install.sh https://your-site.frappe.cloud
```

That copies the helper to `/opt/a3-print-agent`, writes a systemd service for
the logged-in user, starts it, and prints the list of printers it can see.
Then open **Settings** in the branch app and give each printer a kind.

Needs Python 3 and CUPS. Nothing else — no `pip install`, no libraries.

## What it does

| | |
|---|---|
| `GET /ping` | whether it is there, and which version |
| `GET /printers` | the queues CUPS knows on this till, with their state |
| `POST /print` | `{queue, kind: "doc"\|"raw", data: base64, title, copies}` |

`kind: "raw"` sends the bytes to the printer untouched. That is how the label
printer should be driven: the TVS LP 46 Neo speaks ZPL and draws its own
barcode, so the sticker comes out exact rather than as a rendered picture of
one. `kind: "doc"` is a PDF or plain text, which the driver renders.

## Why it is safe

- **It listens on `127.0.0.1` only.** That address means this machine. Nothing
  on the shop wi-fi and nothing on the internet can reach it.
- **It answers only the sites named with `--origin`.** Another web page open in
  the same browser cannot drive the shop's printers.
- **It holds no password and never calls the server.** The browser is already
  signed in, fetches the bill itself, and hands over the finished bytes.
- **A printer name is checked against the real list** before it goes anywhere
  near a command, and no command is ever run through a shell.

## Trying it out locally, without spending paper

Start the helper with `--no-paper` and it prints nothing at all: every job,
including an ordinary one from the branch app, is written to
`/tmp/a3-print-preview/` and the path comes back. You can press Print on a
real bill and then open the PDF it would have sent.

```bash
python3 a3_print_agent.py --no-paper \
    --origin http://127.0.0.1:8000 --origin http://localhost:8000
```

Then, in the branch app on the same machine:

1. Sign in at `http://127.0.0.1:8000/retail/login` as a till.
2. Open **Settings**. The printers this computer has are offered under
   *"not been set up yet"* with a kind already guessed. Press **Set up**.
3. Press **Change** on it, then **Check printer** — that alone proves the
   helper is reachable and spends nothing.
4. Go to **Bills**, open one and press **Print**. With `--no-paper` the PDF
   lands in `/tmp/a3-print-preview/` instead of the printer. Open it: that is
   exactly what would have been printed.

Drop `--no-paper` when you want it to reach the printer for real.

**Before you do, check the driver.** The branch app sends a PDF, so the queue
needs a driver that can render one. A *raw* queue cannot: it would send the
PDF's source to the printer as text and feed paper until the roll runs out.
A raw queue is right only for a printer being sent its own language — ZPL to
the label printer — not for bills.

## If it is not running

Nothing breaks. The branch app tries the helper, gets no answer within a
couple of seconds, and opens the ordinary print dialogue — exactly what the
counter did before. The Settings screen says **no print helper on this till**
and lets the printer name be typed instead of chosen.

## Looking at it

```bash
systemctl status a3-print-agent
journalctl -u a3-print-agent -n 50
curl -H "Origin: https://your-site.frappe.cloud" http://127.0.0.1:9101/printers
```

---

## On Windows

Nothing in this folder runs on a Windows till. Three things it relies on are
simply absent: `lp` and `lpstat` (CUPS), systemd, and a preinstalled Python.

### What to do today: kiosk printing

Chrome has a switch that makes `window.print()` go straight to the till's
default printer with no dialogue. It needs nothing installed, no admin rights
and no code from us, and it works the same on Windows as on Linux.

1. In **Settings → Bluetooth & devices → Printers & scanners**, turn off *Let
   Windows manage my default printer*, then set the default to whichever
   printer that till uses most — usually the thermal roll.
2. Edit the Chrome shortcut the till opens the branch app with. Right-click →
   **Properties** → **Target**, and add the switch:

   ```
   "C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk-printing --app=https://your-site/retail/sales
   ```

3. Reopen Chrome from that shortcut. Bills now print with no dialogue.
4. In the branch app, open **Settings**. Under the printers panel there is a
   tick: *"Chrome on this till is started with --kiosk-printing"*. Turn it on.

That last step is what makes the receipt print **by itself when a sale is
submitted**. Without it the app will not print unbidden, because on a till
that is not in kiosk mode the same path would open a dialogue after every
sale. The tick is stored on that machine, not on the server — it is a fact
about how Chrome was started there, which the server cannot know.

What you get this way is the PDF thermal format rendered by the Windows
driver, not the ESC/POS slip. It needs the printer's Windows driver
installed, and it goes to that till's **default** printer, so set the default
deliberately.

The limit is one silent printer per till — whatever Windows calls the default.
With two tills in a shop you can give them different defaults: the counter
till prints receipts silently, the one beside the sticker printer prints
labels silently.

Nothing in the branch app needs changing. `printDoc` already falls back to the
ordinary print path, and under this switch that path is silent.

### What a Windows helper would need

Same HTTP contract as this one, so the branch app would not change. Three
parts differ:

| | Linux (here) | Windows |
|---|---|---|
| List printers | `lpstat -p` | `Get-Printer`, or `EnumPrinters` via `winspool` |
| Print a PDF silently | `lp -d <queue>` | **nothing built in.** Needs a bundled renderer — SumatraPDF's `-print-to "<name>" -silent` is the usual answer |
| Start automatically | systemd service | a Scheduled Task at logon (no admin needed) |
| Runtime | system Python | the official embeddable Python, unzipped into a folder — registers nothing, needs no admin — or rewrite the helper in PowerShell, which is on every Windows already |

The PowerShell route is the only one that assumes nothing at all on the till.
It would need a hand-rolled HTTP listener on a raw `TcpListener`, because
`HttpListener` wants a URL reservation and that does need admin.

**Note for whoever builds this:** it cannot be written and tested from the
Linux bench this app is developed on. It needs a real Windows till to try it,
and should be treated as unverified until it has printed a bill on one.

## Windows

The same helper file, the same three endpoints. What differs is underneath:
there is no CUPS, so the Windows print spooler is called directly through
`ctypes` — no `pywin32`, no `pip install`, nothing for anybody to maintain.

    powershell -ExecutionPolicy Bypass -File install.ps1 -Site https://<your-site>

It puts the file in `%LOCALAPPDATA%\A3Retail\print-agent` and starts it at
login with a scheduled task. No administrator, no service.

### What prints silently, and what needs one more file

| | how it goes out | works out of the box |
|---|---|---|
| Sticker (ZPL) | RAW to the spooler | yes |
| Thermal slip (ESC/POS) | RAW to the spooler | yes |
| A4 bill (PDF) | SumatraPDF `-print-to` | needs `SumatraPDF.exe` |

Two of the three are already in the printer's own language, and RAW hands
those straight to the device — the same promise `lp -o raw` makes, and the
reason the barcode on a sticker comes out exact.

An A4 bill is a PDF, and **Windows has no built-in way to send a PDF to a
*named* printer**. The shell's "print" verb opens whatever application owns
the file, usually with a window. So that path looks for SumatraPDF — one
portable executable, no installer — and when it is not there the job is
*refused* rather than sent somewhere else. The screen then falls back to the
ordinary print dialogue, for A4 only. Putting `SumatraPDF.exe` beside the
agent is the whole of the fix.

### Why this beats what the browser can do

Chrome's `--kiosk-printing` prints without a dialogue, but only ever to the
machine's **default** printer. With three printers on a till that means two
of them are unreachable, and pressing Print on a bill at a till whose
default is the sticker roll feeds the roll through. The helper names the
queue, so all three are reachable and two can fire at once.
