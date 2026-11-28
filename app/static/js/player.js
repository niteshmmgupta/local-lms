/* Player workspace engine (vanilla, offline, one <video> instance).
 *
 * Responsibilities: transport + shortcuts, resume (restore once per load for
 * the correct lesson), separated progress saving (throttled + on key events,
 * capturing the outgoing lesson id before a switch), completion, bookmarks,
 * captions, PiP, theater, autoplay-next, and the searchable course outline. */
(function () {
  "use strict";
  var I = window.LMS.icons, fmt = window.LMS.fmtTime, api = window.LMS.api, toast = window.LMS.toast;
  var CFG = window.LMS_COURSE;
  var COURSE = CFG.course;

  var $ = function (id) { return document.getElementById(id); };
  var video = $("video");

  // ---- ordered lesson list + index -------------------------------------
  var ORDERED = CFG.ordered || [];
  var INDEX = {};
  ORDERED.forEach(function (l, i) { INDEX[l.id] = i; });
  // progress map: id -> {position, duration, completed, started}
  var PROG = CFG.progress || {};

  // ---- preferences ------------------------------------------------------
  function pref(k, d) { try { var v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function setPref(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  var SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];

  var current = null;          // {id, title, url, index, playable}
  var loadSeq = 0;
  var restoring = false;       // true while we programmatically seek to resume
  var hasPlayed = false;       // user actually started playback this load
  var pendingRestore = null;   // seconds to seek to once metadata is ready
  var pendingAutoplay = false;
  var lastSave = 0;
  var scrubbing = false;
  var countdownTimer = null;

  // ====================================================================
  // Control bar
  // ====================================================================
  function buildControls() {
    var c = $("controls");
    c.innerHTML =
      '<div class="seek-row">' +
        '<div class="seek" id="seek">' +
          '<div class="track"></div><div class="buffered" id="buffered"></div>' +
          '<div class="played" id="played"></div><div class="thumb" id="seek-thumb"></div>' +
          '<div id="bm-markers"></div>' +
          '<input type="range" id="seek-range" min="0" max="0" step="0.1" value="0" ' +
          'aria-label="Seek" />' +
        '</div>' +
      '</div>' +
      '<div class="controls-row">' +
        '<button class="cbtn" id="c-play" aria-label="Play">' + I.play + '</button>' +
        '<button class="cbtn" id="c-back" aria-label="Back 10 seconds">' + I.back10 + '</button>' +
        '<button class="cbtn" id="c-fwd" aria-label="Forward 10 seconds">' + I.fwd10 + '</button>' +
        '<span class="vol-wrap"><button class="cbtn" id="c-mute" aria-label="Mute">' + I.vol + '</button>' +
          '<input type="range" id="c-vol" min="0" max="1" step="0.02" value="1" aria-label="Volume" /></span>' +
        '<span class="time"><span id="t-cur">0:00</span> / <span id="t-dur">0:00</span></span>' +
        '<span class="spacer"></span>' +
        '<span class="menu-wrap"><button class="cbtn wide" id="c-speed" aria-haspopup="true" aria-expanded="false">1×</button>' +
          '<div class="menu" id="speed-menu" role="menu"></div></span>' +
        '<span class="menu-wrap" id="cc-wrap" style="display:none"><button class="cbtn" id="c-cc" aria-label="Captions" aria-haspopup="true" aria-expanded="false">' + I.cc + '</button>' +
          '<div class="menu" id="cc-menu" role="menu"></div></span>' +
        '<button class="cbtn" id="c-pip" aria-label="Picture in picture" style="display:none">' + I.pip + '</button>' +
        '<button class="cbtn" id="c-theater" aria-label="Theater mode">' + I.theater + '</button>' +
        '<button class="cbtn" id="c-full" aria-label="Fullscreen">' + I.fullscreen + '</button>' +
      '</div>';

    // speed menu
    var sm = $("speed-menu");
    sm.innerHTML = '<div class="menu-title">Playback speed</div>' + SPEEDS.map(function (s) {
      return '<button role="menuitemradio" data-speed="' + s + '">' +
        '<span>' + (s === 1 ? "Normal" : s + "×") + '</span><span class="tick">' + I.check + '</span></button>';
    }).join("");
    sm.querySelectorAll("button").forEach(function (b) {
      b.addEventListener("click", function () { setSpeed(parseFloat(b.dataset.speed)); closeMenus(); });
    });

    wireControlEvents();
  }

  function wireControlEvents() {
    $("c-play").addEventListener("click", togglePlay);
    $("big-play").addEventListener("click", function () { video.play().catch(function(){}); });
    $("c-back").addEventListener("click", function () { skip(-10); });
    $("c-fwd").addEventListener("click", function () { skip(10); });
    $("c-mute").addEventListener("click", toggleMute);
    $("c-vol").addEventListener("input", function () { video.muted = false; video.volume = parseFloat(this.value); });
    $("c-theater").addEventListener("click", toggleTheater);
    $("c-full").addEventListener("click", toggleFullscreen);
    $("c-pip").addEventListener("click", togglePip);
    $("c-speed").addEventListener("click", function (e) { e.stopPropagation(); toggleMenu("speed-menu", "c-speed"); });
    $("c-cc").addEventListener("click", function (e) { e.stopPropagation(); toggleMenu("cc-menu", "c-cc"); });

    var range = $("seek-range");
    range.addEventListener("input", function () {
      scrubbing = true;
      updateSeekUI(parseFloat(range.value), video.duration);
      $("t-cur").textContent = fmt(parseFloat(range.value));
    });
    range.addEventListener("change", function () {
      scrubbing = false;
      if (isFinite(video.duration)) { video.currentTime = parseFloat(range.value); }
    });

    // Rich pointer gestures on the video surface:
    //   single tap/click  -> play/pause
    //   double tap/click   -> fullscreen
    //   press & hold RIGHT -> fast-forward (speed boost), release restores speed
    //   press & hold LEFT  -> rewind, release resumes
    initVideoGestures();

    // PiP availability
    if (document.pictureInPictureEnabled && !video.disablePictureInPicture) {
      $("c-pip").style.display = "";
    }
  }

  function toggleMenu(menuId, btnId) {
    var m = $(menuId), open = m.classList.contains("open");
    closeMenus();
    if (!open) { m.classList.add("open"); $(btnId).setAttribute("aria-expanded", "true"); setSticky(true); }
  }
  function closeMenus() {
    document.querySelectorAll(".menu.open").forEach(function (m) { m.classList.remove("open"); });
    ["c-speed", "c-cc"].forEach(function (id) { var b = $(id); if (b) b.setAttribute("aria-expanded", "false"); });
    refreshSticky();
  }
  document.addEventListener("click", function (e) {
    if (!e.target.closest(".menu-wrap")) closeMenus();
  });

  function setSticky(on) { $("controls").classList.toggle("sticky", on); }
  function refreshSticky() {
    var menuOpen = !!document.querySelector(".menu.open");
    setSticky(video.paused || menuOpen);
  }

  // ====================================================================
  // Transport
  // ====================================================================
  function togglePlay() { if (video.paused) video.play().catch(function(){}); else video.pause(); }
  function skip(delta) {
    if (!isFinite(video.duration)) return;
    video.currentTime = Math.min(video.duration, Math.max(0, video.currentTime + delta));
    markUserSeek();
  }
  function toggleMute() { video.muted = !video.muted; }
  function setSpeed(s) {
    video.playbackRate = s; setPref("lms-speed", String(s));
  }

  function toggleTheater() {
    var on = $("stage").classList.toggle("theater");
    setPref("lms-theater", on ? "1" : "0");
    $("c-theater").setAttribute("aria-pressed", on ? "true" : "false");
  }
  function toggleFullscreen() {
    var box = $("video-box");
    if (document.fullscreenElement) document.exitFullscreen();
    else if (box.requestFullscreen) box.requestFullscreen().catch(function(){});
  }
  function togglePip() {
    try {
      if (document.pictureInPictureElement) document.exitPictureInPicture();
      else video.requestPictureInPicture().catch(function () { toast("Picture-in-picture unavailable"); });
    } catch (e) { toast("Picture-in-picture unavailable"); }
  }

  // ---- video surface gestures ------------------------------------------
  var G = {
    holdTimer: null, holdActive: false, side: null, prevRate: 1,
    rewindRAF: null, lastTap: 0, tapTimer: null, wasPlaying: false,
    startX: 0, moved: false,
  };
  var HOLD_MS = 350, BOOST = 2, REWIND_RATE = 2.6, TAP_MS = 250, MOVE_TOL = 14;

  function sideOf(clientX) {
    var r = video.getBoundingClientRect();
    return (clientX - r.left) < r.width / 2 ? "left" : "right";
  }
  function initVideoGestures() {
    video.addEventListener("pointerdown", function (e) {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      G.moved = false; G.startX = e.clientX; G.side = sideOf(e.clientX);
      try { video.setPointerCapture(e.pointerId); } catch (_) {}
      clearTimeout(G.holdTimer);
      G.holdTimer = setTimeout(function () { startHold(G.side); }, HOLD_MS);
    });
    video.addEventListener("pointermove", function (e) {
      if (Math.abs(e.clientX - G.startX) > MOVE_TOL) { G.moved = true; clearTimeout(G.holdTimer); }
    });
    var up = function (e) {
      clearTimeout(G.holdTimer);
      try { video.releasePointerCapture(e.pointerId); } catch (_) {}
      if (G.holdActive) { endHold(); return; }
      if (G.moved) return;
      handleTap();
    };
    video.addEventListener("pointerup", up);
    video.addEventListener("pointercancel", function () {
      clearTimeout(G.holdTimer); if (G.holdActive) endHold();
    });
    // suppress the native dblclick (we manage taps ourselves)
    video.addEventListener("dblclick", function (e) { e.preventDefault(); });
  }
  function handleTap() {
    var now = Date.now();
    if (now - G.lastTap < TAP_MS) {            // double tap -> fullscreen
      clearTimeout(G.tapTimer); G.lastTap = 0;
      toggleFullscreen();
    } else {                                    // wait to see if a second tap comes
      G.lastTap = now;
      G.tapTimer = setTimeout(function () { G.lastTap = 0; togglePlay(); }, TAP_MS);
    }
  }
  function startHold(side) {
    G.holdActive = true;
    G.wasPlaying = !video.paused;
    G.prevRate = video.playbackRate;
    if (side === "right") {
      var rate = Math.max(video.playbackRate + 1, BOOST);
      video.playbackRate = rate;
      if (video.paused) video.play().catch(function () {});
      showHint("right", rate.toFixed(rate % 1 ? 2 : 0) + "×");
    } else {
      video.pause();
      showHint("left", "Rewind");
      var last = performance.now();
      var loop = function (t) {
        var dt = (t - last) / 1000; last = t;
        video.currentTime = Math.max(0, video.currentTime - REWIND_RATE * dt);
        updateSeekUI(video.currentTime, video.duration);
        $("t-cur").textContent = fmt(video.currentTime);
        if (video.currentTime <= 0) { endHold(); return; }
        G.rewindRAF = requestAnimationFrame(loop);
      };
      G.rewindRAF = requestAnimationFrame(loop);
    }
  }
  function endHold() {
    if (!G.holdActive) return;
    G.holdActive = false;
    if (G.rewindRAF) { cancelAnimationFrame(G.rewindRAF); G.rewindRAF = null; }
    video.playbackRate = G.prevRate;            // resume the set speed
    if (G.side === "left" && G.wasPlaying) video.play().catch(function () {});
    hideHints();
    saveProgress(true);                          // a hold is a deliberate seek
  }
  function showHint(side, text) {
    var el = $(side === "right" ? "hint-right" : "hint-left");
    if (!el) return;
    el.querySelector(".hint-text").textContent = text;
    el.classList.add("show");
  }
  function hideHints() {
    ["hint-left", "hint-right"].forEach(function (id) { var e = $(id); if (e) e.classList.remove("show"); });
  }

  // ====================================================================
  // Loading a lesson
  // ====================================================================
  function nextPlayable(fromIdx, dir) {
    for (var i = fromIdx + dir; i >= 0 && i < ORDERED.length; i += dir) {
      if (ORDERED[i].playable) return ORDERED[i];
    }
    return null;
  }

  function loadLesson(id, opts) {
    opts = opts || {};
    if (!(id in INDEX)) return;
    // 1) capture + flush outgoing lesson BEFORE changing the source.
    flushSave();
    cancelCountdown();
    hideOverlay();

    var idx = INDEX[id];
    var meta = ORDERED[idx];
    current = { id: id, title: meta.title, url: meta.url, index: idx, playable: meta.playable };
    loadSeq++;

    // 2) UI that does not depend on media
    updateHeader();
    highlightCurrent();
    updateNavButtons();
    renderBookmarks([]);
    buildCaptionTracks([]);
    $("cc-wrap").style.display = "none";

    // non-playable formats: don't try to load; show a clear message + next action
    if (!meta.playable) {
      video.removeAttribute("src"); video.load();
      showFormatUnsupported();
      pushHistory(id, opts);
      loadLessonMeta(id);   // still fetch bookmarks/captions info
      return;
    }

    restoring = false; hasPlayed = false; pendingRestore = null; pendingAutoplay = !!opts.autoplay;

    // 3) decide restore position
    var rec = PROG[id] || {};
    var pos = 0;
    if (!opts.startOver) {
      if (rec.completed) pos = 0;                 // replay completed -> from start
      else if (opts.position != null) pos = opts.position;
      else pos = rec.position || 0;
    }
    pendingRestore = pos > 1 ? pos : null;

    // 4) apply media
    applyMediaPrefs();
    video.src = meta.url;
    video.load();
    startWatchdog();

    pushHistory(id, opts);
    loadLessonMeta(id);     // captions + authoritative bookmarks/progress
    updateCompleteButton();
    refreshSticky();
  }

  function applyMediaPrefs() {
    var vol = parseFloat(pref("lms-vol", "1"));
    if (isFinite(vol)) video.volume = Math.min(1, Math.max(0, vol));
    video.muted = pref("lms-muted", "0") === "1";
    var sp = parseFloat(pref("lms-speed", "1"));
    video.playbackRate = SPEEDS.indexOf(sp) >= 0 ? sp : 1;
    $("c-vol").value = video.muted ? 0 : video.volume;
    reflectSpeed();
  }

  function loadLessonMeta(id) {
    var seq = loadSeq;
    api("/api/lesson/" + encodeId(id)).then(function (r) {
      if (r.status === 401) { location.href = "/login"; return null; }
      return r.ok ? r.json() : null;
    }).then(function (j) {
      if (!j || seq !== loadSeq) return;  // stale response for a previous lesson
      if (j.progress && Object.keys(j.progress).length) PROG[id] = j.progress;
      renderBookmarks(j.bookmarks || []);
      buildCaptionTracks(j.captions || []);
    }).catch(function () {});
  }

  function encodeId(id) {
    return id.split("/").map(encodeURIComponent).join("/");
  }

  // ====================================================================
  // Media element events
  // ====================================================================
  video.addEventListener("loadedmetadata", function () {
    var dur = video.duration;
    $("t-dur").textContent = isFinite(dur) ? fmt(dur) : "--:--";
    $("seek-range").max = isFinite(dur) ? dur : 0;
    if (pendingRestore != null && isFinite(dur) && pendingRestore < dur - 0.5) {
      restoring = true;
      try { video.currentTime = pendingRestore; } catch (e) {}
    }
    pendingRestore = null;
    renderBookmarkMarkers();
    if (pendingAutoplay) {
      pendingAutoplay = false;
      video.play().catch(function () { showBigPlay(true); });
    }
  });

  video.addEventListener("timeupdate", function () {
    if (!scrubbing) {
      updateSeekUI(video.currentTime, video.duration);
      $("t-cur").textContent = fmt(video.currentTime);
      $("seek-range").value = video.currentTime;
    }
    // throttled save during active playback only
    if (!video.paused && hasPlayed && Date.now() - lastSave > 5000) saveProgress();
  });

  video.addEventListener("play", function () {
    hasPlayed = true; showBigPlay(false);
    $("c-play").innerHTML = I.pause; $("c-play").setAttribute("aria-label", "Pause");
    refreshSticky(); setPlaying(true);
    saveProgress(); // mark started
  });
  video.addEventListener("pause", function () {
    $("c-play").innerHTML = I.play; $("c-play").setAttribute("aria-label", "Play");
    refreshSticky(); setPlaying(false);
    if (hasPlayed) saveProgress();
  });
  video.addEventListener("seeked", function () {
    if (restoring) { restoring = false; return; }  // our resume seek — not progress
    saveProgress(true); // a deliberate seek/rewind is saved
  });
  video.addEventListener("ended", onEnded);
  video.addEventListener("volumechange", function () {
    setPref("lms-vol", String(video.volume));
    setPref("lms-muted", video.muted ? "1" : "0");
    $("c-vol").value = video.muted ? 0 : video.volume;
    $("c-mute").innerHTML = (video.muted || video.volume === 0) ? I.mute : I.vol;
  });
  video.addEventListener("ratechange", reflectSpeed);
  video.addEventListener("progress", renderBuffered);
  video.addEventListener("error", onMediaError);

  // --- live buffering spinner ---
  function showSpinner(on) { var s = $("spinner"); if (s) s.classList.toggle("show", on); }
  video.addEventListener("waiting", function () { showSpinner(true); });
  video.addEventListener("seeking", function () { showSpinner(true); });
  video.addEventListener("loadstart", function () { if (current && current.playable) showSpinner(true); });
  ["canplay", "playing", "seeked", "pause", "error", "stalled", "emptied"].forEach(function (ev) {
    video.addEventListener(ev, function () { showSpinner(false); });
  });

  // --- stall watchdog: turn an endless spinner into an actionable message ---
  var watchdog = null;
  function startWatchdog() { clearWatchdog(); watchdog = setTimeout(function () {
    if (current && current.playable && video.readyState < 3 && !hasPlayed) showStallMessage();
  }, 20000); }
  function clearWatchdog() { if (watchdog) { clearTimeout(watchdog); watchdog = null; } }
  ["playing", "canplay", "loadeddata", "seeked", "error"].forEach(function (ev) {
    video.addEventListener(ev, clearWatchdog);
  });
  function showStallMessage() {
    showSpinner(false);
    var nxt = current ? nextPlayable(current.index, 1) : null;
    showOverlay(
      '<div class="ov-card"><h3>This video is stuck loading</h3>' +
      '<p>The video isn’t arriving fast enough. The usual cause is a slow connection ' +
      'between your browser and the server — on WSL this is the Windows↔WSL localhost ' +
      'relay (see the README’s <b>Network access</b> section; mirrored networking or opening ' +
      'the WSL-IP address usually fixes it). Much more rarely it’s an unsupported codec. ' +
      'Your file is untouched.</p>' +
      '<div class="ov-actions">' +
        '<button class="btn btn-primary" id="ov-retry">Retry</button>' +
        (nxt ? '<button class="btn" id="ov-next">Next lesson</button>' : "") +
        '<a class="btn" href="/media/' + encodeId(current.id) + '" download>Download</a>' +
        '<a class="btn" href="/">Library</a>' +
      '</div></div>'
    );
    var r = $("ov-retry"); if (r) r.addEventListener("click", function () { hideOverlay(); loadLesson(current.id, { autoplay: true }); });
    var b = $("ov-next"); if (b) b.addEventListener("click", function () { loadLesson(nxt.id); });
  }

  // --- live "now playing" indicator on the current outline lesson ---
  function setPlaying(on) {
    var el = document.querySelector(".lesson-item.current");
    if (el) el.classList.toggle("playing", on);
  }

  function markUserSeek() { /* handled by 'seeked' */ }

  function reflectSpeed() {
    var r = video.playbackRate;
    $("c-speed").textContent = (r === 1 ? "1×" : r + "×");
    $("speed-menu").querySelectorAll("button").forEach(function (b) {
      b.setAttribute("aria-checked", parseFloat(b.dataset.speed) === r ? "true" : "false");
    });
  }

  function updateSeekUI(t, dur) {
    var pct = (isFinite(dur) && dur > 0) ? (t / dur) * 100 : 0;
    $("played").style.width = pct + "%";
    $("seek-thumb").style.left = pct + "%";
  }
  function renderBuffered() {
    if (!isFinite(video.duration) || video.duration <= 0 || !video.buffered.length) return;
    var end = video.buffered.end(video.buffered.length - 1);
    $("buffered").style.width = Math.min(100, (end / video.duration) * 100) + "%";
  }

  function showBigPlay(on) { $("big-play").classList.toggle("show", on); if (on) $("big-play").innerHTML = I.play; }

  // ====================================================================
  // Progress saving
  // ====================================================================
  function saveProgress(force) {
    if (!current) return;
    var id = current.id, t = video.currentTime, d = video.duration;
    if (!hasPlayed && !force) return;            // never start a merely-opened lesson
    if (!isFinite(t)) return;
    lastSave = Date.now();
    var body = { id: id, position: t, duration: isFinite(d) ? d : null, started: true };
    PROG[id] = Object.assign({}, PROG[id], {
      position: t, duration: isFinite(d) ? d : (PROG[id] && PROG[id].duration) || null, started: true
    });
    updateOutlineState(id);
    api("/api/progress", { method: "POST", body: body }).catch(function () {});
  }
  // synchronous-ish flush for the outgoing lesson before a source switch / unload
  function flushSave() {
    if (!current || !hasPlayed) return;
    var id = current.id, t = video.currentTime, d = video.duration;
    if (!isFinite(t)) return;
    var body = JSON.stringify({ id: id, position: t, duration: isFinite(d) ? d : null, started: true });
    PROG[id] = Object.assign({}, PROG[id], { position: t, started: true });
    var ok = false;
    try {
      if (navigator.sendBeacon) {
        ok = navigator.sendBeacon("/api/progress?csrf=" + encodeURIComponent(window.LMS.csrf),
          new Blob([body], { type: "application/json" }));
      }
    } catch (e) {}
    if (!ok) api("/api/progress", { method: "POST", body: body, keepalive: true }).catch(function () {});
  }

  // ====================================================================
  // Completion
  // ====================================================================
  function onEnded() {
    setPlaying(false);
    if (current) setCompleted(current.id, true);
    var nxt = current ? nextPlayable(current.index, 1) : null;
    var autoplayNext = $("autoplay-toggle").checked;
    if (nxt && autoplayNext) startCountdown(nxt);
    else if (!nxt) showFinalOverlay();
    else showBigPlay(true); // ended, no autoplay: offer replay/next via controls
  }

  function setCompleted(id, val) {
    PROG[id] = Object.assign({}, PROG[id], { completed: val, started: true });
    updateOutlineState(id);
    updateCompleteButton();
    updateOutlineProgress();
    api("/api/complete", { method: "POST", body: { id: id, completed: val } }).catch(function () {});
  }

  function updateCompleteButton() {
    if (!current) return;
    var done = PROG[current.id] && PROG[current.id].completed;
    var b = $("complete-btn");
    b.innerHTML = (done ? I.checkCircle + " Completed" : I.circle + " Mark complete");
    b.classList.toggle("btn-primary", !done);
    b.setAttribute("aria-pressed", done ? "true" : "false");
  }

  // ====================================================================
  // Autoplay-next countdown + final overlay
  // ====================================================================
  function startCountdown(nextLesson) {
    var n = 5;
    showOverlay(
      '<div class="ov-card"><h3>Up next</h3>' +
      '<p>' + escapeHtml(stripExt(nextLesson.title)) + '</p>' +
      '<div class="ov-actions">' +
        '<button class="btn btn-primary" id="ov-playnow">Play now <span class="countdown-ring" id="ov-count">(' + n + ')</span></button>' +
        '<button class="btn" id="ov-cancel">Cancel</button>' +
      '</div></div>'
    );
    $("ov-playnow").addEventListener("click", function () { cancelCountdown(); loadLesson(nextLesson.id, { autoplay: true }); });
    $("ov-cancel").addEventListener("click", function () { cancelCountdown(); hideOverlay(); showBigPlay(true); });
    countdownTimer = setInterval(function () {
      n--;
      var el = $("ov-count"); if (el) el.textContent = "(" + n + ")";
      if (n <= 0) { cancelCountdown(); loadLesson(nextLesson.id, { autoplay: true }); }
    }, 1000);
  }
  function cancelCountdown() { if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; } }

  function showFinalOverlay() {
    var unfinished = ORDERED.filter(function (l) {
      return l.playable && !(PROG[l.id] && PROG[l.id].completed);
    });
    var html = '<div class="ov-card"><h3>Course complete for now 🎉</h3>';
    if (unfinished.length) {
      html += '<p>' + unfinished.length + ' lesson' + (unfinished.length > 1 ? "s" : "") + ' still unfinished.</p>' +
        '<div class="ov-actions">' +
        '<button class="btn btn-primary" id="ov-unfinished">Go to next unfinished</button>' +
        '<a class="btn" href="/">Back to library</a></div>';
    } else {
      html += '<p>You\u2019ve finished every lesson in this course.</p>' +
        '<div class="ov-actions"><a class="btn btn-primary" href="/">Back to library</a>' +
        '<button class="btn" id="ov-replay">Replay from start</button></div>';
    }
    html += '</div>';
    showOverlay(html);
    var u = $("ov-unfinished");
    if (u) u.addEventListener("click", function () { hideOverlay(); loadLesson(unfinished[0].id, { autoplay: true, startOver: true }); });
    var rp = $("ov-replay");
    if (rp) rp.addEventListener("click", function () { hideOverlay(); loadLesson(ORDERED.find(function(l){return l.playable;}).id, { autoplay: true, startOver: true }); });
  }

  function showFormatUnsupported() {
    var nxt = current ? nextPlayable(current.index, 1) : null;
    showOverlay(
      '<div class="ov-card"><h3>This format can\u2019t play in the browser</h3>' +
      '<p>\u201C' + escapeHtml(current.title) + '\u201D uses a container the browser can\u2019t decode. The original file is untouched.</p>' +
      '<div class="ov-actions">' +
        (nxt ? '<button class="btn btn-primary" id="ov-next">Next playable lesson</button>' : "") +
        '<a class="btn" href="/media/' + encodeId(current.id) + '" download>Download file</a>' +
        '<a class="btn" href="/">Back to library</a>' +
      '</div></div>'
    );
    if (nxt) $("ov-next").addEventListener("click", function () { loadLesson(nxt.id); });
  }

  function onMediaError() {
    if (!current || !current.playable) return;  // handled elsewhere
    var nxt = nextPlayable(current.index, 1);
    showOverlay(
      '<div class="ov-card"><h3>This video couldn\u2019t be played</h3>' +
      '<p>The file may be missing, damaged, or use an unsupported codec. Your original media is untouched.</p>' +
      '<div class="ov-actions">' +
        (nxt ? '<button class="btn btn-primary" id="ov-next">Try next lesson</button>' : "") +
        '<a class="btn" href="/">Back to library</a>' +
      '</div></div>'
    );
    var b = $("ov-next"); if (b) b.addEventListener("click", function () { loadLesson(nxt.id); });
  }

  function showOverlay(html) { var o = $("overlay"); o.innerHTML = html; o.classList.add("show"); }
  function hideOverlay() { var o = $("overlay"); o.classList.remove("show"); o.innerHTML = ""; }

  // ====================================================================
  // Bookmarks
  // ====================================================================
  var BOOKMARKS = [];
  function renderBookmarks(list) {
    BOOKMARKS = list || [];
    var wrap = $("bookmarks");
    $("bm-head").style.display = BOOKMARKS.length ? "" : "none";
    if (!BOOKMARKS.length) { wrap.innerHTML = '<div class="muted small">No bookmarks yet. Press B or the bookmark button to add one at the current time.</div>'; renderBookmarkMarkers(); return; }
    wrap.innerHTML = BOOKMARKS.map(function (b) {
      return '<div class="bookmark-row" data-id="' + b.id + '">' +
        '<button class="icon-btn btn-sm bm-jump" title="Jump to ' + fmt(b.time) + '" style="width:auto;padding:0 8px"><span class="bm-time">' + fmt(b.time) + '</span></button>' +
        '<span class="bm-label">' + escapeHtml(b.label) + '</span>' +
        '<span class="bm-actions">' +
          '<button class="icon-btn bm-rename" title="Rename" style="width:30px;height:30px">' + I.edit + '</button>' +
          '<button class="icon-btn bm-del" title="Remove" style="width:30px;height:30px">' + I.trash + '</button>' +
        '</span></div>';
    }).join("");
    wrap.querySelectorAll(".bookmark-row").forEach(function (row) {
      var id = row.dataset.id, bm = BOOKMARKS.find(function (x) { return x.id === id; });
      row.querySelector(".bm-jump").addEventListener("click", function () { jumpTo(bm.time); });
      row.querySelector(".bm-rename").addEventListener("click", function () { renameBookmark(bm); });
      row.querySelector(".bm-del").addEventListener("click", function () { removeBookmark(bm); });
    });
    renderBookmarkMarkers();
  }
  function renderBookmarkMarkers() {
    var m = $("bm-markers"); if (!m) return;
    var dur = video.duration;
    if (!isFinite(dur) || dur <= 0) { m.innerHTML = ""; return; }
    m.innerHTML = BOOKMARKS.map(function (b) {
      return '<div class="bm-marker" title="' + escapeHtml(b.label) + '" style="left:' + (b.time / dur * 100) + '%"></div>';
    }).join("");
  }
  function addBookmark() {
    if (!current || !current.playable) return;
    var t = video.currentTime || 0;
    api("/api/bookmark", { method: "POST", body: { id: current.id, time: t, label: "Bookmark at " + fmt(t) } })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (j.bookmark) { BOOKMARKS.push(j.bookmark); BOOKMARKS.sort(function (a, b) { return a.time - b.time; }); renderBookmarks(BOOKMARKS); toast("Bookmark added at " + fmt(t)); }
      }).catch(function () { toast("Could not add bookmark"); });
  }
  function renameBookmark(bm) {
    var name = window.prompt("Rename bookmark", bm.label);
    if (name == null) return;
    api("/api/bookmark", { method: "PATCH", body: { id: current.id, bookmarkId: bm.id, label: name } })
      .then(function () { bm.label = name.trim() || bm.label; renderBookmarks(BOOKMARKS); });
  }
  function removeBookmark(bm) {
    api("/api/bookmark", { method: "DELETE", body: { id: current.id, bookmarkId: bm.id } })
      .then(function () { BOOKMARKS = BOOKMARKS.filter(function (x) { return x.id !== bm.id; }); renderBookmarks(BOOKMARKS); toast("Bookmark removed"); });
  }
  function jumpTo(t) { if (isFinite(video.duration)) { video.currentTime = t; video.play().catch(function(){}); } }

  // ====================================================================
  // Captions
  // ====================================================================
  var CAPTIONS = [];
  function buildCaptionTracks(list) {
    // remove old tracks
    Array.prototype.slice.call(video.querySelectorAll("track")).forEach(function (t) { t.remove(); });
    CAPTIONS = list || [];
    var wrap = $("cc-wrap");
    if (!CAPTIONS.length) { wrap.style.display = "none"; return; }
    CAPTIONS.forEach(function (c, i) {
      var tr = document.createElement("track");
      tr.kind = "subtitles"; tr.src = c.url; tr.srclang = c.lang === "und" ? "en" : c.lang; tr.label = c.label;
      video.appendChild(tr);
    });
    // all off by default
    setTimeout(function () { for (var i = 0; i < video.textTracks.length; i++) video.textTracks[i].mode = "disabled"; }, 0);
    wrap.style.display = "";
    var menu = $("cc-menu");
    menu.innerHTML = '<div class="menu-title">Captions</div>' +
      '<button role="menuitemradio" data-cc="-1" aria-checked="true"><span>Off</span><span class="tick">' + I.check + '</span></button>' +
      CAPTIONS.map(function (c, i) {
        return '<button role="menuitemradio" data-cc="' + i + '"><span>' + escapeHtml(c.label) + '</span><span class="tick">' + I.check + '</span></button>';
      }).join("");
    menu.querySelectorAll("button").forEach(function (b) {
      b.addEventListener("click", function () { selectCaption(parseInt(b.dataset.cc, 10)); closeMenus(); });
    });
  }
  function selectCaption(idx) {
    for (var i = 0; i < video.textTracks.length; i++) video.textTracks[i].mode = (i === idx) ? "showing" : "disabled";
    $("cc-menu").querySelectorAll("button").forEach(function (b) {
      b.setAttribute("aria-checked", parseInt(b.dataset.cc, 10) === idx ? "true" : "false");
    });
    $("c-cc").style.color = idx >= 0 ? "var(--accent)" : "";
  }
  function toggleCaptions() {
    if (!CAPTIONS.length) return;
    var anyOn = -1;
    for (var i = 0; i < video.textTracks.length; i++) if (video.textTracks[i].mode === "showing") anyOn = i;
    selectCaption(anyOn >= 0 ? -1 : 0);
  }

  // ====================================================================
  // Header / nav
  // ====================================================================
  function stripExt(s) { return s.replace(/\.[^.]+$/, ""); }
  function updateHeader() {
    $("hdr-lesson").textContent = stripExt(current.title);
    $("hdr-course").textContent = COURSE;
    $("lesson-title").textContent = stripExt(current.title);
    var playableCount = ORDERED.filter(function (l) { return l.playable; }).length;
    var playableIdx = ORDERED.slice(0, current.index + 1).filter(function (l) { return l.playable; }).length;
    $("lesson-counter").textContent = current.playable ? ("Lesson " + playableIdx + " of " + playableCount) : "";
    document.title = stripExt(current.title) + " · " + COURSE;
  }
  function updateNavButtons() {
    var prev = nextPlayable(current.index, -1), next = nextPlayable(current.index, 1);
    var pb = $("prev-btn"), nb = $("next-btn");
    pb.innerHTML = I.prev + " Prev"; nb.innerHTML = "Next " + I.next;
    pb.disabled = !prev; nb.disabled = !next;
    pb.onclick = function () { if (prev) loadLesson(prev.id); };
    nb.onclick = function () { if (next) loadLesson(next.id); };
  }

  // ====================================================================
  // Outline tree
  // ====================================================================
  var expandKey = "lms-exp:" + COURSE;
  function getExpanded() { try { return new Set(JSON.parse(localStorage.getItem(expandKey) || "[]")); } catch (e) { return new Set(); } }
  function saveExpanded(set) { try { localStorage.setItem(expandKey, JSON.stringify(Array.prototype.slice.call(set))); } catch (e) {} }

  function lessonState(id) {
    var r = PROG[id];
    if (r && r.completed) return "completed";
    if (r && r.started && (r.position || 0) > 0) return "in-progress";
    return "unstarted";
  }
  function stateIcon(st) {
    if (st === "completed") return I.checkCircle;
    if (st === "in-progress") return I.halfCircle;
    return I.circle;
  }

  // Lazy outline: a section's lessons are built only when it is expanded, so
  // opening a course with thousands of lessons stays instant (only the path
  // to the current lesson is built up front).
  var sectionNodes = {};   // section id -> tree node, for lazy building

  function renderTree() {
    var treeEl = $("outline-tree");
    treeEl.innerHTML = "";
    sectionNodes = {};
    treeEl.appendChild(renderNode(CFG.tree, getExpanded()));
    updateOutlineProgress();
  }

  function renderNode(node, expanded) {
    var frag = document.createDocumentFragment();
    (node.children || []).forEach(function (child) {
      frag.appendChild(child.type === "section"
        ? renderSection(child, expanded)
        : renderLesson(child));
    });
    return frag;
  }

  function renderSection(node, expanded) {
    var sec = document.createElement("div");
    sec.className = "tree-section";
    sec.dataset.secId = node.id;
    sectionNodes[node.id] = node;
    var head = document.createElement("button");
    head.className = "sec-head";
    head.innerHTML = '<span class="chevron">' + I.chevron + '</span><span class="sec-name">' + escapeHtml(node.name) + '</span>';
    head.addEventListener("click", function () { toggleSection(sec); });
    var kids = document.createElement("div");
    kids.className = "sec-children";
    var inner = document.createElement("div");
    inner.className = "sec-inner";
    kids.appendChild(inner);
    sec.appendChild(head); sec.appendChild(kids);
    if (expanded.has(node.id)) {
      buildSection(sec);
      sec.classList.add("open");
      head.setAttribute("aria-expanded", "true");
    } else {
      sec.dataset.unbuilt = "1";
      head.setAttribute("aria-expanded", "false");
    }
    return sec;
  }

  function buildSection(sec) {
    if (sec.dataset.built) return;
    var node = sectionNodes[sec.dataset.secId];
    if (!node) return;
    sec.querySelector(".sec-inner").appendChild(renderNode(node, getExpanded()));
    sec.dataset.built = "1";
    delete sec.dataset.unbuilt;
  }

  function buildAll() {
    var tree = $("outline-tree"), guard = 0;
    // Building a section reveals deeper (still unbuilt) sections; repeat until none.
    while (guard++ < 100000) {
      var pending = tree.querySelectorAll(".tree-section:not([data-built])");
      if (!pending.length) break;
      pending.forEach(buildSection);
    }
  }

  function renderLesson(l) {
    var btn = document.createElement("button");
    var st = lessonState(l.id);
    btn.className = "lesson-item " + st + (l.playable ? "" : " not-playable");
    btn.dataset.lessonId = l.id;
    btn.dataset.name = l.name.toLowerCase();
    btn.innerHTML = '<span class="state">' + stateIcon(st) + '</span>' +
      '<span class="lname">' + escapeHtml(stripExt(l.name)) + (l.playable ? "" : ' <span class="tag">· not playable</span>') + '</span>';
    btn.addEventListener("click", function () { loadLesson(l.id); if (window.innerWidth <= 900) closeDrawer(); });
    return btn;
  }

  function toggleSection(sec, forceOpen) {
    var open = forceOpen != null ? forceOpen : !sec.classList.contains("open");
    if (open) buildSection(sec);   // lazily build its lessons on first open
    sec.classList.toggle("open", open);
    sec.querySelector(".sec-head").setAttribute("aria-expanded", open ? "true" : "false");
    if (!searching) {
      var set = getExpanded();
      if (open) set.add(sec.dataset.secId); else set.delete(sec.dataset.secId);
      saveExpanded(set);
    }
  }

  // Expand and build the path down to a lesson, then return its element.
  function revealLesson(id) {
    var parts = id.split("/"), tree = $("outline-tree");
    for (var i = 2; i < parts.length; i++) {
      var secId = parts.slice(0, i).join("/");
      var sec = tree.querySelector('.tree-section[data-sec-id="' + cssEsc(secId) + '"]');
      if (sec) toggleSection(sec, true);
    }
    return tree.querySelector('.lesson-item[data-lesson-id="' + cssEsc(id) + '"]');
  }

  function highlightCurrent() {
    document.querySelectorAll(".lesson-item.current").forEach(function (e) {
      e.classList.remove("current"); e.removeAttribute("aria-current");
    });
    if (!current) return;
    var el = revealLesson(current.id);
    if (el) {
      el.classList.add("current");
      el.setAttribute("aria-current", "true");
      // inject the live equalizer indicator once
      var stateEl = el.querySelector(".state");
      if (stateEl && !stateEl.querySelector(".eq")) {
        var eq = document.createElement("span");
        eq.className = "eq"; eq.setAttribute("aria-hidden", "true");
        eq.innerHTML = "<i></i><i></i><i></i>";
        stateEl.appendChild(eq);
      }
      if (!video.paused) el.classList.add("playing");
      el.scrollIntoView({ block: "nearest" });
    }
  }
  function updateOutlineState(id) {
    var el = document.querySelector('.lesson-item[data-lesson-id="' + cssEsc(id) + '"]');
    if (!el) return;
    var wasCompleted = el.classList.contains("completed");
    var st = lessonState(id);
    el.classList.remove("completed", "in-progress", "unstarted");
    el.classList.add(st);
    var s = el.querySelector(".state");
    if (s) {
      var eq = s.querySelector(".eq");
      s.innerHTML = stateIcon(st);
      if (eq) s.appendChild(eq);  // preserve the live equalizer
      if (st === "completed" && !wasCompleted) {
        s.classList.remove("pop"); void s.offsetWidth; s.classList.add("pop");
      }
    }
    updateOutlineProgress();
  }
  var _lastDone = -1;
  function updateOutlineProgress() {
    var playable = ORDERED.filter(function (l) { return l.playable; });
    var done = playable.filter(function (l) { return PROG[l.id] && PROG[l.id].completed; }).length;
    $("outline-progress-text").textContent = done + " / " + playable.length + " complete";
    $("outline-progress-bar").style.width = (playable.length ? (done / playable.length * 100) : 0) + "%";
    // celebrate reaching 100% (only on the transition, not on initial render)
    if (playable.length && done === playable.length && _lastDone !== -1 && _lastDone < done) {
      var bar = $("outline-progress-bar");
      bar.classList.remove("celebrate"); void bar.offsetWidth; bar.classList.add("celebrate");
      toast("🎉 Course complete!");
    }
    _lastDone = done;
  }

  function cssEsc(s) { return (window.CSS && CSS.escape) ? CSS.escape(s) : s.replace(/["\\]/g, "\\$&"); }

  // ---- outline search ----
  var searching = false;
  var savedExpansion = null;
  function doOutlineSearch(q) {
    q = q.trim().toLowerCase();
    var tree = $("outline-tree");
    if (!q) {
      // restore the lazy tree and the previous expansion state
      searching = false;
      renderTree(); highlightCurrent();
      return;
    }
    if (!searching) { savedExpansion = true; searching = true; }
    buildAll();  // ensure every lesson exists in the DOM before filtering
    // show matching lessons and their ancestor sections; open those sections
    tree.querySelectorAll(".lesson-item").forEach(function (li) {
      var match = li.dataset.name.indexOf(q) !== -1;
      li.classList.toggle("tree-hidden", !match);
    });
    tree.querySelectorAll(".tree-section").forEach(function (sec) {
      var hasMatch = sec.querySelector(".lesson-item:not(.tree-hidden)");
      sec.classList.toggle("tree-hidden", !hasMatch);
      if (hasMatch) { sec.classList.add("open"); sec.querySelector(".sec-head").setAttribute("aria-expanded", "true"); }
    });
  }

  // ====================================================================
  // Outline collapse / mobile drawer
  // ====================================================================
  function toggleOutline() {
    var o = $("outline");
    var collapsed = o.classList.toggle("collapsed");
    setPref("lms-outline-collapsed", collapsed ? "1" : "0");
    $("show-outline-btn").style.display = collapsed && window.innerWidth > 900 ? "flex" : "none";
  }
  function openDrawer() {
    $("outline").classList.add("open"); $("outline-backdrop").classList.add("open");
    $("drawer-btn").setAttribute("aria-expanded", "true");
    var first = $("outline").querySelector("input, button"); if (first) first.focus();
  }
  function closeDrawer() {
    var was = $("outline").classList.contains("open");
    $("outline").classList.remove("open"); $("outline-backdrop").classList.remove("open");
    $("drawer-btn").setAttribute("aria-expanded", "false");
    if (was) $("drawer-btn").focus();  // restore focus to the opener
  }

  // ====================================================================
  // History (predictable Back/Forward)
  // ====================================================================
  function pushHistory(id, opts) {
    if (opts && opts._fromPop) return;
    var url = "/course/" + encodeURI(COURSE).replace(/#/g, "%23") + "?lesson=" + encodeURIComponent(id);
    try {
      if (!history.state || history.state.lessonId !== id) history.pushState({ lessonId: id }, "", url);
    } catch (e) {}
  }
  window.addEventListener("popstate", function (e) {
    if (e.state && e.state.lessonId && e.state.lessonId in INDEX) {
      loadLesson(e.state.lessonId, { _fromPop: true });
    }
  });

  // ====================================================================
  // Keyboard shortcuts
  // ====================================================================
  function isTypingTarget(el) {
    if (!el) return false;
    var tag = el.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    if (el.isContentEditable) return true;
    if (el.closest && el.closest(".menu.open")) return true;
    return false;
  }
  document.addEventListener("keydown", function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    // Let focused buttons/links handle their own keys (Space activates once).
    var t = e.target;
    if (isTypingTarget(t)) return;
    if ((t.tagName === "BUTTON" || t.tagName === "A") && (e.key === " " || e.key === "Enter")) return;

    switch (e.key) {
      case " ": case "k": case "K": e.preventDefault(); togglePlay(); break;
      case "j": case "J": case "ArrowLeft": e.preventDefault(); skip(-10); break;
      case "l": case "L": case "ArrowRight": e.preventDefault(); skip(10); break;
      case "m": case "M": toggleMute(); break;
      case "f": case "F": toggleFullscreen(); break;
      case "t": case "T": toggleTheater(); break;
      case "c": case "C": toggleCaptions(); break;
      case "b": case "B": addBookmark(); break;
      case "n": case "N": { var nx = current && nextPlayable(current.index, 1); if (nx) loadLesson(nx.id); break; }
      case "p": case "P": { var pv = current && nextPlayable(current.index, -1); if (pv) loadLesson(pv.id); break; }
      case "?": openHelp(); break;
      case "Escape": closeMenus(); closeHelp(); if (window.innerWidth <= 900) closeDrawer(); break;
      default: return;
    }
  });

  var lastFocus = null;
  function openHelp() { lastFocus = document.activeElement; $("help-modal").classList.add("open"); $("help-close").focus(); }
  function closeHelp() {
    var was = $("help-modal").classList.contains("open");
    $("help-modal").classList.remove("open");
    if (was && lastFocus && lastFocus.focus) lastFocus.focus();
  }

  // ====================================================================
  // Helpers
  // ====================================================================
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (m) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m];
    });
  }

  // ====================================================================
  // Init
  // ====================================================================
  function initIcons() {
    $("back-btn").innerHTML = I.arrowLeft;
    $("help-btn").innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.8.4-1 .8-1 1.7M12 17h.01" stroke-linecap="round"/></svg>';
    $("drawer-btn").innerHTML = I.list;
    $("collapse-btn").innerHTML = I.close;
    $("osearch-icon").innerHTML = I.search;
    $("show-outline-btn").innerHTML = I.list;
    var lo = $("logout-btn"); if (lo) lo.innerHTML = I.logout;
    $("bookmark-btn").innerHTML = I.bookmark + " Bookmark";
    $("startover-btn").innerHTML = I.refresh + " Start over";
  }

  function onSeekHover(e) {
    var tip = $("seek-tip"); if (!tip) return;
    var dur = video.duration;
    var rect = $("seek").getBoundingClientRect();
    var ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    tip.textContent = isFinite(dur) ? fmt(ratio * dur) : "--:--";
    tip.style.left = (ratio * 100) + "%";
    tip.classList.add("show");
  }

  function init() {
    buildControls();
    initIcons();
    renderTree();

    // live UI: buffering spinner + seek hover tooltip
    var vb = $("video-box");
    var sp = document.createElement("div");
    sp.className = "spinner"; sp.id = "spinner"; sp.setAttribute("aria-hidden", "true");
    sp.innerHTML = "<span></span>";
    vb.appendChild(sp);
    // fast-forward / rewind hold indicators
    var hl = document.createElement("div");
    hl.className = "hold-hint left"; hl.id = "hint-left"; hl.setAttribute("aria-hidden", "true");
    hl.innerHTML = '<div class="hint-glyph">' + I.back10 + I.back10 + '</div><div class="hint-text">Rewind</div>';
    var hr = document.createElement("div");
    hr.className = "hold-hint right"; hr.id = "hint-right"; hr.setAttribute("aria-hidden", "true");
    hr.innerHTML = '<div class="hint-glyph">' + I.fwd10 + I.fwd10 + '</div><div class="hint-text">2×</div>';
    vb.appendChild(hl); vb.appendChild(hr);
    var tip = document.createElement("div");
    tip.className = "seek-tip"; tip.id = "seek-tip"; tip.setAttribute("aria-hidden", "true");
    $("seek").appendChild(tip);
    $("seek").addEventListener("mousemove", onSeekHover);
    $("seek").addEventListener("mouseleave", function () { tip.classList.remove("show"); });

    // theater pref
    if (pref("lms-theater", "0") === "1") { $("stage").classList.add("theater"); }
    // outline collapsed pref (desktop only)
    if (pref("lms-outline-collapsed", "0") === "1" && window.innerWidth > 900) {
      $("outline").classList.add("collapsed"); $("show-outline-btn").style.display = "flex";
    }
    // autoplay-next pref
    $("autoplay-toggle").checked = pref("lms-autoplay-next", "0") === "1";
    $("autoplay-toggle").addEventListener("change", function () { setPref("lms-autoplay-next", this.checked ? "1" : "0"); });

    // buttons
    $("complete-btn").addEventListener("click", function () { if (current) setCompleted(current.id, !(PROG[current.id] && PROG[current.id].completed)); });
    $("bookmark-btn").addEventListener("click", addBookmark);
    $("startover-btn").addEventListener("click", function () { if (current) { restoring = true; video.currentTime = 0; video.play().catch(function(){}); } });
    $("collapse-btn").addEventListener("click", toggleOutline);
    $("show-outline-btn").addEventListener("click", toggleOutline);
    $("drawer-btn").addEventListener("click", function () { $("outline").classList.contains("open") ? closeDrawer() : openDrawer(); });
    $("outline-backdrop").addEventListener("click", closeDrawer);
    $("help-btn").addEventListener("click", openHelp);
    $("help-close").addEventListener("click", closeHelp);
    $("help-modal").addEventListener("click", function (e) { if (e.target === this) closeHelp(); });

    var osearch = $("outline-search");
    osearch.addEventListener("input", function () { doOutlineSearch(osearch.value); });

    // save on page hide / tab switch
    window.addEventListener("pagehide", flushSave);
    document.addEventListener("visibilitychange", function () { if (document.hidden) flushSave(); });

    // initial lesson
    var startId = CFG.selected;
    if (startId && startId in INDEX) {
      loadLesson(startId, { autoplay: CFG.autoplay, position: (CFG.resume && CFG.resume.lessonId === startId ? CFG.resume.position : null) });
      try { history.replaceState({ lessonId: startId }, "", "/course/" + encodeURI(COURSE).replace(/#/g, "%23") + "?lesson=" + encodeURIComponent(startId)); } catch (e) {}
    } else {
      $("lesson-title").textContent = "This course has no playable lessons yet.";
      $("lesson-counter").textContent = "";
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
