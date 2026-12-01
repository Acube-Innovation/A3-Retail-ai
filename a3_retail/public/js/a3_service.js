// Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
/**
 * The service counter.
 *
 * Three steps live on one screen — book the device in, bill the repair, hand it
 * back — because that is how a reception counter works: the same customer walks
 * up three times and the person behind the desk should not have to go looking
 * for a different page each time.
 *
 * Every total here is a preview. The Service Job Card prices the repair, decides
 * what warranty covers and owns the status transitions.
 */

window.SVC = (function () {
	const state = {
		branch: "", step: "booking", jobCard: null, status: "Booking",
		customer: null, device: null, serviceTypes: ["general"], priority: "Normal",
		leadSource: "Walk-in", lines: [], issues: [], issueTypes: [], technicians: [], types: [],
		signed: false, photos: [], newCustomer: false,
		brands: [], models: [], canAddModel: false,
		requirePhotos: false, minPhotos: 1,
		// Whether the sticker prints itself when a booking is saved. Off
		// until the till is set up for it, so a counter that has not
		// configured a label printer never has a job fired at a guess.
		autoLabel: true,
	};
	const $ = (id) => document.getElementById(id);
	const money = (value) =>
		"₹" + new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
			.format(value || 0);

	function esc(value) {
		// `"` and `'` as well, not just the tag characters: almost every use of
		// this is inside an attribute, and a name like `APPLE IPAD A16 "11"`
		// would otherwise close the attribute at its first inner quote and the
		// rest of the name would be parsed as stray attributes.
		return String(value == null ? "" : value)
			.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
	}

	/**
	 * Tell the counter something.
	 *
	 * A booking is refused for good reasons — a discount with no reason on it, a
	 * device already on the bench, a promise for a day that has gone. Those used
	 * to land as small red type under the Save button, where a busy counter
	 * never saw them; so anything that stops a booking is also raised as an
	 * alert in the middle of the screen, with a heading that names the problem.
	 */
	function say(text, kind, title) {
		const box = $("svc-msg");
		const message = A3.plain ? A3.plain(text) : text || "";
		box.textContent = message;
		box.className = "msg" + (kind ? " " + kind : "");
		if (kind === "error" && message) alert(message, title);
		return message;
	}

	function alert(text, title) {
		if (A3.toast) return A3.toast(text, "error", title || "");
		window.console.warn(text);
	}

	/** Refuse to go on, and put the cursor where the answer goes. */
	function stop(text, title, focusId) {
		if (focusId && $(focusId)) {
			$(focusId).focus();
			if ($(focusId).scrollIntoView) {
				$(focusId).scrollIntoView({ block: "center", behavior: "smooth" });
			}
		}
		say(text, "error", title);
		return false;
	}

	// ------------------------------------------------------------- device
	async function lookupDevice(code) {
		if (!code) return;
		try {
			const found = await A3.call("a3_retail.api.service_pos.device", { code });
			if (!found) return say("Nothing found for " + code + ".", "error");
			// A scanned sticker is a repair already booked in, and what the
			// counter wants next is that repair's own page — where its stage,
			// its parts and its hand-over live — not a fresh booking screen
			// with the device poured back into it.
			if (found.job_card) {
				say("Opening " + found.job_card + "…");
				window.location = "/retail/booking?name=" + encodeURIComponent(found.job_card);
				return;
			}
			state.device = found;
			if (!found.known) state.device.imei_1 = found.imei_1 || code;
			paintDevice();
			say(found.known ? "" : "Not a handset we sold — name the make and model below.");
		} catch (error) {
			say(error.message, "error", error.title);
		}
	}

	function paintDevice() {
		const box = $("device-card");
		// The form writes straight into `state.device`, so there has to be one
		// before it is drawn. Handing it a throwaway object meant every make and
		// model the counter picked went nowhere, and saving asked for a model
		// that was already on the screen.
		if (!state.device) {
			state.device = { known: false, device_type: "Mobile", warranty_type: "Out of Warranty" };
		}
		const device = state.device;

		// The device answers the "Service Type" question, not the counter.
		if (device.warranty_type && $("warranty-type")) {
			$("warranty-type").value = device.warranty_type;
			paintTotals();
		}

		if (!device.known) return paintDeviceForm(box, device);
		paintDeviceFacts(box, device);
	}

	/** A handset this shop sold: its own sale answers every question. */
	function paintDeviceFacts(box, device) {
		const out = device.warranty_type === "Out of Warranty";
		const rows = [
			["Device", device.device_name || device.device_model || "—"],
			["IMEI", device.imei_1 || "—"],
			["Model / Variant", device.device_model || "—"],
			["Warranty Status", device.warranty_type || "Out of Warranty"],
			["Purchase Date", device.purchase_date || "—"],
			["Accessories", device.accessories || "—"],
		];

		box.innerHTML = `
			<div class="device-photo">${device.image
				? `<img src="${esc(device.image)}" alt="">`
				: '<span class="thumb-fallback">?</span>'}</div>
			<dl class="device-facts">
				${rows.map(([label, value]) => `
					<dt>${esc(label)}</dt>
					<dd class="${label === "Warranty Status" ? (out ? "warn-red" : "warn-good") : ""}">
						${esc(value)}</dd>`).join("")}
			</dl>
			<div class="device-foot">
				${(device.history || []).length
					? `<button class="linkish" id="history">${device.history.length} earlier repair(s)</button>`
					: '<span class="device-none">No earlier repairs on this device.</span>'}
				<button class="linkish" id="edit-device">Not this device? Enter it by hand</button>
			</div>`;

		const history = $("history");
		if (history) {
			history.addEventListener("click", () => showList(
				"Earlier repairs on this device", "",
				device.history.map((row) => ({
					title: row.name + " · " + row.status,
					sub: row.complaint_description || "",
				}))));
		}
		$("edit-device").addEventListener("click", () => {
			state.device = { known: false, imei_1: device.imei_1, brand: device.brand,
			                 device_model: device.device_model,
			                 device_type: device.device_type || "Mobile",
			                 warranty_type: "Out of Warranty" };
			paintDevice();
		});
	}

	/** Anything else — a handset from another shop, or one bought online. The
	 *  counter types the IMEI and names the make and model itself. */
	/** How the phone is locked.
	 *
	 * A pattern is tapped rather than typed. Staff see the shape the customer
	 * draws, not a row of numbers, and translating one to the other at the
	 * counter is how a phone ends up on the bench that nobody can switch on.
	 * The dots are numbered the way every phone numbers them: 1 to 9, reading
	 * across the top row first.
	 */
	function wireLock(device) {
		const type = () => $("d-locktype").value;

		const show = () => {
			const kind = type();
			$("d-lockcode-field").hidden = !(kind === "PIN" || kind === "Password");
			$("d-pattern").hidden = kind !== "Pattern";
			state.device.lock_type = kind;
			if (kind === "None") state.device.lock_value = "";
		};

		$("d-locktype").addEventListener("change", () => {
			// Changing the kind drops whatever was recorded for the old one, so
			// a PIN cannot be filed as a pattern.
			state.device.lock_value = "";
			$("d-lockcode").value = "";
			paintPattern([]);
			show();
		});

		$("d-lockcode").addEventListener("input", () => {
			state.device.lock_value = $("d-lockcode").value.trim();
		});

		const dots = () => (state.device.lock_value || "")
			.split("-").filter((n) => n);

		function paintPattern(seq) {
			state.device.lock_value = seq.join("-");
			$("d-pattern-read").textContent = seq.length
				? seq.join(" → ") : "—";
			$("d-grid").querySelectorAll(".lock-dot").forEach((dot) => {
				const at = seq.indexOf(dot.dataset.n);
				dot.classList.toggle("is-on", at >= 0);
				dot.textContent = at >= 0 ? String(at + 1) : "";
			});
		}

		$("d-grid").addEventListener("click", (event) => {
			const dot = event.target.closest(".lock-dot");
			if (!dot) return;
			const seq = dots();
			// Tapping a dot twice takes it back off, because a mis-tap in the
			// middle of a pattern otherwise means starting over.
			const at = seq.indexOf(dot.dataset.n);
			if (at >= 0) seq.splice(at, 1);
			else seq.push(dot.dataset.n);
			paintPattern(seq);
		});

		$("d-pattern-clear").addEventListener("click", () => paintPattern([]));

		paintPattern(type() === "Pattern" ? dots() : []);
		show();
	}

	/** What goes on the job card: the kind and the code, as one readable line. */
	function lockCode(device) {
		const kind = device.lock_type || "None";
		const value = (device.lock_value || "").trim();
		if (kind === "None" || !value) return "";
		return `${kind}: ${value}`;
	}

	function paintDeviceForm(box, device) {
		const brands = state.brands || [];
		const lockType = device.lock_type || "None";
		const lockValue = device.lock_value || "";
		box.innerHTML = `
			<div class="device-form">
				<div class="device-form-head">
					<h3>Device</h3>
					<span class="device-hint">Scan the IMEI above to fill this in, or type it here.</span>
				</div>
				<label class="field"><span>IMEI / Serial</span>
					<input id="d-imei" inputmode="numeric" maxlength="15"
					       value="${esc(device.imei_1 || "")}" placeholder="15 digits"
					       ${device.imei_unreadable ? "disabled" : ""}></label>
				<label class="tickbox"><input type="checkbox" id="d-noimei"
					${device.imei_unreadable ? "checked" : ""}>
					<span>The device cannot show its IMEI</span></label>
				<label class="field" id="d-condition-field"
				       ${device.imei_unreadable ? "" : "hidden"}>
					<span>Describe the device</span>
					<input id="d-condition" value="${esc(device.condition || "")}"
					       placeholder="Colour, marks, what came with it"></label>
				<div class="field-grid">
					<label class="field"><span>Make</span>
						<input id="d-brand" list="d-brand-list" autocomplete="off"
						       value="${esc(device.brand || "")}"
						       placeholder="Type or pick the make">
						<datalist id="d-brand-list">${brands.map((brand) =>
							`<option value="${esc(brand)}"></option>`).join("")}</datalist></label>
					<label class="field"><span>Model / Variant</span>
						<input id="d-model" list="d-model-list" autocomplete="off"
						       placeholder="Type or pick the model">
						<datalist id="d-model-list"></datalist></label>
				</div>
				<div class="device-new" id="d-new" hidden>
					<span id="d-new-say"></span>
					<button type="button" class="btn btn-sm btn-primary" id="d-new-save">Save</button>
				</div>
				<div class="field-grid">
					<label class="field"><span>Screen lock</span>
						<select id="d-locktype">
							${["None", "PIN", "Password", "Pattern"].map((kind) =>
								`<option value="${kind}"${kind === lockType ? " selected" : ""}>${
									kind}</option>`).join("")}
						</select></label>
					<label class="field" id="d-lockcode-field"
					       ${lockType === "PIN" || lockType === "Password" ? "" : "hidden"}>
						<span>Code</span>
						<input id="d-lockcode" autocomplete="off"
						       value="${esc(lockValue)}" placeholder="As the customer gave it"></label>
				</div>
				<div class="lock-pattern" id="d-pattern"
				     ${lockType === "Pattern" ? "" : "hidden"}>
					<span class="lock-hint">Tap the dots in the order the customer draws them.</span>
					<div class="lock-grid" id="d-grid">
						${[1,2,3,4,5,6,7,8,9].map((n) =>
							`<button type="button" class="lock-dot" data-n="${n}"></button>`).join("")}
					</div>
					<div class="lock-read"><b id="d-pattern-read">—</b>
						<button type="button" class="linkish" id="d-pattern-clear">Start again</button>
					</div>
				</div>
				${state.canAddModel ? "" : `<div class="device-form-foot">
					<span class="device-none">Ask a manager to add a model that is not
						listed.</span>
				</div>`}
			</div>`;

		fillModels(device.brand, device.device_model);

		wireLock(device);

		$("d-imei").addEventListener("input", () => {
			state.device.imei_1 = $("d-imei").value.trim();
		});
		$("d-noimei").addEventListener("change", () => {
			const off = $("d-noimei").checked;
			state.device.imei_unreadable = off;
			if (off) state.device.imei_1 = "";
			$("d-imei").value = "";
			$("d-imei").disabled = off;
			$("d-condition-field").hidden = !off;
			if (off) $("d-condition").focus();
		});
		$("d-condition").addEventListener("input", () => {
			state.device.condition = $("d-condition").value;
		});
		$("d-brand").addEventListener("input", () => {
			state.device.brand = $("d-brand").value.trim();
			state.device.device_model = "";
			fillModels(state.device.brand, "");
		});
		$("d-model").addEventListener("input", resolveModel);
		$("d-new-save").addEventListener("click", saveTypedModel);
	}

	/** Turn what is typed in the model box into a Device Model on file, or
	 *  show the Save that would create one.
	 *
	 *  The box is an `<input list=…>` rather than a `<select>` so it can be
	 *  typed into and searched, which means the display name has to be mapped
	 *  back to the record it stands for — a job card stores the docname, not
	 *  the words on screen. */
	function resolveModel() {
		const typed = ($("d-model").value || "").trim();
		const brand = ($("d-brand").value || "").trim();
		const same = (a, b) => a.toLowerCase() === b.toLowerCase();

		const row = (state.models || []).find((model) =>
			(!brand || same(model.brand || "", brand))
			&& (same(model.model_name || "", typed) || same(model.name || "", typed)));

		if (row) {
			state.device.device_model = row.name;
			state.device.brand = row.brand;
			state.device.device_type = row.device_type || "Mobile";
			if ($("d-brand").value.trim() !== row.brand) $("d-brand").value = row.brand;
		} else {
			state.device.device_model = "";
		}
		offerToAdd(row ? "" : typed, brand);
	}

	/** The only way a make or a model gets added from this screen: no second
	 *  button, no dialog. It appears when what has been typed is not on file
	 *  and goes away the moment it is. */
	function offerToAdd(model, brand) {
		const row = $("d-new");
		if (!row) return;
		const newMake = brand && !(state.brands || [])
			.some((b) => b.toLowerCase() === brand.toLowerCase());

		if (!state.canAddModel || !model) {
			row.hidden = true;
			return;
		}
		row.hidden = false;
		$("d-new-say").textContent = newMake
			? `“${brand} ${model}” is new — the make as well.`
			: `“${model}” is not on file yet.`;
	}

	async function saveTypedModel() {
		const model = ($("d-model").value || "").trim();
		const brand = ($("d-brand").value || "").trim();
		if (!brand || !model) {
			return say("Name the make as well as the model.", "error");
		}
		const newMake = !(state.brands || [])
			.some((b) => b.toLowerCase() === brand.toLowerCase());

		$("d-new-save").disabled = true;
		try {
			const made = await A3.call("a3_retail.api.service_pos.create_device_model", {
				brand: brand,
				model_name: model,
				device_type: state.device.device_type || "Mobile",
				new_make: newMake ? 1 : 0,
			});
			// The make may come back spelled the way it is already on file.
			const onFile = made.brand || brand;
			if (!(state.brands || []).includes(onFile)) {
				state.brands.push(onFile);
				state.brands.sort();
			}
			state.models.push({ name: made.name, model_name: made.model_name || model,
			                    brand: onFile, device_type: made.device_type || "Mobile" });
			state.device.brand = onFile;
			state.device.device_model = made.name;
			state.device.device_type = made.device_type || "Mobile";
			paintDevice();
			say(made.created === false ? made.name + " was already listed."
			                           : made.name + " added.", "ok");
		} catch (error) {
			say(error.message || "Could not add it.", "error");
		} finally {
			if ($("d-new-save")) $("d-new-save").disabled = false;
		}
	}

	/** Models for the chosen make — every model when no make is typed yet.
	 *
	 *  These go into a `<datalist>`, so the box stays typable: the counter can
	 *  search by any part of the name instead of walking a long select, and a
	 *  model that is not there yet can simply be written down. */
	function fillModels(brand, selected) {
		const list = $("d-model-list");
		const box = $("d-model");
		if (!list || !box) return;

		const wanted = (brand || "").toLowerCase();
		const models = (state.models || []).filter(
			(row) => !wanted || (row.brand || "").toLowerCase() === wanted);

		list.innerHTML = models.map((row) =>
			`<option value="${esc(row.model_name || row.name)}"></option>`).join("");

		if (selected) {
			const row = (state.models || []).find((model) => model.name === selected);
			box.value = row ? (row.model_name || row.name) : selected;
		} else if (!models.some((row) =>
				(row.model_name || row.name).toLowerCase() === box.value.trim().toLowerCase())) {
			// The make changed under a model that does not belong to it.
			box.value = "";
		}
		resolveModel();
	}

	/** A shop services handsets it has never sold, so the make and the model
	 *  both have to be nameable with the device in hand. */
	// ----------------------------------------------------------- customer

	/** The customer boxes, which are a read-back of a record most of the time.
	 *  A number nobody has seen before is the exception: then they open up and
	 *  become the form, rather than sending the counter off to a dialog. */
	const CUSTOMER_FIELDS = ["customer-name", "customer-email", "customer-address",
		"customer-city", "customer-state", "customer-pin"];

	function openCustomerFields(open) {
		state.newCustomer = !!open;
		CUSTOMER_FIELDS.forEach((id) => {
			const box = $(id);
			if (!box) return;
			box.readOnly = !open;
			box.classList.toggle("is-fillable", !!open);
		});
		const panel = document.querySelector(".svc-customer");
		if (panel) panel.classList.toggle("is-new", !!open);
	}

	async function findCustomer() {
		const mobile = $("mobile").value.trim();
		if (mobile.length !== 10) return say("Enter the ten-digit mobile number.", "error");

		const found = await A3.call("a3_retail.api.pos.find_customer", { mobile_no: mobile });
		if (!found) {
			state.customer = null;
			CUSTOMER_FIELDS.forEach((id) => { if ($(id)) $(id).value = ""; });
			openCustomerFields(true);
			$("customer-hint").textContent =
				"Nobody on this number yet. Fill these in and they are created "
				+ "with the booking.";
			$("customer-name").focus();
			return say("New number — fill in the name and it is created on save.");
		}
		fillCustomer(found);
	}

	function fillCustomer(found) {
		openCustomerFields(false);
		$("customer-hint").textContent = "Find the customer by phone, or add a new one.";
		state.customer = found.name;
		$("mobile").value = found.a3_mobile_no || found.mobile_no || $("mobile").value;
		$("customer-name").value = found.customer_name || "";
		// The pad's Place: the town we hold for them, which the counter can
		// correct before saving.
		if ($("svc-place") && !$("svc-place").value.trim()) {
			$("svc-place").value = found.city || found.place || "";
		}
		$("customer-email").value = found.email_id || "";
		const address = found.address || {};
		$("customer-address").value = address.address_line1 || "";
		$("customer-city").value = address.city || "";
		if (address.state) $("customer-state").value = address.state;
		$("customer-pin").value = address.pincode || "";
		say("");
	}

	let custTimer;
	async function searchCustomers() {
		const query = $("cust-q").value.trim();
		const box = $("cust-results");
		if (query.length < 3) { box.hidden = true; return; }

		const rows = await A3.call("a3_retail.api.pos.search_customers", { query });
		if (!rows.length) { box.hidden = true; return; }

		box.hidden = false;
		box.innerHTML = rows.map((row) => `
			<li><button data-mobile="${esc(row.mobile_no || "")}" data-name="${esc(row.name)}">
				<strong>${esc(row.customer_name)}</strong>
				<small>${esc(row.mobile_no || row.email_id || "")}</small></button></li>`).join("");

		box.querySelectorAll("button").forEach((node) => {
			node.addEventListener("click", () => {
				box.hidden = true;
				$("cust-q").value = "";
				if (node.dataset.mobile) {
					$("mobile").value = node.dataset.mobile;
					return findCustomer();
				}
				state.customer = node.dataset.name;
			});
		});
	}

	/** A new customer is made in its own dialog, not by typing over whoever was
	 *  on screen. The panel behind only ever shows what is on file. */
	function newCustomer() {
		$("nc-mobile").value = $("mobile").value.trim();
		["nc-name", "nc-email", "nc-address", "nc-city", "nc-pin"].forEach((id) => {
			$(id).value = "";
		});
		$("nc-msg").textContent = "";
		$("cust-modal").hidden = false;
		($("nc-mobile").value ? $("nc-name") : $("nc-mobile")).focus();
	}

	async function saveNewCustomer() {
		const mobile = $("nc-mobile").value.trim();
		const name = $("nc-name").value.trim();
		if (!mobile || !name) {
			$("nc-msg").textContent = "A phone number and a name, at least.";
			$("nc-msg").className = "msg error";
			return;
		}
		$("nc-save").disabled = true;
		$("nc-msg").textContent = "Saving…";
		$("nc-msg").className = "msg";
		try {
			// The counter's own saver: it files the address alongside the
			// customer, which `get_or_create` on its own does not.
			await A3.call("a3_retail.api.pos.save_customer", {
				mobile_no: mobile,
				customer_name: name,
				email: $("nc-email").value.trim() || null,
				address_line1: $("nc-address").value.trim() || null,
				city: $("nc-city").value.trim() || null,
				state: $("nc-state").value.trim() || null,
				pincode: $("nc-pin").value.trim() || null,
				pan: $("nc-pan").value.trim().toUpperCase() || null,
			});
			$("cust-modal").hidden = true;
			$("mobile").value = mobile;
			await findCustomer();
			say(name + " added.", "ok");
		} catch (error) {
			$("nc-msg").textContent = error.message || "Could not add the customer.";
			$("nc-msg").className = "msg error";
		} finally {
			$("nc-save").disabled = false;
		}
	}

	// -------------------------------------------------------------- lines
	async function openLinePicker() {
		$("line-modal").hidden = false;
		$("line-q").value = "";
		showLineForm(false);
		$("line-q").focus();
		await paintLineResults("");
	}

	/** The picker and the little form share the dialog, one at a time. */
	function showLineForm(on) {
		$("line-new-form").hidden = !on;
		$("line-q").hidden = on;
		$("line-results").hidden = on;
		$("line-close-row").hidden = on;
		$("line-new").hidden = on || !state.canCreateLineItem;
		if (on) {
			$("ln-name").value = $("line-q").value.trim();
			$("ln-rate").value = "";
			$("ln-hsn").value = "";
			// Filled each time it opens: a make added while booking the device
			// in should be offered on the very next part.
			$("ln-brand").innerHTML = '<option value="">\u2014</option>'
				+ (state.brands || []).map((brand) =>
					`<option value="${esc(brand)}">${esc(brand)}</option>`).join("");
			// Most parts are for the device on the screen, so start there.
			if (state.device && state.device.brand) $("ln-brand").value = state.device.brand;
			$("ln-msg").textContent = "";
			$("ln-name").focus();
		}
	}

	async function saveLineItem() {
		const name = $("ln-name").value.trim();
		if (!name) {
			$("ln-msg").textContent = "Give it a name.";
			$("ln-msg").className = "msg error";
			return;
		}
		$("ln-save").disabled = true;
		$("ln-msg").textContent = "Saving…";
		$("ln-msg").className = "msg";
		try {
			const made = await A3.call("a3_retail.api.service_pos.create_line_item", {
				item_name: name,
				kind: $("ln-kind").value,
				rate: Number($("ln-rate").value) || 0,
				hsn_code: $("ln-hsn").value.trim(),
				brand: $("ln-brand").value,
			});
			// Straight onto the repair: it was catalogued because it is needed now.
			addLine({
				item_code: made.item_code,
				item_name: made.item_name || name,
				kind: made.kind,
				rate: made.rate,
				is_stock_item: made.is_stock_item,
				branch_qty: 0,
				hsn: $("ln-hsn").value.trim(),
			});
			$("line-modal").hidden = true;
			say(name + " added to the catalogue and to this repair.", "ok");
		} catch (error) {
			$("ln-msg").textContent = error.message || "Could not add it.";
			$("ln-msg").className = "msg error";
		} finally {
			$("ln-save").disabled = false;
		}
	}

	async function paintLineResults(query) {
		const rows = await A3.call("a3_retail.api.service_pos.search_items", { query });
		$("line-results").innerHTML = rows.length
			? rows.map((row, index) => `
				<li><button data-i="${index}">
					<span><b>${esc(row.item_name)}</b>
						<small>${esc(row.kind)} · HSN ${esc(row.hsn || "—")}${
							row.is_stock_item ? " · " + row.branch_qty + " in stock" : ""}</small></span>
					<span>${money(row.rate)}</span>
				</button></li>`).join("")
			: `<li class="pos-loading">Nothing matches that.${
				state.canCreateLineItem ? " Create it below." : ""}</li>`;

		$("line-results").querySelectorAll("button").forEach((node) => {
			node.addEventListener("click", () => {
				addLine(rows[Number(node.dataset.i)]);
				$("line-modal").hidden = true;
			});
		});
	}

	function addLine(item) {
		const existing = state.lines.find((line) => line.item_code === item.item_code);
		if (existing) existing.qty += 1;
		else state.lines.push({
			item_code: item.item_code, item_name: item.item_name, kind: item.kind,
			hsn: item.hsn || "", qty: 1, rate: item.rate, discount: 0,
		});
		paintLines();
	}

	function paintLines() {
		const box = $("lines");
		if (!state.lines.length) {
			box.innerHTML = '<div class="bill-empty">No parts or labour on this repair yet.</div>';
		} else {
			box.innerHTML = state.lines.map((line, index) => `
				<div class="line-row">
					<span class="line-n">${index + 1}</span>
					<span class="line-name"><b>${esc(line.item_name)}</b>
						<small>${esc(line.item_code)}</small></span>
					<span><em class="kind kind-${line.kind.toLowerCase()}">${esc(line.kind)}</em></span>
					<span class="line-hsn">${esc(line.hsn || "—")}</span>
					<span class="qty">
						<button data-act="minus" data-i="${index}">−</button>
						<span>${line.qty}</span>
						<button data-act="plus" data-i="${index}">+</button></span>
					<input class="rate" data-i="${index}" inputmode="decimal" value="${line.rate}">
					<input class="disc" data-i="${index}" inputmode="decimal" value="${line.discount}">
					<span class="amount">${money(amountOf(line))}</span>
					<button class="row-x" data-act="remove" data-i="${index}" aria-label="Remove">
						🗑</button>
				</div>`).join("");
		}

		box.querySelectorAll("[data-act]").forEach((node) => {
			node.addEventListener("click", () => {
				const index = Number(node.dataset.i);
				if (node.dataset.act === "remove") state.lines.splice(index, 1);
				if (node.dataset.act === "plus") state.lines[index].qty += 1;
				if (node.dataset.act === "minus") {
					state.lines[index].qty -= 1;
					if (state.lines[index].qty <= 0) state.lines.splice(index, 1);
				}
				paintLines();
			});
		});
		box.querySelectorAll(".rate, .disc").forEach((node) => {
			node.addEventListener("change", () => {
				const line = state.lines[Number(node.dataset.i)];
				const value = Number(String(node.value).replace(/[^0-9.]/g, "")) || 0;
				if (node.classList.contains("rate")) line.rate = value;
				else line.discount = Math.min(value, 100);
				paintLines();
			});
		});

		paintTotals();
	}

	function amountOf(line) {
		return line.qty * line.rate * (1 - (line.discount || 0) / 100);
	}

	// ------------------------------------------------------------ totals
	const COVERED = ["Brand Warranty", "Extended Warranty", "Screen Protection Plan", "Goodwill/Free"];

	function totals() {
		const sub = state.lines.reduce((sum, line) => sum + amountOf(line), 0);
		const type = $("discount-type").value;
		const typed = Number($("discount-value").value) || 0;
		const discount = Math.min(type === "%" ? sub * typed / 100 : typed, sub);
		const taxable = sub - discount;
		const gst = taxable * 0.18;
		const total = taxable + gst;
		const advance = Number($("advance").value) || 0;
		// The job card decides this too, from the device's own warranty — the
		// screen just stops the counter asking for money it should not ask for.
		const covered = COVERED.indexOf($("warranty-type").value) !== -1;
		const payable = covered ? 0 : total;
		return { sub, discount, taxable, gst, total, advance, covered, payable,
		         balance: Math.max(payable - advance, 0) };
	}

	function showEstimateRow() {
		const row = document.getElementById("estimate-row");
		if (!row) return;
		const costed = state.lines.some((l) => Number(l.rate) > 0);
		row.classList.toggle("is-super", costed);
		row.title = costed
			? "Superseded — the parts and labour below are what the bill is made of"
			: "";
	}

	function paintTotals() {
		const sums = totals();
		const count = state.lines.reduce((sum, line) => sum + line.qty, 0);

		$("line-count").textContent = count;
		$("sub-total").textContent = money(sums.sub);
		$("r-sub").textContent = money(sums.sub);
		$("r-discount").textContent = "- " + money(sums.discount);
		$("r-taxable").textContent = money(sums.taxable);
		$("r-gst").textContent = money(sums.gst);
		$("r-total").textContent = money(sums.total);
		$("balance").textContent = money(sums.balance);
		$("warranty-row").hidden = !sums.covered;
		$("r-warranty").textContent = money(sums.covered ? sums.total : 0);
		$("advance").disabled = sums.covered;

		// Ask for the reason the moment a discount is typed, not after the save
		// has been refused.
		showEstimateRow();
		$("discount-reason-row").hidden = sums.discount <= 0;
		$("discount-reason-row").classList.toggle(
			"is-wanted", sums.discount > 0 && !$("discount-reason").value.trim());

		// Money that is more than the repair is a typo far more often than it is
		// a deposit, so the counter is told before it clicks Save.
		const over = !sums.covered && sums.total > 0 && sums.advance > sums.total + 0.005;
		$("advance").classList.toggle("is-off", over);
		$("balance").textContent = over
			? money(0) + " · " + money(sums.advance - sums.total) + " too much"
			: money(sums.balance);
	}

	// ------------------------------------------------------------- steps
	/** Add or remove a key, keeping the order the counter picked them in —
	 *  the first service type chosen is the one that becomes the category. */
	function pick(list, key, wanted) {
		const at = list.indexOf(key);
		if (wanted && at < 0) list.push(key);
		if (!wanted && at >= 0) list.splice(at, 1);
		return list;
	}

	/** Which service-type tiles are lit, and which one is carrying the
	 *  category. Saying so on the tile beats explaining it in a note. */
	function paintTypeTiles() {
		const grid = $("service-types");
		if (!grid) return;
		grid.querySelectorAll(".type").forEach((tile) => {
			const at = state.serviceTypes.indexOf(tile.dataset.key);
			tile.classList.toggle("is-active", at >= 0);
			tile.classList.toggle("is-primary", at === 0);
		});
	}

	/** The problems, as more of the same cards the service types are.
	 *
	 *  They sit under the service types in the same column and the same grid
	 *  shape, which is what fills it: six tiles left two thirds of that column
	 *  empty while the counter hunted the problem in a dropdown.
	 *
	 *  Built once. Rebuilding the grid on every pick looked fine and broke the
	 *  double-click: the first click replaced the button, so the second click
	 *  and the dblclick that followed landed on a node no longer in the page
	 *  and never reached the handler. Nothing could be unpicked. The tiles
	 *  above never had the bug because they only ever toggle a class, which
	 *  is what this does now.
	 */
	function renderIssueTiles() {
		const grid = $("issue-tiles");
		if (!grid) return;
		grid.innerHTML = (state.issueTypes || [])
			.filter((issue) => issue && issue.issue_name)
			.map((issue) =>
				`<button type="button" class="type" data-key="${esc(issue.name)}"
				        title="${esc(issue.category || "")}"><span>${
					esc(issue.issue_name)}</span></button>`).join("");
		paintIssueTiles();
	}

	function paintIssueTiles() {
		const grid = $("issue-tiles");
		if (!grid) return;
		grid.querySelectorAll(".type").forEach((card) => {
			card.classList.toggle("is-active", state.issues.includes(card.dataset.key));
		});
	}

	function setStep(step) {
		state.step = step;
		document.querySelectorAll(".step").forEach((node) => {
			node.classList.toggle("is-active", node.dataset.step === step);
		});
	}

	function setTrack(index) {
		document.querySelectorAll("#track li").forEach((node, n) => {
			node.classList.toggle("is-active", n <= index);
		});
	}

	// ------------------------------------------------------------ photos
	/** The shop photographs a device before it takes it in, so there is no
	 *  argument later about the scratch that was already there (scope 3.2). */
	async function addPhoto() {
		const room = 4 - state.photos.length;
		if (room <= 0) return say("Four photos is the most a job card holds.", "error");
		// The counter either has the device in front of a tablet camera or the
		// pictures are already on the machine, so ask which rather than guessing.
		const files = await A3.photoPicker({
			title: "Device photos",
			note: "Photograph the device before taking it in. Drag one here, or add from",
			max: room,
		});
		if (files.length) uploadPhotos(files);
	}

	async function uploadPhotos(files) {
		for (const file of files.slice(0, 4 - state.photos.length)) {
			const body = new FormData();
			body.append("file", file, file.name);
			body.append("is_private", "1");
			try {
				const response = await fetch("/api/method/upload_file", {
					method: "POST",
					headers: { "X-Frappe-CSRF-Token": A3.csrfToken() },
					body,
				});
				const payload = await response.json();
				if (!response.ok) throw new Error(payload.exception || "Upload failed");
				state.photos.push(payload.message.file_url);
			} catch (error) {
				say(error.message, "error", error.title);
			}
		}
		paintPhotos();
	}

	function paintPhotos() {
		const box = $("photos");
		const short = state.requirePhotos && state.photos.length < state.minPhotos;
		box.hidden = !state.photos.length && !short;
		const caption = short
			? `Device photos — ${state.minPhotos} needed before this device can be booked in`
			: `Device photos (${state.photos.length})`;

		box.innerHTML = `<p class="photos-label">${caption}</p>`
			+ state.photos.map((url, index) => `
				<span class="shot"><img src="${esc(url)}" alt="">
					<button data-i="${index}" aria-label="Remove">×</button></span>`).join("")
			+ (short || state.photos.length < 4
				? `<button class="shot shot-add" id="shot-add">+<small>Add photo</small></button>`
				: "");
		if ($("shot-add")) $("shot-add").addEventListener("click", addPhoto);
		box.querySelectorAll("button").forEach((node) => {
			node.addEventListener("click", () => {
				state.photos.splice(Number(node.dataset.i), 1);
				paintPhotos();
			});
		});
	}

	// --------------------------------------------------------- signature
	/** A job card is a receipt for someone else's property; the shop asks for a
	 *  signature before it takes the device (scope 3.2). */
	function askSignature() {
		const pad = $("sign-pad");
		const context = pad.getContext("2d");
		context.clearRect(0, 0, pad.width, pad.height);
		context.lineWidth = 2.2;
		context.lineCap = "round";
		context.strokeStyle = "#2a3342";
		state.signed = false;

		let drawing = false;
		const point = (event) => {
			const box = pad.getBoundingClientRect();
			const touch = event.touches ? event.touches[0] : event;
			return [(touch.clientX - box.left) * pad.width / box.width,
			        (touch.clientY - box.top) * pad.height / box.height];
		};
		const down = (event) => {
			drawing = true; state.signed = true;
			context.beginPath(); context.moveTo(...point(event)); event.preventDefault();
		};
		const move = (event) => {
			if (!drawing) return;
			context.lineTo(...point(event)); context.stroke(); event.preventDefault();
		};
		const up = () => { drawing = false; };

		pad.onmousedown = down; pad.onmousemove = move;
		pad.onmouseup = up; pad.onmouseleave = up;
		pad.ontouchstart = down; pad.ontouchmove = move; pad.ontouchend = up;

		$("sign-modal").hidden = false;
	}

	// ------------------------------------------------------------ actions
	async function saveBooking() {
		// Neither the complaint nor the data question stops a booking any more.
		// The counter asked for that: a device is often handed over with the
		// problem obvious from the tiles and nothing worth typing, and the
		// queue should not stall on a sentence. The tiles, the line items and
		// the complaint are three ways of saying the same thing and any of
		// them — or none — is now allowed.
		const device = state.device || {};
		if (!device.imei_1 && !device.imei_unreadable) {
			return stop("Scan or type the 15-digit IMEI — or tick 'The device cannot show its "
				+ "IMEI' if it will not power on.", "The device has no IMEI on it", "d-imei");
		}
		if (device.imei_unreadable && !(device.condition || "").trim()) {
			return stop("Describe the device — colour, marks, what came with it. With no IMEI, "
				+ "that description is all that identifies it.",
				"Describe the device", "d-condition");
		}
		if (!device.device_model) {
			return stop("Pick the make and model of the device — or scan its IMEI and the shop's "
				+ "own record will fill it in.", "No model picked", "d-model");
		}

		const sums = totals();
		if (sums.discount > 0 && !$("discount-reason").value.trim()) {
			$("discount-reason-row").hidden = false;
			$("discount-reason-row").classList.add("is-wanted");
			return stop(`Say why the ${money(sums.discount)} discount is being given. It is `
				+ "printed on the job card and a manager reads it later.",
				"The discount needs a reason", "discount-reason");
		}
		if (!sums.covered && sums.advance > sums.total + 0.005 && sums.total > 0) {
			return stop(`The customer is handing over ${money(sums.advance)}, but this repair `
				+ `comes to ${money(sums.total)}. Take the smaller amount, or add the rest of `
				+ "the work first.", "More than the repair costs", "advance");
		}

		if (state.requirePhotos && state.photos.length < state.minPhotos) {
			say(`Photograph the device before taking it in — ${state.minPhotos} photo`
				+ `${state.minPhotos === 1 ? "" : "s"} at least, and there `
				+ `${state.photos.length === 1 ? "is 1" : "are " + state.photos.length}. `
				+ "The camera is opening now.", "error", "A photo is needed");
			return addPhoto();
		}

		// The pad is offered when the shop wants one. It was asked for here no
		// matter what the setting said, so turning the setting off changed
		// nothing — the counter never got as far as the server.
		if (state.requireSignature && !state.signed) return askSignature();

		// Name, number and place are what the service bill is made of, and a
		// bill missing any of them is one nobody can act on later.
		if (!$("mobile").value.trim()) return say("The customer's number is needed.", "error");
		if (!$("customer-name").value.trim()) return say("The customer needs a name.", "error");
		if ($("svc-place") && !$("svc-place").value.trim()) {
			$("svc-place").focus();
			return say("Where is the customer from? The service bill asks for a place.", "error");
		}

		$("save-booking").disabled = true;

		try {
			// A number Find did not recognise: the boxes were opened for typing,
			// so make the customer from them before the booking needs one. It
			// goes first and on its own because a half-made customer is easier
			// to understand than a booking pointing at nobody.
			if (!state.customer && state.newCustomer) {
				const made = await A3.call("a3_retail.api.pos.save_customer", {
					mobile_no: $("mobile").value.trim(),
					customer_name: $("customer-name").value.trim(),
					email: $("customer-email").value.trim() || null,
					address_line1: $("customer-address").value.trim() || null,
					city: $("customer-city").value.trim() || null,
					state: $("customer-state").value.trim() || null,
					pincode: $("customer-pin").value.trim() || null,
				});
				// `save_customer` hands back the customer as `find_customer`
				// would, so the panel is filled from the record that now
				// exists rather than from what was typed at it.
				if (made && made.name) fillCustomer(made);
				else state.customer = made || null;
			}

			const result = await A3.call("a3_retail.api.service_pos.save_booking", {
				payload: {
					customer: state.customer,
					mobile_no: $("mobile").value.trim(),
					customer_name: $("customer-name").value.trim(),
					place: $("svc-place") ? $("svc-place").value.trim() : "",
					serial_no: device.serial_no,
					imei_1: device.imei_1 || "",
					imei_unreadable: device.imei_unreadable ? 1 : 0,
					device_condition: device.condition || "",
					brand: device.brand,
					device_model: device.device_model,
					device_password: lockCode(device),
					device_type: device.device_type,
					purchase_date: device.purchase_date || null,
					warranty_type: $("warranty-type").value,
					warranty_expiry_date: device.warranty_expiry_date || null,
					warranty_registration: device.warranty_registration,
					// One job card carries one category, so the first tile picked
					// is the one that decides it; the rest ride along as issues.
					service_type: state.serviceTypes[0] || "general",
					service_types: state.serviceTypes,
					issues: state.issues,
					complaint_description: $("complaint").value.trim(),
					priority: state.priority,
					lead_source: state.leadSource,
					technician: $("technician").value || null,
					expected_delivery: $("promised").value || null,
					data_backup_required: $("backup-required").checked ? 1 : 0,
					received_on: $("received-on").value || null,
					estimate_amount: Number($("estimate-amount").value) || 0,
			data_loss_consent: $("data-consent").checked ? 1 : 0,
					sim_tray_not_received: $("sim-tray").checked ? 1 : 0,
					notes: $("notes").value.trim(),
					signature: $("sign-pad").toDataURL("image/png"),
					photos: state.photos,
					discount_amount: sums.discount,
					discount_reason: $("discount-reason").value.trim(),
					advance_amount: sums.advance,
					items: state.lines,
				},
			});
			done(result);
		} catch (error) {
			// The server's own titles say what went wrong — "Already on the
			// bench", "The discount needs a reason" — so they are shown as given.
			say(error.message || "The booking was not saved. Nothing has been charged.",
				"error", error.title || "The booking was not saved");
		} finally {
			$("save-booking").disabled = false;
		}
	}

	/** The device sticker, offered only once there is a job card to put on it. */
	/** The sticker, and the one print that should not need a click.
	 *
	 *  It goes on the bag the device is put in, every single time, and the
	 *  counter never chooses otherwise — so when this till can reach a label
	 *  printer without a dialogue, it simply prints. The button stays for
	 *  the second copy and for tills that cannot.
	 *
	 *  Nothing fires unless the till really can print silently to a *label*
	 *  printer. On a till whose only silent route is its Windows default,
	 *  firing blind would put a job on whatever that happens to be — an A4
	 *  sheet with a 50mm sticker in the middle, or worse, the sticker roll
	 *  fed through for a bill.
	 */
	async function showLabel(url) {
		const button = $("done-label");
		if (!button) return;
		button.hidden = !url;
		if (!url) return;
		button.onclick = () => A3.printDoc(url);

		if (!state.autoLabel) return;
		try {
			if (await A3.printerFor("Label")) {
				A3.printDoc(url);
				say("Sticker printed.", "ok");
			}
		} catch (err) {
			/* the button is still there; a failed guess must not block the save */
		}
	}

	/**
	 * Offer the slip on both papers.
	 *
	 * A repair goes out on an A4 sheet when the customer wants the document
	 * and on the 80mm roll when they want a receipt, exactly as a sale does.
	 * Both buttons print the same document through the same print view — only
	 * the format differs — and both open the printer dialog here rather than a
	 * PDF in a tab.
	 */
	function offerPrints(url, thermalFormat) {
		const parts = A3.printParts(url);
		$("done-print").onclick = () => A3.printDoc(parts);
		const thermal = $("done-thermal");
		if (!thermal) return;
		thermal.hidden = !thermalFormat;
		thermal.onclick = () => A3.printDoc(
			Object.assign({}, parts, { format: thermalFormat }));
	}

	function done(result) {
		state.jobCard = result.job_card;
		$("done-title").textContent = "Booked in";
		$("done-note").textContent = `${result.job_card} · ${result.customer_name || ""} · `
			+ (result.warranty_borne
				? `${result.warranty_type} — the warranty bears ${money(result.warranty_borne)}`
				: `balance ${money(result.balance)}`);
		offerPrints(result.print_url, "Job Card Receipt (Thermal)");
		showLabel(result.label_url);
		$("done-modal").hidden = false;
		setTrack(0);
		say("Job card " + result.job_card + " is open.", "ok");
		bookingPapers(result);
	}

	/**
	 * The slip and the device tag, both at once, the moment it is booked in.
	 *
	 * A repair bench needs two pieces of paper from one action and they go to
	 * two different printers: the acknowledgement on the 80mm roll for the
	 * customer, the sticker on the label printer for the handset, which is
	 * about to go into a drawer with a dozen others. Waiting for somebody to
	 * press two buttons is how a device ends up on the shelf untagged.
	 *
	 * Both are sent together rather than one after the other, so the sticker
	 * is not held up by the roll. Where a till cannot print silently — no
	 * helper, or no printer of that kind set up — this falls back to what the
	 * screen has always done and opens the acknowledgement, so nobody is left
	 * with nothing.
	 */
	async function bookingPapers(result) {
		if (!result.print_url) return;
		const parts = A3.printParts(result.print_url);
		const [slip, tag] = await Promise.all([
			A3.printSilently(
				Object.assign({}, parts, { format: "Job Card Receipt (Thermal)" }),
				"Thermal"),
			result.label_url
				? A3.printSilently(A3.printParts(result.label_url), "Label")
				: Promise.resolve(false),
		]);
		// Whatever came out by itself needs no button; what did not is still
		// offered, and pressing it opens the dialogue as it always has. A
		// bench whose default printer is the sticker printer gets its tag
		// automatically and keeps the slip and the A4 sheet a press away.
		if (slip && $("done-thermal")) $("done-thermal").hidden = true;
		if (tag && $("done-label")) $("done-label").hidden = true;

		if (slip || tag) {
			const got = [slip ? "slip" : "", tag ? "device tag" : ""].filter(Boolean);
			$("done-note").textContent += " · printed the " + got.join(" and the ");
			return;
		}
		A3.printDoc(result.print_url);
	}

	/** Bill the repair and hand it back, in that order, from one press.
	 *
	 *  `create_sales_invoice` returns the existing bill rather than making a
	 *  second one, so pressing this again after a failed hand-over costs
	 *  nothing and bills nobody twice.
	 */
	async function billAndHandOver() {
		if (!state.jobCard) return stop("Save the booking first — there is no job card to work on yet.",
			"Nothing booked in yet", "save-booking");

		$("bill-handover").disabled = true;
		try {
			const result = await A3.call("a3_retail.api.service_pos.generate_invoice",
				{ job_card: state.jobCard });
			state.invoice = result;
			say(result.created === false
				? `Already billed — ${result.sales_invoice}.`
				: `Billed ${result.sales_invoice} · ${money(result.grand_total || 0)}.`, "ok");
			setStep("invoice");
			setTrack(2);
		} catch (error) {
			// Nothing is handed over on a bill that would not make: the phone
			// leaving unbilled is the one outcome worth blocking here.
			return say(error.message, "error", error.title);
		} finally {
			$("bill-handover").disabled = false;
		}

		askDelivery();
	}

	function askDelivery() {
		if (!state.jobCard) return stop("Save the booking first — there is no job card to work on yet.",
			"Nothing booked in yet", "save-booking");
		// A shop that does not use a collection code should not be asked for one.
		const wanted = state.requireDeliveryOtp;
		$("otp").hidden = !wanted;
		$("resend-otp").hidden = !wanted;
		$("otp-modal").querySelector(".modal-note").textContent = wanted
			? "Type the OTP the customer received. It is their signature on the hand-over."
			: "Check who is collecting, then hand it back.";
		$("otp-modal").hidden = false;
		$("otp").value = "";
		(wanted ? $("otp") : $("receiver")).focus();
	}

	async function confirmDelivery() {
		try {
			await A3.call("a3_retail.api.service_pos.mark_delivered", {
				job_card: state.jobCard,
				otp: $("otp").value.trim(),
				receiver: $("receiver").value.trim() || null,
			});
			$("otp-modal").hidden = true;
			setStep("delivery");
			setTrack(3);

			// The bill and the sticker are wanted at the moment the phone goes
			// across the counter, not a dialog earlier — the sticker goes on
			// the bag it is handed back in.
			const billed = state.invoice || {};
			$("done-title").textContent = "Handed over";
			$("done-note").textContent = billed.sales_invoice
				? `${billed.sales_invoice} · ${money(billed.grand_total || 0)}`
				: state.jobCard + " is closed.";
			if (billed.print_url) offerPrints(billed.print_url, "Retail Receipt (Thermal)");
			showLabel(billed.label_url
				|| "/printview?doctype=Service%20Job%20Card&name="
				   + encodeURIComponent(state.jobCard)
				   + "&format=Job%20Card%20Label&no_letterhead=1&trigger_print=1");
			$("done-modal").hidden = false;
			say("Handed over. " + state.jobCard + " is closed.", "ok");
		} catch (error) {
			say(error.message, "error", error.title);
		}
	}

	async function communicate(channel) {
		if (channel === "Print") {
			if (!state.jobCard) return stop("Save the booking first — there is no job card to work on yet.",
			"Nothing booked in yet", "save-booking");
			return A3.printDoc({ doctype: "Service Job Card", name: state.jobCard,
				format: "Job Card Acknowledgement" });
		}
		if (!state.jobCard) return stop("Save the booking first — there is no job card to work on yet.",
			"Nothing booked in yet", "save-booking");
		try {
			const result = await A3.call("a3_retail.api.service_pos.notify",
				{ job_card: state.jobCard, channel });
			say(result.sent ? channel + " sent." : channel + " was not sent — check messaging settings.",
				result.sent ? "ok" : "error");
		} catch (error) {
			say(error.message, "error", error.title);
		}
	}

	function loadBooking(card) {
		state.jobCard = card.job_card;
		state.customer = card.customer;
		state.device = card;
		state.lines = (card.items || []).map((line) => ({ ...line, discount: 0 }));
		$("mobile").value = card.mobile_no || "";
		$("customer-name").value = card.customer_name || "";
		$("complaint").value = card.complaint_description || "";
		$("advance").value = card.advance || "";
		$("estimate-amount").value = card.estimate_amount || "";
		paintDevice();
		paintLines();
		setTrack(card.status === "Delivered" ? 3
			: card.status === "Ready for Delivery" ? 2
			: card.status === "In Progress" ? 1 : 0);
		say("Loaded " + card.job_card + " (" + card.status + ").");
	}

	// ------------------------------------------------------- quick actions
	async function recentBookings() {
		const rows = await A3.call("a3_retail.api.service_pos.recent_bookings", {});
		showList("Recent bookings", "", rows.map((row) => ({
			title: row.name + " · " + (row.customer_name || ""),
			sub: row.status + " · " + (row.device_model || ""),
			onPick: () => lookupDevice(row.name),
		})));
	}

	function showList(title, note, rows) {
		$("list-title").textContent = title;
		$("list-note").textContent = note || "";
		$("list-body").innerHTML = rows.length
			? rows.map((row, index) => `
				<li><button class="linkish" data-i="${index}">${esc(row.title)}</button>
					<small>${esc(row.sub || "")}</small></li>`).join("")
			: "<li>Nothing here yet.</li>";
		$("list-body").querySelectorAll("button").forEach((node) => {
			node.addEventListener("click", () => {
				const row = rows[Number(node.dataset.i)];
				$("list-modal").hidden = true;
				if (row.onPick) row.onPick();
			});
		});
		$("list-modal").hidden = false;
	}

	function clearAll() {
		state.jobCard = null;
		state.device = null;
		state.lines = [];
		state.customer = null;
		["mobile", "customer-name", "customer-email", "customer-address", "customer-city",
		 "customer-pin", "complaint", "notes", "advance", "discount-value", "discount-reason",
		 "promised", "estimate-amount"].forEach((id) => { $(id).value = ""; });
		$("backup-required").checked = false;
		$("data-consent").checked = false;
		$("sim-tray").checked = false;
		state.issues = [];
		state.serviceTypes = ["general"];
		openCustomerFields(false);
		$("customer-hint").textContent = "Find the customer by phone, or add a new one.";
		paintTypeTiles();
		paintIssueTiles();

		state.signed = false;
		state.photos = [];
		paintPhotos();
		paintDevice();
		paintLines();
		setStep("booking");
		setTrack(0);
		say("");
	}

	// --------------------------------------------------------------- start
	async function start(options) {
		state.branch = options.branch;
		$("promised").value = options.today;
		// A device cannot have come in tomorrow; blank means today, so the box
		// is left empty rather than pre-filled with a date nobody chose.
		$("received-on").max = options.today;
		A3.datePicker($("received-on"));
		// The promise sits beside it and must read the same: two date boxes side
		// by side, one a face and one a browser's own control, is the kind of
		// detail a counter reads as a broken screen.
		A3.datePicker($("promised"));

		let boot;
		try {
			boot = await A3.call("a3_retail.api.service_pos.bootstrap", {});
		} catch (error) {
			// Without this the whole screen wires up no listeners and looks alive
			// while doing nothing at all.
			say("The counter could not start: " + error.message
				+ " — reload, and tell whoever runs the system.", "error");
			throw error;
		}
		state.types = boot.service_types;
		// `state.issues` used to hold the catalogue; it now holds what the
		// counter has picked. Assigning the catalogue to it again would alias
		// the two, and every pick would push a bare string into the list the
		// cards are drawn from — which is exactly what it did: three picks,
		// three blank cards on the end of the grid.
		state.technicians = boot.technicians;
		state.brands = boot.brands || [];
		state.canAddModel = !!boot.can_add_model;
		state.canAddMake = !!boot.can_add_make;
		state.deviceTypes = boot.device_types || ["Mobile"];
		state.requirePhotos = !!boot.require_photos;
		state.minPhotos = boot.min_photos || 1;
		state.requireDeliveryOtp = boot.require_delivery_otp !== false;
		state.requireSignature = !!boot.require_signature;

		// Cataloguing a part from the bench is not every counter's job, so the
		// button only appears for whoever the permission matrix allows.
		try {
			const line = await A3.call("a3_retail.api.service_pos.line_item_defaults");
			state.canCreateLineItem = !!line.can_create && (line.kinds || []).length > 0;
			$("ln-kind").innerHTML = (line.kinds || []).map((kind) =>
				`<option value="${esc(kind)}">${esc(kind)}</option>`).join("");
		} catch (error) {
			state.canCreateLineItem = false;
		}
		state.models = await A3.call("a3_retail.api.service_pos.device_models", { limit: 500 });

		// The tiles themselves are server-rendered so they carry the real icons.
		// Click adds, double-click takes away. A double-click fires its two
		// clicks first, and the second is a no-op because the key is already
		// in the list — so the pair reads as "select, then unselect" with no
		// flicker and no special casing.
		$("service-types").addEventListener("click", (event) => {
			const tile = event.target.closest(".type");
			if (!tile) return;
			pick(state.serviceTypes, tile.dataset.key, true);
			paintTypeTiles();
		});
		$("service-types").addEventListener("dblclick", (event) => {
			const tile = event.target.closest(".type");
			if (!tile) return;
			pick(state.serviceTypes, tile.dataset.key, false);
			paintTypeTiles();
		});

		// A copy, so nothing that pushes to a picked-list can ever reach the
		// catalogue again.
		state.issueTypes = (boot.issues || []).slice();
		renderIssueTiles();
		$("issue-tiles").addEventListener("click", (event) => {
			const chip = event.target.closest(".type");
			if (!chip) return;
			pick(state.issues, chip.dataset.key, true);
			paintIssueTiles();
		});
		$("issue-tiles").addEventListener("dblclick", (event) => {
			const chip = event.target.closest(".type");
			if (!chip) return;
			pick(state.issues, chip.dataset.key, false);
			paintIssueTiles();
		});

		$("issue").innerHTML = '<option value="">Pick from the full list…</option>'
			+ boot.issues.map((issue) =>
				`<option value="${esc(issue.name)}">${esc(issue.issue_name)}</option>`).join("");
		// The dropdown is the same list by another route, so a pick there
		// lights the matching chip rather than living as a separate answer.
		$("issue").addEventListener("change", () => {
			if (!$("issue").value) return;
			pick(state.issues, $("issue").value, true);
			$("issue").value = "";
			paintIssueTiles();
		});
		paintTypeTiles();
		paintIssueTiles();
		$("technician").innerHTML = '<option value="">Auto Assign</option>'
			+ boot.technicians.map((tech) =>
				`<option value="${esc(tech.employee)}">${esc(tech.employee_name)}</option>`).join("");
		$("warranty-type").innerHTML = boot.warranty_types.map((type) =>
			`<option value="${esc(type)}"${type === "Out of Warranty" ? " selected" : ""}>
				${esc(type === "Out of Warranty" ? "Paid" : type)}</option>`).join("");

		// ----------------------------------------------------------- wiring
		$("scan").addEventListener("keydown", (event) => {
			if (event.key === "Enter") { lookupDevice($("scan").value.trim()); $("scan").value = ""; }
		});
		$("cust-q").addEventListener("input", () => {
			clearTimeout(custTimer); custTimer = setTimeout(searchCustomers, 220);
		});
		$("find-customer").addEventListener("click", findCustomer);
		$("mobile").addEventListener("keydown", (e) => { if (e.key === "Enter") findCustomer(); });
		$("new-customer").addEventListener("click", newCustomer);
		$("nc-save").addEventListener("click", saveNewCustomer);
		$("another-device").addEventListener("click", () => {
			state.device = null; paintDevice(); $("scan").focus();
		});
		$("scan").addEventListener("blur", () => {
			// A counter that types the IMEI and tabs away should not lose it.
			const typed = $("scan").value.trim();
			if (typed && /^\d{15}$/.test(typed)) lookupDevice(typed);
		});

		$("add-line").addEventListener("click", openLinePicker);
		let lineTimer;
		$("line-q").addEventListener("input", () => {
			clearTimeout(lineTimer);
			lineTimer = setTimeout(() => paintLineResults($("line-q").value.trim()), 220);
		});
		$("line-new").addEventListener("click", () => showLineForm(true));
		$("ln-cancel").addEventListener("click", () => showLineForm(false));
		$("ln-save").addEventListener("click", saveLineItem);

		// A card written up from the day book is dated when the device came in,
		// and the promise that went with it belongs to that week. Pulling the
		// floor back with the arrival date is what lets the counter enter the
		// Monday it actually promised rather than today.
		$("received-on").addEventListener("change", () => {
			const arrived = $("received-on").value;
			$("promised").min = arrived || "";
			if (arrived && $("promised").value && $("promised").value < arrived) {
				$("promised").value = arrived;
				$("promised").dispatchEvent(new Event("change", { bubbles: true }));
			}
		});

		$("warranty-type").addEventListener("change", paintTotals);
		$("discount-type").addEventListener("change", paintTotals);
		$("discount-value").addEventListener("input", paintTotals);
		$("advance").addEventListener("input", paintTotals);
		$("discount-reason").addEventListener("input", () => {
			$("discount-reason-row").classList.toggle(
				"is-wanted", !$("discount-reason").value.trim());
		});

		$("complaint").addEventListener("input", () => {
			$("complaint-count").textContent = $("complaint").value.length;
		});
		$("notes").addEventListener("input", () => {
			$("notes-count").textContent = $("notes").value.length;
		});

		document.querySelectorAll("#lead-source .seg-btn").forEach((node) => {
			node.addEventListener("click", () => {
				document.querySelectorAll("#lead-source .seg-btn")
					.forEach((b) => b.classList.remove("is-active"));
				node.classList.add("is-active");
				state.leadSource = node.dataset.value;
			});
		});
		document.querySelectorAll("#priority .seg-btn").forEach((node) => {
			node.addEventListener("click", () => {
				document.querySelectorAll("#priority .seg-btn")
					.forEach((b) => b.classList.remove("is-active"));
				node.classList.add("is-active");
				state.priority = node.dataset.value;
			});
		});
		document.querySelectorAll(".step").forEach((node) => {
			node.addEventListener("click", () => setStep(node.dataset.step));
		});
		document.querySelectorAll(".comm").forEach((node) => {
			node.addEventListener("click", () => communicate(node.dataset.channel));
		});

		$("save-booking").addEventListener("click", saveBooking);
		$("sign-clear").addEventListener("click", () => {
			const pad = $("sign-pad");
			pad.getContext("2d").clearRect(0, 0, pad.width, pad.height);
			state.signed = false;
		});
		$("sign-done").addEventListener("click", () => {
			if (!state.signed) return say("Ask the customer to sign first.", "error");
			$("sign-modal").hidden = true;
			saveBooking();
		});
		$("bill-handover").addEventListener("click", billAndHandOver);
		$("confirm-delivery").addEventListener("click", confirmDelivery);
		$("resend-otp").addEventListener("click", async () => {
			try {
				await A3.call("a3_retail.api.service_pos.resend_otp", { job_card: state.jobCard });
				say("A fresh OTP is on its way to the customer.", "ok");
			} catch (error) { say(error.message, "error", error.title); }
		});

		const quick = {
			clear: clearAll,
			hold: () => say("Held. The card stays on this screen until you save it."),
			diagnose: recentBookings,
			estimate: () => communicate("Print"),
			advance: () => $("advance").focus(),
			photo: addPhoto,
		};
		document.querySelectorAll(".quick").forEach((node) => {
			node.addEventListener("click", () => (quick[node.dataset.action] || (() => {}))());
		});

		document.querySelectorAll("[data-close]").forEach((node) => {
			node.addEventListener("click", () => {
				node.closest(".modal").hidden = true;
				if (node.closest("#done-modal")) clearAll();
			});
		});

		document.addEventListener("keydown", (event) => {
			if (event.key === "F5") { event.preventDefault(); saveBooking(); }
			if (event.key === "F6") { event.preventDefault(); billAndHandOver(); }
			if (event.key === "Escape") {
				document.querySelectorAll(".modal").forEach((m) => { m.hidden = true; });
			}
		});

		paintLines();
		paintDevice();
		paintPhotos();

		// Service Bookings hands a card back to the counter to be invoiced or
		// handed over; the counter picks up where that page left off.
		const params = new URLSearchParams(window.location.search);
		if (params.get("booking")) return openBooking(params.get("booking"));
		$("scan").focus();
	}

	async function openBooking(name) {
		try {
			loadBooking(await A3.call("a3_retail.api.service_pos.booking", { job_card: name }));
		} catch (error) {
			say(error.message, "error", error.title || "That booking would not open");
		}
	}

	return { start, state };
})();
