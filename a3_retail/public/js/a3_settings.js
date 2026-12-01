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

	const state = { branch: "", bill: {}, kinds: ["Thermal", "Label", "A4"],
	                admin: null, access: null };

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
	}

	function paintNumbering() {
		$("numbering").innerHTML = `
			<table class="bill-table set-table">
				<thead><tr><th>Branch</th><th>Prefix</th><th>Next bill</th>
					<th>Move the counter to</th><th></th></tr></thead>
				<tbody>${state.admin.branches.map((row) => `
					<tr data-branch="${esc(row.branch)}">
						<td><b>${esc(row.branch)}</b><small>${esc(row.branch_code || "")}</small></td>
						<td><input class="num-prefix" maxlength="4" size="5"
						           value="${esc(row.invoice_prefix || "")}"
						           placeholder="—"></td>
						<td class="nowrap">${esc(row.next_number || "ERPNext default")}</td>
						<td><input class="num-counter" type="number" min="1"
						           placeholder="leave blank"></td>
						<td><button class="btn btn-sm btn-outline num-save">Save</button></td>
					</tr>`).join("")}</tbody>
			</table>
			<p class="panel-note">A counter only ever moves forward. Setting it back
				would hand the next bill a number another bill already carries.</p>`;

		$("numbering").querySelectorAll(".num-save").forEach((button) => {
			button.addEventListener("click", () => saveNumbering(button.closest("tr")));
		});
	}

	async function saveNumbering(row) {
		try {
			const out = await A3.call("a3_retail.api.settings.save_numbering", {
				branch: row.dataset.branch,
				prefix: row.querySelector(".num-prefix").value.trim(),
				counter: row.querySelector(".num-counter").value.trim() || null,
			});
			row.children[2].textContent = out.next_number;
			row.querySelector(".num-counter").value = "";
			say(`${row.dataset.branch} now bills as ${out.next_number}.`, "ok");
		} catch (err) {
			say(A3.plain ? A3.plain(err) : String(err && err.message || err), "warn");
		}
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
	function paintTillAccess() {
		const branches = state.access.branches || [];
		$("till-access").innerHTML = `
			<table class="bill-table set-table">
				<thead><tr><th>Login</th><th>Its own till</th>
					<th>Its own shop</th><th>And these</th><th></th></tr></thead>
				<tbody>${(state.access.tills || []).map((till) => `
					<tr data-employee="${esc(till.name)}">
						<td><b>${esc(till.employee_name)}</b><small>${esc(till.user_id)}</small></td>
						<td class="nowrap">${esc(till.branch)}</td>
						<td><label class="set-row tight"><input type="checkbox" class="ta-site"${
							till.same_site ? " checked" : ""}><span>all tills here</span></label></td>
						<td><select class="ta-extra" multiple size="3">${branches
							.filter((b) => b.branch !== till.branch)
							.map((b) => `<option value="${esc(b.branch)}"${
								till.extra.includes(b.branch) ? " selected" : ""}>${
								esc(b.branch)}</option>`).join("")}</select></td>
						<td><button class="btn btn-sm btn-outline ta-save">Save</button></td>
					</tr>`).join("")}</tbody>
			</table>`;

		$("till-access").querySelectorAll(".ta-save").forEach((button) => {
			button.addEventListener("click", () => saveAccess(button.closest("tr")));
		});
	}

	async function saveAccess(row) {
		const picked = [...row.querySelector(".ta-extra").selectedOptions].map((o) => o.value);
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
		$("save-branch").addEventListener("click", saveBranch);
		$("save-rules").addEventListener("click", saveRules);
		load();
		loadAdmin();
	}

	window.SETTINGS = { start };
})();
