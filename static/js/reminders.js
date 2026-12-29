document.addEventListener("DOMContentLoaded", function () {
  const host = document.getElementById("alarmToastHost");
  const notifyButton = document.getElementById("globalNotifyBtn");
  if (!host) return;
  const keyPrefix = "aura_due_reminders_seen:";

  function syncPermissionButton() {
    if (!notifyButton) return;
    const label = notifyButton.querySelector("span");
    if (!label) return;
    if (!("Notification" in window)) label.textContent = "Notifications unavailable";
    else if (Notification.permission === "granted") label.textContent = "Notifications enabled";
    else if (Notification.permission === "denied") label.textContent = "Notifications blocked";
    else label.textContent = "Enable notifications";
  }

  if (notifyButton) {
    notifyButton.addEventListener("click", function () {
      if (!("Notification" in window)) return syncPermissionButton();
      if (Notification.permission === "default") {
        Notification.requestPermission().then(syncPermissionButton).catch(syncPermissionButton);
      } else {
        syncPermissionButton();
      }
    });
  }
  syncPermissionButton();

  function poll() {
    fetch("/reminders/upcoming").then(function (response) {
      if (!response.ok) throw new Error("Reminder poll failed");
      return response.json();
    }).then(function (data) {
      const reminders = data.reminders || [];
      if (!reminders.length) return;
      const date = reminders[0].date || new Date().toISOString().slice(0, 10);
      const key = keyPrefix + date;
      const ids = reminders.map(function (reminder) { return reminder.id; }).sort().join(",");
      try {
        if (localStorage.getItem(key) === ids) return;
        localStorage.setItem(key, ids);
      } catch (e) {}

      // Outside the recognized-person chat, announce only that a reminder is
      // due. Names, titles, and descriptions stay inside the matched thread.
      if (window.auraVerifiedPerson) return;
      const toast = document.createElement("section");
      toast.className = "reminder-toast";
      toast.setAttribute("role", "status");
      const title = document.createElement("strong");
      title.textContent = "AURA reminder due";
      const message = document.createElement("span");
      message.textContent = "Open Aura and verify the person to review their reminder.";
      const open = document.createElement("a");
      open.href = "/assistant?recognize=1";
      open.textContent = "Open Aura →";
      toast.append(title, message, open);
      host.appendChild(toast);
      if ("Notification" in window && Notification.permission === "granted") {
        new Notification("AURA reminder due", { body: "Open Aura to review the reminder." });
      }
    }).catch(function () {});
  }

  poll();
  window.setInterval(poll, 15000);
});
