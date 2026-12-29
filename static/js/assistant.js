document.addEventListener("DOMContentLoaded", function () {
  const messages = document.getElementById("assistantMessages");
  const form = document.getElementById("assistantForm");
  const input = document.getElementById("assistantInput");
  const micButton = document.getElementById("micButton");
  const speakerToggle = document.getElementById("speakerToggle");
  const mentionDropdown = document.getElementById("mentionDropdown");
  const confirmTemplate = document.getElementById("chatConfirmTemplate");
  const alarmConfirmTemplate = document.getElementById("alarmConfirmTemplate");
  const assessmentSetupTemplate = document.getElementById("assessmentSetupTemplate");
  const notifyBtn = document.getElementById("notifyBtn");
  const wakeWordToggle = document.getElementById("wakeWordToggle");
  const wakeWordStatus = document.getElementById("wakeWordStatus");
  const wakeVoicePrivacy = document.getElementById("wakeVoicePrivacy");

  if (!messages || !form) return;

  let allUsers = [];
  let speechEnabled = true;
  let activePerson = null; // { type, id, name } - set when a face is recognized
  let verifiedPersonThisSession = false;
  let verifiedUserKey = null;
  let lastRecognizedThreadKey = null;

  const activePersonChip = document.getElementById("activePersonChip");
  const activePersonName = document.getElementById("activePersonName");
  const activePersonClear = document.getElementById("activePersonClear");
  const chatThreadSwitcher = document.getElementById("chatThreadSwitcher");
  const clearHistoryBtn = document.getElementById("clearHistoryBtn");
  const assessmentBtn = document.getElementById("assessmentBtn");

  const wakeVoice = window.AuraWakeVoice && window.AuraWakeVoice.create({
    onStatus: function (state) {
      const labels = {
        off: "Listen for Aura", starting: "Starting mic…", listening: "Listening for Aura",
        "awaiting-command": "Say your request", "permission-denied": "Microphone blocked",
        error: "Microphone unavailable",
      };
      if (wakeWordStatus) wakeWordStatus.textContent = labels[state] || "Listen for Aura";
      if (wakeWordToggle) {
        wakeWordToggle.setAttribute("aria-pressed", String(Boolean(wakeVoice && wakeVoice.isEnabled())));
        wakeWordToggle.classList.toggle("is-listening", Boolean(wakeVoice && wakeVoice.isEnabled()));
      }
      if (wakeVoicePrivacy) {
        wakeVoicePrivacy.classList.toggle("d-none", !(wakeVoice && wakeVoice.isEnabled()));
      }
    },
    onCommand: function (command) { submitMessage(command); },
    onError: function (message) { addBubble("error", message); },
  });

  if (wakeWordToggle) {
    wakeWordToggle.addEventListener("click", function () {
      if (!wakeVoice) {
        if (wakeWordStatus) wakeWordStatus.textContent = "Wake word unavailable";
        addBubble("error", "Wake-word listening isn't supported by this browser. Use the mic button for push-to-talk.");
        return;
      }
      if (wakeVoice.isEnabled()) wakeVoice.stop();
      else wakeVoice.start();
    });
  }

  // ---------- reminder alarm (popup) ----------
  const NOTIFIED_REMINDERS_KEY = "aura_notified_reminders";
  let notifiedReminderKeys = loadNotifiedReminderKeys();
  let reminderPollTimer = null;
  let reminderPollErrorShown = false;

  function initReminderAlarm() {
    reminderPollTimer = setInterval(pollReminders, 15000);
    pollReminders(); // initial check
  }

  function loadNotifiedReminderKeys() {
    try {
      return new Set(JSON.parse(localStorage.getItem(NOTIFIED_REMINDERS_KEY) || "[]"));
    } catch (e) {
      return new Set();
    }
  }

  function saveNotifiedReminderKey(key) {
    notifiedReminderKeys.add(key);
    try {
      localStorage.setItem(
        NOTIFIED_REMINDERS_KEY,
        JSON.stringify(Array.from(notifiedReminderKeys).slice(-100))
      );
    } catch (e) {}
  }

  function pollReminders() {
    fetch("/reminders/upcoming")
      .then(function (res) {
        if (!res.ok) throw new Error("Reminder check failed.");
        return res.json();
      })
      .then(function (data) {
        reminderPollErrorShown = false;
        const reminders = data.reminders || [];
        reminders.forEach(function (rem) {
          // Scheduled reminders can include personal details. Only announce
          // them in chat after a face has been recognized in this session.
          if (!verifiedPersonThisSession ||
              rem.user_type + ":" + rem.user_id !== verifiedUserKey) return;
          if (notifiedReminderKeys.has(rem.occurrence_key)) return;
          showReminderAlarm(rem);
        });
      })
      .catch(function () {
        if (!reminderPollErrorShown) {
          addBubble("error", "Couldn't check scheduled reminders. Please check the server connection.");
          reminderPollErrorShown = true;
        }
      });
  }

  function showReminderAlarm(rem) {
    saveNotifiedReminderKey(rem.occurrence_key);
    const title = rem.is_recurring
      ? "Reminder: " + rem.title + " (" + rem.repeat_label + ")"
      : "Reminder: " + rem.title;
    const body = rem.description
      ? rem.title + "\n" + rem.description + "\n" + rem.user_name + " at " + rem.time
      : rem.title + "\n" + rem.user_name + " at " + rem.time;

    if ("Notification" in window && Notification.permission === "granted") {
      const notification = new Notification(title, { body: body });
      notification.onclick = function () {
        window.focus();
        notification.close();
      };
    }

    const alertText = "Reminder for " + rem.user_name + ": " + rem.title +
      (rem.description ? " - " + rem.description : "") + " at " + rem.time;
    const bubble = addBubble("activity", "\u26A0 " + alertText);
    const doneButton = document.createElement("button");
    doneButton.type = "button";
    doneButton.className = "btn btn-sm btn-outline-light ms-2";
    doneButton.textContent = "Mark done";
    doneButton.addEventListener("click", function () {
      doneButton.disabled = true;
      fetch("/reminders/dismiss/" + encodeURIComponent(rem.id), { method: "POST" })
        .then(function (res) {
          if (!res.ok) throw new Error("Reminder update failed.");
          return res.json();
        })
        .then(function (data) {
          if (!data.success) throw new Error(data.error || "Reminder update failed.");
          bubble.remove();
          addBubble("success", "Marked \"" + rem.title + "\" done.");
        })
        .catch(function () {
          doneButton.disabled = false;
          addBubble("error", "Couldn't mark that reminder done. Please try again.");
        });
    });
    bubble.appendChild(doneButton);
    speak(alertText);
  }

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
    const content = document.createElement("span");
    content.className = "chat-bubble-text";
    content.textContent = text;
    const timestamp = document.createElement("time");
    timestamp.className = "chat-timestamp";
    timestamp.dateTime = new Date().toISOString();
    timestamp.textContent = new Intl.DateTimeFormat([], { hour: "numeric", minute: "2-digit" }).format(new Date());
    bubble.append(content, timestamp);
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

  // ---------- per-person chat threads ----------
  // Each recognized person gets their own persisted conversation ("general"
  // for no one recognized yet) so a tab switch, reload, or the camera
  // spotting a different face never loses or mixes up history. Stored in
  // localStorage, so it survives regardless of the Flask server's lifetime
  // - it's purely a browser-side log, not tied to a server session.

  const THREADS_STORAGE_KEY = "aura_chat_threads";
  const ACTIVE_THREAD_STORAGE_KEY = "aura_chat_active_thread";

  function loadThreads() {
    try {
      return JSON.parse(localStorage.getItem(THREADS_STORAGE_KEY)) || {};
    } catch (e) {
      return {};
    }
  }

  function saveThreads() {
    try {
      localStorage.setItem(THREADS_STORAGE_KEY, JSON.stringify(threads));
    } catch (e) {}
  }

  const threads = loadThreads();
  let activeThreadKey = localStorage.getItem(ACTIVE_THREAD_STORAGE_KEY) || "general";
  if (!threads[activeThreadKey]) threads[activeThreadKey] = [];
  let history = threads[activeThreadKey];

  function pushHistory(entry) {
    history.push(entry);
    saveThreads();
  }

  function threadLabel(key) {
    if (key === "general") return "General chat";
    const match = allUsers.filter(function (u) { return (u.type + ":" + u.id) === key; })[0];
    return match ? match.name : "Unknown person";
  }

  function resolvePersonFromKey(key) {
    const parts = key.split(":");
    if (parts.length !== 2) return null;
    const match = allUsers.filter(function (u) { return u.type === parts[0] && u.id === parts[1]; })[0];
    return match ? { type: parts[0], id: parts[1], name: match.name } : null;
  }

  function renderThread(key) {
    messages.innerHTML = "";
    if (key === "general" && threads[key].length === 0) {
      const welcome = document.createElement("div");
      welcome.className = "chat-bubble assistant";
      welcome.textContent = "Hi, I'm Aura. Ask me anything, ask me to schedule a reminder, or type @ followed by a name to see that person's upcoming tasks. You can also open the camera above to register a face or get greeted automatically.";
      messages.appendChild(welcome);
    }
    threads[key].forEach(function (turn) {
      addBubble(turn.role === "assistant" ? "assistant" : "user", turn.content);
    });
    messages.scrollTop = messages.scrollHeight;
  }

  function updateThreadSwitcherOptions() {
    if (!chatThreadSwitcher) return;
    const otherKeys = Object.keys(threads).filter(function (k) { return k !== "general"; }).sort();
    chatThreadSwitcher.innerHTML = "";
    const generalOpt = document.createElement("option");
    generalOpt.value = "general";
    generalOpt.textContent = "General chat";
    chatThreadSwitcher.appendChild(generalOpt);
    otherKeys.forEach(function (key) {
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = threadLabel(key);
      chatThreadSwitcher.appendChild(opt);
    });
    chatThreadSwitcher.value = activeThreadKey;
  }

  function switchThread(key, opts) {
    opts = opts || {};
    if (!threads[key]) threads[key] = [];
    const isChange = key !== activeThreadKey;
    if (!isChange && !opts.forceRender) {
      updateThreadSwitcherOptions();
      return;
    }
    activeThreadKey = key;
    history = threads[key];
    try {
      localStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, activeThreadKey);
    } catch (e) {}
    renderThread(key);
    updateThreadSwitcherOptions();
  }

  function activateForKey(key, opts) {
    const person = key === "general" ? null : resolvePersonFromKey(key);
    activePerson = person;
    if (activePersonChip) {
      if (person) {
        activePersonName.textContent = person.name;
        activePersonChip.classList.remove("d-none");
      } else {
        activePersonChip.classList.add("d-none");
      }
    }
    switchThread(key, opts);
  }

  function setActivePerson(person) {
    verifiedPersonThisSession = true;
    verifiedUserKey = person.type + ":" + person.id;
    window.auraVerifiedPerson = true;
    const key = person.type + ":" + person.id;
    const shouldGreet = lastRecognizedThreadKey !== key;
    lastRecognizedThreadKey = key;
    activateForKey(key, { divider: false });
    return shouldGreet;
  }

  function clearActivePerson() {
    verifiedPersonThisSession = false;
    verifiedUserKey = null;
    window.auraVerifiedPerson = false;
    lastRecognizedThreadKey = null;
    activateForKey("general", { divider: false });
  }

  if (activePersonClear) {
    activePersonClear.addEventListener("click", clearActivePerson);
  }

  if (chatThreadSwitcher) {
    chatThreadSwitcher.addEventListener("change", function () {
      activateForKey(chatThreadSwitcher.value, { divider: false });
    });
  }

  function clearHistory() {
    const label = threadLabel(activeThreadKey);
    const confirmed = window.confirm(
      activeThreadKey === "general"
        ? "Clear the general chat history? This can't be undone."
        : "Clear chat history with " + label + "? This can't be undone."
    );
    if (!confirmed) return;
    threads[activeThreadKey] = [];
    history = threads[activeThreadKey];
    saveThreads();
    renderThread(activeThreadKey);
  }

  if (clearHistoryBtn) {
    clearHistoryBtn.addEventListener("click", clearHistory);
  }

  // Restore whichever thread (and recognized person) was active before the
  // tab was switched away from or reloaded.
  if (activeThreadKey !== "general") {
    const resumedPerson = resolvePersonFromKey(activeThreadKey);
    if (resumedPerson) {
      activePerson = resumedPerson;
      if (activePersonChip) {
        activePersonName.textContent = resumedPerson.name;
        activePersonChip.classList.remove("d-none");
      }
    }
  }
  renderThread(activeThreadKey);
  updateThreadSwitcherOptions();
  initReminderAlarm();

  // ---------- text-to-speech (Aura talks back) ----------

  function speak(text) {
    if (!speechEnabled || !text || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    if (wakeVoice) wakeVoice.suspend();
    const utterance = new SpeechSynthesisUtterance(text);
    let resumed = false;
    function resumeListening() {
      if (resumed) return;
      resumed = true;
      if (wakeVoice) wakeVoice.resume();
    }
    utterance.onend = resumeListening;
    utterance.onerror = resumeListening;
    window.speechSynthesis.speak(utterance);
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

  if (notifyBtn) {
    notifyBtn.addEventListener("click", function () {
      if (!("Notification" in window)) {
        addBubble("error", "Desktop notifications aren't supported in this browser.");
        return;
      }
      if (Notification.permission === "granted") {
        addBubble("success", "Reminder notifications are already enabled.");
      } else if (Notification.permission === "denied") {
        addBubble("error", "Notifications are blocked in browser settings. In-chat and spoken reminders still work while this page is open.");
      } else {
        Notification.requestPermission().then(function (perm) {
          if (perm === "granted") {
            addBubble("success", "Reminder notifications enabled.");
          } else if (perm === "denied") {
            addBubble("error", "Notifications blocked. In-chat and spoken reminders still work while this page is open.");
          } else {
            addBubble("error", "Notification permission wasn't granted.");
          }
        });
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

    const selectedUser = card.querySelector('[data-field="user_choice"]');
    const personOptions = Array.from(card.querySelectorAll("[data-user-choice]"));
    const choiceError = card.querySelector("[data-choice-error]");
    const confirmButton = card.querySelector('[data-action="confirm"]');
    confirmButton.disabled = personOptions.length === 0;

    function selectPerson(value) {
      selectedUser.value = value;
      personOptions.forEach(function (option) {
        const isSelected = option.dataset.value === value;
        option.classList.toggle("selected", isSelected);
        option.setAttribute("aria-pressed", String(isSelected));
      });
      if (choiceError) choiceError.classList.add("d-none");
    }

    personOptions.forEach(function (option) {
      option.addEventListener("click", function () { selectPerson(option.dataset.value); });
    });
    if (task.user_choice) selectPerson(task.user_choice);

    card.querySelector('[data-action="cancel"]').addEventListener("click", function () {
      card.remove();
      addBubble("assistant", "Okay, cancelled.");
    });

    confirmButton.addEventListener("click", function () {
      if (!selectedUser.value) {
        if (choiceError) choiceError.classList.remove("d-none");
        const choiceGroup = card.querySelector(".person-choice-grid");
        if (choiceGroup) choiceGroup.scrollIntoView({ block: "nearest", behavior: "smooth" });
        return;
      }
      const payload = {
        title: card.querySelector('[data-field="title"]').value,
        description: card.querySelector('[data-field="description"]').value,
        user_choice: selectedUser.value,
        date: card.querySelector('[data-field="date"]').value,
        time: card.querySelector('[data-field="time"]').value,
        speak: speechEnabled,
      };
      confirmButton.disabled = true;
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
            confirmButton.disabled = false;
            addBubble("assistant", "Couldn't save that: " + (data.errors || []).join(" "));
          }
        })
        .catch(function () {
          confirmButton.disabled = false;
          addBubble("assistant", "Something went wrong saving that task.");
        });
    });

    messages.appendChild(card);
    messages.scrollTop = messages.scrollHeight;
  }

  function addAlarmConfirmCard(alarm) {
    if (!alarmConfirmTemplate) return;
    const card = alarmConfirmTemplate.content.firstElementChild.cloneNode(true);
    card.querySelector('[data-field="label"]').value = alarm.label || "Alarm";
    card.querySelector('[data-field="time"]').value = alarm.time || "";
    const selectedDays = alarm.repeat_days || [0, 1, 2, 3, 4, 5, 6];
    card.querySelectorAll('[data-field="repeat-day"]').forEach(function (input) {
      input.checked = selectedDays.indexOf(Number(input.value)) >= 0;
    });
    card.querySelector('[data-action="cancel"]').addEventListener("click", function () {
      card.remove();
      addBubble("assistant", "Okay, cancelled.");
    });
    card.querySelector('[data-action="confirm"]').addEventListener("click", function () {
      const repeatDays = Array.from(card.querySelectorAll('[data-field="repeat-day"]:checked'))
        .map(function (input) { return Number(input.value); });
      if (!repeatDays.length) {
        addBubble("error", "Choose at least one day for this alarm.");
        return;
      }
      const confirmButton = card.querySelector('[data-action="confirm"]');
      confirmButton.disabled = true;
      fetch("/chat/confirm-alarm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          label: card.querySelector('[data-field="label"]').value,
          time: card.querySelector('[data-field="time"]').value,
          repeat_days: repeatDays,
          enabled: true,
          speak: speechEnabled,
        }),
      }).then(function (response) { return response.json(); }).then(function (data) {
        if (data.success) {
          card.remove();
          addBubble("assistant", data.reply);
          speak(data.reply);
          pushHistory({ role: "assistant", content: data.reply });
        } else {
          confirmButton.disabled = false;
          addBubble("error", (data.errors || ["Couldn't save that alarm."]).join(" "));
        }
      }).catch(function () {
        confirmButton.disabled = false;
        addBubble("error", "Couldn't reach AURA to save that alarm.");
      });
    });
    messages.appendChild(card);
    messages.scrollTop = messages.scrollHeight;
  }

  function addAssessmentQuestionCard(assessmentId, topic, personName, question) {
    const card = document.createElement("section");
    card.className = "assessment-question-card";
    const top = document.createElement("div");
    top.className = "assessment-question-top";
    const count = document.createElement("span");
    count.className = "assessment-progress";
    count.textContent = "Question " + question.number + " of " + question.total;
    const topicLabel = document.createElement("span");
    topicLabel.className = "assessment-topic-label";
    topicLabel.textContent = topic;
    top.append(count, topicLabel);
    const prompt = document.createElement("h3");
    prompt.className = "assessment-question-prompt";
    prompt.textContent = question.question;
    const options = document.createElement("div");
    options.className = "assessment-answer-options";
    let selected = null;
    const answerButtons = question.options.map(function (text, index) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "assessment-answer-option";
      button.setAttribute("aria-pressed", "false");
      const key = document.createElement("span");
      key.className = "assessment-option-key";
      key.textContent = String.fromCharCode(65 + index);
      const label = document.createElement("span");
      label.className = "assessment-option-text";
      label.textContent = text;
      button.append(key, label);
      button.addEventListener("click", function () {
        selected = index;
        answerButtons.forEach(function (other) {
          const active = other === button;
          other.classList.toggle("selected", active);
          other.setAttribute("aria-pressed", String(active));
        });
        checkButton.disabled = false;
      });
      options.appendChild(button);
      return button;
    });

    const feedback = document.createElement("div");
    feedback.className = "assessment-feedback d-none";
    const checkButton = document.createElement("button");
    checkButton.type = "button";
    checkButton.className = "btn btn-sm btn-accent";
    checkButton.textContent = "Check answer";
    checkButton.disabled = true;
    const actionRow = document.createElement("div");
    actionRow.className = "assessment-action-row";
    actionRow.appendChild(checkButton);
    card.append(top, prompt, options, feedback, actionRow);

    checkButton.addEventListener("click", function () {
      if (selected === null) return;
      checkButton.disabled = true;
      fetch("/assessments/" + encodeURIComponent(assessmentId) + "/answer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ index: question.index, selected: selected }),
      }).then(function (response) { return response.json(); }).then(function (data) {
        if (!data.success) throw new Error(data.error || "Couldn't check that answer.");
        answerButtons.forEach(function (button, index) {
          button.disabled = true;
          if (index === data.correct_option) button.classList.add("answer-correct");
          else if (index === selected && !data.correct) button.classList.add("answer-incorrect");
        });
        feedback.classList.remove("d-none");
        feedback.classList.toggle("is-correct", data.correct);
        feedback.classList.toggle("is-incorrect", !data.correct);
        const result = document.createElement("strong");
        result.textContent = data.correct ? "Correct" : "Not quite";
        const explanation = document.createElement("span");
        explanation.textContent = data.explanation || "The highlighted option is the correct answer.";
        feedback.append(result, explanation);
        actionRow.removeChild(checkButton);
        if (data.complete) {
          const finish = document.createElement("span");
          finish.className = "assessment-final-score";
          finish.textContent = "Finished · " + data.score + " / " + data.total + " correct";
          actionRow.appendChild(finish);
          const summary = "Assessment complete for " + personName + ": " + data.score + " out of " + data.total + " correct on " + topic + ".";
          pushHistory({ role: "assistant", content: summary });
        } else {
          const next = document.createElement("button");
          next.type = "button";
          next.className = "btn btn-sm btn-accent";
          next.textContent = "Next question";
          next.addEventListener("click", function () {
            next.disabled = true;
            addAssessmentQuestionCard(assessmentId, topic, personName, data.next_question);
          });
          actionRow.appendChild(next);
        }
        messages.scrollTop = messages.scrollHeight;
      }).catch(function (error) {
        checkButton.disabled = false;
        addBubble("error", error.message || "Couldn't check that answer.");
      });
    });

    messages.appendChild(card);
    messages.scrollTop = messages.scrollHeight;
  }

  function addAssessmentSetupCard(prefill) {
    if (!assessmentSetupTemplate) return;
    prefill = prefill || {};
    const card = assessmentSetupTemplate.content.firstElementChild.cloneNode(true);
    const selectedUser = card.querySelector('[data-field="user_choice"]');
    const personOptions = Array.from(card.querySelectorAll("[data-user-choice]"));
    const choiceError = card.querySelector("[data-choice-error]");
    const assessmentError = card.querySelector("[data-assessment-error]");
    const startButton = card.querySelector('[data-action="start"]');
    startButton.disabled = personOptions.length === 0;

    function selectPerson(value) {
      selectedUser.value = value;
      personOptions.forEach(function (option) {
        const isSelected = option.dataset.value === value;
        option.classList.toggle("selected", isSelected);
        option.setAttribute("aria-pressed", String(isSelected));
      });
      if (choiceError) choiceError.classList.add("d-none");
    }

    personOptions.forEach(function (option) {
      option.addEventListener("click", function () { selectPerson(option.dataset.value); });
    });
    if (prefill.user_choice) selectPerson(prefill.user_choice);
    else if (activePerson) selectPerson(activePerson.type + ":" + activePerson.id);
    const topicInput = card.querySelector('[data-field="topic"]');
    topicInput.value = prefill.topic || "";

    card.querySelector('[data-action="cancel"]').addEventListener("click", function () { card.remove(); });
    startButton.addEventListener("click", function () {
      const topic = topicInput.value.trim();
      if (!selectedUser.value) {
        if (choiceError) choiceError.classList.remove("d-none");
        return;
      }
      if (!topic) {
        assessmentError.textContent = "Enter a subject or topic first.";
        assessmentError.classList.remove("d-none");
        topicInput.focus();
        return;
      }
      assessmentError.classList.add("d-none");
      startButton.disabled = true;
      startButton.textContent = "Creating questions…";
      fetch("/assessments/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_choice: selectedUser.value,
          topic: topic,
          question_count: Number(card.querySelector('[data-field="question_count"]').value),
        }),
      }).then(function (response) { return response.json(); }).then(function (data) {
        if (!data.success) throw new Error(data.error || "Couldn't start the assessment.");
        card.remove();
        const intro = "Let's do a " + data.question.total + "-question assessment on " + data.topic + ", " + data.person_name + ". Choose an answer for each question.";
        addBubble("assistant", intro);
        pushHistory({ role: "assistant", content: intro });
        addAssessmentQuestionCard(data.assessment_id, data.topic, data.person_name, data.question);
      }).catch(function (error) {
        assessmentError.textContent = error.message || "Couldn't start the assessment.";
        assessmentError.classList.remove("d-none");
        startButton.disabled = false;
        startButton.textContent = "Start assessment";
      });
    });

    messages.appendChild(card);
    messages.scrollTop = messages.scrollHeight;
    if (topicInput) topicInput.focus();
  }

  if (assessmentBtn) {
    assessmentBtn.addEventListener("click", addAssessmentSetupCard);
  }

  // ---------- send a message ----------

  function submitMessage(rawMessage) {
    const message = (rawMessage !== undefined ? rawMessage : input.value).trim();
    if (!message) return;

    hideMentionDropdown();
    addBubble("user", message);
    pushHistory({ role: "user", content: message });
    const priorHistory = history.slice(0, -1);
    input.value = "";

    fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: message,
        history: priorHistory,
        active_user: activePerson ? activePerson.type + ":" + activePerson.id : "",
        speak: speechEnabled,
      }),
    })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        addBubble("assistant", data.reply);
        speak(data.reply);
        pushHistory({ role: "assistant", content: data.reply });
        if (data.type === "confirm" && data.task) {
          addConfirmCard(data.task);
        } else if (data.type === "alarm_confirm" && data.alarm) {
          addAlarmConfirmCard(data.alarm);
        } else if (data.type === "assessment_setup") {
          addAssessmentSetupCard(data.assessment || {});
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
          if (wakeVoice) wakeVoice.resume();
          submitMessage(data.text);
        } else {
          addBubble("error", data.error || "Didn't catch that - try again.");
          if (wakeVoice) wakeVoice.resume();
        }
      })
      .catch(function () {
        thinking.remove();
        addBubble("error", "Couldn't reach the voice service.");
        if (wakeVoice) wakeVoice.resume();
      });
  }

  function startRecording() {
    if (wakeVoice && wakeVoice.isEnabled()) wakeVoice.suspend();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      addBubble("error", "Microphone access isn't supported in this browser.");
      if (wakeVoice) wakeVoice.resume();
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
        if (wakeVoice) wakeVoice.resume();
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

    if (merged.length < sampleRate * 0.2) {
      if (wakeVoice) wakeVoice.resume();
      return;
    }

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
  const camLoading = document.getElementById("camLoading");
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

    // Buffering overlay while the camera opens - see vision.js for why
    // this covers both the /start round trip and the first-frame paint.
    const CAM_LOADING_TIMEOUT_MS = 8000;
    let camLoadingTimer = null;

    function hideCamLoading() {
      if (!camLoading) return;
      camLoading.classList.remove("show");
      if (camLoadingTimer) {
        clearTimeout(camLoadingTimer);
        camLoadingTimer = null;
      }
    }

    function armCamLoading() {
      if (!camLoading) return;
      camLoading.classList.add("show");
      camLoadingTimer = setTimeout(hideCamLoading, CAM_LOADING_TIMEOUT_MS);
      camStream.onload = hideCamLoading;
      camStream.onerror = hideCamLoading;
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
      hideCamLoading();
    }

    function pollCamRecognize() {
      fetch("/vision/recognize/status")
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (!data.active || !data.event) return;
          let shouldGreet = true;
          if (data.event.user_type && data.event.user_id) {
            shouldGreet = setActivePerson({
              type: data.event.user_type, id: data.event.user_id, name: data.event.name,
            });
          }
          if (!shouldGreet) return;
          const text = data.event.greeting;
          addBubble("assistant", text);
          if (activePerson) {
            pushHistory({ role: "assistant", content: text });
          }
          const spokenSchedule = (data.event.schedule_text || "").replace(/\n+/g, ". ");
          speak(data.event.greeting + (spokenSchedule ? " " + spokenSchedule : ""));
        })
        .catch(function () {});
    }

    function activateCamUI(mode) {
      camActive = true;
      setCamMode(mode);
      const streamUrl = mode === "register" ? "/vision/faces/stream" : "/vision/recognize/stream";
      camPlaceholder.classList.add("d-none");
      camStream.classList.remove("d-none");
      armCamLoading();
      camStream.src = bust(streamUrl);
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
        if (data.mode === "face_watch") {
          camWidget.classList.remove("d-none");
          activateCamUI("recognize");
        } else if (data.mode === "face_register") {
          camWidget.classList.remove("d-none");
          activateCamUI("register");
        } else if (data.mode === "simulation") {
          camWidget.classList.remove("d-none");
          if (camStatusBadge) camStatusBadge.textContent = "Camera busy (Simulation running on Vision page) - Start will take over";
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

  const params = new URLSearchParams(window.location.search);
  if (params.get("recognize") === "1" && camToggle && camStartBtn) {
    camToggle.click();
    camStartBtn.click();
    window.history.replaceState({}, "", window.location.pathname);
  }
});
