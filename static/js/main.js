/* Aura Atelier — Storefront Interactions */

document.addEventListener("DOMContentLoaded", () => {
  // Mobile navigation drawer
  const menuBtn = document.getElementById("mobile-menu-btn");
  const drawer = document.getElementById("mobile-nav-drawer");
  if (menuBtn && drawer) {
    menuBtn.addEventListener("click", () => {
      const isOpen = drawer.classList.toggle("open");
      menuBtn.setAttribute("aria-expanded", String(isOpen));
    });
  }

  // Flash message dismissal & gentle auto-fade for success/info messages
  document.querySelectorAll("[data-flash]").forEach((el) => {
    const closeBtn = el.querySelector(".flash-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => el.remove());
    }
    if (el.classList.contains("flash-success") || el.classList.contains("flash-info")) {
      window.setTimeout(() => {
        el.style.transition = "opacity 0.35s ease";
        el.style.opacity = "0";
        window.setTimeout(() => el.remove(), 350);
      }, 5000);
    }
  });

  // Auto-submit sort dropdowns
  document.querySelectorAll("[data-auto-submit]").forEach((select) => {
    select.addEventListener("change", () => {
      if (select.form) {
        select.form.submit();
      }
    });
  });

  // Quantity stepper buttons on product detail page
  document.querySelectorAll("[data-stepper]").forEach((stepper) => {
    const input = stepper.querySelector('input[type="number"]');
    if (!input) return;
    stepper.querySelectorAll("[data-step]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const delta = parseInt(btn.dataset.step || "0", 10);
        const min = parseInt(input.min || "1", 10);
        const max = parseInt(input.max || "99", 10);
        const current = parseInt(input.value || "1", 10);
        const next = Math.min(max, Math.max(min, (Number.isNaN(current) ? 1 : current) + delta));
        input.value = String(next);
      });
    });
  });

  // Delete confirmation prompts
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const msg = form.getAttribute("data-confirm") || "Are you sure?";
      if (!window.confirm(msg)) {
        event.preventDefault();
      }
    });
  });

  // Admin product image selector live preview
  document.querySelectorAll("[data-image-preview]").forEach((select) => {
    const targetId = select.getAttribute("data-image-preview");
    const basePath = select.getAttribute("data-base-path") || "";
    const preview = targetId ? document.getElementById(targetId) : null;
    if (!preview) return;
    select.addEventListener("change", () => {
      preview.src = `${basePath}${select.value}`;
    });
  });

  // Progressive AJAX Add-to-Bag for product cards
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";
  const cartBadge = document.getElementById("header-cart-count");

  function showToast(message, type = "success") {
    const main = document.querySelector("main");
    if (!main) return;
    let container = main.querySelector(".flash-container");
    if (!container) {
      container = document.createElement("div");
      container.className = "container flash-container";
      container.setAttribute("role", "status");
      main.prepend(container);
    }
    const toast = document.createElement("div");
    toast.className = `flash flash-${type}`;
    const span = document.createElement("span");
    span.textContent = message;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "flash-close";
    btn.setAttribute("aria-label", "Dismiss");
    btn.textContent = "×";
    btn.addEventListener("click", () => toast.remove());
    toast.append(span, btn);
    container.append(toast);
    window.setTimeout(() => {
      toast.style.transition = "opacity 0.35s ease";
      toast.style.opacity = "0";
      window.setTimeout(() => toast.remove(), 350);
    }, 3800);
  }

  document.querySelectorAll("form.js-add-to-cart").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      if (!window.fetch || !window.FormData) return;
      event.preventDefault();
      const submitBtn = form.querySelector('button[type="submit"]');
      const originalLabel = submitBtn ? submitBtn.textContent : "";
      if (submitBtn) submitBtn.disabled = true;

      try {
        const res = await fetch(form.action, {
          method: "POST",
          body: new FormData(form),
          headers: {
            "X-Requested-With": "fetch",
            "X-CSRF-Token": csrfToken || "",
            Accept: "application/json",
          },
        });
        const data = await res.json();
        if (!res.ok || !data.ok) {
          showToast(data.error || "Could not add item to bag.", "error");
        } else {
          if (cartBadge && typeof data.cart_count === "number") {
            cartBadge.textContent = String(data.cart_count);
          }
          if (submitBtn) {
            submitBtn.textContent = "Added ✓";
            window.setTimeout(() => {
              submitBtn.textContent = originalLabel;
              submitBtn.disabled = false;
            }, 1100);
          }
          showToast(data.message || "Added to bag.", "success");
          return;
        }
      } catch (_err) {
        form.submit();
        return;
      }

      if (submitBtn) submitBtn.disabled = false;
    });
  });
});
