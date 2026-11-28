/* Library page: continue-learning, instant search, filters, sort. */
(function () {
  "use strict";
  var I = window.LMS.icons, fmt = window.LMS.fmtTime;
  var data = window.LMS_LIBRARY || { courses: [], continue: null, title: "" };
  var root = document.getElementById("library-root");

  var state = {
    q: "",
    filter: "all",      // all | progress | completed
    sort: "name"        // name | recent
  };

  function courseStatus(c) {
    if (c.lessonCount > 0 && c.completed >= c.lessonCount) return "completed";
    if (c.completed > 0 || c.inProgress > 0) return "progress";
    return "fresh";
  }

  function actionLabel(c) {
    if (c.action === "review") return "Review";
    if (c.action === "resume") return "Resume";
    return "Start";
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (m) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m];
    });
  }

  function initials(name) {
    var words = name.replace(/[^\p{L}\p{N} ]/gu, " ").trim().split(/\s+/).filter(Boolean);
    if (!words.length) return "·";
    if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
    return (words[0][0] + words[1][0]).toUpperCase();
  }

  // deterministic calm hue from the title for the typographic fallback
  function hueFor(name) {
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 360;
    return h;
  }

  function filtered() {
    var q = state.q.trim().toLowerCase();
    var list = data.courses.filter(function (c) {
      if (q && c.title.toLowerCase().indexOf(q) === -1) return false;
      var st = courseStatus(c);
      if (state.filter === "progress" && st !== "progress") return false;
      if (state.filter === "completed" && st !== "completed") return false;
      return true;
    });
    if (state.sort === "recent") {
      list.sort(function (a, b) {
        return (b.lastActivity || "").localeCompare(a.lastActivity || "");
      });
    } else {
      list.sort(function (a, b) {
        return a.title.localeCompare(b.title, undefined, { numeric: true, sensitivity: "base" });
      });
    }
    return list;
  }

  function continueCard() {
    var c = data.continue;
    if (!c) return "";
    var pct = c.duration ? Math.min(100, Math.round((c.position / c.duration) * 100)) : 0;
    var meta = c.course + " · " + fmt(c.position) + (c.duration ? " / " + fmt(c.duration) : "");
    var href = c.url ? "/course/" + encodeURI(c.course).replace(/#/g, "%23") +
      "?lesson=" + encodeURIComponent(c.lessonId) + "&autoplay=1" : "#";
    return (
      '<a class="continue-card" href="' + href + '">' +
        '<span class="thumb">' + I.play + '</span>' +
        '<span class="cc-body">' +
          '<span class="cc-eyebrow">Continue learning</span>' +
          '<div class="cc-lesson">' + escapeHtml(c.title.replace(/\.[^.]+$/, "")) + '</div>' +
          '<div class="cc-meta">' + escapeHtml(meta) + '</div>' +
          '<div class="cc-progress"><span style="--w:' + pct + '%"></span></div>' +
        '</span>' +
        '<span class="btn btn-primary">' + I.play + ' Resume</span>' +
      '</a>'
    );
  }

  function toolbar() {
    function fbtn(key, label) {
      return '<button data-filter="' + key + '" aria-pressed="' + (state.filter === key) + '">' + label + '</button>';
    }
    return (
      '<div class="library-toolbar">' +
        '<div class="search-box">' + I.search +
          '<input type="search" id="course-search" placeholder="Search courses…" ' +
          'aria-label="Search courses" value="' + escapeHtml(state.q) + '" />' +
        '</div>' +
        '<div class="filter-group" role="group" aria-label="Filter courses">' +
          fbtn("all", "All") + fbtn("progress", "In progress") + fbtn("completed", "Completed") +
        '</div>' +
        '<div class="sort-select">' +
          '<label class="visually-hidden" for="sort">Sort by</label>' +
          '<select id="sort">' +
            '<option value="name"' + (state.sort === "name" ? " selected" : "") + '>Name</option>' +
            '<option value="recent"' + (state.sort === "recent" ? " selected" : "") + '>Recent activity</option>' +
          '</select>' +
        '</div>' +
      '</div>'
    );
  }

  function card(c, i) {
    var pct = c.lessonCount ? Math.round((c.completed / c.lessonCount) * 100) : 0;
    var done = c.lessonCount > 0 && c.completed >= c.lessonCount;
    var href = "/course/" + encodeURI(c.name).replace(/#/g, "%23");
    var delay = ' style="--i:' + Math.min(i || 0, 18) + '"';
    var art;
    if (c.artwork) {
      art = '<img src="' + c.artwork + '" alt="" loading="lazy" />';
    } else {
      // constrained hue near the cobalt accent (200–256) for a curated,
      // consistent duotone — never a random rainbow.
      var hue = 200 + (hueFor(c.title) % 56);
      art = '<div class="fallback" style="--h:' + hue + '">' + escapeHtml(initials(c.title)) + '</div>';
    }
    var countText = c.lessonCount
      ? (c.completed + " / " + c.lessonCount + " lessons")
      : "No lessons";
    return (
      '<a class="course-card" href="' + href + '"' + delay + '>' +
        '<div class="art">' + art +
          (done ? '<span class="badge">✓ Completed</span>' : "") +
        '</div>' +
        '<div class="cc-info">' +
          '<div class="cc-title">' + escapeHtml(c.title) + '</div>' +
          (c.lessonCount ? '<div class="bar"><span style="--w:' + pct + '%"></span></div>' : "") +
          '<div class="cc-row">' +
            '<span class="cc-count">' +
              (done ? '<span class="check">' + I.check + '</span>' : "") +
              escapeHtml(countText) + '</span>' +
            '<span class="cc-action">' + actionLabel(c) + " " + I.chevron + '</span>' +
          '</div>' +
        '</div>' +
      '</a>'
    );
  }

  function grid() {
    var list = filtered();
    if (!data.courses.length) {
      return (
        '<div class="empty-state">' +
          '<div class="big-icon">' + I.empty + '</div>' +
          '<h2>Your library is empty</h2>' +
          '<p>Drop course folders into your <code>courses/</code> directory, then rescan.</p>' +
          '<button class="btn btn-primary" id="empty-refresh">' + I.refresh + ' Rescan</button>' +
        '</div>'
      );
    }
    if (!list.length) {
      return (
        '<div class="empty-state">' +
          '<div class="big-icon">' + I.search + '</div>' +
          '<h2>No courses match</h2>' +
          '<p>Nothing matches your search and filters.</p>' +
          '<button class="btn" id="clear-filters">Clear filters</button>' +
        '</div>'
      );
    }
    return '<div class="course-grid">' + list.map(function (c, i) { return card(c, i); }).join("") + '</div>';
  }

  function warningBanner() {
    if (!data.warning) return "";
    return '<div class="login-error" style="margin-bottom:18px">' + I.warn +
      '<span>' + escapeHtml(data.warning) + '</span></div>';
  }

  function render() {
    root.innerHTML = warningBanner() + continueCard() + toolbar() + grid();
    wire();
  }

  function wire() {
    var search = document.getElementById("course-search");
    if (search) {
      search.addEventListener("input", function () {
        state.q = search.value;
        // Re-render only the grid to keep the input focused.
        renderGridOnly();
      });
    }
    document.querySelectorAll(".filter-group button").forEach(function (b) {
      b.addEventListener("click", function () { state.filter = b.dataset.filter; render(); });
    });
    var sort = document.getElementById("sort");
    if (sort) sort.addEventListener("change", function () { state.sort = sort.value; render(); });
    var clear = document.getElementById("clear-filters");
    if (clear) clear.addEventListener("click", function () {
      state.q = ""; state.filter = "all"; render();
    });
    [document.getElementById("empty-refresh"), document.getElementById("refresh-btn")].forEach(function (b) {
      if (b) b.addEventListener("click", doRefresh);
    });
  }

  function renderGridOnly() {
    var holder = root.querySelector(".course-grid") || root.querySelector(".empty-state");
    var wrap = document.createElement("div");
    wrap.innerHTML = grid();
    if (holder) holder.replaceWith(wrap.firstElementChild);
    else root.insertAdjacentElement("beforeend", wrap.firstElementChild);
    var clear = document.getElementById("clear-filters");
    if (clear) clear.addEventListener("click", function () { state.q = ""; state.filter = "all"; render(); });
  }

  function doRefresh() {
    window.LMS.api("/api/refresh", { method: "POST" })
      .then(function (r) { return r.json(); })
      .then(function (fresh) { data = fresh; render(); window.LMS.toast("Library refreshed"); })
      .catch(function () { window.LMS.toast("Refresh failed"); });
  }

  // set header refresh icon
  var rb = document.getElementById("refresh-btn");
  if (rb) rb.innerHTML = I.refresh;
  document.querySelectorAll('form[action$="/logout"] button').forEach(function (b) { b.innerHTML = I.logout; });

  render();
})();
