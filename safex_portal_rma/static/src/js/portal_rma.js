import publicWidget from "@web/legacy/js/public/public_widget";
import { rpc } from "@web/core/network/rpc";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dialog } from "@web/core/dialog/dialog";
import { Component, onMounted, useRef, useState } from "@odoo/owl";

/** Third-party serials are compared ignoring case, spaces and separators (as on the server). */
function normalizeSerial(serial) {
    return (serial || "").replace(/[\s\-_./]/g, "").toUpperCase();
}

async function verifyDevice(serialNo, imei) {
    return rpc("/my/rma/verify_device", { serial_no: serialNo, imei: imei });
}

const ACCESSORY_TEXTS = {
    acc_battery: {
        kind: "battery",
        title: _t("Battery Serial Number"),
        label: _t("Enter the serial number printed on the battery you send."),
        placeholder: _t("Battery serial number"),
    },
    acc_dock: {
        kind: "dock",
        title: _t("Docking Station Serial Number"),
        label: _t("Enter the serial number printed on the docking station you send."),
        placeholder: _t("Docking station serial number"),
    },
};

/** Pop-up asking the battery / docking station serial number, verified before it is accepted. */
class AccessorySerialDialog extends Component {
    static template = "safex_portal_rma.AccessorySerialDialog";
    static components = { Dialog };
    static props = {
        kind: String,
        title: String,
        label: String,
        placeholder: String,
        serial: { type: String, optional: true },
        onVerified: Function,
        close: Function,
    };

    setup() {
        this.state = useState({ serial: this.props.serial || "", message: "", busy: false });
        this.serialInput = useRef("serialInput");
        onMounted(() => this.serialInput.el?.focus());
    }

    async onVerify() {
        const serial = this.state.serial.trim();
        if (!serial) {
            this.state.message = _t("Enter the serial number.");
            return;
        }
        this.state.busy = true;
        try {
            const result = await rpc("/my/rma/verify_accessory", { kind: this.props.kind, serial_no: serial });
            if (result.verified) {
                this.props.onVerified(result.serial_no);
                this.props.close();
            } else {
                this.state.message = result.message || _t("Serial number not found.");
            }
        } finally {
            this.state.busy = false;
        }
    }
}

function renderResult(container, result) {
    container.replaceChildren();
    const alert = document.createElement("div");
    alert.setAttribute("role", "alert");
    if (result.verified && result.status === "other_dealer") {
        // CR-04: sold through another dealer: only the product and that dealer are shown.
        alert.className = "alert alert-warning mb-0";
        alert.textContent = _t("⚠ %(product)s (S/N %(serial)s) was sold through %(distributor)s.", {
            product: result.product_name,
            serial: result.serial_no,
            distributor: result.distributor,
        });
    } else if (result.verified) {
        alert.className = "alert alert-success mb-0";
        const title = document.createElement("strong");
        title.textContent = _t("Verified: %(product)s (S/N %(serial)s)", {
            product: result.product_name,
            serial: result.serial_no,
        });
        alert.append(title);
        const details = [
            [_t("Delivered on"), result.delivery_date],
            [_t("Last RMA"), result.last_rma],
        ].filter(([, value]) => value);
        if (details.length) {
            const list = document.createElement("div");
            list.className = "small mt-1";
            list.textContent = details.map(([label, value]) => `${label}: ${value}`).join(" · ");
            alert.append(list);
        }
    } else {
        alert.className = "alert alert-danger mb-0";
        alert.textContent = result.message || _t("Device verification failed.");
    }
    container.append(alert);
}

/** Standalone verification tool (/my/verify). */
publicWidget.registry.SafexVerifyTool = publicWidget.Widget.extend({
    selector: ".o_safex_verify_tool",
    events: {
        "click .o_safex_verify_btn": "_onVerify",
    },

    async _onVerify(ev) {
        ev.preventDefault();
        const serial = this.el.querySelector("#safex_verify_serial").value.trim();
        const imei = this.el.querySelector("#safex_verify_imei").value.trim();
        const result = await verifyDevice(serial, imei);
        renderResult(this.el.querySelector(".o_safex_verify_result"), result);
    },
});

/** Multi-device RMA form (/my/rma/new): each device is verified before it is added. */
publicWidget.registry.SafexRmaNewForm = publicWidget.Widget.extend({
    selector: ".o_safex_rma_new_form",
    events: {
        "click .o_safex_add_device": "_onAddDevice",
        "click .o_safex_add_third_party": "_onAddThirdParty",
        submit: "_onSubmit",
        "click .o_safex_device_rows": "_onRowsClick",
        "change .o_safex_device_rows": "_onRowsChange",
    },

    start() {
        this.nextIndex = 0;
        this.rows = this.el.querySelector(".o_safex_device_rows");
        this.template = this.el.querySelector(".o_safex_device_template");
        this.submitButton = this.el.querySelector(".o_safex_submit_rma");
        this.resultEl = this.el.querySelector(".o_safex_verify_result");
        this.tpResultEl = this.el.querySelector(".o_safex_tp_result");
        this.tpAck = this.el.querySelector(".o_safex_tp_ack");
        this._restoreDevices();
        return this._super(...arguments);
    },

    /** After a refused submission the server sends back the devices entered: show them again. */
    _restoreDevices() {
        let devices = [];
        try {
            devices = JSON.parse(this.el.dataset.safexDevices || "[]");
        } catch {
            return;
        }
        for (const device of devices) {
            const thirdParty = device.third_party
                ? { brandId: device.tp_brand_id, model: device.tp_model }
                : null;
            const card = this._addRow(
                device.serial, device.imei, device.product_name,
                device.other_dealer_confirmed ? device.distributor : "",
                thirdParty
            );
            for (const input of card.querySelectorAll("[data-name]")) {
                const name = input.dataset.name;
                if (["serial", "imei", "photos", "third_party", "tp_brand_id", "tp_model"].includes(name)
                    || !(name in device)) {
                    continue;
                }
                if (input.type === "checkbox") {
                    input.checked = Boolean(device[name]);
                    const block = card.querySelector(`.o_safex_acc_sno[data-accessory="${name}"]`);
                    if (block) {
                        this._showAccessorySerial(card, block, input.checked);
                    }
                } else {
                    input.value = device[name] || "";
                }
            }
        }
    },

    async _onAddDevice(ev) {
        ev.preventDefault();
        // One device at a time: no second lookup / add while one is checked or its popup is open.
        if (this.adding) {
            return;
        }
        this.adding = true;
        let popupOpen = false;
        try {
            popupOpen = await this._verifyAndAdd();
        } finally {
            if (!popupOpen) {
                this.adding = false;
            }
        }
    },

    /** Returns true when the "sold through another dealer" popup was opened (it ends the add itself). */
    async _verifyAndAdd() {
        const serialInput = this.el.querySelector("#safex_new_serial");
        const imeiInput = this.el.querySelector("#safex_new_imei");
        const serial = serialInput.value.trim();
        const imei = imeiInput.value.trim();
        const result = await verifyDevice(serial, imei);
        if (result.verified && this._hasDevice(result.serial_no)) {
            renderResult(this.resultEl, { verified: false, message: _t("This device is already in the RMA.") });
            return false;
        }
        renderResult(this.resultEl, result);
        if (!result.verified) {
            return false;
        }
        const add = () => {
            // The device's own serial is submitted, whatever identifier the dealer typed.
            this._addRow(
                result.serial_no, imei, result.product_name,
                result.status === "other_dealer" ? result.distributor : ""
            );
            serialInput.value = "";
            imeiInput.value = "";
            if (result.status === "other_dealer") {
                this.resultEl.replaceChildren(); // the card shows the "Sold through" badge
            }
        };
        if (result.status !== "other_dealer") {
            add();
            return false;
        }
        // CR-04: device sold through another dealer: the dealer may still raise an RMA for it.
        this.call("dialog", "add", ConfirmationDialog, {
            title: _t("Device sold through another dealer"),
            body: _t("⚠ This device was sold through %(distributor)s. You can still raise an RMA for it.", {
                distributor: result.distributor,
            }),
            confirmLabel: _t("Proceed to RMA"),
            cancelLabel: _t("Cancel"),
            confirm: add,
            cancel: () => {},
        }, {
            onClose: () => {
                this.adding = false;
            },
        });
        return true;
    },

    _hasDevice(serial) {
        return [...this.rows.querySelectorAll(".o_safex_device_card")].some(
            (card) => !card.dataset.thirdParty && card.dataset.serial === serial
        );
    },

    _hasThirdPartyDevice(serial) {
        const key = normalizeSerial(serial);
        return [...this.rows.querySelectorAll(".o_safex_device_card")].some(
            (card) => card.dataset.thirdParty && normalizeSerial(card.dataset.serial) === key
        );
    },

    /** Third-party device: added as typed, without verification (its repair is chargeable). */
    _onAddThirdParty(ev) {
        ev.preventDefault();
        const brandSelect = this.el.querySelector("#safex_tp_brand");
        const modelInput = this.el.querySelector("#safex_tp_model");
        const serialInput = this.el.querySelector("#safex_tp_serial");
        const imeiInput = this.el.querySelector("#safex_tp_imei");
        const model = modelInput.value.trim();
        const serial = serialInput.value.trim();
        const showError = (message) => {
            this.tpResultEl.replaceChildren();
            const alert = document.createElement("div");
            alert.className = "alert alert-danger mb-0";
            alert.setAttribute("role", "alert");
            alert.textContent = message;
            this.tpResultEl.append(alert);
        };
        if (!brandSelect.value || !model || !normalizeSerial(serial)) {
            showError(_t("Select the brand and enter the model and serial number of the device."));
            return;
        }
        if (this._hasThirdPartyDevice(serial)) {
            showError(_t("This device is already in the RMA."));
            return;
        }
        this.tpResultEl.replaceChildren();
        const brandName = brandSelect.options[brandSelect.selectedIndex].text;
        this._addRow(serial, imeiInput.value.trim(), `${brandName} ${model}`, "", {
            brandId: brandSelect.value,
            model,
        });
        brandSelect.value = "";
        modelInput.value = "";
        serialInput.value = "";
        imeiInput.value = "";
    },

    /** The form is sent once: the button is disabled while the RMA is created. */
    _onSubmit() {
        this.submitButton.disabled = true;
    },

    /** otherDealer: name of the dealer the device was sold through, once the dealer confirmed it.
     *  thirdParty: {brandId, model} of a third-party device. */
    _addRow(serial, imei, productName, otherDealer = "", thirdParty = null) {
        const idx = this.nextIndex++;
        const card = this.template.firstElementChild.cloneNode(true);
        card.dataset.serial = serial;
        if (thirdParty) {
            card.dataset.thirdParty = "1";
        }
        card.querySelector(".o_safex_device_title").textContent = productName ? `${productName} - ${serial}` : serial;
        card.querySelector(".o_safex_index").value = idx;
        for (const input of card.querySelectorAll("[data-name]")) {
            input.name = `${input.dataset.name}_${idx}`;
            if (input.dataset.required) {
                input.required = true;
            }
        }
        card.querySelector('[data-name="serial"]').value = serial;
        card.querySelector('[data-name="imei"]').value = imei;
        card.querySelector('[data-name="other_dealer_confirmed"]').value = otherDealer ? "1" : "";
        if (thirdParty) {
            card.querySelector('[data-name="third_party"]').value = "1";
            card.querySelector('[data-name="tp_brand_id"]').value = thirdParty.brandId;
            card.querySelector('[data-name="tp_model"]').value = thirdParty.model;
            card.querySelector(".o_safex_third_party_badge").classList.remove("d-none");
        }
        if (otherDealer) {
            const badge = card.querySelector(".o_safex_other_dealer_badge");
            badge.textContent = _t("Sold through %(distributor)s", { distributor: otherDealer });
            badge.classList.remove("d-none");
        }
        this.rows.append(card);
        this._updateSubmit();
        return card;
    },

    _onRowsClick(ev) {
        const removeButton = ev.target.closest(".o_safex_remove_device");
        if (removeButton) {
            removeButton.closest(".o_safex_device_card").remove();
            this._updateSubmit();
        }
    },

    /** Ticking Battery / Docking Station asks its serial number in a pop-up, verified at once: the
     *  accessory stays ticked only with a verified serial number (shown read-only on the card). */
    _onRowsChange(ev) {
        const checkbox = ev.target;
        if (checkbox.type !== "checkbox") {
            return;
        }
        const card = checkbox.closest(".o_safex_device_card");
        const block = card.querySelector(`.o_safex_acc_sno[data-accessory="${checkbox.dataset.name}"]`);
        const texts = ACCESSORY_TEXTS[checkbox.dataset.name];
        if (!block || !texts) {
            return;
        }
        if (card.dataset.thirdParty) {
            // Third-party device: the accessory serial number is typed on the card, not verified.
            this._showAccessorySerial(card, block, checkbox.checked);
            return;
        }
        const input = block.querySelector("input");
        const setSerial = (serial) => {
            input.value = serial;
            checkbox.checked = Boolean(serial);
            block.classList.toggle("d-none", !serial);
            input.required = Boolean(serial);
        };
        if (!checkbox.checked) {
            setSerial("");
            return;
        }
        checkbox.checked = false; // ticked again once the serial number is verified
        let verified = false;
        this.call("dialog", "add", AccessorySerialDialog, {
            kind: texts.kind,
            title: texts.title,
            label: texts.label,
            placeholder: texts.placeholder,
            serial: input.value,
            onVerified: (serial) => {
                verified = true;
                setSerial(serial);
            },
        }, {
            onClose: () => {
                if (!verified) {
                    setSerial("");
                }
            },
        });
    },

    /** Shows / hides a ticked accessory's serial number (typed directly on a third-party device). */
    _showAccessorySerial(card, block, shown) {
        const input = block.querySelector("input");
        block.classList.toggle("d-none", !shown);
        input.required = shown;
        if (card.dataset.thirdParty) {
            input.readOnly = false;
            if (!shown) {
                input.value = "";
            }
        }
    },

    _updateSubmit() {
        this.submitButton.disabled = !this.rows.querySelector(".o_safex_device_card");
        // Third-party devices are chargeable: the dealer confirms it before submitting.
        const hasThirdParty = Boolean(this.rows.querySelector(".o_safex_device_card[data-third-party]"));
        this.tpAck.classList.toggle("d-none", !hasThirdParty);
        const ack = this.tpAck.querySelector("input");
        ack.required = hasThirdParty;
        if (!hasThirdParty) {
            ack.checked = false;
        }
    },
});
