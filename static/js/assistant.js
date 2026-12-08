document.addEventListener("DOMContentLoaded", function () {
  const messages = document.getElementById("assistantMessages");
  const form = document.getElementById("assistantForm");
  const input = document.getElementById("assistantInput");
  const micButton = document.getElementById("micButton");
  const speakerToggle = document.getElementById("speakerToggle");
  const mentionDropdown = document.getElementById("mentionDropdown");
  const confirmTemplate = document.getElementById("chatConfirmTemplate");

  if (!messages || !form) return;

  const history = [];
  let allUsers = [];
  let speechEnabled = true;

  const bubbleClasses = {
    user: "user",
    assistant: "assistant",
    success: "notice notice-success",
    error: "notice notice-error",
    activity: "notice notice-activity",
  };

  function addBubble(role, text) {
    const bubble = document.createElement("div");
    bubble.className = "chat-bubble " + (bubbleClasses[role] || "assistant");
    bubble.textContent = text;
    messages.appendChild(bubble);
    messages.scrollTop = messages.scrollHeight;
    return bubble;
  }

  // ---------- bootstrap data (known people, for @mention autocomplete) ----------

  (function loadBootstrapData() {
    const dataEl = document.getElementById("assistantBootstrapData");
    if (!dataEl) return;
    let data;
    try {
      data = JSON.parse(dataEl.textContent);
    } catch (e) {
      return;
    }
    const grouped = data.users || {};
    Object.keys(grouped).forEach(function (type) {
      (grouped[type] || []).forEach(function (u) {
        allUsers.push({ type: type, id: u.id, name: u.name });
      });
    });
  })();

  // ---------- text-to-speech (Aura talks back) ----------

  function speak(text) {
    if (!speechEnabled || !text || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
  }

  if (speakerToggle) {
    speakerToggle.addEventListener("click", function () {
      speechEnabled = !speechEnabled;
      const icon = speakerToggle.querySelector("i");
      if (!speechEnabled) {
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
        if (icon) icon.className = "bi bi-volume-mute-fill";
        speakerToggle.classList.add("muted");
      } else {
        if (icon) icon.className = "bi bi-volume-up-fill";
        speakerToggle.classList.remove("muted");
      }
    });
  }

  // ---------- @mention autocomplete ----------

  let activeMention = null; // { at, length }

  function hideMentionDropdown() {
    mentionDropdown.classList.remove("show");
    mentionDropdown.innerHTML = "";
    activeMention = null;
  }

  function typeLabel(type) {
    return type === "student" ? "Student" : type === "adult" ? "Adult" : "Elderly";
  }

  function renderMentionDropdown(matches, at, queryLength) {
    activeMention = { at: at, length: queryLength };
    mentionDropdown.innerHTML = "";
    matches.forEach(function (u) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "mention-item";
      item.innerHTML = '<span class="mention-name"></span><span class="mention-type"></span>';
      item.querySelector(".mention-name").textContent = u.name;
      item.querySelector(".mention-type").textContent = typeLabel(u.type);
      item.addEventListener("mousedown", function (e) {
        e.preventDefault();
        insertMention(u.name);
      });
      mentionDropdown.appendChild(item);
    });
    mentionDropdown.classList.add("show");
  }

  function insertMention(name) {
    if (!activeMention) return;
    const value = input.value;
    const before = value.slice(0, activeMention.at);
    const after = value.slice(activeMention.at + 1 + activeMention.length);
    const inserted = "@" + name + " ";
    input.value = before + inserted + after;
    const cursor = before.length + inserted.length;
    input.setSelectionRange(cursor, cursor);
    hideMentionDropdown();
    input.focus();
  }

  function updateMentionDropdown() {
    const pos = input.selectionStart;
    const value = input.value;
    const at = value.lastIndexOf("@", pos - 1);
    if (at === -1) {
      hideMentionDropdown();
      return;
    }
    const query = value.slice(at + 1, pos);
    if (!query.length || query.length > 40 || query.indexOf("\n") !== -1) {
      hideMentionDropdown();
      return;
    }
    const needle = query.toLowerCase();
    const matches = allUsers
      .filter(function (u) { return u.name.toLowerCase().indexOf(needle) !== -1; })
      .slice(0, 6);
    if (!matches.length) {
      hideMentionDropdown();
      return;
    }
    renderMentionDropdown(matches, at, query.length);
  }

  input.addEventListener("input", updateMentionDropdown);
  input.addEventListener("keydown", function (e) {
    if (e.key === "Escape") hideMentionDropdown();
  });
  input.addEventListener("blur", function () {
    setTimeout(hideMentionDropdown, 150);
  });

  // ---------- confirm card (scheduling) ----------

  function addConfirmCard(task) {
    const card = confirmTemplate.content.firstElementChild.cloneNode(true);
    card.querySelector('[data-field="title"]').value = task.title || "";
    card.querySelector('[data-field="description"]').value = task.description || "";
    card.querySelector('[data-field="date"]').value = task.date || "";
    card.querySelector('[data-field="time"]').value = task.time || "";

    const select = card.querySelector('[data-field="user_choice"]');
    if (task.user_choice) select.value = task.user_choice;

    card.querySelector('[data-action="cancel"]').addEventListener("click", function () {
      card.remove();
      addBubble("assistant", "Okay, cancelled.");
    });

    card.querySelector('[data-action="confirm"]').addEventListener("click", function () {
      const payload = {
        title: card.querySelector('[data-field="title"]').value,
        description: card.querySelector('[data-field="description"]').value,
        user_choice: select.value,
        date: card.querySelector('[data-field="date"]').value,
        time: card.querySelector('[data-field="time"]').value,
      };
      fetch("/chat/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })
        .then(function (res) { return res.json(); })
        .then(function (data) {
          card.remove();
          if (data.success) {
            addBubble("assistant", data.reply);
            speak(data.reply);
          } else {
            addBubble("assistant", "Couldn't save that: " + (data.errors || []).join(" "));
          }
        })
        .catch(function () {
          addBubble("assistant", "Something went wrong saving that task.");
        });
    });

    messages.appendChild(card);
    messages.scrollTop = messages.scrollHeight;
  }

  // ---------- send a message ----------

  function submitMessage(rawMessage) {
    const message = (rawMessage !== undefined ? rawMessage : input.value).trim();
    if (!message) return;

    hideMentionDropdown();
    addBubble("user", message);
    history.push({ role: "user", content: message });
    input.value = "";

    fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: message, history: history }),
    })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        addBubble("assistant", data.reply);
        speak(data.reply);
        history.push({ role: "assistant", content: data.reply });
        if (data.type === "confirm" && data.task) {
          addConfirmCard(data.task);
        }
      })
      .catch(function () {
        addBubble("assistant", "Sorry, I couldn't reach the AI service.");
      });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    submitMessage();
  });

  // ---------- voice input (mic -> local Whisper) ----------

  let mediaStream = null;
  let audioCtx = null;
  let sourceNode = null;
  let processorNode = null;
  let recordedChunks = [];
  let isRecording = false;

  function encodeWav(samples, sampleRate) {
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);

    function writeString(offset, str) {
      for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
    }

    writeString(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    writeString(8, "WAVE");
    writeString(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeString(36, "data");
    view.setUint32(40, samples.length * 2, true);

    let offset = 44;
    for (let i = 0; i < samples.length; i++, offset += 2) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return new Blob([view], { type: "audio/wav" });
  }

  function sendVoiceBlob(blob) {
    const thinking = addBubble("activity", "Transcribing...");
    const formData = new FormData();
    formData.append("audio", blob, "voice.wav");
    fetch("/chat/voice", { method: "POST", body: formData })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        thinking.remove();
        if (data.success && data.text) {
          submitMessage(data.text);
        } else {
          addBubble("error", data.error || "Didn't catch that - try again.");
        }
      })
      .catch(function () {
        thinking.remove();
        addBubble("error", "Couldn't reach the voice service.");
      });
  }

  function startRecording() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      addBubble("error", "Microphone access isn't supported in this browser.");
      return;
    }
    navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then(function (stream) {
        mediaStream = stream;
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        sourceNode = audioCtx.createMediaStreamSource(stream);
        processorNode = audioCtx.createScriptProcessor(4096, 1, 1);
        recordedChunks = [];
        sourceNode.connect(processorNode);
        processorNode.connect(audioCtx.destination);
        processorNode.onaudioprocess = function (e) {
          recordedChunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
        };
        isRecording = true;
        micButton.classList.add("recording");
      })
      .catch(function () {
        addBubble("error", "Couldn't access the microphone.");
      });
  }

  function stopRecording() {
    if (!isRecording) return;
    isRecording = false;
    micButton.classList.remove("recording");

    if (processorNode) processorNode.disconnect();
    if (sourceNode) sourceNode.disconnect();
    if (mediaStream) mediaStream.getTracks().forEach(function (t) { t.stop(); });

    let length = 0;
    recordedChunks.forEach(function (c) { length += c.length; });
    const merged = new Float32Array(length);
    let offset = 0;
    recordedChunks.forEach(function (c) {
      merged.set(c, offset);
      offset += c.length;
    });
    const sampleRate = audioCtx.sampleRate;
    audioCtx.close();

    if (merged.length < sampleRate * 0.2) return;

    sendVoiceBlob(encodeWav(merged, sampleRate));
  }

  if (micButton) {
    micButton.addEventListener("click", function () {
      if (isRecording) stopRecording();
      else startRecording();
    });
  }

  // ---------- compact camera widget (face register / recognize) ----------

  const camToggle = document.getElementById("camToggle");
  const camWidget = document.getElementById("camWidget");
  const camStream = document.getElementById("camStream");
  const camPlaceholder = document.getElementById("camPlaceholder");
  const camModeButtons = camWidget ? camWidget.querySelectorAll("[data-cam-mode]") : [];
  const camRegisterFields = document.getElementById("camRegisterFields");
  const camRegisterName = document.getElementById("camRegisterName");
  const camStartBtn = document.getElementById("camStartBtn");
  const camCaptureBtn = document.getElementById("camCaptureBtn");
  const camStopBtn = document.getElementById("camStopBtn");
  const camStatus = document.getElementById("camStatus");
  const camStatusBadge = document.getElementById("camStatusBadge");

  if (camToggle && camWidget) {
    let camMode = "recognize";
    let camActive = false;
    let camPollTimer = null;

    function bust(url) {
      return url + "?t=" + Date.now();
    }

    function setCamMode(mode) {
      camMode = mode;
      camModeButtons.forEach(function (btn) {
        btn.classList.toggle("active", btn.dataset.camMode === mode);
      });
      camRegisterFields.classList.toggle("d-none", mode !== "register");
      camCaptureBtn.classList.toggle("d-none", mode !== "register");
    }

    function updateCamStatusBadge() {
      if (!camStatusBadge) return;
      if (!camActive) camStatusBadge.textContent = "Camera off";
      else if (camMode === "register") camStatusBadge.textContent = "Registering...";
      else camStatusBadge.textContent = "Recognizing...";
    }

    function stopCamPolling() {
      if (camPollTimer) {
        clearInterval(camPollTimer);
        camPollTimer = null;
      }
    }

    function resetCamUI() {
      camStream.src = "";
      camStream.classList.add("d-none");
      camPlaceholder.classList.remove("d-none");
      camStartBtn.classList.remove("d-none");
      camStartBtn.disabled = false;
      camStopBtn.classList.add("d-none");
      camCaptureBtn.classList.add("d-none");
      camModeButtons.forEach(function (btn) { btn.disabled = false; });
      camActive = false;
      stopCamPolling();
      updateCamStatusBadge();
    }

    function pollCamRecognize() {
      fetch("/vision/recognize/status")
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (!data.active || !data.event) return;
          const text = data.event.greeting + (data.event.schedule_text ? "\n\n" + data.event.schedule_text : "");
          addBubble("assistant", text);
          history.push({ role: "assistant", content: text });
          speak(data.event.greeting);
        })
        .catch(function () {});
    }

    function activateCamUI(mode) {
      camActive = true;
      setCamMode(mode);
      const streamUrl = mode === "register" ? "/vision/faces/stream" : "/vision/recognize/stream";
      camStream.src = bust(streamUrl);
      camStream.classList.remove("d-none");
      camPlaceholder.classList.add("d-none");
      camStartBtn.classList.add("d-none");
      camStopBtn.classList.remove("d-none");
      camModeButtons.forEach(function (btn) { btn.disabled = true; });
      updateCamStatusBadge();
      if (mode === "recognize") {
        camPollTimer = setInterval(pollCamRecognize, 1500);
      }
    }

    // Sync with the camera's real state on load - it's one shared
    // resource, so a mode started from the Vision page (or a previous
    // visit here) should show correctly instead of always "Camera off".
    fetch("/vision/status")
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (data.mode === "face_watch") activateCamUI("recognize");
        else if (data.mode === "face_register") activateCamUI("register");
        else if (data.mode === "simulation") {
          if (camStatusBadge) camStatusBadge.textContent = "Camera busy (Simulation running on Vision page)";
          camStartBtn.disabled = true;
        }
      })
      .catch(function () {});

    camToggle.addEventListener("click", function () {
      camWidget.classList.toggle("d-none");
    });

    camModeButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (camActive) return;
        setCamMode(btn.dataset.camMode);
      });
    });

    camStartBtn.addEventListener("click", function () {
      camStatus.textContent = "";
      const startUrl = camMode === "register" ? "/vision/faces/start" : "/vision/recognize/start";
      fetch(startUrl, { method: "POST" })
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (!data.success) {
            camStatus.textContent = data.error || "Could not start the camera.";
            return;
          }
          activateCamUI(camMode);
        })
        .catch(function () {
          camStatus.textContent = "Could not reach the server.";
        });
    });

    camCaptureBtn.addEventListener("click", function () {
      const name = camRegisterName.value.trim();
      if (!name) {
        camStatus.textContent = "Enter a name first.";
        return;
      }
      camStatus.textContent = "Capturing...";
      camCaptureBtn.disabled = true;
      fetch("/vision/faces/capture", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name, user_choice: "" }),
      })
        .then(function (res) { return res.json(); })
        .then(function (data) {
          camCaptureBtn.disabled = false;
          if (!data.success) {
            camStatus.textContent = data.error || "Couldn't capture a face.";
            return;
          }
          camStatus.textContent = "";
          camRegisterName.value = "";
          addBubble("assistant", "Registered " + data.face.name + " - I'll recognize them from now on.");
        })
        .catch(function () {
          camCaptureBtn.disabled = false;
          camStatus.textContent = "Could not reach the server.";
        });
    });

    camStopBtn.addEventListener("click", function () {
      const stopUrl = camMode === "register" ? "/vision/faces/stop" : "/vision/recognize/stop";
      fetch(stopUrl, { method: "POST" }).catch(function () {});
      resetCamUI();
    });
  }
});
