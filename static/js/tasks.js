document.addEventListener("DOMContentLoaded", function () {
  const repeatOnce = document.getElementById("repeatOnce");
  const repeatDaily = document.getElementById("repeatDaily");
  const onceFields = document.getElementById("onceFields");
  const repeatFields = document.getElementById("repeatFields");
  const dateInput = document.getElementById("taskDateInput");
  const timeOnce = document.getElementById("taskTimeOnce");
  const timeRepeat = document.getElementById("taskTimeRepeat");
  const everyDayBtn = document.getElementById("repeatEveryDayBtn");
  const repeatCheckboxes = repeatFields ? repeatFields.querySelectorAll('input[name="repeat_days"]') : [];

  if (!repeatOnce || !repeatDaily) return;

  function applyMode(isRepeat) {
    onceFields.classList.toggle("d-none", isRepeat);
    repeatFields.classList.toggle("d-none", !isRepeat);

    dateInput.disabled = isRepeat;
    dateInput.required = !isRepeat;
    timeOnce.disabled = isRepeat;
    timeOnce.required = !isRepeat;

    timeRepeat.disabled = !isRepeat;
    timeRepeat.required = isRepeat;
    repeatCheckboxes.forEach(function (cb) { cb.disabled = !isRepeat; });
  }

  repeatOnce.addEventListener("change", function () { applyMode(false); });
  repeatDaily.addEventListener("change", function () { applyMode(true); });

  if (everyDayBtn) {
    everyDayBtn.addEventListener("click", function () {
      repeatCheckboxes.forEach(function (cb) { cb.checked = true; });
    });
  }

  applyMode(false);

  // Reset the form (and mode) each time the "Add Task" modal is reopened,
  // so a previous repeat selection doesn't linger with the wrong fields disabled.
  const taskModal = document.getElementById("taskModal");
  if (taskModal) {
    taskModal.addEventListener("show.bs.modal", function () {
      taskModal.querySelector("form").reset();
      applyMode(false);
    });
  }
});
