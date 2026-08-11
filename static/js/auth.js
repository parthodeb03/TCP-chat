document.addEventListener("DOMContentLoaded", () => {

    document.querySelectorAll(".show-password-checkbox").forEach(checkbox => {

        checkbox.addEventListener("change", () => {

            const targetId = checkbox.getAttribute("data-target");
            const input = document.getElementById(targetId);

            if (!input) return;

            input.type = checkbox.checked ? "text" : "password";
        });
    });
});