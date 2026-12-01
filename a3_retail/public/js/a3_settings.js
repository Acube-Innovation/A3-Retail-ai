// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
/**
 * Settings for one branch: how this till prints, and what goes on the bill.
 *
 * Printing asks two things and no more. Chrome started with --kiosk-printing
 * sends every job straight to the machine's default printer without asking,
 * so the app never needs that printer's name — only whether this till prints
 * silently at all, and what kind of thing its default printer is. From those
 * two, every screen knows which document can come out by itself here and
 * which still needs a dialogue.
 *
 * Both answers are kept on the machine, because both are facts about one
 * computer: how its Chrome was launched, and which printer Windows calls the
 * default. The server cannot know either, and a second place to record them
 * would only be a second place to get them wrong.
 */
(function () {
	const $ = (id) => document.getElementById(id);

	const state = { branch: "", bill: {}, kinds: ["Thermal", "Label", "A4"] };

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
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
		paintTill();
		paintBill();
	}

	function start(options) {
		state.branch = options.branch;
		$("save-bill").addEventListener("click", saveBill);
		load();
	}

	window.SETTINGS = { start };
})();
