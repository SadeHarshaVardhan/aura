document.addEventListener("DOMContentLoaded", function () {
  const simStream = document.getElementById("simulationStream");
  const simPlaceholder = document.getElementById("simulationPlaceholder");
  const simLoading = document.getElementById("simulationLoading");
  const simToggle = document.getElementById("simulationToggle");
  const simError = document.getElementById("simulationError");

  const regStream = document.getElementById("registerStream");
  const regPlaceholder = document.getElementById("registerPlaceholder");
  const regLoading = document.getElementById("registerLoading");
  const regStartBtn = document.getElementById("registerStartBtn");
  const regCaptureBtn = document.getElementById("registerCaptureBtn");
  const regStopBtn = document.getElementById("registerStopBtn");
  const regName = document.getElementById("registerName");
  const regUserChoice = document.getElementById("registerUserChoice");
  const regStatus = document.getElementById("registerStatus");

  const recStream = document.getElementById("recognizeStream");
  const recPlaceholder = document.getElementById("recognizePlaceholder");
  const recLoading = document.getElementById("recognizeLoading");
  const recToggle = document.getElementById("recognizeToggle");
  const recError = document.getElementById("recognizeError");
  const recGreeting = document.getElementById("recognizeGreeting");
  const recGreetingText = document.getElementById("recognizeGreetingText");
  const recScheduleList = document.getElementById("recognizeScheduleList");

  if (!simToggle || !regStartBtn || !recToggle) return;

  let activeFeature = null; // null | "simulation" | "register" | "recognize"
  let recognizePollTimer = null;

  function speak(text) {
    if (!text || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
  }

  function bust(url) {
    return url + "?t=" + Date.now();
  }

  // ---------- buffering/loading overlay while the camera opens ----------
  // Covers both the cv2.VideoCapture open lag (the POST /start round trip)
  // and the time until the first MJPEG frame actually paints, so the
  // stream never looks frozen or blank mid-open. A safety timeout keeps
  // it from getting stuck showing "Opening camera..." forever if the
  // first-frame "load" event never fires in a given browser.
  const LOADING_TIMEOUT_MS = 8000;
  const loadingTimers = new WeakMap();

  function showLoading(overlayEl) {
    if (!overlayEl) return;
    overlayEl.classList.add("show");
  }

  function hideLoading(overlayEl) {
    if (!overlayEl) return;
    overlayEl.classList.remove("show");
    const timer = loadingTimers.get(overlayEl);
    if (timer) {
      clearTimeout(timer);
      loadingTimers.delete(overlayEl);
    }
  }

  function armLoadingUntilFirstFrame(imgEl, overlayEl) {
    showLoading(overlayEl);
    const timer = setTimeout(function () { hideLoading(overlayEl); }, LOADING_TIMEOUT_MS);
    loadingTimers.set(overlayEl, timer);
    imgEl.onload = function () { hideLoading(overlayEl); };
    imgEl.onerror = function () { hideLoading(overlayEl); };
  }

  function resetSimulationUI() {
    simStream.src = "";
    simStream.classList.add("d-none");
    simPlaceholder.classList.remove("d-none");
    simToggle.textContent = "Start Simulation";
    hideLoading(simLoading);
  }

  function resetRegisterUI() {
    regStream.src = "";
    regStream.classList.add("d-none");
    regPlaceholder.classList.remove("d-none");
    regStartBtn.disabled = false;
    regCaptureBtn.disabled = true;
    regStopBtn.disabled = true;
    hideLoading(regLoading);
  }

  function stopRecognizePolling() {
    if (recognizePollTimer) {
      clearInterval(recognizePollTimer);
      recognizePollTimer = null;
    }
  }

  function resetRecognizeUI() {
    recStream.src = "";
    recStream.classList.add("d-none");
    recPlaceholder.classList.remove("d-none");
    recToggle.textContent = "Start Recognition";
    recGreeting.classList.add("d-none");
    stopRecognizePolling();
    hideLoading(recLoading);
  }

  function showRecognizeEvent(event) {
    recGreetingText.textContent = event.greeting;
    recScheduleList.innerHTML = "";
    (event.schedule_text || "").split("\n").filter(Boolean).forEach(function (line) {
      const li = document.createElement("li");
      li.textContent = line;
      recScheduleList.appendChild(li);
    });
    recGreeting.classList.remove("d-none");
  }

  function deactivateOthers(except) {
    if (except !== "simulation" && activeFeature === "simulation") resetSimulationUI();
    if (except !== "register" && activeFeature === "register") resetRegisterUI();
    if (except !== "recognize" && activeFeature === "recognize") resetRecognizeUI();
  }

  function activateSimulationUI() {
    activeFeature = "simulation";
    simPlaceholder.classList.add("d-none");
    simStream.classList.remove("d-none");
    armLoadingUntilFirstFrame(simStream, simLoading);
    simStream.src = bust("/vision/simulation/stream");
    simToggle.textContent = "Stop Simulation";
  }

  function activateRegisterUI() {
    activeFeature = "register";
    regPlaceholder.classList.add("d-none");
    regStream.classList.remove("d-none");
    armLoadingUntilFirstFrame(regStream, regLoading);
    regStream.src = bust("/vision/faces/stream");
    regStartBtn.disabled = true;
    regCaptureBtn.disabled = false;
    regStopBtn.disabled = false;
  }

  function pollRecognizeStatus() {
    fetch("/vision/recognize/status")
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (!data.active || !data.event) return;
        showRecognizeEvent(data.event);
        speak(data.event.greeting);
      })
      .catch(function () {});
  }

  function activateRecognizeUI() {
    activeFeature = "recognize";
    recPlaceholder.classList.add("d-none");
    recStream.classList.remove("d-none");
    armLoadingUntilFirstFrame(recStream, recLoading);
    recStream.src = bust("/vision/recognize/stream");
    recToggle.textContent = "Stop Recognition";
    recGreeting.classList.add("d-none");
    recognizePollTimer = setInterval(pollRecognizeStatus, 1500);
  }

  // ---------- sync UI with the camera's real state on load ----------
  // The camera is one shared resource - a mode started from the Aura
  // chat page's compact widget (or a previous visit) is still visible
  // here, so check before assuming "off".

  fetch("/vision/status")
    .then(function (res) { return res.json(); })
    .then(function (data) {
      if (data.mode === "simulation") activateSimulationUI();
      else if (data.mode === "face_register") activateRegisterUI();
      else if (data.mode === "face_watch") activateRecognizeUI();
    })
    .catch(function () {});

  // ---------- simulation ----------

  simToggle.addEventListener("click", function () {
    simError.textContent = "";
    if (activeFeature === "simulation") {
      fetch("/vision/simulation/stop", { method: "POST" }).catch(function () {});
      resetSimulationUI();
      activeFeature = null;
      return;
    }

    deactivateOthers("simulation");
    fetch("/vision/simulation/start", { method: "POST" })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (!data.success) {
          simError.textContent = data.error || "Could not start the camera.";
          return;
        }
        activateSimulationUI();
      })
      .catch(function () {
        simError.textContent = "Could not reach the server.";
      });
  });

  // ---------- register ----------

  regStartBtn.addEventListener("click", function () {
    regStatus.textContent = "";
    deactivateOthers("register");
    fetch("/vision/faces/start", { method: "POST" })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (!data.success) {
          regStatus.textContent = data.error || "Could not start the camera.";
          return;
        }
        activateRegisterUI();
      })
      .catch(function () {
        regStatus.textContent = "Could not reach the server.";
      });
  });

  regCaptureBtn.addEventListener("click", function () {
    const name = regName.value.trim();
    if (!name) {
      regStatus.textContent = "Enter a name first.";
      return;
    }
    regStatus.textContent = "Capturing...";
    regCaptureBtn.disabled = true;
    fetch("/vision/faces/capture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name, user_choice: regUserChoice.value }),
    })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        regCaptureBtn.disabled = false;
        if (!data.success) {
          regStatus.textContent = data.error || "Couldn't capture a face.";
          return;
        }
        regStatus.textContent = "Registered " + data.face.name + "!";
        regName.value = "";
        setTimeout(function () { window.location.reload(); }, 900);
      })
      .catch(function () {
        regCaptureBtn.disabled = false;
        regStatus.textContent = "Could not reach the server.";
      });
  });

  regStopBtn.addEventListener("click", function () {
    fetch("/vision/faces/stop", { method: "POST" }).catch(function () {});
    resetRegisterUI();
    activeFeature = null;
  });

  // ---------- recognize ----------

  recToggle.addEventListener("click", function () {
    recError.textContent = "";
    if (activeFeature === "recognize") {
      fetch("/vision/recognize/stop", { method: "POST" }).catch(function () {});
      resetRecognizeUI();
      activeFeature = null;
      return;
    }

    deactivateOthers("recognize");
    fetch("/vision/recognize/start", { method: "POST" })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (!data.success) {
          recError.textContent = data.error || "Could not start the camera.";
          return;
        }
        activateRecognizeUI();
      })
      .catch(function () {
        recError.textContent = "Could not reach the server.";
      });
  });

  // ---------- fullscreen (expand a stream to the whole screen, minimize back) ----------

  document.querySelectorAll(".vision-fullscreen-btn").forEach(function (btn) {
    const wrap = btn.closest(".vision-stream-wrap");
    if (!wrap) return;
    btn.addEventListener("click", function () {
      if (document.fullscreenElement === wrap) {
        document.exitFullscreen();
      } else if (wrap.requestFullscreen) {
        wrap.requestFullscreen();
      }
    });
  });

  document.addEventListener("fullscreenchange", function () {
    document.querySelectorAll(".vision-fullscreen-btn").forEach(function (btn) {
      const wrap = btn.closest(".vision-stream-wrap");
      const icon = btn.querySelector("i");
      if (!icon) return;
      icon.className = document.fullscreenElement === wrap ? "bi bi-fullscreen-exit" : "bi bi-arrows-fullscreen";
    });
  });
});
