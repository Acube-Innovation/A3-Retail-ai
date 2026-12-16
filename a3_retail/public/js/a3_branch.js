// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
/**
 * A3 Retail — Branch App client.
 *
 * These pages are standalone: no ERPNext desk bundle, no jQuery, no frappe
 * global. Everything the app needs from the server goes through one helper that
 * calls a whitelisted method and carries the CSRF token Frappe expects once a
 * session exists.
 */

window.A3 = (function () {
	function csrfToken() {
		const tag = document.querySelector('meta[name="csrf-token"]');
		return tag ? tag.getAttribute("content") : "";
	}

	async function call(method, args) {
		const response = await fetch("/api/method/" + method, {
			method: "POST",
			headers: {
				"Content-Type": "application/json",
				Accept: "application/json",
				"X-Frappe-CSRF-Token": csrfToken(),
			},
			body: JSON.stringify(args || {}),
		});

		let payload = {};
		try {
			payload = await response.json();
		} catch (error) {
			payload = {};
		}

		if (!response.ok) {
			// Frappe puts the readable reason in _server_messages or exception.
			const error = new Error(firstMessage(payload) || plain(response.statusText));
			error.title = payloadTitle(payload);
			throw error;
		}
		return payload.message;
	}

	/**
	 * The reason, in words somebody behind a counter can act on.
	 *
	 * Frappe answers with HTML in `_server_messages`, and when nothing threw a
	 * message of its own it answers with the exception's class name — "
	 * ValidationError" on a screen tells a counter nothing at all, so the bare
	 * class names are translated here instead of being shown raw.
	 */
	function firstMessage(payload) {
		const messages = blamed(payload);
		if (messages.length) return messages.map((row) => plain(row.message)).join(" ");
		return plain(payload.exception || payload.exc_type || payload.message || "");
	}

	function payloadTitle(payload) {
		const messages = blamed(payload);
		const title = messages.length ? plain(messages[0].title || "") : "";
		return title && title !== "Message" && title !== "Error" ? title : "";
	}

	/**
	 * The message that actually stopped the work.
	 *
	 * ERPNext narrates as it posts — which expense head it chose, that it
	 * noticed a credit note, what to untick if you wanted something else — and
	 * every one of those arrives in the same `_server_messages` list as the one
	 * sentence that matters. Joined together they filled a dialog with four
	 * paragraphs of someone else's internal reasoning, with the real reason
	 * buried at the end. Frappe stamps `raise_exception` on the one it threw,
	 * so that is the one shown; the rest are commentary on work that did not
	 * happen. Only if nothing is stamped does the whole list stand in.
	 */
	function blamed(payload) {
		const messages = serverMessages(payload);
		const thrown = messages.filter((row) => row.raise_exception);
		return thrown.length ? thrown : messages;
	}

	function serverMessages(payload) {
		try {
			return JSON.parse(payload._server_messages || "[]")
				.map((row) => (typeof row === "string" ? JSON.parse(row) : row))
				.filter((row) => row && row.message);
		} catch (error) {
			return [];
		}
	}

	// What Frappe's own exception classes mean to the person at the counter.
	const PLAIN = {
		ValidationError: "Something on this entry is not right — check the highlighted field "
			+ "and try again.",
		MandatoryError: "Something the system needs is still empty.",
		LinkValidationError: "One of the things picked here no longer exists.",
		PermissionError: "You are not allowed to do that. Ask a manager.",
		DoesNotExistError: "That record is not there any more.",
		DuplicateEntryError: "There is already one of these.",
		TimestampMismatchError: "Somebody else changed this while it was open here. "
			+ "Reload the page and try again.",
		CSRFTokenError: "This page has been open too long. Reload it and try again.",
		SessionExpired: "The session has expired. Sign in again.",
	};

	/** HTML out, entities decoded, bare exception names turned into sentences. */
	function plain(text) {
		let value = String(text == null ? "" : text);
		value = value.replace(/<br\s*\/?>/gi, " ").replace(/<\/(p|div|li)>/gi, " ");
		const node = document.createElement("div");
		node.innerHTML = value;
		value = (node.textContent || "").replace(/\s+/g, " ").trim();

		// "frappe.exceptions.ValidationError" and friends, with nothing to say.
		const bare = value.split(".").pop();
		if (PLAIN[bare]) return PLAIN[bare];
		for (const name of Object.keys(PLAIN)) {
			if (value === name || value === "frappe.exceptions." + name) return PLAIN[name];
		}
		return value;
	}

	async function login(usr, pwd) {
		const response = await fetch("/api/method/login", {
			method: "POST",
			headers: { "Content-Type": "application/x-www-form-urlencoded" },
			body: new URLSearchParams({ usr, pwd }),
		});
		const payload = await response.json().catch(() => ({}));

		// Frappe answers "Logged In" for desk users and "No App" for website
		// users — both mean the session is open.
		const ok = payload.message === "Logged In" || payload.message === "No App";
		if (!response.ok || !ok) throw new Error("wrong-credentials");
		return payload;
	}

	async function logout() {
		await fetch("/api/method/logout", { method: "POST" });
		window.location.href = "/retail";
	}

	function money(value) {
		return new Intl.NumberFormat("en-IN", {
			style: "currency", currency: "INR", maximumFractionDigits: 0,
		}).format(value || 0);
	}

	function shortTime(value) {
		if (!value) return "";
		const date = new Date(value.replace(" ", "T"));
		if (Number.isNaN(date.getTime())) return String(value).slice(0, 16);
		return date.toLocaleString("en-IN", {
			day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
		});
	}

	/** An alert every page raises the same way: loud, readable, and gone by itself. */
	function toast(text, kind, title) {
		const box = document.createElement("div");
		box.className = "toast" + (kind ? " " + kind : "");
		box.setAttribute("role", kind === "error" ? "alert" : "status");
		if (title) {
			const head = document.createElement("b");
			head.textContent = title;
			box.appendChild(head);
		}
		const body = document.createElement("span");
		body.textContent = plain(text);
		box.appendChild(body);
		document.body.appendChild(box);
		setTimeout(() => box.remove(), kind === "error" ? 6000 : 3600);
		return box;
	}

	/**
	 * Branch picker.
	 *
	 * Shop-floor staff work at one counter and see no picker at all. Head-office
	 * roles are branch-agnostic, so for them the topbar branch name becomes a
	 * selector. Injected here rather than into each of the ten page templates,
	 * which all render the same `.topbar-branch` block.
	 */
	async function mountBranchPicker() {
		const host = document.querySelector(".topbar-branch");
		if (!host || host.querySelector(".branch-picker")) return;

		let ctx;
		try {
			ctx = await call("a3_retail.api.staff.session_context");
		} catch (error) {
			return; // the page already renders a branch name; leave it alone
		}
		if (!ctx || !ctx.can_switch_branch || !Array.isArray(ctx.branches)) return;

		const heading = host.querySelector("h1");
		const select = document.createElement("select");
		select.className = "branch-picker";
		select.setAttribute("aria-label", "Switch branch");
		ctx.branches.forEach(function (name) {
			const option = document.createElement("option");
			option.value = name;
			option.textContent = name;
			if (name === ctx.branch) option.selected = true;
			select.appendChild(option);
		});

		select.addEventListener("change", async function () {
			const target = select.value;
			select.disabled = true;
			try {
				await call("a3_retail.api.staff.switch_branch", { branch: target });
				window.location.reload();
			} catch (error) {
				select.disabled = false;
				select.value = ctx.branch;
				toast(error.message || "Could not switch branch", "error", error.title);
			}
		});

		// Never take the heading out. Four screens write their own title into
		// it once their data arrives — the booking, the invoice, the parts list
		// and the reports — and replacing it left them setting textContent on
		// nothing, so for anybody who can see two branches those pages died with
		// "Cannot set properties of null". The branch chip inside the heading is
		// what the picker is really replacing; where there is no chip it simply
		// sits alongside.
		const chip = heading && heading.querySelector(".chip");
		if (chip) {
			chip.replaceWith(select);
		} else if (heading) {
			// On the dashboard the heading *is* the branch name, so putting the
			// picker beside it printed the same words twice —
			// "PhoneXpert Accessories UK  PhoneXpert Accessories UK" — which
			// reads as a stuttering label rather than a control. The counter
			// then reaches for "Switch user", which signs them out, and
			// reports that switching counters logs them out.
			//
			// The heading is emptied rather than removed: four screens write
			// their own title into it once their data arrives, and taking it
			// away left them setting textContent on nothing.
			if ((heading.textContent || "").trim() === String(ctx.branch || "").trim()) {
				heading.textContent = "";
			}
			heading.insertAdjacentElement("afterend", select);
		} else {
			host.prepend(select);
		}
	}

	/**
	 * Phone navigation.
	 *
	 * The sidebar is twelve destinations in a column — right on a desk, wrong in
	 * a hand. On a phone the four most-used become a fixed bottom bar, thumb
	 * height, and everything else lives behind More. Built from the sidebar that
	 * is already on the page, so no template has to know about it.
	 */
	const PRIMARY = ["/retail/dashboard", "/retail/sales", "/retail/bills", "/retail/stock"];

	function mountMobileNav() {
		if (document.querySelector(".tabbar")) return;
		const side = document.querySelector(".side .side-nav");
		if (!side) return;

		const links = [...side.querySelectorAll("a")];
		if (!links.length) return;

		const bar = document.createElement("nav");
		bar.className = "tabbar";
		bar.setAttribute("aria-label", "Main");

		const pick = (href) => links.find((a) => (a.getAttribute("href") || "") === href);
		const chosen = PRIMARY.map(pick).filter(Boolean);
		// Fall back to the first four if this build renames its routes.
		const tabs = chosen.length ? chosen : links.slice(0, 4);

		tabs.forEach((link) => {
			const a = document.createElement("a");
			a.href = link.getAttribute("href");
			a.innerHTML = link.innerHTML;
			if (link.classList.contains("is-active")) a.classList.add("is-active");
			bar.appendChild(a);
		});

		const more = document.createElement("button");
		more.type = "button";
		more.className = "tabbar-more";
		more.setAttribute("aria-expanded", "false");
		more.innerHTML =
			'<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor"'
			+ ' stroke-width="2" stroke-linecap="round"><circle cx="5" cy="12" r="1"/>'
			+ '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></svg><span>More</span>';
		bar.appendChild(more);

		const sheet = document.createElement("div");
		sheet.className = "navsheet";
		sheet.hidden = true;
		const card = document.createElement("div");
		card.className = "navsheet-card";
		card.innerHTML = '<div class="navsheet-grip"></div>';
		// Clone the sidebar's own blocks, wrappers and all. Copying the links
		// alone would drop the `.side-nav` container the sheet is styled through.
		const aside = side.closest(".side") || side.parentElement;
		[...aside.children].forEach((node) => card.appendChild(node.cloneNode(true)));
		sheet.appendChild(card);

		const close = () => {
			sheet.hidden = true;
			more.setAttribute("aria-expanded", "false");
			document.body.classList.remove("navsheet-open");
		};
		more.addEventListener("click", () => {
			const open = sheet.hidden;
			sheet.hidden = !open;
			more.setAttribute("aria-expanded", String(open));
			document.body.classList.toggle("navsheet-open", open);
		});
		sheet.addEventListener("click", (event) => { if (event.target === sheet) close(); });
		document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });

		document.body.append(bar, sheet);
		document.body.classList.add("has-tabbar");
	}

	/**
	 * Hand the counter over to the next person without closing the browser.
	 *
	 * Mounted here rather than written into each page's header: the topbar is
	 * copied into twenty templates, and a button that has to be added to all
	 * twenty is a button that ends up on nineteen.
	 *
	 * It signs the current person out rather than keeping two sessions open.
	 * Every bill, every job card and every stock movement is stamped with who
	 * did it, so a till left signed in as the morning shift is how the evening
	 * shift's work ends up under somebody else's name.
	 */
	function mountSwitchUser() {
		const host = document.querySelector(".topbar-right");
		if (!host || host.querySelector(".switch-user")) return;

		const out = host.querySelector('a[href="/retail/logout"]');
		const button = document.createElement("a");
		button.className = "btn btn-quiet switch-user";
		// `to=`, and a same-site path: `logout.py` refuses anything else rather
		// than hand the session to another host.
		button.href = "/retail/logout?to=/retail/login";
		button.textContent = "Switch user";
		button.title = "Sign out and hand the counter to someone else";
		host.insertBefore(button, out || null);
	}

	/* --------------------------------------------------- tables on a phone
	 * Every listing in the app is a table, and a table of eight columns is
	 * unreadable at 390px — the last columns simply run off the side. On a
	 * phone the stylesheet turns each row into a card of "label: value"
	 * lines, the way the shop's old app showed them, and the label it prints
	 * is this: the column heading, copied onto each cell as `data-label`.
	 *
	 * Copied here, once, rather than written into the twelve scripts that
	 * build these tables — they all use the house `.bill-table`, and a
	 * heading typed twice is a heading that will disagree with itself. Rows
	 * arrive long after load (every list is fetched), so new ones are picked
	 * up by watching the page rather than by each caller remembering to ask.
	 */
	function labelTableCells(root) {
		const scope = root && root.querySelectorAll ? root : document;
		scope.querySelectorAll("table.bill-table").forEach((table) => {
			const heads = [...table.querySelectorAll("thead th")]
				.map((th) => (th.textContent || "").trim());
			if (!heads.length) return;
			table.querySelectorAll("tbody tr").forEach((row) => {
				[...row.children].forEach((cell, index) => {
					// A cell spanning the table is an empty state or a total,
					// and belongs to no one column.
					if (cell.hasAttribute("data-label") || cell.colSpan > 1) return;
					if (heads[index]) cell.setAttribute("data-label", heads[index]);
				});
				markCardCorner(row);
			});
		});
	}

	/* The two things a phone card shows on the right: what it comes to, and
	 * where it stands. Picked off the row rather than listed per screen —
	 * the money column by its heading, the status by the pill that is already
	 * in it. A listing with neither is left as plain labelled lines. */
	// What the row comes to, in the words the screens already use for it. The
	// bill's own total first: a counter reading a list wants the figure on the
	// paper. Only a listing with no total at all is shown what is left owed.
	const TOTAL_HEAD = /^(grand total|total|total amount|net total|net|amount|value|bill amount)$/;
	const OWED_HEAD = /^(balance|owed|outstanding|due|to collect|to pay)$/;

	function markCardCorner(row) {
		const pill = row.querySelector("td > .pill");
		if (pill) pill.parentElement.classList.add("c-status");
		let total = null;
		let owed = null;
		[...row.children].forEach((cell) => {
			const head = (cell.getAttribute("data-label") || "").trim().toLowerCase();
			if (!total && TOTAL_HEAD.test(head)) total = cell;
			if (!owed && OWED_HEAD.test(head)) owed = cell;
		});
		if (total || owed) (total || owed).classList.add("c-amount");
	}

	function watchTables() {
		labelTableCells(document);
		let queued = false;
		new MutationObserver(() => {
			if (queued) return;
			queued = true;
			// One pass after the burst of rows, not one per row.
			requestAnimationFrame(() => { queued = false; labelTableCells(document); });
		}).observe(document.body, { childList: true, subtree: true });
	}

	document.addEventListener("DOMContentLoaded", () => {
		mountBranchPicker();
		mountSwitchUser();
		mountMobileNav();
		watchForDates();
		watchNumbers();
		mountNavShortcuts();
		watchTables();
	});

	/* --------------------------------------------------------- nav shortcuts
	 * The sidebar marks a screen with `data-shortcut="F2"`, and this makes that
	 * true. Reading the keys off the markup rather than listing them here means
	 * the badge the counter reads and the key that fires can never drift apart
	 * — there is only one place either is written.
	 *
	 * One key and no modifier, like the F5 and F6 the counter already uses. A
	 * function key carries no character, so it is safe to fire while somebody
	 * is typing — which is the point, since that is when you want to leave.
	 */
	function mountNavShortcuts() {
		const links = [...document.querySelectorAll(".side-nav a[data-shortcut]")];
		if (!links.length) return;

		const wanted = new Map();
		links.forEach((link) => {
			const key = (link.dataset.shortcut || "").trim().toLowerCase();
			if (key) wanted.set(key, link.getAttribute("href"));
		});

		document.addEventListener("keydown", (event) => {
			if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
			const href = wanted.get((event.key || "").toLowerCase());
			if (!href) return;
			event.preventDefault();
			window.location = href;
		});
	}

	/* ------------------------------------------------------------------ dates
	 * A calendar the counter can drive with a thumb.
	 *
	 * The browser's own date box makes you walk a month at a time, which is a
	 * long walk when a bill is dated last April. This is the calendar the shop
	 * already knows from its old software: the month and the year step on their
	 * own, nothing is committed until OK, and Cancel leaves the date alone.
	 *
	 * The real <input type="date"> stays in the form holding an ISO value, so
	 * everything that reads `.value` keeps working; it is just not what the
	 * counter touches any more.
	 */
	const MONTHS = ["January", "February", "March", "April", "May", "June",
		"July", "August", "September", "October", "November", "December"];
	const DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];

	const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1)
		.padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
	const parseIso = (v) => {
		const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(v || ""));
		return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
	};
	const pretty = (d) => d
		? `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)} ${d.getFullYear()}`
		: "";

	function datePicker(input) {
		if (!input) return;
		// Mounted already *and* its face still on the page. Screens redraw their
		// own markup all day; when a redraw takes the face with it the hidden
		// input would be left with nothing to click, so it is mounted again.
		const face = input.nextElementSibling;
		if (input.dataset.a3dp && face && face.classList.contains("dp-face")) return;
		input.dataset.a3dp = "1";
		input.hidden = true;

		const button = document.createElement("button");
		button.type = "button";
		button.className = "dp-face";
		input.parentNode.insertBefore(button, input.nextSibling);

		const show = () => {
			const d = parseIso(input.value);
			// A filter box is narrow and means "any date" when it is empty, which
			// is both shorter and truer than telling it to choose one.
			button.textContent = d ? pretty(d) : (input.dataset.empty || "Choose a date");
			button.classList.toggle("is-empty", !d);
		};
		show();

		// The bounds are read when the calendar opens, not when it is mounted:
		// a screen often fills in the date and its limits after the box is on
		// the page — the payment dialog sets both as it opens — and bounds read
		// once at mount would be the ones that were not there yet.
		button.addEventListener("click", () => open(
			input, button,
			input.max ? parseIso(input.max) : null,
			input.min ? parseIso(input.min) : null,
			show));
		// Something else set the date — keep the face honest.
		input.addEventListener("change", show);
		// A value written straight into .value fires nothing, so the face is
		// refreshed on the way in as well.
		show();
	}

	/** The other half of a Date from / Date to pair, named on the inputs with
	 *  `data-range-to` and `data-range-from`. Null for a date that stands alone. */
	function rangeOf(input) {
		const other = (id) => (id ? document.getElementById(id) : null);
		if (other(input.dataset.rangeTo)) return { from: input, to: other(input.dataset.rangeTo) };
		if (other(input.dataset.rangeFrom)) return { from: other(input.dataset.rangeFrom), to: input };
		return null;
	}

	/** The spans a report is usually asked for, as [label, from, to]. Weeks run
	 *  Sunday to Saturday, the way the calendar above them is laid out. */
	function presets() {
		const now = new Date();
		const y = now.getFullYear(), m = now.getMonth(), d = now.getDate();
		const sunday = d - now.getDay();
		// Quarters and the fiscal year run April to March, as the books do.
		const quarter = Math.floor(m / 3) * 3;
		const fiscal = m >= 3 ? y : y - 1;
		// The same spans, in the same order, as the date box in myBillBook —
		// the shop has asked for its figures by these names for years.
		return [
			["Today", new Date(y, m, d), new Date(y, m, d)],
			["Yesterday", new Date(y, m, d - 1), new Date(y, m, d - 1)],
			["This Week", new Date(y, m, sunday), new Date(y, m, sunday + 6)],
			["Last Week", new Date(y, m, sunday - 7), new Date(y, m, sunday - 1)],
			["Last 7 Days", new Date(y, m, d - 6), new Date(y, m, d)],
			["This Month", new Date(y, m, 1), new Date(y, m + 1, 0)],
			["Previous Month", new Date(y, m - 1, 1), new Date(y, m, 0)],
			["Last 30 Days", new Date(y, m, d - 29), new Date(y, m, d)],
			["This Quarter", new Date(y, quarter, 1), new Date(y, quarter + 3, 0)],
			["Previous Quarter", new Date(y, quarter - 3, 1), new Date(y, quarter, 0)],
			["Current Fiscal Year", new Date(fiscal, 3, 1), new Date(fiscal + 1, 2, 31)],
			["Previous Fiscal Year", new Date(fiscal - 1, 3, 1), new Date(fiscal, 2, 31)],
			["Last 365 Days", new Date(y, m, d - 364), new Date(y, m, d)],
		];
	}

	function open(input, face, limit, floor, show) {
		const chosen = parseIso(input.value) || new Date();
		let year = chosen.getFullYear();
		let month = chosen.getMonth();
		let picked = parseIso(input.value) || new Date();
		// Either half of a range offers whole spans, which fill both dates at once.
		// A box that cannot look ahead (max is today) gets "This Month" up to
		// today, not a date it would refuse.
		const range = rangeOf(input);
		const within = (d, node) => {
			const value = iso(d);
			if (node.max && value > node.max) return node.max;
			if (node.min && value < node.min) return node.min;
			return value;
		};
		const spans = range ? presets().map(([label, from, to]) =>
			[label, within(from, range.from), within(to, range.to)]) : [];

		const wrap = document.createElement("div");
		wrap.className = "dp-backdrop";
		wrap.innerHTML = `<div class="dp-card" role="dialog" aria-label="Pick a date">
			<div class="dp-title"></div>
			<div class="dp-steppers">
				<div class="dp-step"><button type="button" data-m="-1">&lsaquo;</button>
					<span class="dp-month"></span>
					<button type="button" data-m="1">&rsaquo;</button></div>
				<div class="dp-step"><button type="button" data-y="-1">&lsaquo;</button>
					<span class="dp-year"></span>
					<button type="button" data-y="1">&rsaquo;</button></div>
			</div>
			<div class="dp-grid dp-names">${DAYS.map((d) =>
				`<span class="dp-name">${d}</span>`).join("")}</div>
			<div class="dp-grid dp-days"></div>
			${spans.length ? `<div class="dp-presets">${spans.map(([label, from, to], i) =>
				`<button type="button" class="dp-preset${from === range.from.value
					&& to === range.to.value ? " is-on" : ""}" data-span="${i}">${label}</button>`)
				.join("")}</div>` : ""}
			<div class="dp-actions">
				<button type="button" class="dp-flat" data-cancel>CANCEL</button>
				<button type="button" class="dp-flat dp-ok" data-ok>OK</button>
			</div>
		</div>`;
		document.body.appendChild(wrap);

		const q = (sel) => wrap.querySelector(sel);
		const close = () => wrap.remove();

		function paint() {
			q(".dp-title").textContent = pretty(picked);
			q(".dp-month").textContent = MONTHS[month];
			q(".dp-year").textContent = year;

			const first = new Date(year, month, 1);
			const start = first.getDay();
			const cells = [];
			// A month reads as a block of weeks, so the days either side of it
			// are shown greyed rather than left as holes.
			for (let i = 0; i < 42; i++) {
				const d = new Date(year, month, 1 - start + i);
				const out = d.getMonth() !== month;
				const beyond = (limit && d > limit) || (floor && d < floor);
				const on = picked && iso(d) === iso(picked);
				cells.push(`<button type="button" class="dp-day${out ? " is-out" : ""}${
					on ? " is-on" : ""}" data-iso="${iso(d)}"${
					beyond ? " disabled" : ""}>${d.getDate()}</button>`);
			}
			q(".dp-days").innerHTML = cells.join("");
		}
		paint();

		wrap.addEventListener("click", (event) => {
			const step = event.target.closest("[data-m], [data-y]");
			if (step) {
				if (step.dataset.m) {
					month += Number(step.dataset.m);
					if (month < 0) { month = 11; year -= 1; }
					if (month > 11) { month = 0; year += 1; }
				} else {
					year += Number(step.dataset.y);
				}
				return paint();
			}
			const day = event.target.closest(".dp-day");
			if (day && !day.disabled) {
				picked = parseIso(day.dataset.iso);
				month = picked.getMonth();
				year = picked.getFullYear();
				return paint();
			}
			const span = event.target.closest("[data-span]");
			if (span) {
				const [, from, to] = spans[Number(span.dataset.span)];
				range.from.value = from;
				range.to.value = to;
				// Both set before either is announced, so a screen that reads the
				// pair on each change never reloads with half a range.
				[range.from, range.to].forEach((node) =>
					node.dispatchEvent(new Event("change", { bubbles: true })));
				return close();
			}
			if (event.target.closest("[data-ok]")) {
				input.value = iso(picked);
				input.dispatchEvent(new Event("change", { bubbles: true }));
				show();
				return close();
			}
			// Cancel, and the backdrop itself, leave the date as it was.
			if (event.target.closest("[data-cancel]") || event.target === wrap) close();
		});
		document.addEventListener("keydown", function esc(event) {
			if (event.key !== "Escape") return;
			document.removeEventListener("keydown", esc);
			close();
		});
	}

	/** Every date box on the page gets the calendar, not the browser's own.
	 *
	 * Screens build their rows and dialogs as they go, so this runs again
	 * whenever the page grows. Cheap: the work is one attribute check per box.
	 */
	function mountDates(root) {
		(root || document).querySelectorAll('input[type="date"]').forEach(datePicker);
	}

	function watchForDates() {
		mountDates();
		if (typeof MutationObserver !== "function") return;
		let queued = false;
		new MutationObserver(() => {
			if (queued) return;
			queued = true;
			// One pass after the screen has finished redrawing, rather than one
			// per node it happens to add.
			requestAnimationFrame(() => { queued = false; mountDates(); });
		}).observe(document.body, { childList: true, subtree: true });
	}

	// ------------------------------------------------------------- photos
	/**
	 * Ask for pictures, from the camera or from the machine.
	 *
	 * Built after Frappe's own upload window — drop area, and a tile per place
	 * a file can come from — because that is the dialog anyone who has seen the
	 * desk already knows. Resolves to an array of File; an empty one means the
	 * counter changed their mind.
	 *
	 * The camera tile only appears where the browser will actually hand one
	 * over: `getUserMedia` exists and the page is a secure context. Over plain
	 * http on a LAN address it is neither, and a tile that opens nothing is
	 * worse than no tile.
	 */
	function photoPicker(options) {
		const settings = Object.assign({
			title: "Add photo", note: "", accept: "image/*",
			multiple: true, max: 0,
		}, options || {});

		return new Promise((resolve) => {
			const picked = [];
			let stream = null;

			const modal = document.createElement("div");
			modal.className = "modal";
			modal.innerHTML = `
				<div class="modal-card fup">
					<h3>${escapeHtml(settings.title)}</h3>
					<p class="modal-note">${escapeHtml(settings.note
						|| "Drag a picture here, or add one from")}</p>
					<div class="fup-sources">
						<button type="button" class="fup-source" data-src="camera" hidden>
							<span class="fup-ico">${CAMERA_GLYPH}</span>Camera</button>
						<button type="button" class="fup-source" data-src="device">
							<span class="fup-ico">${DEVICE_GLYPH}</span>My Device</button>
					</div>
					<div class="fup-stage" data-drop>
						<p class="fup-hint">Drop a picture here</p>
					</div>
					<div class="fup-strip"></div>
					<div class="msg" data-msg></div>
					<div class="modal-actions">
						<button type="button" class="btn btn-quiet" data-cancel>Cancel</button>
						<button type="button" class="btn btn-primary" data-done disabled>Add</button>
					</div>
				</div>`;
			document.body.appendChild(modal);

			const q = (sel) => modal.querySelector(sel);
			const stage = q("[data-drop]");
			const strip = q(".fup-strip");
			const done = q("[data-done]");
			const msg = q("[data-msg]");

			function say(text, kind) {
				msg.textContent = text || "";
				msg.className = "msg" + (kind ? " " + kind : "");
			}

			function room() {
				return settings.max ? settings.max - picked.length : Infinity;
			}

			function paint() {
				strip.innerHTML = picked.map((file, index) =>
					`<span class="fup-thumb"><img src="${URL.createObjectURL(file)}" alt="">
						<button type="button" data-drop-i="${index}" aria-label="Remove">×</button>
					</span>`).join("");
				strip.querySelectorAll("[data-drop-i]").forEach((node) => {
					node.addEventListener("click", () => {
						picked.splice(Number(node.dataset.dropI), 1);
						paint();
					});
				});
				done.disabled = !picked.length;
				done.textContent = picked.length > 1
					? `Add ${picked.length} photos` : "Add";
			}

			function take(files) {
				const images = [...files].filter((f) => f.type.startsWith("image/")
					|| settings.accept !== "image/*");
				if (!images.length) return say("That is not a picture.", "error");
				const space = room();
				if (space <= 0) return say(`That is already ${settings.max}.`, "error");
				picked.push(...images.slice(0, settings.multiple ? space : 1));
				if (images.length > space) say(`Only ${settings.max} fit — the rest were left.`);
				else say("");
				paint();
			}

			// ---- from the machine
			function fromDevice() {
				const input = document.createElement("input");
				input.type = "file";
				input.accept = settings.accept;
				input.multiple = Boolean(settings.multiple);
				input.addEventListener("change", () => take(input.files));
				input.click();
			}

			// ---- from the camera
			async function fromCamera() {
				say("");
				stage.innerHTML = `<video autoplay playsinline muted></video>
					<div class="fup-shoot">
						<button type="button" class="btn btn-primary" data-snap>Take photo</button>
						<button type="button" class="btn btn-quiet" data-stop>Stop camera</button>
					</div>`;
				try {
					stream = await navigator.mediaDevices.getUserMedia({
						video: { facingMode: { ideal: "environment" } }, audio: false });
				} catch (error) {
					stopCamera();
					// A shop tablet refuses for one of two reasons and the fix
					// differs, so the browser's own words are more use than ours.
					say(error && error.name === "NotAllowedError"
						? "The browser blocked the camera. Allow it for this site, then try again."
						: "No camera the browser will open: " + (error.message || error.name),
						"error");
					return;
				}
				const video = stage.querySelector("video");
				video.srcObject = stream;
				stage.querySelector("[data-snap]").addEventListener("click", () => snap(video));
				stage.querySelector("[data-stop]").addEventListener("click", stopCamera);
			}

			function snap(video) {
				const canvas = document.createElement("canvas");
				canvas.width = video.videoWidth;
				canvas.height = video.videoHeight;
				canvas.getContext("2d").drawImage(video, 0, 0);
				canvas.toBlob((blob) => {
					if (!blob) return say("The camera gave nothing back.", "error");
					const stamp = new Date().toISOString().replace(/[:.]/g, "-");
					take([new File([blob], `photo-${stamp}.jpg`, { type: "image/jpeg" })]);
					if (room() <= 0) stopCamera();
				}, "image/jpeg", 0.9);
			}

			function stopCamera() {
				if (stream) {
					stream.getTracks().forEach((track) => track.stop());
					stream = null;
				}
				stage.innerHTML = '<p class="fup-hint">Drop a picture here</p>';
			}

			// ---- wiring
			if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia
					&& window.isSecureContext) {
				q('[data-src="camera"]').hidden = false;
				q('[data-src="camera"]').addEventListener("click", fromCamera);
			}
			q('[data-src="device"]').addEventListener("click", fromDevice);

			["dragenter", "dragover"].forEach((name) =>
				stage.addEventListener(name, (event) => {
					event.preventDefault();
					stage.classList.add("is-over");
				}));
			["dragleave", "drop"].forEach((name) =>
				stage.addEventListener(name, () => stage.classList.remove("is-over")));
			stage.addEventListener("drop", (event) => {
				event.preventDefault();
				take(event.dataTransfer.files);
			});

			function close(result) {
				stopCamera();
				modal.remove();
				document.removeEventListener("keydown", onKey);
				resolve(result);
			}
			function onKey(event) {
				if (event.key === "Escape") close([]);
			}
			document.addEventListener("keydown", onKey);
			q("[data-cancel]").addEventListener("click", () => close([]));
			done.addEventListener("click", () => close(picked.slice()));
			modal.addEventListener("mousedown", (event) => {
				if (event.target === modal) close([]);
			});

			paint();
		});
	}

	function escapeHtml(value) {
		return String(value == null ? "" : value)
			.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
	}

	const CAMERA_GLYPH =
		'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
		+ '<path d="M3 8.5A1.5 1.5 0 0 1 4.5 7h2.2l1.1-2h8.4l1.1 2h2.2A1.5 1.5 0 0 1 21 8.5v9A1.5'
		+ ' 1.5 0 0 1 19.5 19h-15A1.5 1.5 0 0 1 3 17.5z"/><circle cx="12" cy="13" r="3.6"/></svg>';
	const DEVICE_GLYPH =
		'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">'
		+ '<path d="M12 16V4"/><path d="m7.5 8.5 4.5-4.5 4.5 4.5"/>'
		+ '<path d="M4 16v2.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V16"/></svg>';

	// ------------------------------------------------------------- filters
	/**
	 * A filter button for a list of transactions, and the sheet behind it.
	 *
	 * The long-standing lists — bills, bookings, EMI — carry a filter bar across
	 * the top because they are searched all day. The rest are read a screenful
	 * at a time and only occasionally narrowed, so they get an icon instead:
	 * the same filters, out of the way until they are wanted.
	 *
	 * `host` is the element the button is appended to, usually a `.panel-head`.
	 * `onApply` is handed `{query, from_date, to_date}`; blank strings mean the
	 * filter is not set, which is what every endpoint here treats as "all".
	 */
	function filterSheet(host, options) {
		const settings = Object.assign({ search: "", label: "Filter" }, options || {});
		const chosen = { query: "", from_date: "", to_date: "" };
		if (!host) return { get: () => ({}), clear() {} };

		const button = document.createElement("button");
		button.type = "button";
		button.className = "icon-btn plain filter-btn";
		button.title = settings.label;
		button.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor"'
			+ ' stroke-width="1.7"><path d="M3 5h18l-7 8v6l-4 2v-8z"/></svg>';
		host.appendChild(button);

		const isSet = () => Boolean(chosen.query || chosen.from_date || chosen.to_date);
		const paint = () => button.classList.toggle("is-on", isSet());

		function open() {
			const today = new Date().toLocaleDateString("en-CA");
			const modal = document.createElement("div");
			modal.className = "modal";
			modal.innerHTML = `
				<div class="modal-card">
					<h3>${escapeHtml(settings.label)}</h3>
					${settings.search ? `<label class="field"><span>Search</span>
						<input id="fs-q" placeholder="${escapeHtml(settings.search)}"
							value="${escapeHtml(chosen.query)}"></label>` : ""}
					<div class="field-grid">
						<label class="field"><span>From</span>
							<input id="fs-from" type="date" max="${today}" data-range-to="fs-to"
								value="${chosen.from_date}"></label>
						<label class="field"><span>To</span>
							<input id="fs-to" type="date" max="${today}" data-range-from="fs-from"
								value="${chosen.to_date}"></label>
					</div>
					<div class="modal-actions">
						<button type="button" class="btn btn-quiet" data-clear>Clear</button>
						<span class="fs-gap"></span>
						<button type="button" class="btn btn-quiet" data-cancel>Cancel</button>
						<button type="button" class="btn btn-primary" data-apply>Apply</button>
					</div>
				</div>`;
			document.body.appendChild(modal);
			// The shared picker claims any date box on the page, but only on the
			// next frame — these are wanted the moment the sheet is on screen.
			modal.querySelectorAll('input[type="date"]').forEach(datePicker);

			const close = () => {
				modal.remove();
				document.removeEventListener("keydown", onKey);
			};
			function onKey(event) {
				if (event.key === "Escape") close();
			}
			document.addEventListener("keydown", onKey);

			function apply(next) {
				Object.assign(chosen, next);
				paint();
				close();
				settings.onApply(Object.assign({}, chosen));
			}

			modal.querySelector("[data-apply]").addEventListener("click", () => {
				const from = modal.querySelector("#fs-from").value;
				const to = modal.querySelector("#fs-to").value;
				if (from && to && from > to) {
					// Said plainly rather than silently swapped: the counter meant
					// one of the two and only they know which.
					toast("The From date is after the To date.", "error");
					return;
				}
				apply({ from_date: from, to_date: to,
				        query: settings.search
					        ? modal.querySelector("#fs-q").value.trim() : "" });
			});
			modal.querySelector("[data-clear]").addEventListener("click", () =>
				apply({ query: "", from_date: "", to_date: "" }));
			modal.querySelector("[data-cancel]").addEventListener("click", close);
			modal.addEventListener("mousedown", (event) => {
				if (event.target === modal) close();
			});
		}

		button.addEventListener("click", open);
		return { get: () => Object.assign({}, chosen),
		         clear() { Object.assign(chosen, { query: "", from_date: "", to_date: "" }); paint(); } };
	}

	// ------------------------------------------------------- figures that fit
	/**
	 * Shrink a headline figure until it fits its tile.
	 *
	 * The tiles size their text off the viewport, which says nothing about how
	 * long the number in them is: a branch holding a crore of stock, in rupees
	 * and paise, needs half as much room again as the tile has. It ran off the
	 * edge rather than resizing. This measures the number that is actually
	 * there and steps the size down until it is inside.
	 */
	function fitNumbers(root) {
		(root || document).querySelectorAll(".tile .value, .ctile-value")
			.forEach((el) => {
				if (el.dataset.fitBase) el.style.fontSize = el.dataset.fitBase;
				else el.style.fontSize = "";
				// Hidden tiles measure zero, and shrinking to a floor on every
				// pass would leave them tiny when they are finally shown.
				if (!el.clientWidth) return;
				const base = parseFloat(getComputedStyle(el).fontSize);
				if (!el.dataset.fitBase) el.dataset.fitBase = base + "px";
				let size = base;
				while (el.scrollWidth > el.clientWidth + 1 && size > 12) {
					size -= 1;
					el.style.fontSize = size + "px";
				}
			});
	}

	/** Re-fit whenever tiles are repainted, which every filter change does. */
	function watchNumbers() {
		fitNumbers();
		if (typeof MutationObserver !== "function") return;
		let queued = false;
		// `childList` only: the pass sets `style`, and watching attributes too
		// would make it retrigger itself for ever.
		new MutationObserver(() => {
			if (queued) return;
			queued = true;
			requestAnimationFrame(() => { queued = false; fitNumbers(); });
		}).observe(document.body, { childList: true, subtree: true });
	}

	// ----------------------------------------------------------- printing
	/**
	 * Read a document out of whichever print link we were handed.
	 *
	 * The server hands back a `download_pdf` address in a dozen places. Both
	 * that and a `/printview` address carry the same four things in the query
	 * string, so one reader covers either and callers need not care which they
	 * were given.
	 */
	function printParts(url) {
		const query = String(url || "").split("?")[1] || "";
		const params = new URLSearchParams(query);
		return {
			doctype: params.get("doctype") || "",
			name: params.get("name") || "",
			format: params.get("format") || "",
			letterhead: params.get("no_letterhead") === "1" ? "1" : "0",
		};
	}

	/** The address of the printable page for a document. */
	function printUrl(options) {
		const parts = typeof options === "string" ? printParts(options) : (options || {});
		const query = new URLSearchParams({
			doctype: parts.doctype || "",
			name: parts.name || "",
			format: parts.format || "",
			no_letterhead: parts.letterhead || parts.no_letterhead || "0",
			_lang: "en",
		});
		if (!parts.format) query.delete("format");
		return "/printview?" + query.toString();
	}

	/**
	 * Send a document to the printer.
	 *
	 * The counter presses Print because a customer is standing there waiting
	 * for a piece of paper. Opening a PDF in a second tab puts two more steps
	 * in the way — find the tab, find its own print button — and leaves the tab
	 * behind afterwards. So the page is loaded into an iframe nobody sees and
	 * the printer dialog comes straight up over the till, which is what
	 * pressing Print is understood to mean everywhere else.
	 *
	 * `trigger_print` is Frappe's own flag: its print view calls `window.print()`
	 * once the format has rendered, so the dialog never opens on a half-drawn
	 * page. Printing from an iframe is same-origin, so no popup blocker is in
	 * play and nothing has to be allowed first.
	 */
	/**
	 * Send a document to a printer without asking, if this till can.
	 *
	 * Returns true only when the helper confirms it took the job. Every other
	 * answer — no helper, no printer of that kind, no permission, a refused
	 * job — returns false, and the caller opens the dialogue instead. A till
	 * that has not been set up must behave exactly as it did before.
	 */
	const PRINT_AGENT = "http://127.0.0.1:9101";
	let printersPromise = null;
	// Once the helper has failed to answer, stop asking for the rest of this
	// page's life. Without this, a till that has printers configured but no
	// helper installed would wait for a timeout before every single bill —
	// which is slower than the dialogue it was meant to replace.
	let agentDown = false;

	function myPrinters() {
		// Asked once per page: the answer changes when somebody edits
		// Settings, and they reload to see it anyway.
		if (!printersPromise) {
			printersPromise = call("a3_retail.api.settings.my_printers", {})
				.then((out) => (out && out.printers) || [])
				.catch(() => []);
		}
		return printersPromise;
	}

	function printerKind(parts) {
		if (parts.kind) return parts.kind;
		const format = String(parts.format || "");
		if (/thermal|receipt/i.test(format)) return "Thermal";
		if (/label|sticker|barcode/i.test(format)) return "Label";
		return "A4";
	}

	/** Which computer this browser is on, as the helper reports it. */
	let hostPromise = null;

	function thisTill() {
		if (!hostPromise) {
			const stop = new AbortController();
			setTimeout(() => stop.abort(), 2500);
			hostPromise = fetch(PRINT_AGENT + "/ping",
				{ mode: "cors", signal: stop.signal })
				.then((res) => (res.ok ? res.json() : null))
				.then((body) => (body && body.host) || "")
				.catch(() => { agentDown = true; return ""; });
		}
		return hostPromise;
	}

	/** What the helper on *this* machine says is plugged into it.
	 *
	 *  Only this browser can ask: the server cannot reach a till, and nor
	 *  can the owner's browser in another shop. So the Settings screen asks
	 *  here and reports the answer up, which is how a printer name gets in
	 *  front of whoever assigns the types.
	 */
	async function agentPrinters() {
		const stop = new AbortController();
		const timer = setTimeout(() => stop.abort(), 3000);
		try {
			const res = await fetch(PRINT_AGENT + "/printers",
				{ mode: "cors", signal: stop.signal });
			if (!res.ok) { agentDown = res.status === 403; return []; }
			const body = await res.json();
			return (body && body.printers) || [];
		} catch (err) {
			agentDown = true;
			return [];
		} finally {
			clearTimeout(timer);
		}
	}

	/**
	 * Print a document on this branch's printer of a given kind, silently.
	 *
	 * Says which kind rather than guessing, so one document can go to one
	 * printer and another to a second in the same breath — the repair bench
	 * wants the slip on the roll and the device tag on the sticker printer
	 * the moment a handset is booked in, and neither should wait for the
	 * other or for anybody to press anything.
	 *
	 * False whenever it could not be done silently. The caller decides what
	 * that means; this never opens a dialogue of its own.
	 */
	async function printSilently(parts, kind) {
		const printer = await printerFor(kind);
		if (printer) {
			const data = await documentBytes(parts);
			if (!data) return false;
			return toAgent(printer, printer.send_raw ? "raw" : "doc", data,
			               parts.name || "");
		}
		// No helper, but this till's default printer is of this very kind and
		// Chrome here prints without asking — so the ordinary path is silent.
		if (defaultKind() !== kind) return false;
		printViaDialog(parts);
		return true;
	}

	async function silentPrint(parts) {
		return printSilently(parts, printerKind(parts));
	}

	/** The document as the printer should receive it, base64'd. */
	async function documentBytes(parts) {
		const query = new URLSearchParams({
			doctype: parts.doctype || "", name: parts.name || "",
			format: parts.format || "", no_letterhead: parts.letterhead
				|| parts.no_letterhead || "0",
		});
		if (!parts.format) query.delete("format");

		let bytes;
		try {
			const res = await fetch(
				"/api/method/frappe.utils.print_format.download_pdf?" + query.toString(),
				{ credentials: "same-origin" });
			if (!res.ok) return "";
			bytes = await res.arrayBuffer();
		} catch (err) {
			return "";
		}
		if (!bytes || !bytes.byteLength) return "";

		let data = "";
		const view = new Uint8Array(bytes);
		for (let i = 0; i < view.length; i += 0x8000) {
			data += String.fromCharCode.apply(null, view.subarray(i, i + 0x8000));
		}
		return btoa(data);
	}

	/** Hand bytes to the till's helper. True only if it took them. */
	async function toAgent(printer, kind, data, title) {
		const stop = new AbortController();
		const timer = setTimeout(() => stop.abort(), 4000);
		try {
			const res = await fetch(PRINT_AGENT + "/print", {
				method: "POST", mode: "cors", signal: stop.signal,
				headers: { "Content-Type": "application/json" },
				body: JSON.stringify({
					queue: printer.queue, kind: kind, title: title || "",
					copies: printer.copies || 1, data: data,
				}),
			});
			if (!res.ok) agentDown = res.status === 403;
			return res.ok;
		} catch (err) {
			agentDown = true;
			return false;
		} finally {
			clearTimeout(timer);
		}
	}

	/** The printer of this kind this till should use, or nothing. */
	async function printerFor(kind) {
		if (agentDown) return null;
		const printers = await myPrinters();
		if (!printers.length) return null;
		const host = await thisTill();
		if (agentDown || !host) return null;
		const fit = printers.filter(
			(p) => p.printer_type === kind && (!p.till || p.till === host));
		return fit.find((p) => p.is_default) || fit[0] || null;
	}

	/**
	 * Everything this till prints by itself when a document is finished.
	 *
	 * A counter can mark more than one printer "print automatically", and
	 * they all go at once rather than one after another — the sticker, the
	 * slip and the bill are three different machines and there is no reason
	 * for the second to wait on the first.
	 *
	 * Silent or nothing. A dialogue that opened by itself after every sale
	 * would be worse than no automatic printing, so a printer that cannot
	 * be reached is skipped and the counter presses Print as before.
	 *
	 * Returns the printers that took a job, so the screen can say so.
	 */
	async function printAuto(parts) {
		if (agentDown) return [];
		const printers = await myPrinters();
		if (!printers.length) return [];
		const host = await thisTill();
		if (agentDown || !host) return [];

		const wanted = printers.filter(
			(p) => p.auto_print && (!p.till || p.till === host));
		if (!wanted.length) return [];

		const base = typeof parts === "string" ? printParts(parts) : (parts || {});
		const jobs = wanted.map(async (printer) => {
			// Each kind wants the document in its own shape, and getting this
			// wrong is not a formatting problem — a PDF sent raw to a thermal
			// printer comes out as pages of binary and empties the roll.
			const data = await bytesFor(printer, base);
			if (!data) return null;
			const took = await toAgent(printer, printer.send_raw ? "raw" : "doc",
			                           data, base.name || "");
			return took ? printer : null;
		});
		return (await Promise.all(jobs)).filter(Boolean);
	}

	/** The document as this particular printer needs it. */
	async function bytesFor(printer, base) {
		// A thermal slip is ESC/POS built by the server, not a rendered PDF.
		if (printer.printer_type === "Thermal" && printer.send_raw
		    && base.doctype === "Sales Invoice" && base.name) {
			try {
				const slip = await call("a3_retail.api.receipt.thermal_bytes",
				                        { invoice: base.name });
				return (slip && slip.data) || "";
			} catch (err) {
				return "";
			}
		}
		const want = Object.assign({}, base);
		if (printer.print_format) want.format = printer.print_format;
		return documentBytes(want);
	}

	/**
	 * Print a submitted bill's thermal slip, if this till can do it silently.
	 *
	 * Called the moment a sale is finished, so the paper is coming out of the
	 * printer while the counter is still saying the total. It never opens a
	 * dialogue: a dialogue that appeared by itself after every sale would be
	 * worse than no automatic printing at all, so when anything is missing —
	 * no helper, no thermal printer set to skip the dialogue — this quietly
	 * does nothing and the counter presses Print as before.
	 *
	 * The slip is the printer's own language rather than a PDF, which is why
	 * it needs no driver. See `a3_retail.api.receipt`.
	 */
	async function printReceipt(invoice) {
		if (!invoice) return false;
		const printer = await printerFor("Thermal");
		if (printer) {
			let slip;
			try {
				slip = await call("a3_retail.api.receipt.thermal_bytes", { invoice });
			} catch (err) {
				return false;
			}
			if (slip && slip.data) {
				return toAgent(printer, "raw", slip.data, invoice);
			}
			return false;
		}
		// No helper on this till. If Chrome here was started with
		// --kiosk-printing then the ordinary print path is already silent —
		// it goes straight to this machine's default printer — so the slip
		// can still come out by itself. Only somebody who set that flag can
		// say so, which is why it is a tick on this browser rather than a
		// guess: wrong, it would pop a dialogue after every sale.
		if (defaultKind() !== "Thermal") return false;
		printViaDialog({ doctype: "Sales Invoice", name: invoice,
		                 format: "Retail Receipt (Thermal)" });
		return true;
	}

	/**
	 * What this one till prints silently, and on what.
	 *
	 * Chrome started with --kiosk-printing sends every job to the machine's
	 * default printer without asking. So the app never needs that printer's
	 * name — only what kind of thing it is, which decides which document can
	 * be printed silently here and which still needs a dialogue.
	 *
	 * Both answers live on the machine. How Chrome was started and which
	 * printer Windows calls the default are facts about one computer, and the
	 * server cannot know either.
	 */
	const KIOSK_KEY = "a3.kioskPrinting";
	const KIND_KEY = "a3.defaultPrinterKind";

	function kioskPrinting() {
		return remembered(KIOSK_KEY) === "1";
	}

	function setKioskPrinting(on) {
		return remember(KIOSK_KEY, on ? "1" : "0");
	}

	/** The kind of printer this till's default is: Thermal, Label or A4. */
	function defaultKind() {
		return kioskPrinting() ? (remembered(KIND_KEY) || "") : "";
	}

	function setDefaultKind(kind) {
		return remember(KIND_KEY, kind || "");
	}

	function remembered(key) {
		try {
			return window.localStorage.getItem(key) || "";
		} catch (err) {
			return "";
		}
	}

	function remember(key, value) {
		try {
			window.localStorage.setItem(key, value);
			return true;
		} catch (err) {
			return false;
		}
	}

	/** Can this till print a thing of this kind without anybody pressing anything? */
	async function canPrintSilently(kind) {
		if (await printerFor(kind)) return true;
		return defaultKind() === kind;
	}

	/**
	 * Print a tiny page, to prove whether this till prints silently.
	 *
	 * The one thing nobody can check by looking at a screen is whether
	 * Chrome was started with the flag. So the till is asked to print
	 * something a few lines long: if paper appears with no dialogue the
	 * setup is done, and if a dialogue opens the flag is missing. It is
	 * built here rather than fetched so it costs the server nothing and
	 * works before any printer is configured.
	 */
	function printTestPage(where) {
		const when = new Date().toLocaleString();
		const html =
			"<!doctype html><meta charset='utf-8'><title>A3 Retail</title>"
			+ "<style>@page{margin:4mm}body{font:12px/1.45 -apple-system,"
			+ "'Segoe UI',Roboto,sans-serif;margin:0}h1{font-size:15px;"
			+ "margin:0 0 6px}p{margin:2px 0}hr{border:0;border-top:1px dashed"
			+ " #999;margin:6px 0}</style>"
			+ "<h1>A3 Retail — printer test</h1><hr>"
			+ "<p>" + (where || "") + "</p><p>" + when + "</p><hr>"
			+ "<p>If this came out on its own, this till prints silently and "
			+ "the setup is finished.</p>"
			+ "<p>If a print dialogue opened first, Chrome here was not started "
			+ "with --kiosk-printing.</p>";
		const frame = document.createElement("iframe");
		frame.setAttribute("aria-hidden", "true");
		frame.style.cssText =
			"position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
		frame.srcdoc = html;
		frame.addEventListener("load", function () {
			try {
				frame.contentWindow.focus();
				frame.contentWindow.print();
			} catch (err) {
				/* nothing to do: the dialogue is the browser's business */
			}
			setTimeout(function () {
				if (frame.parentNode) frame.parentNode.removeChild(frame);
			}, 60000);
		});
		document.body.appendChild(frame);
	}

	function printDoc(options) {
		const parts = typeof options === "string" ? printParts(options) : (options || {});
		silentPrint(parts).then(function (done) {
			if (done) return;
			const only = defaultKind();
			const wanted = printerKind(parts);
			if (only && wanted !== only) {
				// Kiosk printing has exactly one destination: whatever the
				// machine calls its default printer. Pressing Print on an A4
				// sheet at a till whose default is the sticker printer would
				// put the sheet on the sticker roll and empty it. So it is
				// opened instead, and the reason is said out loud.
				toast("This till prints everything on its " + only.toLowerCase()
					+ " printer, so the " + wanted + " copy has been opened "
					+ "rather than printed. Print it from a till that has "
					+ "an " + wanted + " printer, or set this one up with "
					+ "the print helper.", "warn", "One printer on this till");
				viewDoc(options);
				return;
			}
			printViaDialog(options);
		});
	}

	function printViaDialog(options) {
		const src = printUrl(options) + "&trigger_print=1";
		const frame = document.createElement("iframe");
		frame.setAttribute("aria-hidden", "true");
		frame.style.cssText =
			"position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
		// A printer dialog blocks this thread, so the tidy-up is hung off the
		// frame rather than a timer that would fire while the dialog is open.
		frame.addEventListener("load", function () {
			setTimeout(function () {
				if (frame.parentNode) frame.parentNode.removeChild(frame);
			}, 60000);
		});
		frame.src = src;
		document.body.appendChild(frame);
		return frame;
	}

	/** The same page, opened to look at rather than to print. */
	function viewDoc(options) {
		window.open(printUrl(options), "_blank");
	}

	// ------------------------------------------------------------ PIN codes
	/** India Post's reply, reduced to what a bill needs.
	 *
	 *  Mirrors `customer._parse_pincode` so both routes to the directory hand
	 *  the screen the same four fields. */
	function parsePincode(payload, code, fallback) {
		const block = Array.isArray(payload) ? (payload[0] || {}) : {};
		const offices = block.PostOffice || [];
		if (block.Status !== "Success" || !offices.length) {
			return fallback || { pincode: code, found: false, offices: [],
				note: "No post office is listed under " + code + "." };
		}
		const names = [];
		offices.forEach((office) => {
			const name = (office.Name || "").trim();
			if (name && names.indexOf(name) < 0) names.push(name);
		});
		const first = offices[0];
		return {
			pincode: code, found: true,
			state: (first.State || "").trim() || null,
			// India Post calls it District; on a bill it is the city line.
			city: (first.District || "").trim() || null,
			offices: names,
			office: names[0] || null,
		};
	}

	/** State, district and post offices for a PIN code.
	 *
	 *  The site answers first, because it caches a code for a month: a counter
	 *  typing the same PIN all day reaches India Post once rather than once a
	 *  till. When the site cannot reach the directory the counter asks for
	 *  itself — the shop's server is not always allowed out, which is what
	 *  "Could not reach the PIN code directory" meant, while the machine at
	 *  the counter is plainly online because it is running this page. India
	 *  Post serves browsers directly for exactly this.
	 *
	 *  It matters beyond the typing it saves: the state decides whether a bill
	 *  carries CGST and SGST or IGST, and a counter in Kerala keying a Tamil
	 *  Nadu customer has no reason to notice the state box still says Kerala.
	 */
	async function pincode(code) {
		const six = String(code || "").replace(/\D/g, "");
		if (six.length !== 6) return { pincode: six, found: false, offices: [] };

		let info = null;
		try {
			info = await call("a3_retail.api.customer.pincode_info", { pincode: six });
		} catch (error) { info = null; }
		if (info && info.found) return info;

		try {
			const reply = await fetch("https://api.postalpincode.in/pincode/" + six,
			                          { mode: "cors", credentials: "omit" });
			if (!reply.ok) throw new Error(String(reply.status));
			return parsePincode(await reply.json(), six, info);
		} catch (error) {
			// Neither route answered. The counter types the address itself,
			// exactly as it did before any of this existed.
			return info || { pincode: six, found: false, offices: [],
				note: "Could not reach the PIN code directory just now." };
		}
	}

	return {
		call, login, logout, money, shortTime, csrfToken, plain, toast,
		mountBranchPicker, datePicker, mountDates, photoPicker, filterSheet,
		fitNumbers, printDoc, viewDoc, printUrl, printParts, pincode,
		printReceipt, printerFor, printSilently, printAuto, agentPrinters,
		tillHost: thisTill,
		kioskPrinting, setKioskPrinting, defaultKind, setDefaultKind,
		canPrintSilently, printTestPage,
	};
})();
