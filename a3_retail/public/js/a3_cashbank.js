// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
/**
 * Cash and bank, for one branch.
 *
 * The closing-time question: how much is in the drawer, how much reached the
 * bank, and what moved today. Every figure is this branch's own — the company
 * balance belongs to head office and would tell a cashier nothing useful.
 */
(function () {
	const $ = (id) => document.getElementById(id);
	const money = (v) =>
		"₹" + new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2,
			maximumFractionDigits: 2 }).format(v || 0);

	function esc(v) {
		// `"` and `'` as well, not just the tag characters: almost every use of
		// this is inside an attribute, and a name like `APPLE IPAD A16 "11"`
		// would otherwise close the attribute at its first inner quote and the
		// rest of the name would be parsed as stray attributes.
		return String(v == null ? "" : v)
			.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
	}

	const state = { branch: "", accounts: [], saving: false };

	function say(text, kind) {
		const toast = $("toast");
		toast.textContent = text || "";
		toast.className = "toast" + (kind ? " " + kind : "");
		toast.hidden = !text;
		if (text) setTimeout(() => { toast.hidden = true; }, 4500);
	}

	// ------------------------------------------------------------- balances
	// The filter icon over this list, and the window it is currently asking
	// for. Mounted on first load so the button exists before anyone can press it.
	let sheet = null;

	async function load() {
		if (!sheet) {
			sheet = A3.filterSheet(document.getElementById("list-head"), {
				label: "Filter", search: "Voucher no, account, or what it was for",
				onApply: () => load(),
			});
		}
		try {
			// Every section on this page answers for the same branch, so it
			// is asked once and passed to both.
			const branch = $("filter-branch").value || null;
			const [sums, txns] = await Promise.all([
				A3.call("a3_retail.api.cashbank.summary", { branch }),
				A3.call("a3_retail.api.cashbank.transactions",
					{ limit: 50, account: $("filter-account").value || null,
					  filters: sheet ? sheet.get() : {}, branch }),
			]);
			state.accounts = [...(sums.cash || []), ...(sums.banks || [])];
			paintTiles(sums);
			paintAccounts(sums);
			paintRows(txns.rows || [], txns.totals);
			fillPickers(sums);
		} catch (error) {
			$("accounts").innerHTML =
				`<p class="muted">${esc(error.message || "Could not load cash and bank.")}</p>`;
		}
	}

	function paintTiles(sums) {
		$("tiles").innerHTML = `
			<div class="ctile"><span class="ctile-label">In the drawer</span>
				<strong class="ctile-value">${money(sums.cash_total)}</strong></div>
			<div class="ctile"><span class="ctile-label">At the bank</span>
				<strong class="ctile-value">${money(sums.bank_total)}</strong></div>
			<div class="ctile"><span class="ctile-label">Held by this branch</span>
				<strong class="ctile-value">${money(sums.total)}</strong></div>`;
	}

	function paintAccounts(sums) {
		const row = (a, kind) => `
			<tr>
				<td>${esc(a.label)}</td>
				<td><span class="pill">${kind}</span></td>
				<td class="num">${money(a.balance)}</td>
			</tr>`;
		const cash = (sums.cash || []).map((a) => row(a, "Cash")).join("");
		const banks = (sums.banks || []).map((a) => row(a, "Bank")).join("");
		$("accounts").innerHTML = (cash || banks)
			? `<table class="bill-table">
					<thead><tr><th>Account</th><th>Type</th><th class="num">This branch</th></tr></thead>
					<tbody>${cash}${banks}</tbody>
				</table>
				<p class="muted">Balances count only what this branch banked or took in.</p>`
			: '<p class="muted">No cash or bank account is set up for this company yet.</p>';
	}

	function paintRows(rows, totals) {
		if (!rows.length) {
			$("rows").innerHTML = '<p class="muted">Nothing has moved yet.</p>';
			return;
		}
		// Totals come from the server over the whole window, not from the rows
		// on screen — the list stops at 50, the closing count does not.
		const sums = totals || { in: 0, out: 0, net: 0, entries: rows.length };
		// The difference sits under whichever side is ahead: more came in, or
		// more went out.
		const net = sums.net || 0;
		$("rows").innerHTML = `
			<table class="bill-table cash-moves">
				<thead><tr>
					<th>Date</th><th>Account</th><th>Document</th><th>Detail</th>
					<th class="num">In</th><th class="num">Out</th>
				</tr></thead>
				<tbody>${rows.map((r) => `
					<tr>
						<td>${esc(r.posting_date)}</td>
						<td>${esc(r.account_name)}</td>
						<td>${esc(r.voucher_no)}</td>
						<td>${esc((r.remarks || r.against || "").slice(0, 60))}</td>
						<td class="num">${r.debit ? money(r.debit) : "—"}</td>
						<td class="num">${r.credit ? money(r.credit) : "—"}</td>
					</tr>`).join("")}
				</tbody>
				<tfoot>
					<tr>
						<td colspan="4">Total</td>
						<td class="num">${money(sums.in)}</td>
						<td class="num">${money(sums.out)}</td>
					</tr>
					<tr>
						<td colspan="4">Difference</td>
						<td class="num${net > 0 ? " is-in" : ""}">${net > 0 ? money(net) : "—"}</td>
						<td class="num${net < 0 ? " is-out" : ""}">${net < 0 ? money(-net) : "—"}</td>
					</tr>
				</tfoot>
			</table>
			${sums.entries > rows.length
				? `<p class="muted">Showing the latest ${rows.length} of ${sums.entries} entries. `
					+ `The totals cover all ${sums.entries}.</p>`
				: ""}`;
	}

	function fillPickers(sums) {
		const options = (list) => list
			.map((a) => `<option value="${esc(a.account)}">${esc(a.label)}</option>`).join("");
		// Cash goes to the bank, so the drawer is the natural source and a bank
		// account the natural destination — but neither list is locked down, since
		// a branch may also move money the other way to float the till.
		$("d-from").innerHTML = options(state.accounts);
		$("d-to").innerHTML = options(state.accounts);
		if ((sums.cash || []).length) $("d-from").value = sums.cash[0].account;
		if ((sums.banks || []).length) $("d-to").value = sums.banks[0].account;

		const keep = $("filter-account").value;
		$("filter-account").innerHTML = '<option value="">All accounts</option>'
			+ options(state.accounts);
		$("filter-account").value = keep;
	}

	// ------------------------------------------------------------- the deposit
	function open() {
		$("d-amount").value = "";
		$("d-note").value = "";
		$("d-date").value = new Date().toISOString().slice(0, 10);
		$("d-msg").textContent = "";
		$("deposit-modal").hidden = false;
	}

	const close = () => { $("deposit-modal").hidden = true; };

	async function save() {
		if (state.saving) return;
		const amount = Number($("d-amount").value) || 0;
		if (amount <= 0) {
			$("d-msg").textContent = "Enter how much was banked.";
			$("d-msg").className = "msg error";
			return;
		}
		state.saving = true;
		$("d-save").disabled = true;
		try {
			const result = await A3.call("a3_retail.api.cashbank.deposit", {
				payload: {
					amount,
					from_account: $("d-from").value,
					to_account: $("d-to").value,
					date: $("d-date").value,
					note: $("d-note").value.trim(),
				},
			});
			say(`${money(result.amount)} moved from ${result.from} into ${result.to}.`, "ok");
			close();
			load();
		} catch (error) {
			$("d-msg").textContent = error.message || "Could not record it.";
			$("d-msg").className = "msg error";
		} finally {
			state.saving = false;
			$("d-save").disabled = false;
		}
	}

	/** The branches this person may look at.
	 *
	 *  The same list the picker at the top of every screen uses, so a till
	 *  granted another counter sees it here too and nobody maintains two
	 *  ideas of who may see what.
	 */
	async function fillBranches() {
		let ctx;
		try {
			ctx = await A3.call("a3_retail.api.staff.session_context");
		} catch (error) {
			return;                       // the page still works for one branch
		}
		const branches = (ctx && ctx.branches) || [];
		if (branches.length < 2) return;  // nothing to choose between

		$("filter-branch").innerHTML = branches.map((name) =>
			`<option value="${esc(name)}"${name === state.branch ? " selected" : ""}>${
				esc(name)}</option>`).join("");
		$("branch-row").hidden = false;
		$("filter-branch").addEventListener("change", () => {
			markWhoseMoney();
			load();
		});
		markWhoseMoney();
	}

	/** Banking cash moves real money, so it happens at the branch the person
	 *  is actually working — not at one they are merely reading. */
	function markWhoseMoney() {
		const showing = $("filter-branch").value || state.branch;
		const mine = showing === state.branch;
		const button = $("new-deposit");
		button.disabled = !mine;
		button.title = mine ? ""
			: "You are looking at " + showing + ". Switch to it at the top of "
			  + "the screen to bank its cash.";
		$("branch-note").textContent = mine
			? ""
			: "Looking at " + showing + " — figures only, no banking from here.";
	}

	function start(options) {
		state.branch = options.branch;
		fillBranches();
		$("new-deposit").addEventListener("click", open);
		$("d-cancel").addEventListener("click", close);
		$("d-save").addEventListener("click", save);
		$("refresh").addEventListener("click", load);
		$("filter-account").addEventListener("change", load);
		load();
	}

	window.CASHBANK = { start };
})();
