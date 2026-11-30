"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const titles = {
    inbox: "Decision inbox",
    snoozed: "Snoozed",
    reference: "Reference",
    jobs: "Jobs",
    history: "History",
    sources: "Sources",
    preferences: "Preferences",
  };
  const shortcuts = [
    ["J / K", "Next / previous decision"],
    ["1–6", "Choose an option"],
    ["A", "Approve the only option"],
    ["E", "Edit the draft"],
    ["S", "Snooze for one hour"],
    ["X", "Dismiss"],
    ["Z", "Undo last decision"],
    ["/", "Search"],
    ["?", "Show shortcuts"],
  ];
  const views = new Set(["inbox", "snoozed", "reference", "history"]);
  const sourceMarks = { Slack: "#", GitHub: "⑂", Calendar: "▦", Email: "@", Manual: "✎" };
  const names = { now: "Now", today: "Today", later: "Later" };
  const activeDrafts = new Map();
  let data,
    signature = "",
    view = "inbox",
    selection = "",
    query = "",
    project = "",
    mobileDetail = false;
  let busy = false,
    pendingRefresh = null,
    undo = null,
    toastTimeout,
    offline = false,
    list = [];
  const link = (url, label) => {
    try {
      const u = new URL(url);
      return ["https:", "http:"].includes(u.protocol)
        ? `<a target="_blank" rel="noopener noreferrer" href="${esc(u.href)}">${esc(label)} ↗</a>`
        : "";
    } catch {
      return "";
    }
  };
  const mark = (source) =>
    `<span class="mark ${Object.hasOwn(sourceMarks, source) ? esc(source.toLowerCase()) : ""}" aria-hidden="true">${esc(sourceMarks[source] || "•")}</span>`;
  const button = (action, label, cls = "", attrs = "") =>
    `<button type="button" class="${cls}" data-action="${action}" ${attrs}>${label}</button>`;
  const current = () => data?.cards.find((c) => c.id === selection);
  function empty(title, detail = "", actions = "") {
    return `<div class="empty"><div class="empty-symbol" aria-hidden="true">✓</div><h2>${esc(title)}</h2><p>${esc(detail)}</p>${actions}</div>`;
  }
  function toast(message, canUndo = false) {
    clearTimeout(toastTimeout);
    $("feedback").innerHTML = `<span>${esc(message)}</span>${canUndo ? button("undo-last", "Undo") : ""}`;
    toastTimeout = setTimeout(
      () => {
        $("feedback").replaceChildren();
      },
      canUndo ? Math.max(0, Date.parse(undo.until) - Date.now()) : 5500,
    );
  }
  async function api(path, payload) {
    const res = await fetch(
      path,
      payload
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }
        : {},
    );
    const result = await res.json();
    if (!res.ok) throw new Error(result.error || "The board could not save this change.");
    return result;
  }
  async function refresh(force = false) {
    if (pendingRefresh) {
      await pendingRefresh;
      if (!force) return;
    }
    pendingRefresh = readState(force);
    try {
      await pendingRefresh;
    } finally {
      pendingRefresh = null;
    }
  }
  let snapshotTag = "";
  async function readState(force) {
    try {
      const response = await fetch("/api/state", {
        headers: !force && !offline && snapshotTag ? { "If-None-Match": snapshotTag } : {},
      });
      if (response.status === 304) return;
      if (!response.ok) throw new Error("Cannot read the board.");
      const next = await response.json();
      snapshotTag = response.headers.get("ETag") || "";
      const stamp = JSON.stringify([
        next.cards,
        next.jobs,
        next.rules,
        view === "sources" ? next.settings : next.settings.heartbeat,
        next.sources,
        next.mode,
        next.cards.filter((c) => Date.parse(c.undoUntil) > Date.now()).map((c) => c.id),
      ]);
      data = next;
      if (force || signature !== stamp || offline) {
        signature = stamp;
        const focus = document.activeElement,
          id = focus?.id,
          start = focus?.selectionStart,
          end = focus?.selectionEnd;
        render();
        if (id && $(id) && focus !== document.activeElement && !focus.isConnected) {
          $(id).focus({ preventScroll: true });
          if (typeof start === "number" && $(id).setSelectionRange) $(id).setSelectionRange(start, end);
        }
      }
      offline = false;
    } catch (e) {
      offline = true;
      $("workspace").textContent = "Connection lost";
      if (!data)
        $("content").innerHTML = empty(
          "Cannot reach the board",
          "Check that the local server is running.",
          button("retry", "Retry"),
        );
    }
  }
  function setView(next, id = "") {
    if (!Object.hasOwn(titles, next)) return;
    view = next;
    selection = id;
    query = "";
    project = "";
    $("search").value = "";
    mobileDetail = !!id;
    location.hash = next + (id ? "/" + encodeURIComponent(id) : "");
    render();
  }
  function fromHash() {
    const [name, id] = location.hash.slice(1).split("/");
    if (Object.hasOwn(titles, name) && (view !== name || (id && selection !== id))) {
      view = name;
      selection = id || "";
      mobileDetail = !!id;
      query = "";
      project = "";
      $("search").value = "";
    }
    if (data) render();
  }
  function navItem(name, glyph, label, count) {
    return `<button class="nav-item ${view === name ? "active" : ""}" data-view="${name}" ${view === name ? 'aria-current="page"' : ""}><span class="glyph" aria-hidden="true">${glyph}</span>${label}${count ? `<span class="count">${count}</span>` : ""}</button>`;
  }
  function render() {
    if (!data) return;
    const count = (name) => data.cards.filter((c) => c.view === name).length;
    $("nav").innerHTML =
      '<p class="nav-label">Workspace</p>' +
      navItem("inbox", "▤", "Decision inbox", count("inbox")) +
      navItem("snoozed", "◷", "Snoozed") +
      navItem("reference", "▱", "Reference") +
      navItem("jobs", "▦", "Jobs") +
      navItem("history", "↺", "History") +
      '<p class="nav-label">Manage</p>' +
      navItem("sources", "⌁", "Sources") +
      navItem("preferences", "☷", "Preferences");
    $("workspace").textContent = data.mode === "demo" ? "Demo workspace" : "Local workspace";
    $("heading").textContent = $("breadcrumb").textContent = titles[view];
    document.title = titles[view] + " · Work Board";
    $("summary").textContent = {
      inbox: `${count("inbox")} open ${count("inbox") === 1 ? "decision" : "decisions"} · ${data.cards.filter((c) => c.view === "inbox" && c.draft).length} with drafts`,
      snoozed: "Decisions return to the inbox when their timer ends.",
      reference: "Updates sorted as information or noise. Move any item into the inbox.",
      history: "Recorded decisions, agent pickups, and outcomes.",
      preferences: "Your approvals and dismissals adjust the order within each priority.",
      sources: "Bring messages, invitations, and agent requests into this workspace.",
      jobs: "Track work in progress and see what each job needs.",
    }[view];
    $("controls").hidden = !views.has(view);
    const projects = [...new Set(data.cards.map((c) => c.project))].sort();
    if (!projects.includes(project)) project = "";
    $("project").innerHTML =
      '<option value="">All projects</option>' +
      projects
        .map((p) => `<option value="${esc(p)}" ${p === project ? "selected" : ""}>${esc(p)}</option>`)
        .join("");
    $("content").setAttribute("aria-busy", "false");
    if (!views.has(view)) {
      $("content").innerHTML = { jobs: jobsPanel, preferences: prefPanel, sources: sourcePanel }[view]();
      return;
    }
    list = data.cards.filter(
      (c) =>
        c.view === view &&
        (!project || c.project === project) &&
        [c.question, c.title, c.body, c.source, c.project, c.sender, c.draft, c.answer, c.outcome]
          .join(" ")
          .toLowerCase()
          .includes(query.toLowerCase()),
    );
    if (view === "history") list.sort((a, b) => b.answeredAt.localeCompare(a.answeredAt));
    if (view === "snoozed") list.sort((a, b) => a.snoozedUntil.localeCompare(b.snoozedUntil));
    if (!list.some((c) => c.id === selection)) {
      selection = list[0]?.id || "";
      if (location.hash.includes("/"))
        history.replaceState(null, "", "#" + view + (selection ? "/" + encodeURIComponent(selection) : ""));
    }
    if (!list.length) {
      const filtered = query || project;
      const messages = {
        inbox: ["Your inbox is clear", "New decisions from your sources will appear here."],
        snoozed: ["Nothing snoozed", "Snooze an inbox decision to bring it back later."],
        reference: ["No reference items", "Informational updates appear here after intake."],
        history: ["No decisions yet", "Review an inbox item to see its outcome here."],
      };
      const [title, desc] = filtered ? ["No matches", "Try a different search or project."] : messages[view];
      const action = filtered
        ? button("clear", "Clear filters")
        : view === "inbox"
          ? button("sources", "Set up sources")
          : "";
      $("content").innerHTML = `<div class="panel">${empty(title, desc, action)}</div>`;
      return;
    }
    let previous = "",
      rows = "";
    for (const c of list) {
      if (view === "inbox" && previous !== c.priority) {
        rows += `<div class="grouphead"><span class="pip ${esc(c.priority)}"></span>${esc(names[c.priority])}</div>`;
        previous = c.priority;
      }
      rows += `<button class="queue-item ${selection === c.id ? "selected" : ""}" data-id="${esc(c.id)}" aria-pressed="${selection === c.id}">
        <span class="row-meta">${mark(c.source)}${esc(c.source)} <span aria-hidden="true">·</span> ${esc(c.project)}</span>
        <strong>${esc(c.question)}</strong><span class="queue-note">${esc(view === "history" ? status(c) : c.sender || c.title)}</span></button>`;
    }
    $("content").innerHTML =
      `<div class="board ${mobileDetail ? "open" : ""}"><section class="queue" aria-label="Decision list"><div class="queue-head"><b>${view === "inbox" ? "Review queue" : titles[view]}</b><span>${list.length} ${list.length === 1 ? "item" : "items"}</span></div>${rows}</section><article class="detail" aria-label="Selected decision">${detail(current())}</article></div>`;
  }
  function status(c) {
    if (c.decision === "dismiss") return "Dismissed";
    if (c.resolution === "unsent") return "Returned for review";
    if (c.pickedUp) return "Completed";
    if (c.canReconcile) return "Delivery unknown";
    if (c.deliveryError) return "Check delivery";
    if (c.claimedBy) return "Claimed by " + c.claimedBy;
    if (c.decision === "send") return "Queued for delivery";
    if (Date.now() < Date.parse(c.undoUntil)) return "Approved · undo available";
    return "Waiting for " + c.sessionId;
  }
  function detail(c) {
    const open = c.status === "open",
      reviewable = open && view === "inbox",
      working = activeDrafts.get(c.id);
    const draft = working?.draft ?? c.draft ?? "",
      note = working?.note ?? "";
    const stale = working && working.version !== c.version;
    const sendable =
      reviewable && data.sources.replies && c.replyProvider && c.sessionId === data.sources.owner;
    const sendAction = sendable
      ? button("send", "Send reply", "primary", !draft.trim() || note.trim() || stale ? "disabled" : "")
      : "";
    const options = reviewable
      ? c.options
          .map((o, i) =>
            button(
              "approve",
              esc(typeof o === "string" ? o : o.label),
              i === 0 && !sendable ? "primary" : "",
              `data-index="${i}" ${stale ? "disabled" : ""}`,
            ),
          )
          .join(" ")
      : "";
    const decision =
      view === "history"
        ? `<div class="draft-box"><div class="eyebrow">${esc(status(c))}</div><p class="text-block">${esc(c.answer)}</p>${c.deliveryError && !c.pickedUp ? `<p>Check the provider before retrying. ${esc(c.deliveryError)}</p>` : ""}${c.handoff?.draft ? `<p class="text-block">${esc(c.handoff.draft)}</p>` : ""}${c.note ? `<p class="text-block">${esc(c.note)}</p>` : ""}${c.outcome && c.outcome !== c.answer ? `<p>${esc(c.outcome)}</p>` : ""}</div>`
        : "";
    return `<div class="detail-top">${button("back", "← List", "back")}<span class="badge ${esc(c.priority)}"><span class="pip ${esc(c.priority)}"></span>${esc(names[c.priority])} priority</span><span class="muted">${esc(c.project)}</span></div>
      <h2>${esc(c.question)}</h2><p class="reason">${esc(c.reason)}</p>
      <div class="source-box"><div class="source-head">${mark(c.source)}${esc(c.sender || c.source)}${link(c.link, "Open source")}</div><p class="source-body">${esc(c.body || c.title)}</p></div>
      ${reviewable && (c.draft || working?.draft !== undefined) ? `<div class="draft-box"><label class="draft-title" for="draft">Draft reply</label>${c.destination ? `<div class="muted">To ${esc(c.destination)}</div>` : ""}<textarea id="draft" maxlength="24000" aria-label="Draft reply">${esc(draft)}</textarea><label class="details"><input type="checkbox" id="remember" ${working?.remember ? "checked" : ""}> Use this draft as a writing example for ${esc(c.project)} · ${esc(c.source)}</label></div>` : ""}
      ${reviewable && (working?.note !== undefined || (!c.draft && !c.options.length)) ? `<label class="draft-box">Note or other answer<textarea id="note" maxlength="24000">${esc(note)}</textarea></label>` : ""}
      ${stale ? `<div class="panel"><p>This item changed while you edited it. Check the current source before using your edits.</p>${button("rebase", "Use my edits")} ${button("discard", "Discard edits")}</div>` : ""}
      ${c.thread || c.destination ? '<details class="details"><summary>Handoff details</summary><p>Owner · ' + esc(c.sessionId) + "</p><p>Destination · " + esc(c.destination || c.source) + "</p><p>Thread · " + esc(c.thread || c.eventId) + "</p></details>" : ""}
      ${decision}
      ${c.canReconcile ? button("reconcile", "Resolve delivery", "primary") : ""}
      ${c.newReview ? `<p><a href="#${esc(data.cards.find((x) => x.id === c.newReview)?.view || "inbox")}/${esc(c.newReview)}">Open fresh review</a></p>` : ""}
      ${
        reviewable
          ? `<div class="card-actions">${sendAction}${options}${button("other", "Use my answer", "", (stale ? "disabled " : "") + (note.trim() ? "" : "hidden"))}${button("dismiss", "Dismiss", "quiet")}</div>
        ${
          c.options.some((o) => o.detail)
            ? `<div class="details">${c.options
                .filter((o) => o.detail)
                .map((o) => `<p><b>${esc(o.label)}</b> · ${esc(o.detail)}</p>`)
                .join("")}</div>`
            : ""
        }
        <div class="card-foot"><span>${button("snooze", "◷ Snooze 1h", "quiet")} ${button("note", "Add note", "quiet")} ${data.sources.engine !== "rules" ? button("suggest", "Draft with " + (data.sources.engine === "claude" ? "Claude" : "Codex"), "quiet", stale ? "disabled" : "") : ""} ${!c.draft && working?.draft === undefined ? button("edit", "Add draft", "quiet") : ""}${button("save", "Save draft", "quiet", (stale ? "disabled " : "") + (draft.trim() && draft !== c.draft ? "" : "hidden"))}</span><span id="edit-state">${activeDrafts.has(c.id) ? "Editing" : "Owner · " + esc(c.session)}</span></div>`
          : ""
      }
      ${view === "reference" || view === "snoozed" ? `<div class="card-actions">${button("review", view === "snoozed" ? "Return to inbox" : "Move to inbox", "primary")}</div>` : ""}
      ${view === "snoozed" ? `<p class="hint">Returns ${esc(new Date(c.snoozedUntil).toLocaleString())}</p>` : ""}
      ${view === "history" && Date.parse(c.undoUntil) > Date.now() ? `<div class="card-actions">${button("undo", "Undo decision")}</div>` : ""}
      ${c.weight && open ? `<p class="details">Your ${esc(c.source)} decisions in ${esc(c.project)} move this item ${c.weight > 0 ? "up" : "down"} within ${esc(names[c.priority])}.</p>` : ""}`;
  }
  function jobsPanel() {
    const groups = {
      blocked: "Blocked",
      failed: "Blocked",
      "needs-answer": "Needs a decision",
      "needs-review": "Needs a decision",
      "needs-merge": "Needs a decision",
      working: "Working",
      ci: "Working",
      backlog: "Backlog",
      done: "Done",
    };
    const bins = new Map();
    for (const j of data.jobs) {
      const stale =
        Date.now() - Date.parse(j.updatedAt) > 7 * 86400000 && !["done", "backlog"].includes(j.stage);
      const group = stale ? "Stale" : groups[j.stage] || "Waiting for others";
      if (!bins.has(group)) bins.set(group, []);
      bins.get(group).push(j);
    }
    const heart = data.settings.heartbeat ? JSON.parse(data.settings.heartbeat) : null;
    let html = heart
      ? `<div class="panel"><p>Last pickup · ${esc(heart.owner)} · ${esc(new Date(heart.checkedAt).toLocaleString())}</p><p class="muted">${esc(heart.note)}</p></div>`
      : "";
    if (!data.jobs.length)
      return (
        html +
        `<div class="panel">${empty("No jobs yet", "Agents can post job updates with the workboard job command.", button("sources", "View setup"))}</div>`
      );
    for (const group of [
      "Blocked",
      "Needs a decision",
      "Working",
      "Waiting for others",
      "Stale",
      "Backlog",
      "Done",
    ]) {
      if (!bins.has(group)) continue;
      html += `<section class="panel"><h2>${group}</h2>${bins
        .get(group)
        .map(
          (j) =>
            `<div class="list-row"><div><div class="eyebrow">${esc(j.project || "Personal")} · ${esc(j.stage)}</div><h3>${esc(j.title)}</h3><p>${esc(j.lastChange)}</p><p class="muted">Next · ${esc(j.nextAction || "Unspecified")}</p>${j.waitingOn ? `<p class="muted">Waiting on ${esc(j.waitingOn)}</p>` : ""}${link(j.link, "Open source")}</div></div>`,
        )
        .join("")}</section>`;
    }
    return html;
  }
  function prefPanel() {
    if (!data.rules.length)
      return `<div class="panel">${empty("No preferences yet", "Approve or dismiss an item to start a preference for that source and project.")}</div>`;
    return `<section class="panel"><h2>Learned order</h2><p class="muted">Each approval adds one point. Each dismissal removes one. The limit is three points in either direction.</p>${data.rules.map((r, i) => `<div class="list-row"><div><h3>${esc(r.scope.join(" · "))}</h3><p class="muted">${r.approvals} approved · ${r.dismissals} dismissed · ${r.weight > 0 ? "+" : ""}${r.weight} points</p>${r.examples?.length ? `<details class="details"><summary>Writing examples (${r.examples.length})</summary>${r.examples.map((x) => `<p class="text-block">${esc(x)}</p>`).join("")}</details>` : ""}</div>${button("forget", "Forget", "", `data-index="${i}"`)}</div>`).join("")}</section>`;
  }
  function sourcePanel() {
    const sources = data.sources,
      info = data.settings.intake && JSON.parse(data.settings.intake);
    const remote = Object.entries(sources.remote || {});
    const issues = [
      ...remote.map(([name]) => data.settings[name + "Error"]).filter(Boolean),
      ...(sources.folder && info ? info.errors : []),
      ...(sources.github && data.settings.githubError ? [data.settings.githubError] : []),
    ];
    return `<section class="panel"><p class="eyebrow">Current workspace</p><h2>${data.mode === "demo" ? "Temporary demo" : "Local board"}</h2>
      <p>Intake uses ${esc(sources.engine)}. New decisions go to ${esc(sources.owner)}.</p>${sources.folder ? `<p>Watching ${esc(sources.folder)}</p>` : ""}${sources.github ? `<p>Reading GitHub notifications from ${esc(sources.github)}</p>` : ""}${remote.map(([name, target]) => "<p>" + esc(name) + " · " + esc(target) + "</p>").join("")}${info && (sources.folder || sources.github || remote.length) ? `<p class="muted">Last checked ${esc(new Date(info.checkedAt).toLocaleString())}</p>` : ""}${issues.map((e) => `<p>${esc(e)}</p>`).join("")}</section>
      <section class="panel"><h2>Connect sources</h2><p class="muted">Run these commands from the repository folder.</p>
      <div class="list-row"><div><h3>Gmail, Slack, and Google Calendar</h3><p>With a provider read token, follow a Gmail search, a Slack channel, or calendar invitations. See the connection guide in the repository.</p><code>python3 -m workboard serve --gmail "in:inbox" --slack CHANNEL_ID --calendar primary</code></div></div>
      <div class="list-row"><div><h3>Local files</h3><p>Point the board at a folder that receives email files, Slack event JSON, or calendar invites.</p><code>python3 -m workboard serve --watch /path/to/incoming</code></div></div>
      <div class="list-row"><div><h3>GitHub</h3><p>Read notifications for one repository through your signed-in GitHub CLI.</p><code>python3 -m workboard serve --github OWNER/REPO</code></div></div>
      <div class="list-row"><div><h3>Claude Code and Codex</h3><p>Add <b>--engine claude</b> or <b>--engine codex</b> to triage new events and prepare drafts through that CLI. Rules run locally by default.</p></div></div></section>`;
  }
  function choose(id, open = true) {
    selection = id;
    mobileDetail = open;
    history.replaceState(null, "", "#" + view + "/" + encodeURIComponent(id));
    render();
  }
  function move(step) {
    const index = list.findIndex((c) => c.id === selection),
      next = list[Math.min(list.length - 1, Math.max(0, index + step))];
    if (next) choose(next.id);
  }
  function editor(field) {
    const c = current();
    if (!c || view !== "inbox") return;
    const edit = activeDrafts.get(c.id) || { version: c.version };
    edit[field] ??= field === "draft" ? c.draft || "" : "";
    activeDrafts.set(c.id, edit);
    render();
    $(field)?.focus();
  }
  async function review(action, index = 0, explicit = null) {
    const c = explicit || current();
    if (!c || busy) return;
    const edit = activeDrafts.get(c.id);
    if (edit && edit.version !== c.version && ["approve", "draft", "send"].includes(action)) {
      toast("Review the changed item first.");
      return;
    }
    const payload = { id: c.id, version: c.version, action };
    if (action === "approve" || action === "send") {
      const option = c.options[index];
      payload.answer =
        action === "send"
          ? "Send reply"
          : index === -1
            ? edit?.note
            : typeof option === "string"
              ? option
              : option?.label;
      payload.note = index === -1 ? "" : edit?.note || "";
      payload.draft = edit?.draft ?? c.draft ?? "";
      payload.remember = !!edit?.remember;
      if (!payload.answer || (c.draft && !payload.draft.trim())) {
        toast("Enter the answer or draft first.");
        return;
      }
    }
    if (action === "snooze" && edit?.draft !== undefined) payload.draft = edit.draft;
    if (action === "draft") payload.draft = edit?.draft ?? c.draft;
    busy = true;
    try {
      const r = await api("/api/review", payload);
      if (["approve", "dismiss", "send"].includes(action)) {
        undo = { id: r.id, version: r.version, until: r.undoUntil };
        toast(
          action === "send"
            ? "Reply queued. Delivery starts in 30 seconds."
            : action === "approve"
              ? "Approved for pickup in 30 seconds."
              : "Decision dismissed.",
          true,
        );
      } else {
        if (action === "undo") {
          undo = null;
        }
        toast(
          {
            undo: "Decision restored.",
            snooze: "Snoozed for one hour.",
            draft: "Draft saved.",
            review: "Moved to inbox.",
          }[action],
        );
      }
      activeDrafts.delete(c.id);
      await refresh(true);
      if (action === "undo") setView("inbox", c.id);
    } catch (e) {
      toast(e.message);
      await refresh(true);
    } finally {
      busy = false;
    }
  }
  function dialog(title, body) {
    $("dialog-content").innerHTML =
      `<div class="sheet-head"><h2 id="dialog-title">${esc(title)}</h2>${button("close", "×", "quiet", 'aria-label="Close dialog"')}</div>${body}`;
    $("dialog").setAttribute("aria-labelledby", "dialog-title");
    $("dialog").showModal();
  }
  function help() {
    dialog(
      "Keyboard shortcuts",
      shortcuts.map(([k, v]) => `<div class="list-row"><span>${v}</span><kbd>${k}</kbd></div>`).join(""),
    );
  }
  function suggestDialog(c) {
    dialog(
      "Prepare a draft",
      `<form id="suggest-form"><label>What should the draft say?<textarea name="direction" maxlength="1000" autofocus></textarea></label><button type="submit" class="primary">Generate draft</button><p class="hint" role="status"></p></form>`,
    );
    const form = $("suggest-form");
    form.onsubmit = async (e) => {
      e.preventDefault();
      const submit = e.submitter;
      submit.disabled = true;
      const hint = form.querySelector('[role="status"]');
      hint.textContent = "Drafting…";
      const edit = activeDrafts.get(c.id) || { version: c.version };
      try {
        const r = await api("/api/suggest", {
          id: c.id,
          version: edit.version,
          draft: edit.draft ?? c.draft ?? "",
          direction: new FormData(form).get("direction"),
        });
        if (!form.isConnected || !$("dialog").open) return;
        activeDrafts.set(c.id, { ...edit, draft: r.draft });
        $("dialog").close();
        await refresh(true);
        $("draft")?.focus();
        toast("Draft ready to review.");
      } catch (err) {
        hint.textContent = err.message;
      } finally {
        submit.disabled = false;
      }
    };
  }
  function reconcileDialog(c) {
    dialog(
      "Resolve delivery",
      `<p>Check the original thread and confirm that the worker has stopped. ${link(c.link, "Open source")}</p>
      <p class="details">Approval key <code>${esc(c.handoff.key)}</code><br>Approval ID <code>${esc(c.handoff.approvalId)}</code></p>
      <form id="resolve"><label>What did you verify?<input class="field" name="evidence" required maxlength="1000" autofocus></label>
      <button class="primary" value="confirmed">Confirm delivery</button>
      <button value="unsent">Confirmed unsent · review again</button><p id="resolve-error" role="alert"></p></form>`,
    );
    $("resolve").onsubmit = async (e) => {
      e.preventDefault();
      const submit = e.submitter;
      submit.disabled = true;
      try {
        const r = await api("/api/reconcile", {
          id: c.id,
          version: c.version,
          resolution: submit.value,
          evidence: new FormData(e.target).get("evidence"),
        });
        $("dialog").close();
        await refresh(true);
        if (r.newReview) setView("inbox", r.newReview);
        toast(r.newReview ? "Returned for fresh approval." : "Delivery confirmed.");
      } catch (err) {
        $("resolve-error").textContent = err.message;
      } finally {
        submit.disabled = false;
      }
    };
  }
  function newCard() {
    dialog(
      "New decision",
      `<form id="create"><label>Decision question<input class="field" name="title" required maxlength="500" autofocus></label><label>Context<textarea name="body" maxlength="24000"></textarea></label><label>Project<input class="field" name="project" maxlength="160" value="${esc(project || "Personal")}"></label><label>Priority<select name="priority"><option value="today">Today</option><option value="now">Now</option><option value="later">Later</option></select></label><button class="primary" type="submit">Add to inbox</button><p id="form-error" role="alert"></p></form>`,
    );
    $("create").onsubmit = async (e) => {
      e.preventDefault();
      const submit = e.submitter;
      submit.disabled = true;
      try {
        const r = await api("/api/new", Object.fromEntries(new FormData(e.target)));
        $("dialog").close();
        await refresh(true);
        setView("inbox", r.id);
        toast("Decision added.");
      } catch (err) {
        $("form-error").textContent = err.message;
      } finally {
        submit.disabled = false;
      }
    };
  }
  $("new").onclick = newCard;
  $("help").onclick = help;
  $("search").oninput = (e) => {
    query = e.target.value;
    mobileDetail = false;
    render();
  };
  $("project").onchange = (e) => {
    project = e.target.value;
    mobileDetail = false;
    render();
  };
  document.addEventListener("input", (e) => {
    if (e.target.id === "remember") {
      const c = current(),
        edit = activeDrafts.get(c.id) || { version: c.version };
      edit.remember = e.target.checked;
      activeDrafts.set(c.id, edit);
      return;
    }
    if (!["draft", "note"].includes(e.target.id)) return;
    const c = current(),
      edit = activeDrafts.get(c.id) || { version: c.version };
    edit[e.target.id] = e.target.value;
    activeDrafts.set(c.id, edit);
    // Keep the cursor in place as contextual actions become available.
    const save = document.querySelector('[data-action="save"]'),
      other = document.querySelector('[data-action="other"]');
    save.hidden = !edit.draft?.trim() || edit.draft === c.draft;
    other.hidden = !edit.note?.trim();
    const send = document.querySelector('[data-action="send"]');
    if (send)
      send.disabled = !(edit.draft ?? c.draft)?.trim() || !!edit.note?.trim() || edit.version !== c.version;
    $("edit-state").textContent = "Editing";
  });
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.view) {
      setView(b.dataset.view);
      return;
    }
    if (b.dataset.id) {
      choose(b.dataset.id);
      return;
    }
    const act = b.dataset.action,
      idx = Number(b.dataset.index || 0);
    if (act === "close") $("dialog").close();
    if (act === "suggest") suggestDialog(current());
    if (act === "reconcile") reconcileDialog(current());
    if (act === "retry") await refresh(true);
    if (act === "sources") setView("sources");
    if (act === "clear") {
      query = "";
      project = "";
      $("search").value = "";
      render();
    }
    if (act === "back") {
      mobileDetail = false;
      history.replaceState(null, "", "#" + view);
      render();
    }
    if (act === "note" || act === "edit") editor(act === "edit" ? "draft" : "note");
    if (act === "approve" || act === "other") await review("approve", act === "other" ? -1 : idx);
    if (["dismiss", "snooze", "undo", "review"].includes(act)) await review(act);
    if (act === "send") await review("send");
    if (act === "save") await review("draft");
    if (act === "undo-last" && undo) await review("undo", 0, undo);
    if (act === "discard") {
      activeDrafts.delete(selection);
      render();
    }
    if (act === "rebase") {
      activeDrafts.get(selection).version = current().version;
      render();
    }
    if (act === "forget") {
      try {
        await api("/api/forget", { scope: data.rules[idx].scope });
        await refresh(true);
        toast("Preference removed.");
      } catch (err) {
        toast(err.message);
      }
    }
  });
  document.addEventListener("keydown", (e) => {
    if (
      e.defaultPrevented ||
      e.isComposing ||
      e.repeat ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey ||
      $("dialog").open ||
      e.target.closest("input,textarea,select,[contenteditable]")
    )
      return;
    if (e.key === "/") {
      if (views.has(view)) {
        e.preventDefault();
        $("search").focus();
      }
      return;
    }
    if (e.key === "?") {
      help();
      return;
    }
    if (e.key.toLowerCase() === "z" && undo && Date.now() < Date.parse(undo.until)) {
      review("undo", 0, undo);
      return;
    }
    if (!views.has(view) || !list.length) return;
    const key = e.key.toLowerCase();
    if (key === "j" || key === "k") {
      e.preventDefault();
      move(key === "j" ? 1 : -1);
      return;
    }
    if (view !== "inbox") return;
    if (key === "e") editor("draft");
    if (key === "s") review("snooze");
    if (key === "x") review("dismiss");
    if (key === "a" && current().options.length === 1) review("approve");
    if (/^[1-6]$/.test(key) && Number(key) <= current().options.length) review("approve", Number(key) - 1);
  });
  window.addEventListener("hashchange", fromHash);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh(true);
  });
  fromHash();
  refresh(true);
  setInterval(() => {
    if (!document.hidden && !busy && !$("dialog").open) refresh();
  }, 3000);
})();
