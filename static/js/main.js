// main.js — students will add JavaScript here as features are built

// Add / edit expense modal (profile page)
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

    const title = dialog.querySelector(".expense-modal__title");
    // The HTML holds the "add" version of the modal; editing overrides it.
    const addMode = {
        url: form.getAttribute("action"),
        title: title.textContent,
        button: saveButton.textContent,
    };

    function openModal(url, heading, buttonText, values) {
        form.reset();
        showError("");
        saveButton.disabled = false;
        form.setAttribute("action", url);
        title.textContent = heading;
        saveButton.textContent = buttonText;
        for (const [name, value] of Object.entries(values)) {
            form.elements[name].value = value;
        }
        dialog.showModal();
    }

    document.getElementById("expense-open").addEventListener("click", function () {
        openModal(addMode.url, addMode.title, addMode.button, {});
    });

    document.querySelectorAll(".profile-table__edit").forEach(function (button) {
        button.addEventListener("click", function () {
            const { url, amount, category, date, description } = button.dataset;
            openModal(url, "Edit expense", "Save changes", {
                amount, category, date, description,
            });
        });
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
            } else if (response.status === 200 || response.status === 201) {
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

// Delete expense confirmation (profile page)
(function () {
    const dialog = document.getElementById("expense-delete-dialog");
    if (!dialog) return;

    const summary = dialog.querySelector(".expense-modal__summary");
    const errorBox = dialog.querySelector(".auth-error");
    const deleteButton = dialog.querySelector(".expense-modal__delete");
    const genericError = "Could not delete the expense. Please try again.";
    let deleteUrl = "";

    function showError(message) {
        errorBox.textContent = message;
        errorBox.hidden = !message;
    }

    function fail() {
        showError(genericError);
        deleteButton.disabled = false;
    }

    document.querySelectorAll(".profile-table__delete").forEach(function (button) {
        button.addEventListener("click", function () {
            deleteUrl = button.dataset.url;
            summary.textContent = button.dataset.summary;
            showError("");
            deleteButton.disabled = false;
            dialog.showModal();
        });
    });

    dialog.querySelector(".expense-modal__cancel").addEventListener("click", function () {
        dialog.close();
    });

    deleteButton.addEventListener("click", async function () {
        showError("");
        deleteButton.disabled = true;

        try {
            const response = await fetch(deleteUrl, { method: "POST" });

            if (response.redirected) {
                window.location.assign(response.url);
            } else if (response.status === 200) {
                window.location.reload();
            } else {
                fail();
            }
        } catch (error) {
            fail();
        }
    });
})();
