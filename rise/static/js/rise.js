// Small helpers for RISE pages. Everything still works with plain forms; this only adds comfort.
(function () {
  // Submit a form when a select inside it changes (filters, pickers).
  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // Drop boxes: highlight on drag, submit the form when a file is chosen.
  document.querySelectorAll(".drop").forEach(function (drop) {
    var input = drop.querySelector("input[type=file]");
    ["dragenter", "dragover"].forEach(function (ev) {
      drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.add("over"); });
    });
    ["dragleave", "drop"].forEach(function (ev) {
      drop.addEventListener(ev, function () { drop.classList.remove("over"); });
    });
    drop.addEventListener("drop", function (e) {
      e.preventDefault();
      if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; input.form.submit(); }
    });
    input.addEventListener("change", function () {
      if (input.files.length) {
        drop.querySelector(".drop-title").textContent = "Checking " + input.files[0].name + "…";
        input.form.submit();
      }
    });
  });

  // Select all / Clear all and the "N selected of M" counter.
  function updateCount(scope) {
    var boxes = scope.querySelectorAll("input[data-pick]");
    var n = 0;
    boxes.forEach(function (b) {
      if (b.checked) n++;
      var tr = b.closest("tr");
      if (tr) tr.classList.toggle("picked", b.checked);
    });
    var c = scope.querySelector("[data-count]");
    if (c) c.textContent = n + " selected of " + boxes.length;
  }
  document.querySelectorAll("[data-pick-scope]").forEach(function (scope) {
    scope.addEventListener("change", function (e) { if (e.target.matches("input[data-pick]")) updateCount(scope); });
    scope.querySelectorAll("[data-select]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var on = btn.getAttribute("data-select") === "all";
        scope.querySelectorAll("input[data-pick]").forEach(function (b) { b.checked = on; });
        updateCount(scope);
      });
    });
    updateCount(scope);
  });

  // Attendance: tap a student to switch present/absent.
  document.querySelectorAll(".att-list .att-item input").forEach(function (box) {
    function paint() { box.closest(".att-item").classList.toggle("absent", !box.checked); }
    box.addEventListener("change", function () {
      paint();
      var form = box.form;
      var all = form.querySelectorAll(".att-list .att-item input");
      var on = form.querySelectorAll(".att-list .att-item input:checked").length;
      var c = form.querySelector("[data-present-count]");
      if (c) c.textContent = on + " of " + all.length + " present";
    });
    paint();
  });

  // Sessions per week: − / + steppers (1 or 2).
  document.querySelectorAll("[data-stepper]").forEach(function (wrap) {
    var input = wrap.querySelector("input");
    var show = wrap.querySelector("[data-value]");
    wrap.querySelectorAll("button").forEach(function (b) {
      b.addEventListener("click", function () {
        var v = Math.min(2, Math.max(1, parseInt(input.value, 10) + parseInt(b.getAttribute("data-step"), 10)));
        input.value = v; show.textContent = v;
      });
    });
  });

  // Dialogs: buttons with data-open="id" open a <dialog>, filling fields from data-* values.
  document.querySelectorAll("[data-open]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var dlg = document.getElementById(btn.getAttribute("data-open"));
      if (!dlg) return;
      Object.keys(btn.dataset).forEach(function (k) {
        if (k.indexOf("fill") !== 0) return;
        var name = k.slice(4).toLowerCase();
        var field = dlg.querySelector("[name=" + name + "]");
        if (field) field.value = btn.dataset[k];
        var text = dlg.querySelector("[data-text=" + name + "]");
        if (text) text.textContent = btn.dataset[k];
      });
      if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    });
  });
  document.querySelectorAll("dialog [data-close]").forEach(function (b) {
    b.addEventListener("click", function () { b.closest("dialog").close(); });
  });

  // Long jobs (Make timetable, Reschedule): show a spinner line while the page works.
  document.querySelectorAll("form[data-busy]").forEach(function (f) {
    f.addEventListener("submit", function () {
      var target = document.querySelector(f.getAttribute("data-busy"));
      if (target) { target.classList.add("busy"); var t = target.querySelector("[data-busy-text]"); if (t) t.textContent = "Making the timetable for every semester… this can take a few seconds."; }
      f.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-disabled", "true"); });
    });
  });

  // + Add student: section buttons, search box, tick count.
  document.querySelectorAll("[data-add-students]").forEach(function (form) {
    var items = form.querySelectorAll(".add-list .att-item");
    var search = form.querySelector("[data-search]");
    var section = "";
    function count() {
      var c = form.querySelector("[data-ticked]");
      if (c) c.textContent = form.querySelectorAll(".add-list input:checked").length + " ticked";
    }
    function filter() {
      var q = search ? search.value.trim().toLowerCase() : "";
      items.forEach(function (it) {
        it.hidden = (section && it.getAttribute("data-sec") !== section) || (q && it.getAttribute("data-find").indexOf(q) < 0);
      });
    }
    form.querySelectorAll("[data-section]").forEach(function (b) {
      b.addEventListener("click", function () {
        section = b.getAttribute("data-section");
        form.querySelectorAll("[data-section]").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
        filter();
      });
    });
    if (search) search.addEventListener("input", filter);
    form.querySelectorAll("[data-tick]").forEach(function (b) {
      b.addEventListener("click", function () {
        var on = b.getAttribute("data-tick") === "all";
        items.forEach(function (it) { if (!it.hidden) it.querySelector("input").checked = on; });
        count();
      });
    });
    form.addEventListener("change", count);
  });

  // Copy buttons.
  document.querySelectorAll("[data-copy]").forEach(function (b) {
    b.addEventListener("click", function () {
      var el = document.getElementById(b.getAttribute("data-copy"));
      el.select();
      if (navigator.clipboard) navigator.clipboard.writeText(el.value);
      b.textContent = "Copied";
    });
  });

  // Forms that need a typed confirmation word.
  document.querySelectorAll("[data-confirm-word]").forEach(function (form) {
    var input = form.querySelector("input[name=confirm]");
    var btn = form.querySelector("button[type=submit]");
    function upd() { btn.disabled = input.value.trim() !== form.getAttribute("data-confirm-word"); }
    input.addEventListener("input", upd);
    upd();
  });

  // Cutoff typed in marks: show the % live, and what the same % means for other maxes.
  function fmt(x) { return String(Math.round(x * 100) / 100); }
  document.querySelectorAll("[data-cutoff]").forEach(function (row) {
    var m = row.querySelector("[data-cut-marks]"), o = row.querySelector("[data-cut-max]");
    var out = row.querySelector("[data-cut-pct]");
    var note = row.nextElementSibling && row.nextElementSibling.hasAttribute("data-cut-note") ? row.nextElementSibling : null;
    var same = note ? note.querySelector("[data-cut-same]") : null;
    var maxes = note && note.getAttribute("data-maxes") ? note.getAttribute("data-maxes").split(",").map(Number) : [];
    function upd() {
      var mv = parseFloat(m.value), ov = parseFloat(o.value);
      if (isNaN(mv) || isNaN(ov) || ov <= 0) { out.textContent = "—"; if (same) same.textContent = ""; return; }
      var pct = Math.min(100, Math.max(0, 100 * mv / ov));
      out.textContent = fmt(pct) + "%";
      if (same) {
        var all = maxes.slice();
        if (all.indexOf(ov) < 0) all.push(ov);
        all.sort(function (a, b) { return a - b; });
        same.textContent = all.length > 1 ? "Same " + fmt(pct) + "% for every subject: " +
          all.map(function (x) { return fmt(pct * x / 100) + " of " + fmt(x); }).join(", ") : "";
      }
    }
    m.addEventListener("input", upd); o.addEventListener("input", upd);
    upd();
  });

  // Faculty preview: tap a period to change E -> F -> R, then save that teacher's week.
  document.querySelectorAll("[data-fac]").forEach(function (form) {
    var hidden = form.querySelector("[data-fac-grid]"), original = hidden.value;
    var save = form.querySelector(".fac-save"), rCount = form.querySelector("[data-fac-r]");
    var next = { E: "F", F: "R", R: "E" };
    function refresh() {
      var g = hidden.value;
      form.querySelectorAll(".fac-cell").forEach(function (c) {
        var v = g[+c.getAttribute("data-i")];
        c.textContent = v; c.className = "fac-cell v" + v + (v !== original[+c.getAttribute("data-i")] ? " changed" : "");
      });
      rCount.textContent = (g.match(/R/g) || []).length;
      save.hidden = g === original;
    }
    form.querySelectorAll(".fac-cell").forEach(function (c) {
      c.addEventListener("click", function () {
        var i = +c.getAttribute("data-i"), g = hidden.value;
        hidden.value = g.slice(0, i) + next[g[i]] + g.slice(i + 1);
        refresh();
      });
    });
    form.querySelector("[data-fac-undo]").addEventListener("click", function () { hidden.value = original; refresh(); });
  });

  // Students page: a confirmed list only needs "Save changes" after a tick changes.
  var saveBtn = document.querySelector("[data-save-changes]");
  if (saveBtn) {
    var boxes = document.querySelectorAll("#confirm-form input[data-pick]");
    var start = Array.prototype.map.call(boxes, function (b) { return b.checked; }).join();
    var flag = document.querySelector("[data-unsaved]");
    var check = function () {
      var changed = Array.prototype.map.call(boxes, function (b) { return b.checked; }).join() !== start;
      saveBtn.disabled = !changed;
      if (flag) flag.hidden = !changed;
    };
    document.getElementById("confirm-form").addEventListener("change", check);
    document.querySelectorAll("#confirm-form [data-select]").forEach(function (b) { b.addEventListener("click", function () { setTimeout(check, 0); }); });
  }

  // Email report to HoD: one button downloads the report and opens Gmail in a new tab.
  document.querySelectorAll("[data-also-download]").forEach(function (a) {
    a.addEventListener("click", function () {
      var d = document.createElement("a");
      d.href = a.getAttribute("data-also-download"); d.setAttribute("download", "");
      document.body.appendChild(d); d.click(); d.remove();
    });
  });
})();
