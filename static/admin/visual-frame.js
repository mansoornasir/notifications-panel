"use strict";
// Runs inside the visual editor's board (/display?preview=1&edit=1), added by visual.js after the page loads.
// It shares display.js's globals (data, renderAll, renderSlide, ...). The parent page owns the data and saves it;
// this file draws the board, makes its text editable in place and reports edits back with parent.nbVisual.
(() => {
  const V = window.parent.nbVisual;
  const style = document.createElement("style");
  style.textContent = `
    .ed { outline: 0.2rem dashed transparent; outline-offset: 0.25rem; border-radius: 0.3rem; cursor: text; }
    .ed:hover { outline-color: rgba(31, 111, 235, 0.65); }
    .ed:focus { outline: 0.25rem solid #1f6feb; background: rgba(255, 255, 255, 0.75); color: #14181f; -webkit-text-fill-color: #14181f; }
    header .ed:focus { background: rgba(0, 0, 0, 0.25); color: #fff; -webkit-text-fill-color: #fff; }
    .body.raw { white-space: pre-wrap; }
    [data-id].sel { box-shadow: 0 0 0 0.35rem #f59e0b; border-radius: 0.6rem; }
    #stage .slide.sel { box-shadow: inset 0 0 0 0.35rem #f59e0b; }
    .add-btn { margin-inline-start: auto; font: 700 1rem/1 system-ui, sans-serif; letter-spacing: 0; text-transform: none;
      background: #1f6feb; color: #fff; border: 0; border-radius: 99px; padding: 0.45rem 0.9rem; cursor: pointer; }
    .add-btn::before { display: none !important; }
    .ticker-label .add-btn { margin-inline-start: 0.8rem; background: #fff; color: #14181f; }
    #ticker-track { animation: none !important; padding-inline-start: 1.5rem !important; }
    .ticker-window { overflow-x: auto; scrollbar-width: thin; }
    #ticker-track > span[data-id] { padding: 0.2rem 0.4rem; }
    #ticker-track.static { display: flex !important; inset: 0 auto 0 0 !important; gap: 2rem; }
    #ticker-track.static > span { display: inline-block !important; height: auto !important; animation: none !important; }
    #ticker-track.static .tk-txt { animation: none !important; }
    #emergency, #sleep { display: none !important; }
    .is-pending { opacity: 0.6; }
  `;
  document.head.append(style);

  let shownId = null;
  let isAdmin = false;
  let all = []; // every item, paused and programme ones too: the side panel may pick any of them
  let drawing = false; // a redraw removes the focused box: that is not an edit
  let stale = false;    // new data arrived while a box was being typed in: redraw once it loses focus
  const typing = () => document.hasFocus() && !!document.activeElement && !!document.activeElement.closest(".ed");
  const onBoardIds = () => [...document.querySelectorAll("aside [data-id], #ticker [data-id]")].map((e) => +e.dataset.id);

  function setData(settings, items, admin, showId) {
    isAdmin = admin;
    all = items;
    if (typing()) { // never redraw under someone's cursor (e.g. the previous field's save just finished)
      stale = true;
      if (showId !== undefined) shownId = showId;
      return onBoardIds();
    }
    stale = false;
    // Frozen board: no animation, no alert overlay, no night sleep, whatever the real settings say.
    // Like /api/display: no paused items, and no notices meant only for some programmes' card taps.
    const shown = items.filter((i) => i.status !== "paused" && !(i.programmes || []).length);
    serverData = data = { settings: { ...settings, motion: "off", emergency: "", sleep_from: "", sleep_until: "" }, items: shown };
    tickerText = null;
    drawing = true;
    try {
      renderAll();
      $("ticker").hidden = false; // always visible here, so a first ticker line can be added
      show(showId === undefined ? shownId : showId);
    } finally {
      drawing = false;
    }
    return onBoardIds();
  }

  // Put one rotation item on the stage: the live slide if it is in the rotation now, otherwise drawn anyway.
  function show(id) {
    const slides = buildSlides();
    let s = slides.find((x) => x.item.id === id);
    if (!s) {
      const it = all.find((i) => i.id === id && ROTATION.includes(i.kind)); // a paused one is drawn anyway, so it can be edited
      if (it) s = { item: it, file: it.media[0] || null, key: "x" };
    }
    s = s || slides[0];
    const stage = $("stage");
    if (!s) {
      const e = el("div", "slide empty in");
      e.append(el("div", null, "Nothing in the rotation yet: add a notice below the board"));
      stage.replaceChildren(e);
      renderDots(0, -1);
      shownId = null;
      decorate();
      return;
    }
    shownId = s.item.id;
    const node = renderSlide(s);
    node.classList.add("in");
    stage.replaceChildren(node);
    renderDots(slides.length, Math.max(0, slides.indexOf(s)));
    const textBox = node.querySelector(".text");
    if (textBox) requestAnimationFrame(() => fit(textBox));
    decorate();
  }

  // Mark what can be typed into, and add the "+ Add" buttons.
  function decorate() {
    const mark = (node, field) => {
      if (!node) return;
      node.classList.add("ed");
      node.dataset.field = field;
      try { node.contentEditable = "plaintext-only"; } catch (e) { node.contentEditable = "true"; } // older browsers; innerText drops formatting anyway
      node.spellcheck = false;
    };
    const slide = $("stage").querySelector(".slide[data-id]");
    if (slide) {
      mark(slide.querySelector(".notice h2, .media:not(.gallery) .caption, .gallery .g-title, .cd-title"), "title"); // not the "3 / 24"
      mark(slide.querySelector(".notice .body"), "body");
    }
    document.querySelectorAll("aside li[data-id] .t, #ticker-track > span[data-id]").forEach((n) => mark(n, "title"));
    if (isAdmin) {
      mark($("name"), "name");
      mark($("subtitle"), "subtitle");
      $("subtitle").hidden = false; // shown empty so it can be filled in
    }
    for (const [h, kind] of [["h-events", "event"], ["h-calendar", "calendar"], ["h-updates", "ticker"]]) {
      const head = $(h);
      if (!head.querySelector(".add-btn")) {
        const b = el("button", "add-btn");
        b.textContent = "+ Add";
        b.dataset.add = kind;
        b.contentEditable = "false";
        head.append(b);
      }
    }
    for (const n of document.querySelectorAll("[data-id]")) {
      const it = data.items.find((i) => i.id === +n.dataset.id);
      n.classList.toggle("is-pending", !!it && it.status === "pending");
    }
    highlight(V.selected());
  }

  function highlight(id) {
    document.querySelectorAll("[data-id].sel").forEach((n) => n.classList.remove("sel"));
    if (id != null) document.querySelectorAll(`[data-id="${+id}"]`).forEach((n) => n.classList.add("sel"));
  }

  function valueOf(node) {
    const field = node.dataset.field;
    if (field === "name" || field === "subtitle") return data.settings[field] || "";
    const it = all.find((i) => i.id === +node.closest("[data-id]").dataset.id);
    return it ? it[field] || "" : "";
  }

  document.addEventListener("click", (e) => {
    const add = e.target.closest("[data-add]");
    if (add) return V.add(add.dataset.add);
    const host = e.target.closest("[data-id]");
    if (host) V.select(+host.dataset.id);
  });

  // A notice's text shows its raw ** and - marks while it is being edited.
  document.addEventListener("focusin", (e) => {
    const n = e.target.closest(".ed");
    if (!n) return;
    n.dataset.before = valueOf(n);
    if (n.dataset.field === "body" && !n.classList.contains("raw")) {
      n.classList.add("raw");
      n.textContent = n.dataset.before;
      const r = document.createRange();
      r.selectNodeContents(n);
      r.collapse(false);
      getSelection().removeAllRanges();
      getSelection().addRange(r);
    }
  });

  document.addEventListener("keydown", (e) => {
    const n = e.target.closest && e.target.closest(".ed");
    if (!n && (e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z") { e.preventDefault(); V.undo(); return; }
    if (!n) return;
    if (e.key === "Escape") {
      n.dataset.cancel = "1";
      n.blur();
    } else if (e.key === "Enter" && n.dataset.field !== "body") {
      e.preventDefault(); // one-line fields: Enter saves
      n.blur();
    }
  });

  document.addEventListener("focusout", (e) => {
    const n = e.target.closest(".ed");
    if (!n || drawing || !n.isConnected) return;
    const cancel = n.dataset.cancel === "1";
    delete n.dataset.cancel;
    const value = n.innerText.replace(/ /g, " ").trim();
    if (cancel || value === n.dataset.before) {
      // Redraw only if something needs it, and after the click that moved focus has landed on its target.
      if (cancel || stale || n.classList.contains("raw")) setTimeout(() => V.refresh(), 0);
      return;
    }
    const host = n.closest("[data-id]");
    V.saveField(host ? +host.dataset.id : null, n.dataset.field, value);
  });

  // Typing into the box must not grow it past the board: shrink the notice text as it gets longer.
  document.addEventListener("input", (e) => {
    const box = e.target.closest && e.target.closest(".text");
    if (box) fit(box);
  });

  window.nbEdit = { setData, show, highlight, focus(id, field) {
    const n = document.querySelector(`[data-id="${+id}"] [data-field="${field}"], [data-id="${+id}"][data-field="${field}"]`);
    if (!n) return;
    n.focus();
    const r = document.createRange();
    r.selectNodeContents(n);
    getSelection().removeAllRanges();
    getSelection().addRange(r);
  } };
  V.frameReady();
})();
