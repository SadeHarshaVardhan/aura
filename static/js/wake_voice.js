(function () {
  "use strict";

  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  function create(options) {
    options = options || {};
    if (!Recognition) return null;

    const recognition = new Recognition();
    recognition.continuous = true;
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    recognition.lang = navigator.language || "en-US";

    let enabled = false;
    let suspended = false;
    let running = false;
    let awaitingCommand = false;
    let restartTimer = null;

    function status(value) {
      if (typeof options.onStatus === "function") options.onStatus(value);
    }

    function begin() {
      if (!enabled || suspended || running) return;
      try {
        recognition.start();
      } catch (error) {
        // Some engines throw while a previous recognition session is closing.
        if (error && error.name !== "InvalidStateError" && typeof options.onError === "function") {
          options.onError("Microphone listening could not start.");
        }
      }
    }

    function deliver(text) {
      const command = (text || "").trim();
      awaitingCommand = false;
      status("listening");
      if (command && typeof options.onCommand === "function") options.onCommand(command);
    }

    recognition.onstart = function () {
      running = true;
      status(awaitingCommand ? "awaiting-command" : "listening");
    };

    recognition.onresult = function (event) {
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        if (!result.isFinal) continue;
        const transcript = (result[0] && result[0].transcript || "").trim();
        if (!transcript) continue;

        if (awaitingCommand) {
          deliver(transcript);
          continue;
        }

        const wakeMatch = /\baura\b[\s,:;.!?\-]*/i.exec(transcript);
        if (!wakeMatch) continue;
        const command = transcript.slice(wakeMatch.index + wakeMatch[0].length).trim();
        if (command) deliver(command);
        else {
          awaitingCommand = true;
          status("awaiting-command");
        }
      }
    };

    recognition.onerror = function (event) {
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        enabled = false;
        awaitingCommand = false;
        status("permission-denied");
        if (typeof options.onError === "function") options.onError("Allow microphone access to use wake-word listening.");
      } else if (event.error === "audio-capture") {
        status("error");
        if (typeof options.onError === "function") options.onError("No microphone is available.");
      }
    };

    recognition.onend = function () {
      running = false;
      if (enabled && !suspended) {
        clearTimeout(restartTimer);
        restartTimer = setTimeout(begin, 300);
      } else if (!enabled) {
        status("off");
      }
    };

    return {
      start: function () {
        enabled = true;
        suspended = false;
        awaitingCommand = false;
        status("starting");
        begin();
      },
      stop: function () {
        enabled = false;
        suspended = false;
        awaitingCommand = false;
        clearTimeout(restartTimer);
        if (running) recognition.stop();
        else status("off");
      },
      suspend: function () {
        if (!enabled) return;
        suspended = true;
        if (running) recognition.stop();
      },
      resume: function () {
        if (!enabled) return;
        suspended = false;
        status("starting");
        begin();
      },
      isEnabled: function () { return enabled; },
    };
  }

  window.AuraWakeVoice = { supported: Boolean(Recognition), create: create };
})();
