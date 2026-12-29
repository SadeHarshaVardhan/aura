document.addEventListener("DOMContentLoaded", function () {
  const host = document.getElementById("alarmToastHost");
  if (!host) return;
  const shown = new Set();

  function poll() {
    fetch("/alarms/due").then(function (response) {
      if (!response.ok) throw new Error("Alarm poll failed");
      return response.json();
    }).then(function (data) {
      (data.alarms || []).forEach(showAlarm);
    }).catch(function () {});
  }

  function showAlarm(alarm) {
    if (shown.has(alarm.id)) return;
    shown.add(alarm.id);
    const toast = document.createElement("section");
    toast.className = "alarm-toast";
    toast.setAttribute("role", "alert");
    const heading = document.createElement("div");
    heading.className = "alarm-toast-heading";
    heading.innerHTML = '<i class="bi bi-alarm-fill"></i> Alarm';
    const label = document.createElement("strong");
    label.className = "alarm-toast-label";
    label.textContent = alarm.label;
    const time = document.createElement("span");
    time.className = "alarm-toast-time";
    time.textContent = alarm.time;
    const actions = document.createElement("div");
    actions.className = "alarm-toast-actions";
    const snooze = document.createElement("button");
    snooze.type = "button";
    snooze.className = "btn btn-sm btn-outline-light";
    snooze.textContent = "Snooze 5 min";
    snooze.addEventListener("click", function () {
      action("/alarms/" + encodeURIComponent(alarm.id) + "/snooze", toast);
    });
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "btn btn-sm btn-accent";
    dismiss.textContent = "Dismiss";
    dismiss.addEventListener("click", function () {
      action("/alarms/" + encodeURIComponent(alarm.id) + "/dismiss", toast);
    });
    actions.append(snooze, dismiss);
    toast.append(heading, label, time, actions);
    host.appendChild(toast);
    if ("speechSynthesis" in window && "SpeechSynthesisUtterance" in window) {
      window.speechSynthesis.cancel();
      window.speechSynthesis.speak(new SpeechSynthesisUtterance("Alarm. " + alarm.label));
    }
    if ("Notification" in window && Notification.permission === "granted") {
      new Notification("AURA alarm", { body: alarm.label + " · " + alarm.time });
    }
  }

  function action(url, toast) {
    fetch(url, { method: "POST" }).then(function (response) {
      if (!response.ok) throw new Error("Alarm action failed");
      return response.json();
    }).then(function (result) {
      if (!result.success) throw new Error("Alarm action failed");
      toast.remove();
      shown.clear();
      poll();
    }).catch(function () {});
  }

  poll();
  window.setInterval(poll, 15000);
});
