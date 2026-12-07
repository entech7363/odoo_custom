/** @odoo-module ignore **/
// CR-02 public verification page (/safex/verify). Plain script, own bundle: no Odoo framework needed.
(function () {
    "use strict";
    const $ = (id) => document.getElementById(id);
    const card = $("sfx_card");
    const form = $("sfx_form");
    if (!card || !form) {
        return; // page switched off in Settings
    }
    const STATES = ["sfx_s_form", "sfx_s_check", "sfx_s_ok", "sfx_s_no", "sfx_s_wait"];
    const MIN_CHECK_MS = 1500; // the "Checking" step stays at least this long
    const captchaKey = card.dataset.captchaKey;
    const serialInput = $("sfx_serial");
    const imeiInput = $("sfx_imei");
    const submitButton = form.querySelector("button[type=submit]");
    let busy = false;
    submitButton.disabled = false; // the form only works with this script: never a page change

    function show(id) {
        STATES.forEach((s) => ($(s).style.display = s === id ? "block" : "none"));
    }

    function wait(title, text, badge) {
        $("sfx_w_badge").textContent = badge || "Please wait";
        $("sfx_w_title").textContent = title;
        $("sfx_w_text").textContent = text;
        show("sfx_s_wait");
    }

    function animateChecking(serial) {
        $("sfx_chkline").textContent = "Serial " + serial;
        const steps = Array.from($("sfx_steps").children);
        steps.forEach((li) => li.classList.remove("on"));
        $("sfx_prog").style.width = "0";
        show("sfx_s_check");
        steps.forEach((li, i) =>
            setTimeout(() => {
                li.classList.add("on");
                $("sfx_prog").style.width = ((i + 1) / steps.length) * 100 + "%";
            }, (MIN_CHECK_MS / (steps.length + 1)) * (i + 1))
        );
        return new Promise((resolve) => setTimeout(resolve, MIN_CHECK_MS));
    }

    function captchaToken() {
        if (!captchaKey || !window.grecaptcha) {
            return Promise.resolve(null);
        }
        return new Promise((resolve) =>
            window.grecaptcha.ready(() =>
                window.grecaptcha
                    .execute(captchaKey, { action: "safex_verify" })
                    .then(resolve, () => resolve(null))
            )
        );
    }

    async function check(serial, imei) {
        const body = new FormData(form);
        body.set("serial_no", serial);
        body.set("imei", imei);
        const token = await captchaToken();
        if (token) {
            body.set("recaptcha_token_response", token);
        }
        const response = await fetch(form.dataset.checkUrl, { method: "POST", body, credentials: "same-origin" });
        if (!response.ok) {
            throw new Error("HTTP " + response.status);
        }
        return response.json();
    }

    form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        if (busy) {
            return;
        }
        const serial = serialInput.value.trim();
        const imei = imeiInput.value.trim();
        serialInput.setAttribute("aria-invalid", String(!serial));
        imeiInput.setAttribute("aria-invalid", String(!imei));
        if (!serial || !imei) {
            $("sfx_err").textContent = "Enter both the Serial Number and the IMEI.";
            (serial ? imeiInput : serialInput).focus();
            return;
        }
        $("sfx_err").textContent = "";
        busy = true;
        submitButton.disabled = true;
        let result;
        try {
            [result] = await Promise.all([check(serial, imei), animateChecking(serial)]);
        } catch {
            result = { status: "unavailable" };
        } finally {
            busy = false;
            submitButton.disabled = false;
        }
        switch (result.status) {
            case "verified":
                $("sfx_r_prod").textContent = result.product || "";
                $("sfx_r_dist").textContent = result.distributor || "";
                $("sfx_r_ser").textContent = serial;
                show("sfx_s_ok");
                break;
            case "not_found":
                show("sfx_s_no");
                break;
            case "rate_limited":
                wait("Too many attempts", "For security, verification is limited. Please wait a minute and try again.");
                break;
            case "captcha":
                wait("We couldn’t confirm the check", "Our security check didn’t pass. Please reload the page and try again.");
                break;
            case "bad_request":
                wait("Check the numbers", "The Serial Number or IMEI is not valid. Please check both numbers and try again.", "Invalid input");
                break;
            case "disabled":
                wait("Verification is not available", "Online verification is switched off at the moment. Please try again later.", "Not available");
                break;
            default:
                // Never say "not genuine" when the check itself failed
                wait("Verification temporarily unavailable", "We couldn’t reach the verification service. Please try again in a few minutes.", "Unavailable");
        }
    });

    card.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-sfx-back]")) {
            show("sfx_s_form");
            serialInput.focus();
        }
    });
})();
