document.addEventListener("DOMContentLoaded", function () {
  initSidebarToggle();
  initConfirmForms();
  initUserModal();
  initQuickAdd();
  initThemeToggle();
});

function initThemeToggle() {
  const buttons = document.querySelectorAll("[data-theme-toggle]");
  if (!buttons.length) return;

  function syncIcons(theme) {
    buttons.forEach(function (btn) {
      const icon = btn.querySelector("i");
      if (icon) icon.className = theme === "light" ? "bi bi-sun-fill" : "bi bi-moon-stars";
    });
  }

  syncIcons(document.documentElement.getAttribute("data-bs-theme"));

  buttons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      const current = document.documentElement.getAttribute("data-bs-theme") === "light" ? "light" : "dark";
      const next = current === "light" ? "dark" : "light";
      document.documentElement.setAttribute("data-bs-theme", next);
      syncIcons(next);

      fetch("/settings/theme", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ theme: next }),
      }).catch(function () {});
    });
  });
}

function initSidebarToggle() {
  const toggleBtn = document.getElementById("sidebarToggle");
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  if (!toggleBtn || !sidebar) return;

  function closeSidebar() {
    sidebar.classList.remove("show");
    if (backdrop) backdrop.classList.remove("show");
  }

  toggleBtn.addEventListener("click", function () {
    sidebar.classList.toggle("show");
    if (backdrop) backdrop.classList.toggle("show");
  });

  if (backdrop) backdrop.addEventListener("click", closeSidebar);
}

function initConfirmForms() {
  document.querySelectorAll(".confirm-form").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      const message = form.dataset.confirmMessage || "Are you sure?";
      if (!confirm(message)) {
        e.preventDefault();
      }
    });
  });
}

function clearInvalid(form) {
  form.querySelectorAll(".is-invalid").forEach(function (el) {
    el.classList.remove("is-invalid");
  });
}

function validateUserForm(form) {
  let valid = true;
  clearInvalid(form);

  const name = form.querySelector('[name="name"]');
  if (name && !name.value.trim()) {
    name.classList.add("is-invalid");
    valid = false;
  }

  const age = form.querySelector('[name="age"]');
  if (age) {
    const ageVal = parseInt(age.value, 10);
    if (isNaN(ageVal) || ageVal < 1 || ageVal > 120) {
      age.classList.add("is-invalid");
      valid = false;
    }
  }

  const phone = form.querySelector('[name="emergency_phone"]');
  if (phone) {
    const digits = phone.value.replace(/\D/g, "");
    if (digits.length < 7 || digits.length > 15) {
      phone.classList.add("is-invalid");
      valid = false;
    }
  }

  ["class", "school", "occupation", "emergency_name"].forEach(function (field) {
    const input = form.querySelector('[name="' + field + '"]');
    if (input && input.hasAttribute("required") && !input.value.trim()) {
      input.classList.add("is-invalid");
      valid = false;
    }
  });

  return valid;
}

function initUserModal() {
  const form = document.getElementById("userForm");
  if (!form) return;

  const addBtn = document.getElementById("addUserBtn");
  const modalLabel = document.getElementById("userModalLabel");

  if (addBtn) {
    addBtn.addEventListener("click", function () {
      form.reset();
      form.action = form.dataset.addUrl;
      if (modalLabel) modalLabel.textContent = form.dataset.addTitle || "Add";
      clearInvalid(form);
    });
  }

  document.querySelectorAll(".edit-user-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      form.reset();
      clearInvalid(form);
      form.action = btn.dataset.editUrl;
      if (modalLabel) modalLabel.textContent = btn.dataset.editTitle || "Edit";

      Object.keys(btn.dataset).forEach(function (key) {
        if (key === "editUrl" || key === "editTitle") return;
        const input = form.querySelector('[name="' + key + '"]');
        if (input) input.value = btn.dataset[key];
      });
    });
  });

  form.addEventListener("submit", function (e) {
    if (!validateUserForm(form)) {
      e.preventDefault();
    }
  });
}

function initQuickAdd() {
  const params = new URLSearchParams(window.location.search);
  if (params.get("add") === "1") {
    const addBtn = document.getElementById("addUserBtn");
    if (addBtn) {
      addBtn.click();
      const modalEl = document.getElementById("userModal");
      if (modalEl && window.bootstrap) {
        const modal = window.bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();
      }
    }
  }
}
