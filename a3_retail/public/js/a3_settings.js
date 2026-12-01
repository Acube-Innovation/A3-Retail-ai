// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
/**
 * Settings for one branch: how this till prints, and what goes on the bill.
 *
 * The screen has two halves, and they answer different questions.
 *
 * **The counter's half** asks two things and no more. Chrome started with
 * --kiosk-printing sends every job straight to the machine's default printer
 * without asking, so that path never needs the printer's name — only whether
 * this till prints silently at all, and what kind of thing its default
 * printer is. Both are kept on the machine, because both are facts about one
 * computer: how its Chrome was launched, and what Windows calls the default.
 *
 * **The owner's half** is only drawn for an administrator, and it does ask
 * for names — because with the print helper running a *named* queue is the
 * whole mechanism. It is what lets a sticker go to the label printer and a
 * bill to the A4 in the same breath, which the default-printer route can
 * never do. The names themselves come from each till: only that machine can
 * see what is plugged into it, so it reports them when Settings is opened
 * there and the owner assigns the types from the list.
 */
(function () {
	const $ = (id) => document.getElementById(id);

	const state = { branch: "", bill: {}, kinds: ["Thermal", "Label", "A4"],
	                admin: null, access: null, printers: [], seen: [], host: "" };

	function esc(v) {
		return String(v == null ? "" : v)
			.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
	}

	function say(text, kind) {
		const toast = $("toast");
		if (!toast) return;
		toast.textContent = text || "";
		toast.className = "toast" + (kind ? " " + kind : "");
		toast.hidden = !text;
		if (text) setTimeout(() => { toast.hidden = true; }, 4200);
	}

	// ------------------------------------------------- how this till prints
	function paintTill() {
		const box = $("till-printing");
		if (!box) return;
		const on = A3.kioskPrinting();
		const kind = A3.defaultKind();
		box.innerHTML =
			'<label class="check"><input type="checkbox" id="kiosk-on"'
			+ (on ? " checked" : "")
			+ "> Print without the dialogue on this till "
			+ '<small class="hint">(Chrome here must be started with '
			+ "<code>--kiosk-printing</code>)</small></label>"
			+ '<div class="field till-kind"' + (on ? "" : " hidden")
			+ '><label for="kiosk-kind">Its default printer is a</label>'
			+ '<select id="kiosk-kind"><option value="">— pick one —</option>'
			+ state.kinds.map((k) =>
				'<option value="' + esc(k) + '"' + (k === kind ? " selected" : "")
				+ ">" + esc(k) + " printer</option>").join("")
			+ "</select></div>"
			+ '<p class="panel-note till-says">' + esc(explain(on, kind)) + "</p>"
			+ '<div class="till-actions">'
			+ '<button class="btn btn-quiet" id="try-print">Print a test page</button>'
			+ (onWindows() ? '<button class="btn btn-quiet" id="show-shortcut">'
				+ "How to start Chrome here</button>" : "")
			+ "</div>"
			+ '<div id="shortcut-how" hidden></div>';

		$("kiosk-on").addEventListener("change", (e) => {
			A3.setKioskPrinting(e.target.checked);
			paintTill();
		});
		$("try-print").addEventListener("click", () => {
			A3.printTestPage(state.branch);
			say("Sent. If a dialogue opened, Chrome here is missing the flag.", "ok");
		});
		const how = $("show-shortcut");
		if (how) how.addEventListener("click", showShortcut);
		const picker = $("kiosk-kind");
		if (picker) picker.addEventListener("change", (e) => {
			A3.setDefaultKind(e.target.value);
			paintTill();
			say("Saved.", "ok");
		});
	}

	function onWindows() {
		return /Windows/i.test(navigator.userAgent);
	}

	/**
	 * The one step nobody can do from inside a browser.
	 *
	 * Chrome only prints without asking when it was started with the flag,
	 * and a web page cannot start it. So the line that makes the shortcut is
	 * handed over to be pasted once, with this site's own address already in
	 * it — rather than left as an instruction to be mistyped at seven shops.
	 */
	function showShortcut() {
		const box = $("shortcut-how");
		if (!box.hidden) { box.hidden = true; return; }
		const site = window.location.origin;
		const line =
			'$s=(New-Object -ComObject WScript.Shell).CreateShortcut('
			+ '"$env:USERPROFILE\\Desktop\\A3 Retail.lnk");'
			+ '$s.TargetPath="C:\\Program Files\\Google\\Chrome\\Application'
			+ '\\chrome.exe";$s.Arguments="--kiosk-printing --app=' + site
			+ '/retail/dashboard";$s.Save()';
		box.hidden = false;
		box.innerHTML =
			'<p class="panel-note"><b>Once per till.</b> Open PowerShell on this '
			+ "computer, paste this, press Enter. It puts an <b>A3 Retail</b> "
			+ "shortcut on the desktop. Staff must open the app from that "
			+ "shortcut \u2014 Chrome opened any other way still asks.</p>"
			+ '<code class="install-line" id="shortcut-line">' + esc(line) + "</code>"
			+ ' <button class="btn btn-quiet" id="copy-shortcut">Copy</button>';
		$("copy-shortcut").addEventListener("click", () => {
			(navigator.clipboard
				? navigator.clipboard.writeText($("shortcut-line").textContent)
				: Promise.reject()
			).then(() => say("Copied.", "ok"))
				.catch(() => say("Select the line and copy it.", "warn"));
		});
	}

	/** What the two answers mean, in the words of somebody at the counter. */
	function explain(on, kind) {
		if (!on) {
			return "Everything prints the way it does now: the dialogue opens "
				+ "and somebody picks the printer.";
		}
		if (!kind) {
			return "Say what kind the default printer is, and that kind will "
				+ "print here by itself.";
		}
		// "A4" is a paper size, not a word — lowercasing it reads as a typo.
		const plain = (k) => (k === "A4" ? k : k.toLowerCase());
		const others = state.kinds.filter((k) => k !== kind).map(plain);
		return "A " + plain(kind) + " document prints here by itself when a "
			+ "sale or a job card is saved. The " + others.join(" and the ")
			+ " still print, with the dialogue, from the buttons.";
	}

	// ------------------------------------------------------------ the bill
	const FLAGS = [
		["show_bill_time", "Show the time, not just the date"],
		["show_item_description", "Show the item description"],
		["show_shop_number", "Show the shop's phone number"],
		["show_previous_balance", "Show what the customer owed before"],
		["show_our_signature_box", "Leave a box for our signature"],
		["show_customer_signature_box", "Leave a box for the customer's signature"],
		["thermal_by_default", "Print the thermal bill by default"],
	];

	function paintBill() {
		$("bill-flags").innerHTML =
			FLAGS.map(([key, label]) =>
				'<label class="check"><input type="checkbox" data-flag="'
				+ esc(key) + '"' + (state.bill[key] ? " checked" : "") + "> "
				+ esc(label) + "</label>").join("")
			+ '<div class="field"><label for="bf-serial">What to call the serial'
			+ ' number</label><input id="bf-serial" type="text" value="'
			+ esc(state.bill.serial_wording || "")
			+ '" placeholder="IMEI/Serial No"></div>'
			+ '<div class="field"><label for="bf-paper">Thermal paper</label>'
			+ '<select id="bf-paper">'
			+ ["2 inch", "3 inch"].map((s) =>
				'<option value="' + s + '"'
				+ (state.bill.thermal_paper === s ? " selected" : "") + ">"
				+ s + "</option>").join("")
			+ "</select></div>";
	}

	async function saveBill() {
		const data = { serial_wording: $("bf-serial").value,
		               thermal_paper: $("bf-paper").value };
		document.querySelectorAll("#bill-flags [data-flag]").forEach((node) => {
			data[node.dataset.flag] = node.checked ? 1 : 0;
		});
		try {
			const out = await A3.call("a3_retail.api.settings.save_bill", { data });
			state.bill = out.bill || {};
			paintBill();
			say("Saved.", "ok");
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	// ----------------------------------------------------------------- run
	async function load() {
		try {
			const out = await A3.call("a3_retail.api.settings.overview", {});
			state.bill = out.bill || {};
			state.kinds = out.kinds || state.kinds;
			state.printers = out.printers || [];
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
		paintTill();
		paintBill();
		paintMyPrinters();
	}

	// ----------------------------------------------- this till's printers
	//
	// Only this machine can see what is plugged into it, so this is the one
	// screen where the list can be discovered rather than typed. The owner
	// can set the same things for any branch from the panel below; this is
	// here so a counter that can see its printers does not have to telephone
	// anybody to have them named.

	async function paintMyPrinters() {
		const box = $("till-printers");
		if (!box) return;

		let seen = [];
		try {
			// The name of this computer, because a queue name only means
			// something on the machine it is plugged into — two tills at one
			// branch each have their own.
			state.host = (await A3.tillHost()) || "";
			seen = await A3.agentPrinters();
		} catch (err) {
			seen = [];
		}
		state.seen = seen;

		if (!seen.length && !(state.printers || []).length) {
			box.innerHTML = `<p class="panel-note">The print helper is not
				answering on this computer, so there is nothing to set up here
				yet. Install it and reload this page.</p>`;
			return;
		}

		const rows = (state.printers || []);
		box.innerHTML = `
			<table class="bill-table set-table">
				<thead><tr><th>What to call it</th><th>Kind</th>
					<th>Printer on this computer</th><th>No dialogue</th>
					<th>Print automatically</th><th>Copies</th><th></th></tr></thead>
				<tbody>${rows.map(myRow).join("") + myRow({})}</tbody>
			</table>
			<datalist id="mine-seen">${seen.map((p) =>
				`<option value="${esc(p.queue)}"></option>`).join("")}</datalist>
			<p class="panel-note">${seen.length
				? `The helper sees ${seen.length} printer(s) on this computer.`
				: "The helper is not answering, so the list is from what was "
				  + "saved earlier."}
				Tick <b>Print automatically</b> on as many as you like — they all
				go at once when a sale is completed or a booking saved.</p>`;

		box.querySelectorAll(".mine-save").forEach((b) =>
			b.addEventListener("click", () => saveMine(b.closest("tr"))));
		box.querySelectorAll(".mine-del").forEach((b) =>
			b.addEventListener("click", () => removeMine(b.closest("tr"))));
		// Automatic only makes sense without a dialogue in the way.
		box.querySelectorAll(".mine-direct").forEach((b) =>
			b.addEventListener("change", () => {
				const auto = b.closest("tr").querySelector(".mine-auto");
				auto.disabled = !b.checked;
				if (!b.checked) auto.checked = false;
			}));
	}

	function myRow(row) {
		const isNew = !row.name;
		const kinds = state.kinds || ["Thermal", "Label", "A4"];
		return `<tr data-name="${esc(row.name || "")}">
			<td><input class="mine-label" value="${esc(row.printer_label || "")}"
			           placeholder="${isNew ? "add one…" : ""}"></td>
			<td><select class="mine-kind">${kinds.map((k) =>
				`<option value="${esc(k)}"${k === row.printer_type ? " selected" : ""}>${
					esc(k)}</option>`).join("")}</select></td>
			<td><input class="mine-queue" list="mine-seen" value="${esc(row.queue || "")}"
			           placeholder="pick or type"></td>
			<td><label class="set-row tight"><input type="checkbox" class="mine-direct"${
				row.direct_print ? " checked" : ""}><span></span></label></td>
			<td><label class="set-row tight"><input type="checkbox" class="mine-auto"${
				row.auto_print ? " checked" : ""}${row.direct_print ? "" : " disabled"}>
				<span></span></label></td>
			<td><input class="mine-copies" type="number" min="1" max="10"
			           value="${Number(row.copies) || 1}"></td>
			<td class="nowrap"><button class="btn btn-sm btn-outline mine-save">Save</button>${
				isNew ? "" : '<button class="btn btn-sm btn-quiet mine-del">Remove</button>'}</td>
		</tr>`;
	}

	async function saveMine(row) {
		const kind = row.querySelector(".mine-kind").value;
		const direct = row.querySelector(".mine-direct").checked;
		try {
			const out = await A3.call("a3_retail.api.settings.save_printer", {
				data: {
					name: row.dataset.name || "",
					printer_label: row.querySelector(".mine-label").value.trim(),
					printer_type: kind,
					queue: row.querySelector(".mine-queue").value.trim(),
					// The queue name belongs to this computer, so it is
					// stamped with this computer — another till at the same
					// branch has its own printers under its own name.
					till: state.host || "",
					direct_print: direct ? 1 : 0,
					auto_print: direct && row.querySelector(".mine-auto").checked ? 1 : 0,
					copies: row.querySelector(".mine-copies").value,
					send_raw: kind === "A4" ? 0 : 1,
					is_active: 1,
				},
			});
			state.printers = out.printers || [];
			say("Saved.", "ok");
			paintMyPrinters();
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	async function removeMine(row) {
		try {
			const out = await A3.call("a3_retail.api.settings.remove_printer",
			                          { name: row.dataset.name });
			state.printers = out.printers || [];
			say("Removed.", "ok");
			paintMyPrinters();
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	// --------------------------------------------------------------- admin
	//
	// The owner's half of the screen. It is drawn only when the server says
	// so, and every button behind it is checked again on the way in — a
	// hidden panel keeps a counter from being confused, not from being
	// naughty.

	const RULE_LABELS = {
		require_device_photos: "Photograph the device at booking",
		require_signature: "Take the customer's signature at booking",
		require_delivery_otp: "Ask for an OTP when handing a device back",
		activate_communication_rules: "Send the scheduled WhatsApp reminders",
	};

	async function loadAdmin() {
		let allowed = false;
		try {
			allowed = await A3.call("a3_retail.api.settings.may_administer", {});
		} catch (err) {
			return;                       // not an admin, and that is not an error
		}
		if (!allowed) return;

		const [over, access] = await Promise.all([
			A3.call("a3_retail.api.settings.admin_overview", {}),
			A3.call("a3_retail.api.settings.till_access", {}),
		]);
		state.admin = over;
		state.access = access;
		$("admin-panel").hidden = false;
		paintNumbering();
		paintBranchPicker();
		paintRules();
		paintTillAccess();
		paintPrinterPicker();
	}

	// ----------------------------------------------- printers, as the owner
	//
	// A queue name only means something on the machine the printer is
	// plugged into, and no browser can see another machine's printers. So
	// the owner picks from what that till last reported about itself, and
	// can still type a name for a till that has not been opened yet.

	function paintPrinterPicker() {
		const picker = $("pr-branch");
		picker.innerHTML = state.admin.branches.map((row) =>
			`<option value="${esc(row.branch)}">${esc(row.branch)}</option>`).join("");
		picker.addEventListener("change", loadPrinters);
		loadPrinters();
	}

	async function loadPrinters() {
		const branch = $("pr-branch").value;
		try {
			state.printers = await A3.call("a3_retail.api.settings.admin_printers",
			                               { branch });
			paintPrinters();
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	function paintPrinters() {
		const data = state.printers;
		const seen = (data.seen && data.seen.queues) || [];
		const rows = data.printers || [];

		$("admin-printers").innerHTML = `
			<table class="bill-table set-table">
				<thead><tr><th>What it is called</th><th>Kind</th>
					<th>Printer name on that computer</th><th>Till</th>
					<th>Silent</th><th>Copies</th><th></th></tr></thead>
				<tbody>${rows.map((row) => printerRow(row, seen)).join("")
					+ printerRow({}, seen)}</tbody>
			</table>
			<datalist id="pr-seen">${seen.map((q) =>
				`<option value="${esc(q)}"></option>`).join("")}</datalist>
			<p class="panel-note">${seen.length
				? `That till last reported ${seen.length} printer(s)`
					+ (data.seen.when ? ` on ${esc(String(data.seen.when).slice(0, 16))}` : "")
					+ ". Type a name if the one you want is not listed."
				: "That till has not reported its printers yet — it does so when "
					+ "somebody opens Settings on the machine itself, with the "
					+ "print helper running. Until then, type the name exactly "
					+ "as Windows shows it."}</p>`;

		$("admin-printers").querySelectorAll(".pr-save").forEach((b) =>
			b.addEventListener("click", () => savePrinter(b.closest("tr"))));
		$("admin-printers").querySelectorAll(".pr-del").forEach((b) =>
			b.addEventListener("click", () => removePrinter(b.closest("tr"))));
	}

	function printerRow(row, seen) {
		const kinds = (state.printers.kinds || ["Thermal", "Label", "A4"]);
		const isNew = !row.name;
		return `<tr data-name="${esc(row.name || "")}"${isNew ? ' class="pr-new"' : ""}>
			<td><input class="pr-label" value="${esc(row.printer_label || "")}"
			           placeholder="${isNew ? "add one…" : ""}"></td>
			<td><select class="pr-kind">${kinds.map((k) =>
				`<option value="${esc(k)}"${k === row.printer_type ? " selected" : ""}>${
					esc(k)}</option>`).join("")}</select></td>
			<td><input class="pr-queue" list="pr-seen" value="${esc(row.queue || "")}"
			           placeholder="as Windows names it"></td>
			<td><input class="pr-till" value="${esc(row.till || "")}"
			           placeholder="any"></td>
			<td><label class="set-row tight"><input type="checkbox" class="pr-direct"${
				row.direct_print ? " checked" : ""}><span>no dialogue</span></label></td>
			<td><input class="pr-copies" type="number" min="1" max="10"
			           value="${Number(row.copies) || 1}"></td>
			<td class="nowrap"><button class="btn btn-sm btn-outline pr-save">Save</button>${
				isNew ? "" : '<button class="btn btn-sm btn-quiet pr-del">Remove</button>'}</td>
		</tr>`;
	}

	async function savePrinter(row) {
		const kind = row.querySelector(".pr-kind").value;
		try {
			await A3.call("a3_retail.api.settings.save_admin_printer", {
				branch: $("pr-branch").value,
				data: {
					name: row.dataset.name || "",
					printer_label: row.querySelector(".pr-label").value.trim(),
					printer_type: kind,
					queue: row.querySelector(".pr-queue").value.trim(),
					till: row.querySelector(".pr-till").value.trim(),
					direct_print: row.querySelector(".pr-direct").checked ? 1 : 0,
					copies: row.querySelector(".pr-copies").value,
					// A sticker and a thermal slip are the printer's own
					// language; an A4 sheet is a document the driver lays out.
					send_raw: kind === "A4" ? 0 : 1,
					is_active: 1,
				},
			});
			say("Saved.", "ok");
			loadPrinters();
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	async function removePrinter(row) {
		try {
			await A3.call("a3_retail.api.settings.remove_admin_printer",
			              { name: row.dataset.name });
			say("Removed.", "ok");
			loadPrinters();
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	/** Two questions, asked separately, because they have different answers.
	 *
	 *  Which prefix a counter uses is about that counter. The running number
	 *  is about the *series*, and several counters can be on one — Sales
	 *  PSLA, Sales UK and Sales VLD all bill on `PT/SL/26-27/`. Listed per
	 *  branch, somebody sets "Sales UK's counter" without realising they
	 *  have moved Parassala's too, so the number is listed per series with
	 *  the counters sharing it named on the row.
	 */
	function paintNumbering() {
		$("numbering").innerHTML = `
			<h3 class="set-sub">Which prefix each counter bills on</h3>
			<table class="bill-table set-table">
				<thead><tr><th>Counter</th><th>Prefix</th><th>Shares its number with</th>
					<th></th></tr></thead>
				<tbody>${state.admin.branches.map((row) => `
					<tr data-branch="${esc(row.branch)}">
						<td><b>${esc(row.branch)}</b><small>${esc(row.branch_code || "")}</small></td>
						<td><input class="num-prefix" maxlength="4" size="5"
						           value="${esc(row.invoice_prefix || "")}"
						           placeholder="—"></td>
						<td class="num-with">${esc(sharedWith(row))}</td>
						<td><button class="btn btn-sm btn-outline num-save">Save</button></td>
					</tr>`).join("")}</tbody>
			</table>

			<h3 class="set-sub">The running numbers</h3>
			<table class="bill-table set-table">
				<thead><tr><th>Series</th><th>Used by</th><th>Counter is at</th>
					<th>Next bill</th><th>Move it to</th><th></th></tr></thead>
				<tbody>${(state.admin.series || []).map((row) => `
					<tr data-prefix="${esc(row.prefix)}">
						<td><b>${esc(row.series)}</b>${row.shared
							? '<small class="num-shared">shared</small>' : ""}</td>
						<td class="num-with">${row.branches.map(esc).join("<br>")}</td>
						<td class="num-at"><b>${row.current}</b></td>
						<td class="nowrap num-next">${esc(row.next_number)}</td>
						<td><input class="num-counter" type="number" min="1"
						           placeholder="${row.current + 1}"></td>
						<td><button class="btn btn-sm btn-outline ctr-save">Save</button></td>
					</tr>`).join("")}</tbody>
			</table>
			<p class="panel-note">A counter only ever moves forward. Setting it back
				would hand the next bill a number another bill already carries — and
				where a series is shared, moving it moves every counter on it.</p>`;

		$("numbering").querySelectorAll(".num-save").forEach((button) => {
			button.addEventListener("click", () => saveNumbering(button.closest("tr")));
		});
		$("numbering").querySelectorAll(".ctr-save").forEach((button) => {
			button.addEventListener("click", () => saveCounter(button.closest("tr")));
		});
	}

	function sharedWith(row) {
		if (!row.invoice_prefix) return "—";
		const others = state.admin.branches
			.filter((b) => b.invoice_prefix === row.invoice_prefix && b.branch !== row.branch)
			.map((b) => b.branch_code || b.branch);
		return others.length ? others.join(", ") : "nobody — its own number";
	}

	async function saveNumbering(row) {
		try {
			const out = await A3.call("a3_retail.api.settings.save_numbering", {
				branch: row.dataset.branch,
				prefix: row.querySelector(".num-prefix").value.trim(),
			});
			const branch = state.admin.branches.find((b) => b.branch === row.dataset.branch);
			branch.invoice_prefix = out.prefix;
			branch.next_number = out.next_number;
			say(out.now_sharing.length
				? `${row.dataset.branch} now shares a number with ${out.now_sharing.join(", ")}.`
				: `${row.dataset.branch} bills as ${out.next_number}.`, "ok");
			await refreshAdmin();
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	async function saveCounter(row) {
		const wanted = row.querySelector(".num-counter").value.trim();
		if (!wanted) return say("Type the number to move it to.", "warn");
		try {
			const out = await A3.call("a3_retail.api.settings.save_counter", {
				prefix: row.dataset.prefix, current: wanted,
			});
			row.querySelector(".num-at").innerHTML = `<b>${out.current}</b>`;
			row.querySelector(".num-next").textContent = out.next_number;
			row.querySelector(".num-counter").value = "";
			say(out.branches.length > 1
				? `${out.prefix} moved — ${out.branches.join(", ")} all bill from ${out.next_number}.`
				: `Next bill is ${out.next_number}.`, "ok");
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	/** Re-read after a prefix change: who shares what has just moved. */
	async function refreshAdmin() {
		state.admin = await A3.call("a3_retail.api.settings.admin_overview", {});
		paintNumbering();
	}

	function paintBranchPicker() {
		$("admin-branch").innerHTML = state.admin.branches.map((row) =>
			`<option value="${esc(row.branch)}">${esc(row.branch)}</option>`).join("");
		$("admin-branch").addEventListener("change", paintBranchForm);
		paintBranchForm();
	}

	/** The one branch the admin is looking at. Everything here is a field the
	 *  owner would otherwise have to open the desk for. */
	function paintBranchForm() {
		const row = state.admin.branches.find((b) => b.branch === $("admin-branch").value);
		if (!row) return;
		const text = (name, label, extra = "") =>
			`<label class="field"><span>${label}</span>
				<input data-field="${name}" value="${esc(row[name] || "")}" ${extra}></label>`;

		$("branch-form").innerHTML = `
			<div class="field-grid three">
				<label class="field"><span>Open for business</span>
					<select data-field="is_active">
						<option value="1"${row.is_active ? " selected" : ""}>Open</option>
						<option value="0"${row.is_active ? "" : " selected"}>Closed</option>
					</select></label>
				${text("working_hours_from", "Opens at", 'type="time"')}
				${text("working_hours_to", "Closes at", 'type="time"')}
			</div>
			<div class="field-grid three">
				<label class="field"><span>Weekly off</span>
					<select data-field="weekly_off">${state.admin.weekdays.map((day) =>
						`<option value="${esc(day)}"${day === (row.weekly_off || "")
							? " selected" : ""}>${esc(day || "None")}</option>`).join("")}
					</select></label>
				<label class="field"><span>Branch manager</span>
					<select data-field="branch_manager">
						<option value="">—</option>
						${state.admin.managers.map((m) =>
							`<option value="${esc(m.name)}"${m.name === row.branch_manager
								? " selected" : ""}>${esc(m.employee_name)}</option>`).join("")}
					</select></label>
				${text("default_tat_hours", "Default repair hours", 'type="number" min="0"')}
			</div>
			<div class="field-grid three">
				${text("trade_name", "Trade name on the bill")}
				${text("contact_no", "Phone")}
				${text("branch_email", "Email")}
			</div>
			<div class="field-grid three">
				${text("google_review_code", "Google review code")}
				<label class="field"><span>WhatsApp — sales</span>
					<select data-field="whatsapp_sender_sales">
						<option value="">—</option>
						${senderOptions(row.whatsapp_sender_sales)}</select></label>
				<label class="field"><span>WhatsApp — service</span>
					<select data-field="whatsapp_sender_service">
						<option value="">—</option>
						${senderOptions(row.whatsapp_sender_service)}</select></label>
			</div>
			<div class="field-grid three">
				${text("bank_name", "Bank on the receipt")}
				${text("bank_account_no", "Account number")}
				${text("bank_ifsc", "IFSC")}
			</div>
			<label class="field"><span>Terms printed on the bill</span>
				<textarea data-field="invoice_terms" rows="3">${esc(row.invoice_terms || "")}</textarea></label>`;
	}

	function senderOptions(selected) {
		return (state.admin.senders || []).map((s) =>
			`<option value="${esc(s.name)}"${s.name === selected ? " selected" : ""}>${
				esc(s.profile_name)} (${esc(s.stream)})</option>`).join("");
	}

	async function saveBranch() {
		const branch = $("admin-branch").value;
		const data = {};
		$("branch-form").querySelectorAll("[data-field]").forEach((box) => {
			data[box.dataset.field] = box.value;
		});
		try {
			await A3.call("a3_retail.api.settings.save_branch", { branch, data });
			const row = state.admin.branches.find((b) => b.branch === branch);
			Object.assign(row, data, { is_active: Number(data.is_active) });
			say(`${branch} saved.`, "ok");
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	function paintRules() {
		const rules = state.admin.rules || {};
		$("service-rules").innerHTML = Object.entries(RULE_LABELS).map(([key, label]) =>
			`<label class="set-row"><input type="checkbox" data-rule="${key}"${
				rules[key] ? " checked" : ""}><span>${label}</span></label>`).join("")
			+ `<label class="field"><span>How many photos</span>
				<input type="number" min="1" max="4" data-rule="min_photos"
				       value="${Number(rules.min_photos) || 1}"></label>`;
	}

	async function saveRules() {
		const data = {};
		$("service-rules").querySelectorAll("[data-rule]").forEach((box) => {
			data[box.dataset.rule] = box.type === "checkbox" ? (box.checked ? 1 : 0) : box.value;
		});
		try {
			await A3.call("a3_retail.api.settings.save_service_rules", { data });
			state.admin.rules = { ...state.admin.rules, ...data };
			say("Service rules saved.", "ok");
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	/** Which other tills each login may step into. The counter picks them from
	 *  the dropdown at the top of every screen; no password is asked for, so
	 *  this list is the permission and only the owner writes it. */
	/** One card per till, with the other counters as tick boxes.
	 *
	 *  This was a `<select multiple>`, which asks the counter to know that
	 *  ctrl-click adds and a plain click throws the rest away — and shows
	 *  three of ten rows while it does. Tick boxes say what is on at a
	 *  glance and cannot lose a selection by being clicked wrong.
	 */
	function paintTillAccess() {
		const branches = state.access.branches || [];
		const tills = state.access.tills || [];

		if (!tills.length) {
			$("till-access").innerHTML =
				'<p class="panel-note">No counter logins on this site yet.</p>';
			return;
		}

		$("till-access").innerHTML = tills.map((till) => `
			<div class="ta-card" data-employee="${esc(till.name)}">
				<div class="ta-head">
					<div>
						<b>${esc(till.employee_name)}</b>
						<small>${esc(till.user_id)} · its own counter is
							${esc(till.branch)}</small>
					</div>
					<div class="ta-actions">
						<label class="set-row tight"><input type="checkbox" class="ta-site"${
							till.same_site ? " checked" : ""}>
							<span>every till in its own shop</span></label>
						<button class="btn btn-sm btn-outline ta-save">Save</button>
					</div>
				</div>
				<div class="ta-picks">${branches
					.filter((b) => b.branch !== till.branch)
					.map((b) => `
						<label class="ta-pick${till.extra.includes(b.branch) ? " is-on" : ""}">
							<input type="checkbox" value="${esc(b.branch)}"${
								till.extra.includes(b.branch) ? " checked" : ""}>
							<span>${esc(b.branch)}</span>
							<em>${esc(b.branch_code || "")}</em></label>`).join("")}
				</div>
			</div>`).join("");

		$("till-access").querySelectorAll(".ta-save").forEach((button) => {
			button.addEventListener("click", () => saveAccess(button.closest(".ta-card")));
		});
		// The tick is the state; the card just shows it more loudly.
		$("till-access").querySelectorAll(".ta-pick input").forEach((box) => {
			box.addEventListener("change", () => {
				box.closest(".ta-pick").classList.toggle("is-on", box.checked);
			});
		});
	}

	async function saveAccess(row) {
		const picked = [...row.querySelectorAll(".ta-picks input:checked")]
			.map((box) => box.value);
		try {
			const out = await A3.call("a3_retail.api.settings.save_till_access", {
				employee: row.dataset.employee,
				branches: picked,
				same_site: row.querySelector(".ta-site").checked ? 1 : 0,
			});
			say(out.granted.length
				? `Can now work ${out.granted.length + 1} tills.`
				: "Back to its own till only.", "ok");
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
	}

	function start(options) {
		state.branch = options.branch;
		$("save-bill").addEventListener("click", saveBill);
		reportMyPrinters();
		$("save-branch").addEventListener("click", saveBranch);
		$("save-rules").addEventListener("click", saveRules);
		load();
		loadAdmin();
	}

	/** Tell the server what this till's helper can see.
	 *
	 *  This is the only place the answer exists — the owner's browser cannot
	 *  reach this machine's printers, and nor can the server. Opening
	 *  Settings on a till is therefore what puts its printer names in front
	 *  of whoever sets them up.
	 */
	async function reportMyPrinters() {
		try {
			const queues = await A3.agentPrinters();
			if (!queues || !queues.length) return;
			await A3.call("a3_retail.api.settings.seen_printers", {
				queues: queues.map((p) => p.queue),
				// The helper's own name for this computer, which is what the
				// printers are stamped with — not the browser's guess at an
				// operating system.
				till: (await A3.tillHost()) || "",
			});
		} catch (err) {
			/* no helper on this till, which is a normal state of affairs */
		}
	}

	window.SETTINGS = { start };
})();
