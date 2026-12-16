// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
/**
 * Branch Stock Control — one screen for a branch's shelves.
 *
 * Everything on it is read from ERPNext, and every action writes an ERPNext
 * document: a Stock Request to ask another branch, its own dispatch and receive
 * for the two legs of a transfer, a Stock Entry to move stock inside the branch,
 * a Stock Reconciliation to correct a count, a Material Request to ask head
 * office to buy. Nothing here edits a quantity directly, and nothing navigates
 * away — the work happens in modals over the same page.
 */

window.STOCK = (function () {
	const state = {
		branch: "", boot: null, filters: {}, page: 1, tab: "overview", sub: "incoming",
		rows: [], work: null,
		// The item whose network window is open, for its IMEI tab.
		networkItem: null,
		// This branch's warranty shelf and what is on it; null where none is kept.
		warrantyShelf: null, stockSub: "",
	};
	const $ = (id) => document.getElementById(id);

	const money = (value) =>
		"₹" + new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(value || 0);
	const qty = (value) => new Intl.NumberFormat("en-IN",
		{ maximumFractionDigits: 2 }).format(value || 0);

	function esc(value) {
		// `"` and `'` as well, not just the tag characters: almost every use of
		// this is inside an attribute, and a name like `APPLE IPAD A16 "11"`
		// would otherwise close the attribute at its first inner quote and the
		// rest of the name would be parsed as stray attributes.
		return String(value == null ? "" : value)
			.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
	}

	function day(value) {
		if (!value) return "";
		const date = new Date(String(value).slice(0, 10) + "T00:00:00");
		return isNaN(date) ? String(value)
			: date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
	}

	function toast(text, kind) {
		const box = document.createElement("div");
		box.className = "toast" + (kind ? " " + kind : "");
		box.textContent = text;
		document.body.appendChild(box);
		setTimeout(() => box.remove(), 4200);
	}

	function tone(status) {
		return {
			"Healthy": "pill-good", "Available": "pill-good", "Received": "pill-good",
			"Approved": "pill-good", "Submitted": "pill-good", "In Warranty": "pill-good",
			"Low Stock": "pill-warn", "Low": "pill-warn", "Pending Approval": "pill-warn",
			"In Transit": "pill-warn", "Partially Received": "pill-warn",
			"Out of Stock": "pill-bad", "Rejected": "pill-bad", "Cancelled": "pill-bad",
			"Incoming": "pill-purple", "Reserved": "pill-sky", "Draft": "pill-sky",
			"Warranty Return": "pill-fuchsia",
		}[status] || "pill-sky";
	}

	function icon(name) {
		const paths = {
			box: '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
			truck: '<rect x="2" y="7" width="12" height="9" rx="2"/><path d="M14 10h4l3 3v3h-7z"/><circle cx="7" cy="18" r="1.8"/><circle cx="17" cy="18" r="1.8"/>',
			alert: '<path d="M12 3 22 20H2z"/><path d="M12 10v4M12 17h.01"/>',
			check: '<path d="M20 6 9 17l-5-5"/>',
			clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
			print: '<path d="M7 9V4h10v5"/><rect x="4" y="9" width="16" height="7" rx="2"/><path d="M7 14h10v6H7z"/>',
		};
		return `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor"
			stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${paths[name] || ""}</svg>`;
	}

	/** One print route for every stock document — the application's own. */
	async function print(doctype, name) {
		const url = await A3.call("a3_retail.api.stock_control.print_url", { doctype, name });
		window.open(url, "_blank");
	}

	// ------------------------------------------------------------- loading
	async function loadAll() {
		await Promise.all([loadKpis(), loadStock(1), loadTab(state.tab), loadSide(),
			loadWarranty()]);
		$("as-of").textContent = "Updated " + new Date().toLocaleTimeString("en-IN",
			{ hour: "2-digit", minute: "2-digit" });
	}

	async function loadKpis() {
		const kpis = await A3.call("a3_retail.api.stock_control.kpis", { filters: state.filters });
		$("kpis").innerHTML = Object.keys(kpis).map((key) => {
			const card = kpis[key];
			return `<button class="ctile stk-kpi" data-kpi="${key}">
				<div class="ctile-label">${esc(card.label)}</div>
				<div class="ctile-value ${card.tone === "bad" ? "warn-red"
					: card.tone === "warn" ? "amber" : ""}">${
					card.money ? money(card.value) : qty(card.value)}</div>
			</button>`;
		}).join("");

		$("kpis").querySelectorAll("[data-kpi]").forEach((node) => {
			node.addEventListener("click", () => {
				const card = kpis[node.dataset.kpi];
				if (card.filter) {
					// The cards count stock for sale, so they lead back to it.
					if (state.filters.view === "warranty") showWarranty(false, false);
					Object.assign(state.filters, card.filter);
					$("status").value = card.filter.status || "all";
					loadStock(1);
					toast("Showing " + (card.filter.status || "everything").toLowerCase() + ".");
				}
				if (card.tab) {
					state.tab = card.tab;
					state.sub = card.sub || state.sub;
					$("tabs").querySelectorAll(".tab").forEach((t) =>
						t.classList.toggle("is-active", t.dataset.tab === card.tab));
					loadTab(card.tab);
					$("tab-body").scrollIntoView({ block: "start" });
				}
			});
		});
	}

	/** The Warranty Returns button: there only where a warranty shelf is kept,
	 *  with how many faulty units are waiting on it. */
	async function loadWarranty() {
		const shelf = await A3.call("a3_retail.api.stock_control.warranty_returns", {})
			.catch(() => null);
		state.warrantyShelf = shelf;
		$("warranty-btn").hidden = !shelf;
		if (!shelf) return;
		$("warranty-count").hidden = !(shelf.units > 0);
		$("warranty-count").textContent = qty(shelf.units);
		$("warranty-btn").title = shelf.units > 0
			? `${qty(shelf.units)} faulty ${shelf.units === 1 ? "unit" : "units"} of `
				+ `${shelf.items} ${shelf.items === 1 ? "item" : "items"} waiting for the dealer`
			: "Nothing waiting for the dealer";
	}

	/** Live Stock or Warranty Returns — the same table, over a different shelf. */
	function showWarranty(on, reload = true) {
		state.filters.view = on ? "warranty" : "";
		$("warranty-btn").classList.toggle("is-active", on);
		$("stock-title").textContent = on ? "Warranty Returns" : "Live Stock";
		if (!state.stockSub) state.stockSub = $("stock-sub").textContent;
		$("stock-sub").textContent = on && state.warrantyShelf
			? `Faulty goods on ${state.warrantyShelf.warehouse}, waiting for the dealer`
			: state.stockSub;
		if (reload) loadStock(1);
	}

	async function loadStock(page) {
		state.page = page || state.page;
		$("stock-wrap").innerHTML = '<div class="pos-loading">Reading the shelf…</div>';

		const data = await A3.call("a3_retail.api.stock_control.live_stock",
			{ filters: state.filters, page: state.page, page_size: 25 });
		state.rows = data.rows;
		const warranty = state.filters.view === "warranty";

		if (!data.rows.length) {
			$("stock-wrap").innerHTML = warranty
				? `<div class="rep-empty"><b>Nothing waiting for the dealer</b>
					<span>Accessories replaced at a counter and sent here show up in this list.</span></div>`
				: `<div class="rep-empty"><b>No stock matches that</b>
					<span>Try clearing the filters, or ask another branch.</span></div>`;
			$("showing").textContent = "";
			$("pager").innerHTML = "";
			return;
		}

		// Faulty stock is not for sale, reserving, ordering or reordering, so the
		// four quantities give way to the one that matters: how many came back.
		// What it cost is a manager's column; the server sends no figure to a
		// counter, so the column is not drawn for one either.
		const costs = !!(state.boot.can || {}).see_costs;
		const amounts = warranty
			? '<th class="num">Warranty Return</th>'
			: `<th class="num">Available</th><th class="num">Reserved</th>
				<th class="num">Incoming</th><th class="num">Reorder</th>`;
		$("stock-wrap").innerHTML = `<table class="bill-table stk-table">
			<thead><tr>
				<th>Item</th><th>SKU</th><th>Group</th><th>Brand</th><th>Warehouse</th>
				${amounts}<th class="num">Sale Price</th>${costs
					? '<th class="num">Purchase Price</th>' : ""}
				<th>Status</th><th>Network</th><th>Actions</th>
			</tr></thead>
			<tbody>${data.rows.map((row, index) => `
				<tr>
					<td class="c-name"><b>${esc(row.item_name)}</b>${row.has_serial
						? '<small>Serialised — moves by IMEI</small>' : ""}</td>
					<td class="nowrap c-min">${esc(row.item_code)}</td>
					<td class="c-min">${esc(row.item_group || "—")}</td>
					<td class="c-min">${esc(row.brand || "—")}</td>
					<td class="nowrap c-min">${esc(row.warehouse)}</td>
					${warranty
						? `<td class="num strong c-qty">${qty(row.warranty_return)}
							<small class="uom">${esc(row.stock_uom || "")}</small></td>`
						: `<td class="num strong c-qty">${qty(row.available)}
							<small class="uom">${esc(row.stock_uom || "")}</small></td>
							<td class="num c-min">${qty(row.reserved_qty)}</td>
							<td class="num c-min">${qty(row.incoming)}</td>
							<td class="num c-min">${qty(row.reorder_level)}</td>`}
					<td class="num c-sell">${money(row.selling_rate)}</td>
					${costs ? `<td class="num c-cost">${money(row.purchase_rate)}</td>` : ""}
					<td class="c-status"><span class="pill ${tone(row.status)}">${esc(row.status)}</span></td>
					<td class="c-min"><button class="linkish" data-network="${index}">${
						row.branches ? row.branches + " branches" : "Only here"}</button></td>
					<td class="bill-actions">
						${warranty ? ""
							: `<button class="btn btn-outline btn-sm" data-ask="${index}">Request</button>`}
						${(state.boot.can || {}).see_costs
							? `<button class="btn btn-quiet btn-sm" data-card="${index}">View</button>`
							: ""}
						<button class="btn btn-quiet btn-sm" data-edit="${index}">Edit</button>
					</td>
				</tr>`).join("")}</tbody>
		</table>`;

		$("showing").textContent = `Showing ${data.showing[0]}–${data.showing[1]} of ${data.total}`;
		paintPager(data);

		$("stock-wrap").querySelectorAll("[data-network]").forEach((node) => {
			node.addEventListener("click", () => showNetwork(state.rows[Number(node.dataset.network)]));
		});
		$("stock-wrap").querySelectorAll("[data-ask]").forEach((node) => {
			node.addEventListener("click", () => openRequest(state.rows[Number(node.dataset.ask)]));
		});
		$("stock-wrap").querySelectorAll("[data-edit]").forEach((node) => {
			node.addEventListener("click", () => openItem(state.rows[Number(node.dataset.edit)]));
		});
		$("stock-wrap").querySelectorAll("[data-card]").forEach((node) => {
			node.addEventListener("click", () => openItemCard(state.rows[Number(node.dataset.card)]));
		});
	}

	/** Everything behind one line that the list has no room for: what it cost,
	 *  what the shelf is worth, what it sells for, and where it is sitting.
	 *
	 *  Read-only on purpose — Edit is next to it for changing anything. The
	 *  figures are a manager's, so the button is only offered when bootstrap
	 *  says so, and `item_card` refuses it anyway if it is reached another way. */
	async function openItemCard(row) {
		$("card-title").textContent = row.item_name;
		$("card-note").textContent = row.item_code;
		$("card-body").innerHTML = '<div class="pos-loading">Reading the figures…</div>';
		$("card-modal").hidden = false;

		let data;
		try {
			data = await A3.call("a3_retail.api.stock.item_card", { item_code: row.item_code });
		} catch (error) {
			$("card-body").innerHTML = `<div class="rep-empty"><b>Could not read that item</b>
				<span>${esc(error.message || "")}</span></div>`;
			return;
		}

		const margin = data.selling_rate && data.valuation_rate
			? ((data.selling_rate - data.valuation_rate) / data.selling_rate * 100) : 0;

		$("card-note").textContent = [data.item_code, data.item_group, data.brand]
			.filter(Boolean).join(" · ");
		$("card-body").innerHTML = `
			<div class="ctiles stk-card-tiles">
				<div class="ctile">
					<div class="ctile-label">Selling price</div>
					<div class="ctile-value">${money(data.selling_rate)}</div>
					<div class="ctile-sub">at the counter</div></div>
				<div class="ctile">
					<div class="ctile-label">Purchase price</div>
					<div class="ctile-value">${money(
						data.purchase_rate || data.last_purchase_rate)}</div>
					<div class="ctile-sub">${data.purchase_rate
						? "the buying list" : "what it last cost"}</div></div>
				<div class="ctile">
					<div class="ctile-label">Average cost</div>
					<div class="ctile-value">${money(data.valuation_rate)}</div>
					<div class="ctile-sub">per piece on hand</div></div>
				<div class="ctile">
					<div class="ctile-label">Stock value</div>
					<div class="ctile-value">${money(data.stock_value)}</div>
					<div class="ctile-sub">${qty(data.on_hand)} ${esc(data.stock_uom)}
						in all</div></div>
			</div>
			<p class="muted">${data.selling_rate && data.valuation_rate
				? `Margin ${margin.toFixed(1)}% — ${money(data.selling_rate - data.valuation_rate)}
					a piece over what it is carried at.`
				: "No margin to show until the item has both a selling price and stock."}
				${data.reorder_level ? ` Reorder at ${qty(data.reorder_level)}.` : ""}
				${data.has_serial_no ? " Tracked by IMEI." : ""}
				${data.disabled ? " <b>Not for sale.</b>" : ""}</p>
			${data.branches.length ? `<table class="bill-table">
				<thead><tr><th>Branch</th><th>Warehouse</th><th class="num">Available</th>
					<th class="num">Reserved</th><th class="num">Value</th></tr></thead>
				<tbody>${data.branches.map((b) => `<tr>
					<td><b>${esc(b.branch || "Unassigned")}</b></td>
					<td class="nowrap">${esc(b.warehouse)}</td>
					<td class="num strong">${qty(b.available)}</td>
					<td class="num">${qty(b.reserved_qty)}</td>
					<td class="num">${money(b.stock_value)}</td>
				</tr>`).join("")}</tbody>
			</table>` : `<div class="rep-empty"><b>Not on any shelf</b>
				<span>Nothing of this item is in stock anywhere in the chain.</span></div>`}`;
	}

	/** Correct an item from the shop floor. A typo in a name, a missing HSN or a
	 *  barcode that never got scanned in are all things the branch finds and head
	 *  office does not. What decides how existing stock is valued or counted —
	 *  the code, the unit, whether it is serialised — is shown but not editable. */
	async function openItem(row) {
		const details = await A3.call("a3_retail.api.stock.item_details",
		                              { item_code: row.item_code });
		state.editing = details.item_code;
		$("item-code").textContent = details.item_code;
		$("item-fixed").textContent = details.stock_uom
			+ (details.has_serial_no ? " · serialised, moves by IMEI" : "");
		$("item-name").value = details.item_name || "";
		$("item-brand").value = details.brand || "";
		$("item-hsn").value = details.gst_hsn_code || "";
		$("item-rate").value = details.selling_rate || "";
		$("item-barcode").value = (details.barcodes || [])[0] || "";
		$("item-barcodes").textContent = (details.barcodes || []).length > 1
			? "also scans as " + details.barcodes.slice(1).join(", ") : "";
		$("item-disabled").checked = !!details.disabled;

		// How a piece is counted can only be turned around while the shelf is
		// empty: stock already counted in without IMEIs could never produce one.
		const serial = $("item-serial");
		serial.checked = !!details.has_serial_no;
		serial.disabled = !details.can_serialise;
		$("item-serial-note").textContent = details.can_serialise
			? "Nothing on hand, so this can still be changed."
			: `${details.on_hand} on hand — clear the shelf before changing this.`;

		// Deleting is head office's, and only for an item nothing has ever
		// named. Everything else is stopped from selling instead.
		$("item-delete").hidden = !details.can_delete;

		$("item-note").textContent = "";
		$("item-modal").hidden = false;
		$("item-name").focus();
	}

	async function deleteItem() {
		const code = state.editing;
		if (!code) return;
		if (!confirm(`Delete ${code}? This cannot be undone.`)) return;
		$("item-delete").disabled = true;
		try {
			await A3.call("a3_retail.api.stock.delete_item", { item_code: code });
			$("item-modal").hidden = true;
			toast(code + " deleted.", "ok");
			await loadStock(state.page || 1);
		} catch (error) {
			$("item-note").textContent = error.message || "Could not delete that item.";
		} finally {
			$("item-delete").disabled = false;
		}
	}

	async function saveItem() {
		const name = $("item-name").value.trim();
		if (!name) { $("item-note").textContent = "The item needs a name."; return; }
		$("item-save").disabled = true;
		try {
			await A3.call("a3_retail.api.stock.save_item", {
				item_code: state.editing,
				item_name: name,
				brand: $("item-brand").value.trim(),
				gst_hsn_code: $("item-hsn").value.trim(),
				barcode: $("item-barcode").value.trim(),
				selling_rate: $("item-rate").value.trim(),
				disabled: $("item-disabled").checked ? 1 : 0,
				has_serial: $("item-serial").disabled
					? null : ($("item-serial").checked ? 1 : 0),
			});
			$("item-modal").hidden = true;
			toast(name + " saved.", "ok");
			await loadStock(state.page || 1);
		} catch (error) {
			$("item-note").textContent = error.message || "Could not save that item.";
		} finally {
			$("item-save").disabled = false;
		}
	}

	function paintPager(data) {
		const here = data.page;
		$("pager").innerHTML =
			`<button class="page-btn" data-go="${here - 1}" ${here <= 1 ? "disabled" : ""}>Previous</button>`
			+ `<span class="page-gap">${here} / ${data.pages}</span>`
			+ `<button class="page-btn" data-go="${here + 1}" ${
				here >= data.pages ? "disabled" : ""}>Next</button>`;
		$("pager").querySelectorAll("[data-go]").forEach((node) => {
			node.addEventListener("click", () => loadStock(Number(node.dataset.go)));
		});
	}

	async function loadSide() {
		const [alerts, activity] = await Promise.all([
			A3.call("a3_retail.api.stock_control.alerts", {}),
			A3.call("a3_retail.api.stock_control.activity", {}),
		]);

		$("alerts").innerHTML = alerts.length
			? alerts.map((alert, index) => `
				<button class="stk-alert" data-alert="${index}">
					<span class="dot ${alert.tone}"></span>${esc(alert.text)}</button>`).join("")
			: '<div class="cust-none">Nothing needs attention.</div>';

		$("alerts").querySelectorAll("[data-alert]").forEach((node) => {
			node.addEventListener("click", () => {
				const alert = alerts[Number(node.dataset.alert)];
				if (alert.filter) {
					Object.assign(state.filters, alert.filter);
					$("status").value = alert.filter.status || "all";
					loadStock(1);
				}
				if (alert.tab) {
					state.tab = alert.tab;
					$("tabs").querySelectorAll(".tab").forEach((t) =>
						t.classList.toggle("is-active", t.dataset.tab === alert.tab));
					loadTab(alert.tab);
				}
			});
		});

		$("activity").innerHTML = activity.length
			? activity.map((row) => `
				<div class="stk-act">
					<span class="stk-act-at">${esc(row.at)}</span>
					<span class="stk-act-main"><b>${esc(row.kind)}</b>
						<small>${esc(row.text)}</small></span>
					<button class="linkish" data-open-doc="${esc(row.kind)}|${esc(row.reference)}">${
						esc(row.reference)}</button>
				</div>`).join("")
			: '<div class="cust-none">Nothing has moved yet today.</div>';

		$("activity").querySelectorAll("[data-open-doc]").forEach((node) => {
			node.addEventListener("click", () => {
				const [doctype, name] = node.dataset.openDoc.split("|");
				print(doctype, name);
			});
		});
	}

	// ---------------------------------------------------------------- tabs
	async function loadTab(name) {
		state.tab = name;
		$("tab-body").innerHTML = '<div class="pos-loading">Loading…</div>';
		const data = await A3.call("a3_retail.api.stock_control.tab",
			{ name, sub: state.sub });

		if (name === "overview") return paintOverview(data.panels || []);
		if (name === "requests") return paintRequests(data);
		if (name === "transfers") return paintTransfers(data);
		if (name === "receipts") return paintReceipts(data);
		if (name === "service" || name === "devices") return paintCards(name, data);
		return paintRows(name, data.rows || []);
	}

	function paintOverview(panels) {
		$("tab-body").innerHTML = `<section class="stk-overview">${panels.map((panel) => `
			<div class="svc-panel">
				<div class="panel-head"><h2>${esc(panel.title)}</h2></div>
				${panel.rows.length ? `<div class="row-list">${panel.rows.map((row) => `
					<div class="row-line">
						<span class="row-main"><b>${esc(row.title)}</b>
							<small>${esc(row.sub || "")}</small></span>
						<span class="row-amount">${esc(row.value)}</span>
					</div>`).join("")}</div>`
					: '<div class="cust-none">Nothing here.</div>'}
			</div>`).join("")}</section>`;
	}

	const COLUMNS = {
		purchases: [["name", "Purchase Order"], ["party", "Supplier"], ["date", "Date", "date"],
		            ["items", "Items", "num"], ["amount", "Amount", "money"],
		            ["expected", "Expected", "date"], ["status", "Status", "pill"]],
		movements: [["date", "Date", "date"], ["kind", "Transaction"], ["item", "Item"],
		            ["warehouse", "Warehouse"], ["qty", "Qty", "num"], ["serial", "Serial"],
		            ["user", "By"], ["reference", "Reference"], ["status", "In / Out", "pill"]],
		adjustments: [["name", "Adjustment"], ["date", "Date", "date"], ["warehouse", "Warehouse"],
		              ["reason", "Reason"], ["items", "Items", "num"],
		              ["amount", "Value", "money"], ["user", "By"], ["status", "Status", "pill"],
		              ["held", "", "continue"]],
		reservations: [["item", "Item"], ["warehouse", "Warehouse"],
		               ["reserved", "Reserved", "num"], ["available", "Available", "num"],
		               ["status", "Status", "pill"]],
		service: [["item_name", "Part"], ["item_code", "Part No."], ["available", "Available", "num"],
		          ["reserved", "Reserved", "num"], ["reorder_level", "Reorder", "num"],
		          ["status", "Status", "pill"]],
		devices: [["job_card", "Booking"], ["customer", "Customer"], ["device", "Device"],
		          ["imei", "IMEI"], ["received", "Received"], ["promised", "Promised"],
		          ["status", "Service status", "pill"]],
	};

	function cell(row, [key, , kind]) {
		const value = row[key];
		if (value == null || value === "") return kind === "continue" ? "" : "—";
		if (kind === "money") return money(value);
		if (kind === "num") return qty(value);
		if (kind === "date") return esc(day(value));
		if (kind === "pill") return `<span class="pill ${tone(value)}">${esc(value)}</span>`;
		if (kind === "continue") {
			return `<button class="btn btn-quiet btn-sm" data-continue="${esc(value)}"
			        type="button">Continue</button>`;
		}
		return esc(value);
	}

	function paintRows(name, rows, extra) {
		const columns = COLUMNS[name] || [];
		$("tab-body").innerHTML = `<section class="svc-panel bill-table-panel">
			${extra || ""}
			<div class="bill-table-wrap">
				${rows.length ? `<table class="bill-table">
					<thead><tr>${columns.map(([, label, kind]) =>
						`<th class="${kind === "num" || kind === "money" ? "num" : ""}">${label}</th>`)
						.join("")}</tr></thead>
					<tbody>${rows.map((row) => `<tr>${columns.map((column) =>
						`<td class="${column[2] === "num" || column[2] === "money" ? "num" : ""}">${
							cell(row, column)}</td>`).join("")}</tr>`).join("")}</tbody>
				</table>` : `<div class="rep-empty"><b>Nothing here yet</b>
					<span>This list fills in as the branch works.</span></div>`}
			</div>
		</section>`;

		$("tab-body").querySelectorAll("[data-continue]").forEach((node) => {
			node.addEventListener("click", () => continueCount(node.dataset.continue));
		});
	}

	/** Pick a half-finished count back up where it was left. */
	async function continueCount(name) {
		let held;
		try {
			held = await A3.call("a3_retail.api.stock_control.load_adjustment", { name });
		} catch (error) {
			toast(error.message || "Could not open that count.", "warn");
			return;
		}
		openAdjust(held);
	}

	function paintCards(name, data) {
		const cards = (data.cards || []).map((card) => `
			<div class="ctile"><div class="ctile-label">${esc(card.label)}</div>
				<div class="ctile-value">${qty(card.value)}</div></div>`).join("");
		paintRows(name, data.rows || [],
			cards ? `<section class="ctiles stk-subcards">${cards}</section>` : "");
	}

	function paintRequests(data) {
		const inbox = data.inbox || [];
		const rows = data.rows || [];

		$("tab-body").innerHTML = `
			${inbox.length ? `<section class="svc-panel stk-inbox">
				<div class="panel-head"><h2>Requests requiring your action</h2>
					<span class="pill pill-warn">${inbox.length}</span></div>
				${inbox.map((request, index) => `
					<div class="stk-inbox-row">
						<span class="row-main"><b>${esc(request.name)}</b>
							<small>${esc(request.party)} · ${request.items.map((item) =>
								`${qty(item.qty)} × ${esc(item.item_name || item.item_code)}`)
								.join(", ")}</small></span>
						<span class="pill ${tone(request.priority)}">${esc(request.priority || "Normal")}</span>
						<button class="btn btn-outline btn-sm" data-approve="${index}">Approve</button>
						<button class="btn btn-quiet btn-sm" data-reject="${index}">Reject</button>
					</div>`).join("")}
			</section>` : ""}

			<section class="svc-panel bill-table-panel">
				<div class="bill-table-wrap">
					${rows.length ? `<table class="bill-table">
						<thead><tr><th>Request</th><th>Date</th><th>Requested from</th>
							<th class="num">Items</th><th>Priority</th><th>Required by</th>
							<th>Status</th><th>Actions</th></tr></thead>
						<tbody>${rows.map((row) => `<tr>
							<td><b>${esc(row.name)}</b></td>
							<td class="nowrap">${esc(day(row.date))}</td>
							<td>${esc(row.party)}</td>
							<td class="num">${row.items}</td>
							<td>${esc(row.priority || "Normal")}</td>
							<td class="nowrap">${esc(day(row.required))}</td>
							<td><span class="pill ${tone(row.status)}">${esc(row.status)}</span></td>
							<td class="bill-actions">
								<button class="icon-btn plain" data-print="Stock Request|${esc(row.name)}"
								        title="Print">${icon("print")}</button>
							</td></tr>`).join("")}</tbody>
					</table>` : `<div class="rep-empty"><b>No requests yet</b>
						<span>Ask another branch when the shelf runs short.</span></div>`}
				</div>
			</section>`;

		wireInbox(inbox);
		wirePrint();
	}

	function wireInbox(inbox) {
		document.querySelectorAll("[data-approve]").forEach((node) => {
			node.addEventListener("click", () => approve(inbox[Number(node.dataset.approve)]));
		});
		document.querySelectorAll("[data-reject]").forEach((node) => {
			node.addEventListener("click", () => reject(inbox[Number(node.dataset.reject)]));
		});
	}

	function wirePrint() {
		document.querySelectorAll("[data-print]").forEach((node) => {
			node.addEventListener("click", () => {
				const [doctype, name] = node.dataset.print.split("|");
				print(doctype, name);
			});
		});
	}

	function paintTransfers(data) {
		const rows = data.rows || [];
		$("tab-body").innerHTML = `
			<div class="seg stk-subtabs">
				${["incoming", "outgoing"].map((key) =>
					`<button class="seg-btn ${key === state.sub ? "is-active" : ""}"
					        data-sub="${key}">${key === "incoming" ? "Incoming" : "Outgoing"}</button>`)
					.join("")}
			</div>
			<section class="svc-panel bill-table-panel">
				<div class="bill-table-wrap">
					${rows.length ? `<table class="bill-table">
						<thead><tr><th>Transfer</th><th>Date</th><th>From</th><th>To</th>
							<th class="num">Items</th><th class="num">Qty</th><th>Status</th>
							<th>Dispatched</th><th>Actions</th></tr></thead>
						<tbody>${rows.map((row) => `<tr>
							<td><b>${esc(row.name)}</b></td>
							<td class="nowrap">${esc(day(row.date))}</td>
							<td>${esc(row.from)}</td><td>${esc(row.to)}</td>
							<td class="num">${row.items}</td><td class="num">${qty(row.qty)}</td>
							<td><span class="pill ${tone(row.status)}">${esc(row.status)}</span></td>
							<td class="nowrap">${esc(row.dispatched || "—")}</td>
							<td class="bill-actions">
								${state.sub === "outgoing" && row.status === "Approved"
									? `<button class="btn btn-orange btn-sm"
									     data-dispatch="${esc(row.name)}">Dispatch</button>` : ""}
								${state.sub === "incoming" && row.status === "In Transit"
									? `<button class="btn btn-save btn-sm"
									     data-receive="${esc(row.name)}">Receive</button>` : ""}
								<button class="icon-btn plain" data-print="Stock Request|${esc(row.name)}"
								        title="Print">${icon("print")}</button>
							</td></tr>`).join("")}</tbody>
					</table>` : `<div class="rep-empty"><b>No ${state.sub} transfers</b>
						<span>Approved requests appear here on their way.</span></div>`}
				</div>
			</section>`;

		document.querySelectorAll("[data-sub]").forEach((node) => {
			node.addEventListener("click", () => { state.sub = node.dataset.sub; loadTab("transfers"); });
		});
		document.querySelectorAll("[data-dispatch]").forEach((node) => {
			node.addEventListener("click", () => dispatch(node.dataset.dispatch));
		});
		document.querySelectorAll("[data-receive]").forEach((node) => {
			node.addEventListener("click", () => openReceive(node.dataset.receive));
		});
		wirePrint();
	}

	function paintReceipts(data) {
		const rows = data.rows || [];
		$("tab-body").innerHTML = `<section class="svc-panel bill-table-panel">
			<div class="bill-table-wrap">
				${rows.length ? `<table class="bill-table">
					<thead><tr><th>Transfer</th><th>From</th><th>Dispatched</th>
						<th class="num">Items</th><th>Status</th><th>Actions</th></tr></thead>
					<tbody>${rows.map((row) => `<tr>
						<td><b>${esc(row.name)}</b></td>
						<td>${esc(row.party)}</td>
						<td class="nowrap">${esc(row.date || "—")}</td>
						<td class="num">${row.items.length}</td>
						<td><span class="pill ${tone(row.status)}">${esc(row.status)}</span></td>
						<td class="bill-actions">
							<button class="btn btn-save btn-sm" data-receive="${esc(row.name)}">
								Acknowledge receipt</button>
							<button class="icon-btn plain" data-print="Stock Request|${esc(row.name)}"
							        title="Print">${icon("print")}</button>
						</td></tr>`).join("")}</tbody>
				</table>` : `<div class="rep-empty"><b>Nothing waiting to be received</b>
					<span>Transfers on their way here show up in this list.</span></div>`}
			</div>
		</section>`;

		document.querySelectorAll("[data-receive]").forEach((node) => {
			node.addEventListener("click", () => openReceive(node.dataset.receive));
		});
		wirePrint();
	}

	// ------------------------------------------------------------- network
	async function showNetwork(row) {
		$("network-body").innerHTML = '<div class="pos-loading">Looking across the branches…</div>';
		// Every item opens on its branches; the IMEI tab is only there for an
		// item that is tracked by IMEI, and loads when it is first asked for.
		state.networkItem = row;
		$("network-imei").innerHTML = "";
		$("network-imei").dataset.item = "";
		$("network-views").hidden = !row.has_serial;
		showNetworkView("branches");
		$("network-modal").hidden = false;

		const data = await A3.call("a3_retail.api.stock_control.network",
			{ item_code: row.item_code });
		$("network-note").textContent =
			`${data.item_name} · ${data.item_code} · ${qty(data.network_qty)} across the network`;

		$("network-body").innerHTML = `
			<div class="stk-reco">${esc(data.recommendation)}</div>
			<table class="bill-table">
				<thead><tr><th>Branch</th><th>Warehouse</th><th class="num">Available</th>
					<th class="num">Reserved</th><th class="num">Incoming</th><th>Status</th>
					<th>Action</th></tr></thead>
				<tbody>${data.branches.map((branch, index) => `<tr>
					<td><b>${esc(branch.branch)}</b>${branch.is_mine
						? ' <span class="pill pill-sky">This branch</span>' : ""}</td>
					<td class="nowrap">${esc(branch.warehouse)}</td>
					<td class="num strong">${qty(branch.available)}</td>
					<td class="num">${qty(branch.reserved)}</td>
					<td class="num">${qty(branch.incoming)}</td>
					<td><span class="pill ${tone(branch.status)}">${esc(branch.status)}</span></td>
					<td>${branch.is_mine ? "—"
						: `<button class="btn btn-outline btn-sm" data-from="${index}">Request</button>`}</td>
				</tr>`).join("")}</tbody>
			</table>`;

		$("network-body").querySelectorAll("[data-from]").forEach((node) => {
			node.addEventListener("click", () => {
				const branch = data.branches[Number(node.dataset.from)];
				$("network-modal").hidden = true;
				openRequest(row, branch.branch);
			});
		});
	}

	/** Branches and IMEI are two tabs over the same item. */
	async function showNetworkView(view) {
		$("network-views").querySelectorAll("[data-view]").forEach((button) => {
			button.classList.toggle("is-active", button.dataset.view === view);
		});
		$("network-body").hidden = view !== "branches";
		$("network-imei").hidden = view !== "imei";

		const item = state.networkItem && state.networkItem.item_code;
		if (view !== "imei" || !item || $("network-imei").dataset.item === item) return;

		$("network-imei").dataset.item = item;
		$("network-imei").innerHTML = '<div class="pos-loading">Finding every handset…</div>';
		try {
			const data = await A3.call("a3_retail.api.stock_control.network_serials",
				{ item_code: item });
			// Another item may have been opened while this one was loading.
			if ($("network-imei").dataset.item === item) paintImeis(data);
		} catch (error) {
			$("network-imei").dataset.item = "";
			$("network-imei").innerHTML = `<div class="rep-empty"><b>Could not list the IMEIs</b>
				<span>${esc(error.message)}</span></div>`;
		}
	}

	function paintImeis(data) {
		const rows = data.rows || [];
		// A second IMEI column only when some handset actually has one.
		const second = rows.some((row) => row.imei_2);
		$("network-imei").innerHTML = `
			<div class="stk-imei-item"><b>${esc(data.item_name || data.item_code)}</b>
				<span>${rows.length} ${rows.length === 1 ? "handset" : "handsets"} on the shelf
					across the network${data.truncated ? ` (the first ${rows.length})` : ""}</span></div>
			${rows.length ? `<table class="bill-table">
				<thead><tr><th class="num">#</th><th>IMEI</th>${second ? "<th>IMEI 2</th>" : ""}
					<th>Branch</th><th>Warehouse</th><th>Received</th></tr></thead>
				<tbody>${rows.map((row, index) => `<tr>
					<td class="num">${index + 1}</td>
					<td class="stk-imei">${esc(row.imei)}</td>
					${second ? `<td class="stk-imei">${row.imei_2 ? esc(row.imei_2) : "—"}</td>` : ""}
					<td><b>${esc(row.branch)}</b>${row.is_mine
						? ' <span class="pill pill-sky">This branch</span>' : ""}</td>
					<td class="nowrap">${esc(row.warehouse)}</td>
					<td class="nowrap">${esc(day(row.received_on))}</td>
				</tr>`).join("")}</tbody>
			</table>` : `<div class="rep-empty"><b>No handset is on a shelf</b>
				<span>Every unit of this item has been sold or moved out.</span></div>`}`;
	}

	// --------------------------------------------------------------- work
	function openWork(title, note, body, action, go) {
		$("work-title").textContent = title;
		$("work-note").textContent = note;
		$("work-body").innerHTML = body;
		$("work-go").textContent = action;
		// The importer leaves this off until a sheet has been read; whatever is
		// opened next is not waiting on anything, so it starts live.
		$("work-go").disabled = false;
		$("work-msg").textContent = "";
		// Every other dialog posts or does nothing; only a count can be put
		// aside, so this starts hidden and the count turns it on.
		const hold = $("work-hold");
		if (hold) { hold.hidden = true; }
		state.hold = null;
		$("work-modal").hidden = false;
		state.work = go;
	}

	function say(text, kind) {
		$("work-msg").textContent = text || "";
		$("work-msg").className = "msg" + (kind ? " " + kind : "");
	}

	async function openRequest(row, source) {
		const branches = state.boot.branches;
		startLines(row);
		openWork("Request stock",
			`${row ? row.item_name + " · " : ""}Ask another branch to send stock here.`,
			`<div class="field-grid three">
				<label class="field"><span>Request from</span>
					<select id="w-source">${branches.map((branch) =>
						`<option value="${esc(branch)}"${branch === source ? " selected" : ""}>${
							esc(branch)}</option>`).join("")}</select></label>
				<label class="field"><span>Priority</span>
					<select id="w-priority"><option>Normal</option><option>Urgent</option></select></label>
				<label class="field"><span>Required by</span>
					<input id="w-required" type="date"></label>
			</div>
			${linesMarkup()}
			<label class="field"><span>Purpose</span>
				<select id="w-purpose">
					<option>Stock Balancing</option><option>Customer Sale</option>
					<option>Service Job Card</option></select></label>`,
			"Send request",
			async () => {
				const result = await A3.call("a3_retail.api.stock_control.create_request", {
					payload: {
						source_branch: $("w-source").value,
						priority: $("w-priority").value,
						required_by: $("w-required").value || null,
						purpose: $("w-purpose").value,
						items: linesPayload(),
					},
				});
				toast(`${result.request} sent to ${$("w-source").value}.`, "ok");
				loadTab("requests");
				loadKpis();
			});
	}

	function openProcure(row) {
		openWork("Request procurement",
			"Nothing in the network — ask head office to buy it. This raises a Material Request.",
			`<div class="field-grid">
				<label class="field"><span>Item</span>
					<input id="w-item" value="${esc(row ? row.item_code : "")}"
					       placeholder="Item code"></label>
				<label class="field"><span>Quantity</span>
					<input id="w-qty" type="number" min="1" step="1" value="1"></label>
			</div>
			<div class="field-grid">
				<label class="field"><span>Required by</span><input id="w-required" type="date"></label>
				<label class="field"><span>Reason</span>
					<input id="w-reason" placeholder="Why this is needed"></label>
			</div>`,
			"Raise request",
			async () => {
				const result = await A3.call("a3_retail.api.stock_control.request_procurement", {
					payload: {
						required_by: $("w-required").value || null,
						reason: $("w-reason").value.trim(),
						items: linesPayload(),
					},
				});
				toast(`${result.material_request} raised.`, "ok");
				loadTab("purchases");
			});
	}

	/**
	 * Lines a move or a request carries.
	 *
	 * The counter is usually shifting a handful of things at once — three
	 * chargers and a phone — and raising four documents for that was the reason
	 * nobody used the screen. Kept here so the move and the request behave the
	 * same way.
	 */
	let workLines = [];
	// "Quantity" when moving stock, "Counted" when correcting it.
	let workLineLabel = "Quantity";
	// Moving offers what the shelf holds; counting has to offer what it does
	// not, because a count exists to settle a disagreement about exactly that.
	let workSearch = "search_stock";
	/* What ticking an IMEI means in the window that is open. Moving or writing
	   off asks which pieces are *leaving*; counting asks which are *there*, and
	   a stock take can also meet a handset the system has never heard of. */
	let workSerialMode = "out";
	// Whether the lines carry a money box. Counting asks what a piece cost;
	// goods arriving before their bill ask what it will sell for, which is the
	// only figure the person signing for the box actually knows.
	let workLineRate = false;
	let workRateLabel = "Cost each";
	let workRatePlaceholder = "Only if asked";

	/** The shelf the lines are about. Moving stock calls it "From" and counting
	 *  calls it "Warehouse", and the line search has to find either. */
	const workWarehouse = () => {
		const box = $("w-source") || $("w-warehouse");
		return box ? box.value : null;
	};

	function linesMarkup(label, withRate, rateLabel, ratePlaceholder) {
		workLineLabel = label || "Quantity";
		workRateLabel = rateLabel || "Cost each";
		workRatePlaceholder = ratePlaceholder || "Only if asked";
		// Counting asks what a piece is worth; moving does not, because moving
		// carries the value that is already on the shelf.
		workLineRate = !!withRate;
		return `<div class="work-lines" id="w-lines"></div>
			<button class="btn btn-quiet btn-block" id="w-add" type="button">
				+ Add another item</button>`;
	}

	function paintLines() {
		const host = $("w-lines");
		if (!host) return;
		host.innerHTML = workLines.map((line, index) => `
			<div class="field-grid work-line${workLineRate ? " has-rate" : ""}">
				<label class="field"><span>${index ? "" : "Item"}</span>
					<input class="w-code" data-i="${index}" value="${esc(line.item_code)}"
					       placeholder="Type the item name or scan it" autocomplete="off"></label>
				<label class="field"><span>${index ? "" : workLineLabel}</span>
					<input class="w-num" data-i="${index}" inputmode="numeric"
					       value="${line.qty || ""}"
					       ${line.serials ? "readonly title='Counted from the IMEIs'" : ""}></label>
				${workLineRate ? `<label class="field"><span>${index ? "" : workRateLabel}</span>
					<input class="w-rate" data-i="${index}" inputmode="decimal"
					       value="${line.rate || ""}"
					       placeholder="${workRatePlaceholder}"></label>` : ""}
				<button class="btn btn-quiet work-drop" data-i="${index}" type="button"
				        ${workLines.length > 1 ? "" : "disabled"}>×</button>
			</div>
			<div class="w-hits" data-i="${index}"></div>
			${line.serials ? imeiMarkup(line, index) : ""}`).join("");

		// Typing must not redraw the row — replacing an input mid-keystroke takes
		// the focus with it.
		host.querySelectorAll(".w-code").forEach((n) => {
			let timer = null;
			n.addEventListener("input", () => {
				const i = Number(n.dataset.i);
				workLines[i].item_code = n.value.trim();
				clearTimeout(timer);
				timer = setTimeout(() => suggest(i, n.value.trim()), 200);
			});
			// Leaving the box is the moment to find out whether this one is a
			// handset, and if it is, which handsets are on that shelf — but only
			// when the item has actually changed. Repainting every line on every
			// blur is what used to wipe the suggestion the cursor was heading
			// for.
			n.addEventListener("change", () => {
				const i = Number(n.dataset.i);
				if (workLines[i].item_code !== workLines[i].loaded_for) loadSerials(i);
			});
		});
		host.querySelectorAll(".w-rate").forEach((n) => n.addEventListener("input", () => {
			workLines[Number(n.dataset.i)].rate = Number(n.value) || 0;
		}));
		host.querySelectorAll(".w-num").forEach((n) => n.addEventListener("input", () => {
			workLines[Number(n.dataset.i)].qty = Number(n.value) || 0;
		}));
		host.querySelectorAll(".work-drop").forEach((n) => n.addEventListener("click", () => {
			workLines.splice(Number(n.dataset.i), 1);
			paintLines();
		}));
		// The gun sends the digits then Enter, so this runs once per handset.
		host.querySelectorAll(".w-scan").forEach((n) => n.addEventListener("keydown", (event) => {
			if (event.key !== "Enter") return;
			event.preventDefault();
			scanSerial(Number(n.dataset.i), n.value);
			n.value = "";
		}));
		// A handset on the shelf that the system has never heard of — bought in
		// before the shop kept IMEIs, or counted in without one. The count is
		// the only place it can be written down.
		const addTyped = (i, box) => {
			const line = workLines[i];
			const imei = (box.value || "").replace(/\s+/g, "");
			if (!line || !imei) return;
			if (!/^\d{6,20}$/.test(imei)) {
				return toast("An IMEI is digits only.", "error");
			}
			if (line.serials.includes(imei)) {
				return toast(imei + " is already on the list.", "error");
			}
			line.serials.push(imei);
            line.picked.push(imei);
			line.qty = line.picked.length;
			box.value = "";
			paintLines();
			const back = $("w-lines").querySelector(`.w-imei-new[data-i="${i}"]`);
			if (back) back.focus();
		};
		host.querySelectorAll(".w-imei-add").forEach((n) => n.addEventListener("click", () => {
			const i = Number(n.dataset.i);
			addTyped(i, host.querySelector(`.w-imei-new[data-i="${i}"]`));
		}));
		host.querySelectorAll(".w-imei-new").forEach((n) =>
			n.addEventListener("keydown", (event) => {
				if (event.key !== "Enter") return;
				event.preventDefault();
				addTyped(Number(n.dataset.i), n);
			}));

		host.querySelectorAll(".w-imei").forEach((n) => n.addEventListener("change", () => {
			const line = workLines[Number(n.dataset.i)];
			const imei = n.value;
			if (n.checked) line.picked.push(imei);
			else line.picked = line.picked.filter((s) => s !== imei);
			line.qty = line.picked.length;
			const count = host.querySelector(`.w-imei-count[data-i="${n.dataset.i}"]`);
			if (count) count.textContent = line.picked.length + "/" + line.serials.length;
			const qty = host.querySelector(`.w-num[data-i="${n.dataset.i}"]`);
			if (qty) qty.value = line.qty || "";
		}));
	}

	/** What is on the shelf the stock is leaving. Offering the whole catalogue
	 *  here is how somebody picks a line that then fails on submit for want of
	 *  stock, so only what that warehouse actually holds is listed. */
	async function suggest(index, query) {
		const host = $("w-lines");
		const box = host && host.querySelector(`.w-hits[data-i="${index}"]`);
		if (!box) return;
		await fillHits(box, query, workWarehouse(), (code) => {
			workLines[index].item_code = code;
			const input = host.querySelector(`.w-code[data-i="${index}"]`);
			if (input) input.value = code;
			loadSerials(index);
		});
	}

	/** The same list for any dialog that needs one: by element id rather than by
	 *  line, because the adjustment screen counts one item, not a basket. */
	async function suggestInto(boxId, query, warehouse, pick) {
		const box = $(boxId);
		if (box) await fillHits(box, query, warehouse, pick);
	}

	async function fillHits(box, query, warehouse, pick) {
		if (!warehouse || query.length < 2) { box.innerHTML = ""; return; }
		let rows = [];
		try {
			rows = await A3.call(`a3_retail.api.stock_control.${workSearch}`,
			                     { query, warehouse, limit: 8 });
		} catch (error) {
			box.innerHTML = `<p class="muted">${esc(error.message || "Could not search.")}</p>`;
			return;
		}
		if (!rows.length) {
			box.innerHTML = `<p class="muted">${workSearch === "search_countable"
				? "Nothing by that name in the catalogue."
				: `Nothing by that name in ${esc(warehouse)}.`}</p>`;
			return;
		}
		box.innerHTML = rows.map((r) => `
			<button type="button" class="w-hit" data-code="${esc(r.item_code)}">
				<span>${esc(r.item_name)}${r.has_serial ? " <small>IMEI</small>" : ""}</span>
				<b>${qty(r.available)} ${esc(r.stock_uom || "")}</b>
			</button>`).join("");
		// `mousedown`, not `click`, and the default suppressed with it. Clicking
		// one of these takes focus off the box above, which fires its `change`
		// and repaints the lines — and the repaint replaced this button before
		// the click could land on it. The pick silently did nothing and the
		// typed text stayed behind, so the move was attempted against whatever
		// had been half-typed.
		box.querySelectorAll(".w-hit").forEach((node) => {
			node.addEventListener("mousedown", (event) => {
				event.preventDefault();
				box.innerHTML = "";
				pick(node.dataset.code);
			});
		});
	}

	/** A serialised item moves by IMEI: the shop is not moving "two phones", it
	 *  is moving these two. The list is what is actually on the source shelf, so
	 *  a number that has already gone cannot be picked by mistake. */
	function imeiMarkup(line, index) {
		// "count" ticks what the system already believes; "scan" starts empty
		// and fills from the gun. Both are counting, and the list below reads
		// the same for either.
		const counting = workSerialMode === "count" || workSerialMode === "scan";
		// Nothing on file is a dead end when stock is leaving — there is
		// nothing to send. While counting it is the ordinary state of a handset
		// just switched to IMEI tracking, and of the first one of a model to
		// reach the shelf, so the gun and the add box stay.
		const nothingYet = !line.serials.length;
		if (nothingYet && !counting) {
			return `<p class="muted w-imei-none">No IMEIs of that item in this warehouse.</p>`;
		}
		// Scanned rather than hunted for. A shelf can hold forty of the same
		// handset, and finding one number in that list by eye is slower than
		// reading the box — so the gun goes to the top, as it does on a
		// purchase, and the list below is there to check the tally and to
		// correct a mis-scan.
		return `<div class="w-imei-box">
			<div class="imei-scan-row">
				<span class="scan-glyph" aria-hidden="true"></span>
				<input class="w-scan" data-i="${index}" autocomplete="off" inputmode="numeric"
				       placeholder="Scan the IMEI on the box, or type it and press Enter">
				<span class="imei-tally w-imei-count" data-i="${index}"
				      >${line.picked.length}/${line.serials.length}</span>
			</div>
			<div class="imei-flash w-flash" data-i="${index}" hidden></div>
			<div class="w-imei-head">${counting ? "Counted on this shelf" : "On this shelf"}
				<b>${line.picked.length
					? line.picked.length + (counting ? " counted" : " going")
					: (nothingYet ? "none on file yet \u2014 scan them in"
					              : "none picked yet")}</b></div>
			${counting ? `<div class="imei-scan-row w-imei-add-row">
				<input class="w-imei-new" data-i="${index}" autocomplete="off"
				       inputmode="numeric"
				       placeholder="An IMEI on the shelf that is not listed \u2014 add it">
				<button class="btn btn-quiet w-imei-add" data-i="${index}"
				        type="button">Add</button>
			</div>` : ""}
			<ul class="imei-list">${line.serials.map((imei) => `
				<li><label><input type="checkbox" class="w-imei" data-i="${index}"
				        value="${esc(imei)}" ${line.picked.includes(imei) ? "checked" : ""}>
					<span>${esc(imei)}</span></label></li>`).join("")}</ul>
		</div>`;
	}

	/** One scan, against the handsets actually on the shelf being emptied. */
	function scanSerial(index, raw) {
		const line = workLines[index];
		const imei = (raw || "").trim();
		if (!line || !line.serials || !imei) return;
		const flash = (text, kind) => {
			const node = $("w-lines").querySelector(`.w-flash[data-i="${index}"]`);
			if (!node) return;
			node.textContent = text;
			node.className = "imei-flash w-flash" + (kind ? " " + kind : "");
			node.hidden = !text;
		};
		// Matched loosely, because a scanner reads the whole label and a person
		// types the digits — but only against this shelf, so a handset that has
		// already gone cannot be sent twice.
		const found = line.serials.find(
			(s) => s === imei || s.replace(/\s/g, "") === imei.replace(/\s/g, ""));
		if (!found) {
			// Stock leaving can only be stock the system has. A count is the
			// opposite: a handset on the shelf that nothing on file knows about
			// is precisely what counting is for, so it is written down rather
			// than argued with.
			const counting = workSerialMode === "count" || workSerialMode === "scan";
			if (!counting) {
				flash(`${imei} is not on this shelf.`, "warn");
				return;
			}
			if (!/^\d{6,20}$/.test(imei.replace(/\s/g, ""))) {
				flash("An IMEI is digits only.", "warn");
				return;
			}
			const fresh = imei.replace(/\s/g, "");
			line.serials.push(fresh);
			line.picked.push(fresh);
			line.qty = line.picked.length;
			flash(`${fresh} counted \u2014 not on file before.`, "ok");
			paintLines();
			const back = $("w-lines").querySelector(`.w-scan[data-i="${index}"]`);
			if (back) back.focus();
			return;
		}
		if (line.picked.includes(found)) {
			flash(`${found} is already going.`, "warn");
			return;
		}
		line.picked.push(found);
		line.qty = line.picked.length;
		flash(`${found} added`, "ok");
		const host = $("w-lines");
		const box = host.querySelector(
			`.w-imei[data-i="${index}"][value="${found.replace(/"/g, "&quot;")}"]`);
		if (box) box.checked = true;
		const tally = host.querySelector(`.w-imei-count[data-i="${index}"]`);
		if (tally) tally.textContent = `${line.picked.length}/${line.serials.length}`;
		const qty = host.querySelector(`.w-num[data-i="${index}"]`);
		if (qty) qty.value = line.qty || "";
	}

	/** One scan during a reconciliation, against the whole count rather than
	 *  one line of it.
	 *
	 *  The per-line scanner above answers "is this one of the handsets I am
	 *  already counting". This one answers "what did I just pick up" — it finds
	 *  the item itself, opens a line for it if there is not one yet, and adds
	 *  the piece. That is the difference between ticking a list and counting a
	 *  shelf: the person holding the gun does not know what is coming next.
	 */
	async function scanIntoCount(raw) {
		const code = (raw || "").trim();
		if (!code) return;
		const flash = (text, kind) => {
			const node = $("w-scan-flash");
			if (!node) return;
			node.textContent = text;
			node.className = "imei-flash" + (kind ? " " + kind : "");
			node.hidden = !text;
		};

		let hit;
		try {
			hit = await A3.call("a3_retail.api.stock_control.scan_for_count",
			                    { code, warehouse: workWarehouse() });
		} catch (error) {
			flash(error.message || "Could not read that.", "warn");
			return;
		}
		if (!hit || !hit.found) {
			flash(`${code} is not an item or an IMEI we know.`, "warn");
			return;
		}

		let index = workLines.findIndex((line) => line.item_code === hit.item_code);
		if (index === -1) {
			// The dialog opens with one blank line; fill that before adding more.
			const blank = workLines.findIndex((line) => !line.item_code);
			index = blank === -1
				? workLines.push({ item_code: "", qty: 0, serials: null, picked: [] }) - 1
				: blank;
			workLines[index].item_code = hit.item_code;
			workLines[index].qty = 0;
			await loadSerials(index);
		}

		const line = workLines[index];
		if (hit.found === "serial") {
			if (line.picked.includes(hit.serial_no)) {
				flash(`${hit.imei} is already counted.`, "warn");
				return;
			}
			// A handset on this shelf that the system files elsewhere is a
			// finding, not an error — it is half of what a count is for. It is
			// counted here and the discrepancy is said out loud.
			if (!hit.here) {
				flash(`${hit.imei} is filed at ${hit.where} — counted here.`, "warn");
			} else {
				flash(`${hit.imei} counted`, "ok");
			}
			if (!line.serials) line.serials = [];
			if (!line.serials.includes(hit.serial_no)) line.serials.push(hit.serial_no);
			line.picked.push(hit.serial_no);
			line.qty = line.picked.length;
		} else if (hit.has_serial) {
			// The box barcode of a handset. It says which model is in hand and
			// nothing about which piece, so counting it as one more would put a
			// quantity on the line with no IMEI behind it.
			if (!line.serials) line.serials = [];
			flash(`${hit.item_name} is tracked by IMEI \u2014 scan the number on `
			      + `the box, not the barcode.`, "warn");
		} else {
			// An accessory has no number of its own, so each scan is one more.
			line.qty = (Number(line.qty) || 0) + 1;
			flash(`${hit.item_name} \u00d7 ${line.qty}`, "ok");
		}

		paintLines();
		const tally = $("w-scan-tally");
		if (tally) {
			tally.textContent = workLines.reduce(
				(total, l) => total + (Number(l.qty) || 0), 0);
		}
		const box = $("w-countscan");
		if (box) box.focus();
	}

	async function loadSerials(index) {
		const line = workLines[index];
		const source = workWarehouse();
		if (!line.item_code || !source) return;
		let found = null;
		try {
			found = await A3.call("a3_retail.api.stock_control.countable_serials",
			                      { item_code: line.item_code, warehouse: source });
		} catch (error) {
			found = null;
		}
		// Whether the item is counted piece by piece is the item's own answer,
		// not the shelf's. An empty shelf used to read as "not serialised", so
		// a handset just switched over to IMEI tracking — which by definition
		// has no numbers on file — offered a plain quantity box and the IMEIs
		// had nowhere to go. An empty list still means "scan them in".
		line.serials = found && found.has_serial ? (found.serials || []) : null;
		line.picked = [];
		line.loaded_for = line.item_code;
		// Counting starts from "everything the system thinks is here is here",
		// because that is true far more often than not and unticking the two
		// that have walked is less work than ticking the thirty-eight that
		// have not. Moving starts from nothing picked.
		if (line.serials) {
			line.qty = 0;
			if (workSerialMode === "count") {
				line.picked = line.serials.slice();
				line.qty = line.picked.length;
			}
		}
		paintLines();
		// Straight on to the next thing the person has to do: the number on the
		// box if this is a handset, otherwise how many are going.
		const host = $("w-lines");
		const next = host && host.querySelector(
			line.serials ? `.w-scan[data-i="${index}"]` : `.w-num[data-i="${index}"]`);
		if (next) next.focus();
	}

	function startLines(row) {
		workLines = [{ item_code: row ? row.item_code : "", qty: 1,
		               serials: null, picked: [] }];
		setTimeout(() => {
			paintLines();
			if (workLines[0].item_code) loadSerials(0);
			const add = $("w-add");
			if (add) add.addEventListener("click", () => {
				workLines.push({ item_code: "", qty: 1, serials: null, picked: [] });
				paintLines();
			});
			// Changing where the stock comes from changes which handsets are on
			// offer, so every line has to be asked again.
			const source = $("w-source");
			if (source) source.addEventListener("change", () => {
				workLines.forEach((_, i) => loadSerials(i));
			});
		}, 0);
	}

	/** The count, in the shape the server takes. Shared by "Submit" and
	 *  "Save as draft" so the two can never describe it differently. */
	const countedLines = () => workLines
		.filter((line) => line.item_code)
		.map((line) => ({ item_code: line.item_code,
		                  counted: Number(line.qty) || 0,
		                  rate: Number(line.rate) || 0,
		                  // For a handset the list is the count.
		                  serials: line.serials ? line.picked : null }));

	const linesPayload = () => workLines
		.filter((l) => l.item_code && l.qty > 0)
		.map((l) => ({ item_code: l.item_code, qty: l.qty,
		               serials: l.serials ? l.picked : [] }));

	/** Today in the shop's own day, as a date input writes it.
	 *
	 * Not toISOString(), which the other screens use: that is UTC, and IST runs
	 * five and a half hours ahead of it, so before half past five in the morning
	 * it hands back yesterday. Here that date is also the picker's ceiling, which
	 * would leave an early opener unable to choose the day they are standing in.
	 */
	const today = () => new Date().toLocaleDateString("en-CA");

	function openMove() {
		workSerialMode = "out";
		workSearch = "search_stock";
		const options = (state.network || []).map((w) =>
			`<option value="${esc(w.warehouse)}">${esc(w.label)}</option>`).join("");

		startLines(null);
		openWork("Move stock",
			"Any warehouse in the chain to any other. Creates a Stock Entry — Material Transfer.",
			`<div class="field-grid three">
				<label class="field"><span>From</span><select id="w-source">${options}</select></label>
				<label class="field"><span>To</span><select id="w-target">${options}</select></label>
				<label class="field"><span>Moved on</span>
					<input id="w-date" type="date" max="${today()}" value="${today()}"></label>
			</div>
			${linesMarkup()}
			<label class="field"><span>Remarks</span><input id="w-remarks"></label>`,
			"Move it",
			async () => {
				const short = workLines.find((l) => l.item_code && l.serials
				                                    && l.picked.length === 0);
				if (short) throw new Error(
					short.item_code + " moves by IMEI — pick which handsets are going.");
				const result = await A3.call("a3_retail.api.stock_control.move_stock", {
					payload: {
						source: $("w-source").value, target: $("w-target").value,
						posting_date: $("w-date").value,
						remarks: $("w-remarks").value.trim(),
						items: linesPayload(),
					},
				});
				toast(`Moved — ${result.stock_entry}.`
					+ ($("w-date").value !== today() ? ` Dated ${$("w-date").value}.` : ""),
					"ok");
				loadStock();
				loadKpis();
				loadSide();
			});

		// The list is every warehouse in the chain, in branch order, so without
		// this it opened on whichever branch sorts first — and the item search,
		// which only offers what is actually on the shelf it is pointed at,
		// then found nothing for stock the counter can see in front of them.
		const mine = (state.boot.warehouses || [])[0];
		const supplier = state.boot.receives_from;
		const known = (name) => (state.network || []).some((w) => w.warehouse === name);

		if (supplier && known(supplier) && mine) {
			// A branch that is supplied opens the way its stock travels: in from
			// the shelf that feeds it, onto its own.
			$("w-source").value = supplier;
			$("w-target").value = mine;
		} else {
			// Otherwise stock moves out of your own shop far more often than into it.
			if (mine) $("w-source").value = mine;
			const elsewhere = (state.network || []).find(
				(w) => w.warehouse !== $("w-source").value);
			if (elsewhere) $("w-target").value = elsewhere.warehouse;
		}
	}

	function openDamage() {
		workSerialMode = "out";
		workSearch = "search_stock";
		const options = (state.boot.warehouses || []).map((warehouse) =>
			`<option value="${esc(warehouse)}">${esc(warehouse)}</option>`).join("");

		startLines(null);
		openWork("Damage entry",
			"Takes broken stock off the shelf for good. Creates a Stock Entry — "
			+ "Material Issue, under the Damage Entry type, written off at what it "
			+ "was worth.",
			`<div class="field-grid">
				<label class="field"><span>Off which shelf</span>
					<select id="w-warehouse">${options}</select></label>
				<label class="field"><span>Found on</span>
					<input id="w-date" type="date" max="${today()}" value="${today()}"></label>
			</div>
			${linesMarkup()}
			<label class="field"><span>What happened to it</span>
				<input id="w-remarks" placeholder="Screen cracked in transit, water damage…">
			</label>`,
			"Write it off",
			async () => {
				if (!$("w-remarks").value.trim())
					throw new Error("Say what happened to it.");
				const short = workLines.find((l) => l.item_code && l.serials
				                                    && l.picked.length === 0);
				if (short) throw new Error(
					short.item_code + " goes by IMEI — pick which handsets are damaged.");
				const result = await A3.call("a3_retail.api.stock_control.damage_entry", {
					payload: {
						source: $("w-warehouse").value,
						posting_date: $("w-date").value,
						remarks: $("w-remarks").value.trim(),
						items: linesPayload(),
					},
				});
				toast(`Written off — ${result.stock_entry}`
					+ (result.written_off ? ` · ${money(result.written_off)}` : "") + ".",
					"ok");
				loadStock();
				loadKpis();
				loadSide();
			});

	}

	/** Taking a second-hand handset in over the counter.
	 *
	 *  Not a line editor like the others: a used phone comes in one at a time,
	 *  priced on its own, from a person rather than a supplier. The three
	 *  things the margin scheme needs on it — which handset, what was paid,
	 *  and who it was bought from — are the three the form asks for first.
	 */
	function openBuyUsed() {
		state.usedItem = null;
		openWork("Buy a used device",
			"Books the handset in at what you paid for it, on this counter's "
			+ "second-hand shelf. That price is what the GST on the resale is "
			+ "worked out from, so it has to be right.",
			`<div class="field-grid">
				<label class="field"><span>Model</span>
					<input id="w-used-item" autocomplete="off"
					       placeholder="Which handset — type the model">
					<div class="w-hits" id="w-used-hits"></div></label>
				<label class="field"><span>IMEI</span>
					<input id="w-used-imei" autocomplete="off" inputmode="numeric"
					       placeholder="Scan the IMEI, or type it"></label>
			</div>
			<div class="field-grid">
				<label class="field"><span>What you paid</span>
					<input id="w-used-paid" inputmode="decimal" placeholder="0.00"></label>
				<label class="field"><span>Bought on</span>
					<input id="w-date" type="date" max="${today()}" value="${today()}"></label>
			</div>
			<p class="muted">Who you bought it from. The margin scheme assumes
				the shop can show this, so it is kept against the handset.</p>
			<div class="field-grid">
				<label class="field"><span>Their name</span>
					<input id="w-used-seller" autocomplete="off"></label>
				<label class="field"><span>Their mobile</span>
					<input id="w-used-mobile" inputmode="numeric" autocomplete="off"></label>
			</div>
			<div class="field-grid">
				<label class="field"><span>ID shown (optional)</span>
					<input id="w-used-id" placeholder="Aadhaar, licence…"></label>
				<label class="field"><span>Condition (optional)</span>
					<input id="w-used-condition"
					       placeholder="Scratches, battery health…"></label>
			</div>`,
			"Take it in",
			async () => {
				if (!state.usedItem) throw new Error("Pick which handset this is.");
				const imei = $("w-used-imei").value.trim();
				if (!imei) throw new Error("A used handset needs its IMEI.");
				const paid = Number($("w-used-paid").value) || 0;
				if (paid <= 0) throw new Error("Say what you paid for it.");
				const seller = $("w-used-seller").value.trim();
				if (!seller) throw new Error("Record who you bought it from.");

				const out = await A3.call(
					"a3_retail.api.stock_control.buy_used_device", {
						payload: {
							item_code: state.usedItem,
							serial_no: imei,
							imei: imei,
							paid: paid,
							date: $("w-date").value,
							seller: seller,
							mobile: $("w-used-mobile").value.trim(),
							id_shown: $("w-used-id").value.trim(),
							condition: $("w-used-condition").value.trim(),
						},
					});
				toast(`${out.serial_no} taken in at ${money(out.paid)} — `
					+ `${out.entry}.`, "ok");
				loadStock();
				loadKpis();
				loadSide();
			});

		// Only models set up for the margin scheme: buying a phone in against
		// an ordinary item would have the resale taxed on the whole price.
		const box = $("w-used-item");
		const hits = $("w-used-hits");
		let timer = null;
		box.addEventListener("input", () => {
			state.usedItem = null;
			clearTimeout(timer);
			timer = setTimeout(async () => {
				const q = box.value.trim();
				if (q.length < 2) { hits.innerHTML = ""; return; }
				const rows = await A3.call(
					"a3_retail.api.stock_control.search_used_models",
					{ query: q, limit: 8 }).catch(() => []);
				hits.innerHTML = (rows || []).length
					? rows.map((r) => `<button type="button" class="w-hit"
							data-code="${esc(r.item_code)}">${esc(r.item_name)}</button>`).join("")
					: `<p class="muted">No second-hand model by that name. Ask head
						office to add it.</p>`;
			}, 220);
		});
		hits.addEventListener("mousedown", (event) => {
			const hit = event.target.closest(".w-hit");
			if (!hit) return;
			event.preventDefault();
			state.usedItem = hit.dataset.code;
			box.value = hit.textContent.trim();
			hits.innerHTML = "";
			const imei = $("w-used-imei");
			if (imei) imei.focus();
		});
		box.addEventListener("blur", () => setTimeout(() => { hits.innerHTML = ""; }, 120));
	}

	function openGoodsIn() {
		workSearch = "search_countable";
		startLines(null);
		openWork("Goods in, no bill yet",
			"Books the stock in against the supplier and records what the shop "
			+ "will sell it at. What it cost goes on later, when the bill arrives.",
			`<div class="field-grid">
				<label class="field"><span>Who sent it</span>
					<input id="w-supplier" autocomplete="off"
					       placeholder="Supplier name">
					<div class="w-hits" id="w-supplier-hits"></div></label>
				<label class="field"><span>Came in on</span>
					<input id="w-date" type="date" max="${today()}" value="${today()}"></label>
			</div>
			${linesMarkup("Quantity", true, "Selling price", "What it sells for")}
			<label class="field"><span>Docket / LR number (optional)</span>
				<input id="w-docket"></label>`,
			"Book it in",
			async () => {
				if (!state.goodsInSupplier) throw new Error("Say who sent it.");
				const result = await A3.call("a3_retail.api.receipts.receive", {
					payload: {
						supplier: state.goodsInSupplier,
						date: $("w-date").value,
						docket: $("w-docket").value.trim(),
						// The cost box on these lines is the *selling* price:
						// what it cost is on a bill nobody has yet.
						items: linesPayload().map((l) => ({
							item_code: l.item_code, qty: l.qty,
							serials: l.serials, selling_rate: l.rate,
						})),
					},
				});
				toast(`Booked in — ${result.receipt}, ${result.lines} line(s).`
					+ ` Waiting for the bill.`, "ok");
				loadStock();
				loadKpis();
				loadSide();
			});

		state.goodsInSupplier = null;
		const box = $("w-supplier");
		const hits = $("w-supplier-hits");
		let timer = null;
		box.addEventListener("input", () => {
			state.goodsInSupplier = null;
			clearTimeout(timer);
			timer = setTimeout(async () => {
				const q = box.value.trim();
				if (q.length < 2) { hits.innerHTML = ""; return; }
				const rows = await A3.call("a3_retail.api.expenses.search_suppliers",
					{ query: q, limit: 6 }).catch(() => []);
				hits.innerHTML = (rows || []).map((r) =>
					`<button type="button" class="w-hit" data-name="${esc(r.name)}"
						data-label="${esc(r.supplier_name)}">${esc(r.supplier_name)}</button>`)
					.join("");
			}, 220);
		});
		hits.addEventListener("mousedown", (event) => {
			const hit = event.target.closest(".w-hit");
			if (!hit) return;
			event.preventDefault();
			state.goodsInSupplier = hit.dataset.name;
			box.value = hit.dataset.label;
			hits.innerHTML = "";
		});
		box.addEventListener("blur", () => setTimeout(() => { hits.innerHTML = ""; }, 120));
	}

	function openAdjust(held) {
		workSearch = "search_countable";
		// Ticking means "this one is on the shelf", not "this one is leaving".
		workSerialMode = "count";
		const options = state.boot.warehouses.map((warehouse) =>
			`<option value="${esc(warehouse)}">${esc(warehouse)}</option>`).join("");

		startLines(null);
		openWork("Stock adjustment",
			"Correct the system against what is actually on the shelf. Creates a Stock "
			+ "Reconciliation — the count you enter becomes the new quantity.",
			`<div class="field-grid">
				<label class="field"><span>Type</span>
					<select id="w-kind">
						<option value="count">Adjustment \u2014 type what you counted</option>
						<option value="scan">Reconciliation \u2014 scan every piece</option>
					</select></label>
				<label class="field"><span>Warehouse</span>
					<select id="w-warehouse">${options}</select></label>
				<label class="field"><span>Counted on</span>
					<input id="w-date" type="date" max="${today()}" value="${today()}"></label>
				<label class="field"><span>Reason</span>
					<input id="w-reason" placeholder="Stock take, breakage, miscount…"></label>
			</div>
			<p class="muted" id="w-kind-note"></p>
			<div class="imei-scan-row w-count-scan" id="w-scan-row" hidden>
				<span class="scan-glyph" aria-hidden="true"></span>
				<input id="w-countscan" autocomplete="off"
				       placeholder="Scan each piece \u2014 the IMEI on a handset, or the barcode on a box">
				<span class="imei-tally" id="w-scan-tally">0</span>
			</div>
			<div class="imei-flash" id="w-scan-flash" hidden></div>
			${linesMarkup("Counted", true)}`,
			"Submit adjustment",
			async () => {
				const counted = countedLines();
				if (!counted.length) throw new Error("Add at least one item to count.");
				const result = await A3.call("a3_retail.api.stock_control.adjust_stock", {
					payload: {
						warehouse: $("w-warehouse").value,
						// A stock take happens on the shop floor and reaches the
						// screen afterwards. Dated today, a count taken on Sunday
						// also sits ahead of Monday's sales in the ledger.
						date: $("w-date").value,
						reason: $("w-reason").value.trim(),
						items: counted,
						// Carrying on with one that was put aside.
						name: state.hold || null,
					},
				});
				const gone = (result.retired || []).length;
				toast(`${result.adjustment} submitted \u2014 ${counted.length} line`
					+ `${counted.length === 1 ? "" : "s"} (${money(result.difference)})`
					+ (gone ? `, ${gone} IMEI${gone === 1 ? "" : "s"} marked inactive` : "")
					+ ".", "ok");
				loadStock();
				loadKpis();
				loadTab("adjustments");
			});

		setTimeout(() => {
			// Put aside rather than posted. Offered only here.
			const holdBtn = $("work-hold");
			if (holdBtn) {
				holdBtn.hidden = false;
				holdBtn.onclick = async () => {
					const counted = countedLines();
					if (!counted.length) { say("Nothing counted yet.", "warn"); return; }
					holdBtn.disabled = true;
					try {
						const out = await A3.call(
							"a3_retail.api.stock_control.adjust_stock", {
								payload: {
									warehouse: $("w-warehouse").value,
									date: $("w-date").value,
									reason: $("w-reason").value.trim(),
									kind: $("w-kind") ? $("w-kind").value : "count",
									items: counted,
									draft: 1,
									name: state.hold || null,
								},
							});
						// Held once, the same count is updated from then on
						// rather than left behind as a second draft.
						state.hold = out.adjustment;
						say(`Held as ${out.adjustment}. Nothing has been posted.`, "ok");
						loadTab("adjustments");
					} catch (error) {
						say(error.message || "Could not hold the count.", "warn");
					} finally {
						holdBtn.disabled = false;
					}
				};
			}

			// Carrying on with one that was put aside.
			if (held) {
				state.hold = held.name;
				if ($("w-warehouse")) $("w-warehouse").value = held.warehouse;
				if ($("w-date")) $("w-date").value = held.date;
				if ($("w-reason")) $("w-reason").value = held.reason || "";
			}

			const kind = $("w-kind");
			const note = $("w-kind-note");
			const row = $("w-scan-row");
			const box = $("w-countscan");
			if (!kind) return;

			let restoring = !!held;
			const applyKind = () => {
				workSerialMode = kind.value;      // "count" or "scan"
				const scanning = kind.value === "scan";
				if (row) row.hidden = !scanning;
				if (note) {
					note.textContent = scanning
						? "Nothing is counted until it is scanned. Anything you do not "
						  + "scan is treated as not on the shelf."
						: "Every IMEI the system believes is here starts ticked. Untick "
						  + "what is missing, or type the counted quantity.";
				}
				// The two start from opposite ends, so switching has to clear
				// what the other one filled in — a half-ticked list carried into
				// a scan would count handsets nobody looked at. A count being
				// carried on with is the exception: it is restored once, on the
				// first pass, and only wiped if the kind is changed afterwards.
				if (restoring && held) {
					workLines = held.items.map((row) => ({
						item_code: row.item_code,
						qty: Number(row.counted) || 0,
						rate: Number(row.rate) || 0,
						serials: (row.serials || []).length ? row.serials.slice() : null,
						picked: (row.serials || []).slice(),
						loaded_for: row.item_code,
					}));
					if (!workLines.length) {
						workLines = [{ item_code: "", qty: 0, serials: null, picked: [] }];
					}
				} else {
					workLines = [{ item_code: "", qty: scanning ? 0 : 1,
					               serials: null, picked: [] }];
				}
				restoring = false;
				paintLines();
				const tally = $("w-scan-tally");
				if (tally) tally.textContent = "0";
				const flash = $("w-scan-flash");
				if (flash) flash.hidden = true;
				if (scanning && box) box.focus();
			};

			kind.addEventListener("change", applyKind);
			if (held && held.kind) kind.value = held.kind;
			applyKind();

			// The gun sends the digits then Enter, so this fires once a piece.
			if (box) {
				box.addEventListener("keydown", (event) => {
					if (event.key !== "Enter") return;
					event.preventDefault();
					const code = box.value;
					box.value = "";
					scanIntoCount(code);
				});
			}
		}, 0);

		// The lines search the shelf being counted, so changing the warehouse
		// has to re-point them: a reconciliation sets a figure, and an item the
		// warehouse does not hold is how stock gets conjured out of a typo.
		setTimeout(() => {
			const picker = $("w-warehouse");
			if (picker) picker.addEventListener("change", () => paintLines());
		}, 0);
	}

	/**
	 * Bringing a catalogue in from a spreadsheet.
	 *
	 * A shop changing systems has its items in a file already, and typing four
	 * hundred of them in one at a time is how a migration stalls. Nothing is
	 * written until the person has seen what would happen: the sheet is read,
	 * every row checked, and the result shown as a list before a single item is
	 * made. A bad row holds up itself and nothing else, because four hundred
	 * rows always contain a few.
	 */
	let importState = { file: null, sheet: "", preview: null, spec: null };

	async function openImport() {
		importState = { file: null, sheet: "", preview: null, spec: null };
		try {
			importState.spec = await A3.call("a3_retail.api.item_import.spec");
		} catch (error) {
			return toast(error.message || "Could not open the importer.", "error");
		}
		const spec = importState.spec;
		const stores = (state.boot.warehouses || []).map((warehouse) =>
			`<option value="${esc(warehouse)}">${esc(warehouse)}</option>`).join("");

		openWork("Import items",
			"A spreadsheet of items, checked before anything is added. "
			+ `Up to ${spec.row_limit} at a time.`,
			`<div class="imp">
				<div class="imp-start">
					<button class="btn btn-quiet" id="imp-template" type="button">
						Download the template</button>
					<span class="imp-or">then</span>
					<label class="btn btn-outline imp-pick">
						<input type="file" id="imp-file" accept=".xlsx,.xls,.csv,.tsv" hidden>
						Choose a file</label>
					<span class="imp-chosen" id="imp-chosen">No file chosen</span>
				</div>
				<details class="imp-sheet">
					<summary>…or read it straight from a Google Sheet</summary>
					<div class="imp-sheet-row">
						<input id="imp-url" placeholder="https://docs.google.com/spreadsheets/d/…">
						<button class="btn btn-quiet" id="imp-read" type="button">Read it</button>
					</div>
					<p class="muted">The sheet has to be shared as “Anyone with the link”.</p>
				</details>
				${spec.can_open_stock ? `<label class="field imp-store">
					<span>Opening stock goes into</span>
					<select id="imp-store">${stores}</select></label>` : ""}
				<div id="imp-result"></div>
				<details class="imp-help">
					<summary>What the columns mean</summary>
					<table class="imp-cols"><tbody>${spec.columns.map((column) => `
						<tr><td><b>${esc(column.label)}</b>${
							column.required ? ' <span class="req">*</span>' : ""}</td>
						<td>${esc(column.help || "")}</td></tr>`).join("")}</tbody></table>
					<p class="muted">Headings are matched loosely — “Sales Price”, “MRP” and
						“Price” all mean the same column.</p>
				</details>
			</div>`,
			"Import",
			async () => {
				if (!importState.preview || !importState.preview.ready) {
					throw new Error("Nothing is ready to import yet.");
				}
				const store = $("imp-store");
				const result = await A3.call("a3_retail.api.item_import.commit", {
					file_url: importState.file || null,
					sheet_url: importState.sheet || null,
					warehouse: store ? store.value : null,
				});
				toast(`${result.made} item${result.made === 1 ? "" : "s"} added`
					+ (result.failed ? `, ${result.failed} could not be.` : "."),
					result.failed ? "warn" : "ok");
				loadAll();
			});

		// Nothing has been read yet, so there is nothing to import yet.
		$("work-go").disabled = true;

		$("imp-template").addEventListener("click", async () => {
			try {
				const url = await A3.call("a3_retail.api.item_import.template");
				window.open(url, "_blank");
			} catch (error) {
				say(error.message || "Could not build the template.", "error");
			}
		});
		$("imp-file").addEventListener("change", async (event) => {
			const file = event.target.files[0];
			if (!file) return;
			$("imp-chosen").textContent = file.name;
			await readSheet(file, "");
		});
		$("imp-read").addEventListener("click", () => readSheet(null, $("imp-url").value.trim()));
	}

	/** Upload if it is a file, then show what the sheet would do. */
	async function readSheet(file, sheetUrl) {
		const panel = $("imp-result");
		panel.innerHTML = '<p class="muted">Reading the sheet…</p>';
		importState.preview = null;
		$("work-go").disabled = true;
		say("");

		try {
			if (file) {
				const body = new FormData();
				body.append("file", file, file.name);
				body.append("is_private", "1");
				const response = await fetch("/api/method/upload_file", {
					method: "POST",
					headers: { "X-Frappe-CSRF-Token": A3.csrfToken() },
					body,
				});
				const payload = await response.json();
				if (!response.ok) throw new Error(payload.exception || "Could not upload that file.");
				importState.file = payload.message.file_url;
				importState.sheet = "";
			} else {
				if (!sheetUrl) throw new Error("Paste the sheet's link first.");
				importState.sheet = sheetUrl;
				importState.file = null;
			}

			importState.preview = await A3.call("a3_retail.api.item_import.preview", {
				file_url: importState.file || null,
				sheet_url: importState.sheet || null,
			});
			paintPreview();
		} catch (error) {
			importState.preview = null;
			panel.innerHTML = `<p class="imp-bad">${esc(error.message || "Could not read that sheet.")}</p>`;
		}
	}

	function paintPreview() {
		const got = importState.preview;
		const bad = got.rows.filter((row) => !row.ok);
		const panel = $("imp-result");

		panel.innerHTML = `
			<div class="imp-tally">
				<span class="imp-ok">${got.ready} ready</span>
				${got.blocked ? `<span class="imp-no">${got.blocked} to fix</span>` : ""}
				${got.opening ? `<span class="imp-note">${got.opening} with opening stock</span>` : ""}
				${got.blocked ? `<button class="link" id="imp-problems" type="button"
					>Download the rows to fix</button>` : ""}
			</div>
			${got.opening_note ? `<p class="imp-warn">${esc(got.opening_note)}</p>` : ""}
			${got.ignored.length ? `<p class="muted">Columns ignored: ${
				got.ignored.map(esc).join(", ")}.</p>` : ""}
			${bad.length ? `
			<div class="imp-rows">
				<table class="imp-table"><thead><tr>
					<th>Row</th><th>Item</th><th>What is wrong</th>
				</tr></thead><tbody>${bad.slice(0, 200).map((row) => `
					<tr><td class="imp-rowno">${row.row}</td>
						<td>${esc(row.item_name) || '<span class="muted">—</span>'}</td>
						<td class="imp-why">${row.problems.map(esc).join(" · ")}</td></tr>`).join("")}
				</tbody></table>
				${bad.length > 200 ? `<p class="muted">…and ${bad.length - 200} more.</p>` : ""}
			</div>` : '<p class="imp-clean">Every row is ready.</p>'}`;

		const download = $("imp-problems");
		if (download) download.addEventListener("click", async () => {
			try {
				const url = await A3.call("a3_retail.api.item_import.problem_sheet", {
					file_url: importState.file || null,
					sheet_url: importState.sheet || null,
				});
				window.open(url, "_blank");
			} catch (error) {
				say(error.message || "Could not build that file.", "error");
			}
		});

		$("work-go").textContent = got.ready ? `Import ${got.ready} item${
			got.ready === 1 ? "" : "s"}` : "Nothing to import";
		$("work-go").disabled = !got.ready;
	}

	function openNewItem() {
		// Typable, not picked: the category or the make of the thing in the
		// rep's hand is routinely one the catalogue has never carried, and the
		// list is 160 entries long to walk. A `datalist` searches on any part of
		// the name and still takes an answer that is not in it — the server
		// matches an existing one however it was typed, so this does not become
		// Samsung beside SAMSUNG.
		const groups = (state.boot.item_groups || []).map((group) =>
			`<option value="${esc(group)}"></option>`).join("");
		const brands = (state.boot.brands || []).map((brand) =>
			`<option value="${esc(brand)}"></option>`).join("");
		const uoms = (state.boot.uoms || ["Nos"]).map((uom) =>
			`<option value="${esc(uom)}"${uom === "Nos" ? " selected" : ""}>${esc(uom)}</option>`)
			.join("");
		const warehouses = (state.boot.warehouses || []).map((warehouse) =>
			`<option value="${esc(warehouse)}">${esc(warehouse)}</option>`).join("");

		openWork("New item",
			"Adds to the catalogue for every branch, so check it is not already there. "
			+ "Leave the opening quantity at zero if the stock has not arrived yet.",
			`<div class="field-grid">
				<label class="field"><span>Item name</span>
					<input id="w-name" placeholder="What it is called on the shelf"></label>
				<label class="field"><span>Item code</span>
					<input id="w-code" placeholder="Left blank, the name is used"></label>
			</div>
			<div class="field-grid three">
				<label class="field"><span>Item group</span>
					<input id="w-group" list="w-group-list" autocomplete="off"
					       placeholder="Type or pick the category">
					<datalist id="w-group-list">${groups}</datalist></label>
				<label class="field"><span>Brand</span>
					<input id="w-brand" list="w-brand-list" autocomplete="off"
					       placeholder="Type or pick the make">
					<datalist id="w-brand-list">${brands}</datalist></label>
				<label class="field"><span>Unit</span>
					<select id="w-uom">${uoms}</select></label>
			</div>
			<div class="field-grid three">
				<label class="field"><span>HSN code</span>
					<input id="w-hsn" placeholder="Ask accounts"></label>
				<label class="field"><span>Selling price</span>
					<input id="w-sell" type="number" min="0" step="1" placeholder="0"></label>
				<label class="field"><span>Cost per piece</span>
					<input id="w-cost" type="number" min="0" step="1" placeholder="0"></label>
			</div>
			<div class="field-grid three">
				<label class="field"><span>Opening quantity</span>
					<input id="w-qty" type="number" min="0" step="1" value="0"></label>
				<label class="field"><span>Into warehouse</span>
					<select id="w-warehouse">${warehouses}</select></label>
				<label class="field"><span>Barcode</span>
					<input id="w-barcode" placeholder="Optional"></label>
			</div>
			<label class="field check">
				<input id="w-serial" type="checkbox">
				<span>Track each piece by IMEI or serial number</span></label>`,
			"Add item",
			async () => {
				const name = $("w-name").value.trim();
				if (!name) throw new Error("Give the item a name.");
				// The box was a list that was never empty; typed into, it can be.
				if (!$("w-group").value.trim()) {
					throw new Error("Say which category this item belongs in.");
				}
				const qty = Number($("w-qty").value) || 0;
				const cost = Number($("w-cost").value) || 0;
				const sell = Number($("w-sell").value) || 0;
				if (qty > 0 && !cost && !sell) {
					throw new Error("Opening stock needs a cost per piece, so the stock has a value.");
				}

				const result = await A3.call("a3_retail.api.stock_control.create_item", {
					payload: {
						item_name: name,
						item_code: $("w-code").value.trim(),
						item_group: $("w-group").value.trim(),
						brand: $("w-brand").value.trim(),
						uom: $("w-uom").value,
						hsn_code: $("w-hsn").value.trim(),
						selling_rate: sell,
						purchase_rate: cost,
						opening_qty: qty,
						warehouse: $("w-warehouse").value,
						barcode: $("w-barcode").value.trim(),
						has_serial: $("w-serial").checked ? 1 : 0,
					},
				});
				toast(result.opening_qty
					? `${result.item_code} added with ${result.opening_qty} in stock.`
					: `${result.item_code} added to the catalogue.`, "ok");
				loadStock();
				loadKpis();
			});
	}

	async function openReceive(request) {
		const data = await A3.call("a3_retail.api.stock_control.tab", { name: "receipts" });
		const row = (data.rows || []).find((entry) => entry.name === request);
		if (!row) return toast("That transfer is no longer waiting to be received.", "error");

		openWork("Receive stock",
			`${row.name} from ${row.party} · dispatched ${row.date || "—"}`,
			`<table class="bill-table">
				<thead><tr><th>Item</th><th class="num">Sent</th><th class="num">Received</th></tr></thead>
				<tbody>${row.items.map((item, index) => `<tr>
					<td>${esc(item.item_name || item.item_code)}
						<small>${esc(item.item_code)}</small></td>
					<td class="num">${qty(item.qty)}</td>
					<td class="num"><input class="rate" type="number" min="0" step="1"
						data-item="${esc(item.item_code)}" value="${item.qty}"></td>
				</tr>`).join("")}</tbody>
			</table>
			<label class="field"><span>Reason, if anything is short</span>
				<input id="w-reason" placeholder="Damaged in transit, short packed…"></label>`,
			"Confirm receipt",
			async () => {
				const received = {};
				document.querySelectorAll("#work-body [data-item]").forEach((node) => {
					received[node.dataset.item] = Number(node.value) || 0;
				});
				const result = await A3.call("a3_retail.api.stock_control.receive_request", {
					request, received, reason: $("w-reason").value.trim() || null,
				});
				toast(result.short.length
					? `Received short — ${result.stock_entry} posted for what arrived.`
					: `Received — ${result.stock_entry} posted.`, "ok");
				loadTab("receipts");
				loadStock();
				loadKpis();
				loadSide();
			});
	}

	async function approve(request) {
		openWork(`Approve ${request.name}`,
			`${request.party} asked for these. The quantities you approve are what will move.`,
			`<table class="bill-table">
				<thead><tr><th>Item</th><th class="num">Asked</th><th class="num">Here</th>
					<th class="num">Approve</th></tr></thead>
				<tbody>${request.items.map((item) => `<tr>
					<td>${esc(item.item_name || item.item_code)}</td>
					<td class="num">${qty(item.qty)}</td>
					<td class="num ${item.available < item.qty ? "warn-red" : ""}">${
						qty(item.available)}</td>
					<td class="num"><input class="rate" type="number" min="0" step="1"
						data-item="${esc(item.item_code)}"
						value="${Math.min(item.qty, item.available)}"></td>
				</tr>`).join("")}</tbody>
			</table>`,
			"Approve",
			async () => {
				const quantities = {};
				document.querySelectorAll("#work-body [data-item]").forEach((node) => {
					quantities[node.dataset.item] = Number(node.value) || 0;
				});
				await A3.call("a3_retail.api.stock_control.approve_request",
					{ request: request.name, qty_by_item: quantities });
				toast(`${request.name} approved — dispatch it from Transfers.`, "ok");
				loadTab("requests");
				loadKpis();
			});
	}

	function reject(request) {
		openWork(`Reject ${request.name}`,
			`${request.party} asked for stock this branch cannot spare. Say why.`,
			'<label class="field"><span>Reason</span><input id="w-reason"></label>',
			"Reject",
			async () => {
				await A3.call("a3_retail.api.stock_control.reject_request",
					{ request: request.name, reason: $("w-reason").value.trim() });
				toast(`${request.name} rejected.`, "ok");
				loadTab("requests");
				loadKpis();
			});
	}

	async function dispatch(request) {
		try {
			const result = await A3.call("a3_retail.api.stock_control.dispatch_request", { request });
			toast(`Dispatched — ${result.stock_entry} posted to transit.`, "ok");
			loadTab("transfers");
			loadStock();
			loadKpis();
		} catch (error) {
			toast(error.message, "error");
		}
	}

	// --------------------------------------------------------------- start
	let searchTimer;
	async function start(options) {
		state.branch = options.branch;
		state.boot = await A3.call("a3_retail.api.stock_control.bootstrap", {});
		// Every warehouse in the chain, so a move or a request can name any of
		// them rather than only this branch's own shelves.
		state.network = await A3.call("a3_retail.api.stock_control.network_warehouses", {})
			.catch(() => (state.boot.warehouses || []).map((w) => ({ warehouse: w, label: w })));

		$("item-group").innerHTML += state.boot.item_groups.map((group) =>
			`<option value="${esc(group)}">${esc(group)}</option>`).join("");
		$("brand").innerHTML += state.boot.brands.map((brand) =>
			`<option value="${esc(brand)}">${esc(brand)}</option>`).join("");
		$("warehouse").innerHTML += state.boot.warehouses.map((warehouse) =>
			`<option value="${esc(warehouse)}">${esc(warehouse)}</option>`).join("");

		// Not every counter does every one of these, and the matrix in
		// `setup/permissions.py` decides which. A button that is going to be
		// refused is worse than no button: it is offered, the dialog is filled
		// in, and the refusal lands after the work — so each one is shown only
		// to whoever can actually finish it.
		const can = state.boot.can || {};
		const ALLOWED = {
			"new-item": "create_item", "request": "request", "procure": "procure",
			"move": "transfer", "adjust": "adjust", "import": "create_item",
			"damage": "transfer", "goods-in": "receive", "buy-used": "receive",
		};
		document.querySelectorAll("[data-do]").forEach((node) => {
			const needs = ALLOWED[node.dataset.do];
			if (needs) node.hidden = !can[needs];
		});

		$("q").addEventListener("input", () => {
			clearTimeout(searchTimer);
			searchTimer = setTimeout(() => {
				state.filters.query = $("q").value.trim();
				loadStock(1);
				loadKpis();
			}, 220);
		});
		[["item-group", "item_group"], ["brand", "brand"], ["warehouse", "warehouse"],
		 ["status", "status"], ["kind", "kind"]].forEach(([id, key]) => {
			$(id).addEventListener("change", () => {
				state.filters[key] = $(id).value;
				loadStock(1);
				loadKpis();
			});
		});
		$("clear").addEventListener("click", () => {
			// Clearing the boxes keeps whichever shelf is being looked at.
			state.filters = { view: state.filters.view || "" };
			["q", "item-group", "brand", "warehouse"].forEach((id) => { $(id).value = ""; });
			$("status").value = "all";
			$("kind").value = "all";
			loadStock(1);
			loadKpis();
		});
		$("warranty-btn").addEventListener("click", () =>
			showWarranty(state.filters.view !== "warranty"));

		$("tabs").addEventListener("click", (event) => {
			const tab = event.target.closest(".tab");
			if (!tab) return;
			$("tabs").querySelectorAll(".tab").forEach((t) => t.classList.remove("is-active"));
			tab.classList.add("is-active");
			loadTab(tab.dataset.tab);
		});

		document.querySelectorAll("[data-do]").forEach((node) => {
			node.addEventListener("click", () => {
				const what = node.dataset.do;
				if (what === "request") return openRequest(null);
				if (what === "procure") return openProcure(null);
				if (what === "move") return openMove();
				if (what === "damage") return openDamage();
				if (what === "goods-in") return openGoodsIn();
				if (what === "buy-used") return openBuyUsed();
				if (what === "adjust") return openAdjust();
				if (what === "new-item") return openNewItem();
				if (what === "import") return openImport();
				if (what === "receive") {
					state.tab = "receipts";
					$("tabs").querySelectorAll(".tab").forEach((t) =>
						t.classList.toggle("is-active", t.dataset.tab === "receipts"));
					return loadTab("receipts");
				}
			});
		});

		$("work-go").addEventListener("click", async () => {
			if (!state.work) return;
			$("work-go").disabled = true;
			say("Working…");
			try {
				await state.work();
				$("work-modal").hidden = true;
			} catch (error) {
				say(error.message, "error");
			} finally {
				$("work-go").disabled = false;
			}
		});
		$("refresh").addEventListener("click", () => { loadAll(); toast("Refreshed."); });

		$("item-save").addEventListener("click", saveItem);
		$("item-delete").addEventListener("click", deleteItem);
		$("network-views").addEventListener("click", (event) => {
			const button = event.target.closest("[data-view]");
			if (button) showNetworkView(button.dataset.view);
		});
		document.querySelectorAll("[data-close]").forEach((node) => {
			node.addEventListener("click", () => { node.closest(".modal").hidden = true; });
		});
		document.addEventListener("keydown", (event) => {
			if (event.key === "Escape") {
				document.querySelectorAll(".modal").forEach((m) => { m.hidden = true; });
			}
		});

		loadAll();
	}

	return { start, state };
})();
