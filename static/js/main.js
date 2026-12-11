// main.js — students will add JavaScript here as features are built

// Add expense modal (profile page)
(function () {
    const dialog = document.getElementById("expense-dialog");
    if (!dialog) return;

    const form = dialog.querySelector("form");
    const errorBox = form.querySelector(".auth-error");
    const saveButton = form.querySelector('[type="submit"]');
    const genericError = "Could not save the expense. Please try again.";

    function showError(message) {
        errorBox.textContent = message;
        errorBox.hidden = !message;
    }

    function fail(message) {
        showError(message);
        saveButton.disabled = false;
    }

    document.getElementById("expense-open").addEventListener("click", function () {
        form.reset();
        showError("");
        dialog.showModal();
    });

    dialog.querySelector(".expense-modal__cancel").addEventListener("click", function () {
        dialog.close();
    });

    form.addEventListener("submit", async function (event) {
        event.preventDefault();
        showError("");
        saveButton.disabled = true;

        try {
            const response = await fetch(form.getAttribute("action"), {
                method: "POST",
                body: new FormData(form),
            });

            if (response.redirected) {
                window.location.assign(response.url);
            } else if (response.status === 201) {
                window.location.reload();
            } else if (response.status === 400) {
                fail((await response.json()).error || genericError);
            } else {
                fail(genericError);
            }
        } catch (error) {
            fail(genericError);
        }
    });
})();
