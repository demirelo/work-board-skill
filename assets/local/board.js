"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const params = new URL(location.href).searchParams;
  const spaceHeaders = { "X-Workboard-Workspace": params.get("space") || "home" };
  const embedded = window.parent !== window && params.get("embed");
  const embeddedCard = embedded === "card" ? decodeURIComponent(location.hash.split("/")[1] || "") : "";
  if (embedded) {
    document.body.dataset.embed = embedded;
    const measured = embeddedCard ? $("main") : $("content");
    const reportSize = () =>
      parent.postMessage({ workboard: "height", height: measured.offsetHeight + 12 }, location.origin);
    new ResizeObserver(reportSize).observe(measured);
  }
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
    ["1–6", "Select an option"],
    ["Enter", "Confirm the selected option when Confirm choice has focus"],
    ["A", "Select the only option"],
    ["O", "Write your own answer"],
    ["E", "Edit the draft"],
    ["S", "Snooze for one hour"],
    ["X", "Dismiss"],
    ["Z", "Undo last decision"],
    ["/", "Search"],
    ["?", "Show shortcuts"],
  ];
  const views = new Set(["inbox", "snoozed", "reference", "history"]);
  const sourceMarks = { Slack: "#", GitHub: "GH", Calendar: "▦", Email: "@", Manual: "✎" };
  const names = { now: "Now", today: "Today", later: "Later" };
  const activeDrafts = new ReviewDrafts();
  const seenThreads = new Map();
  const openChats = new Map(),
    composers = new Map();
  const compact = matchMedia("(max-width: 680px)");
  let threads = new Map(),
    projects = [],
    projectCounts = new Map(),
    workspaceId = "",
    projectMarkup = "";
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
  const projectOf = (item) => item.project || "Personal";
  const inProject = (item) => !project || projectOf(item) === project;
  const threadOf = (card) => threads.get(card.threadKey || card.id);
  const latest = (card) => threadOf(card).at(-1);

  function indexWorkspace() {
    if (workspaceId !== data.settings.boardId) {
      workspaceId = data.settings.boardId;
      activeDrafts.open(workspaceId);
      seenThreads.clear();
      openChats.clear();
      composers.clear();
      const explicit = new URL(location.href).searchParams.get("project");
      project = explicit || "";
      if (explicit === null) {
        try {
          project = localStorage.getItem("workboard:project:" + workspaceId) || "";
        } catch {}
      }
      const target = current();
      if (target) followCard(target);
    }
    threads = new Map();
    projectCounts = new Map();
    for (const card of data.cards) {
      const key = card.threadKey || card.id;
      if (!threads.has(key)) threads.set(key, []);
      threads.get(key).push(card);
      if (card.view === "inbox")
        projectCounts.set(projectOf(card), (projectCounts.get(projectOf(card)) || 0) + 1);
    }
    for (const group of threads.values()) group.sort((a, b) => a.sequence - b.sequence);
    projects = [...new Set([...data.cards, ...data.jobs].map(projectOf))].sort((a, b) => a.localeCompare(b));
  }

  function rememberProject(value) {
    project = value;
    try {
      localStorage.setItem("workboard:project:" + workspaceId, value);
    } catch {}
    const url = new URL(location.href);
    url.searchParams.set("project", value);
    history.replaceState(null, "", url);
  }

  function followCard(target) {
    if (project && !inProject(target)) rememberProject(projectOf(target));
    if (view !== target.view) {
      view = target.view;
      history.replaceState(null, "", "#" + view + "/" + encodeURIComponent(target.id));
    }
  }

  function selectProject(value) {
    rememberProject(value);
    selection = "";
    query = $("search").value = "";
    mobileDetail = false;
    history.replaceState(null, "", "#" + view);
    render();
    $("projects").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
  }

  function projectBar() {
    const overflow = projects.length > (compact.matches ? 2 : 4);
    const visible = overflow
      ? project
        ? [project]
        : []
      : [...new Set([...projects, ...(project ? [project] : [])])];
    const chip = (p) =>
      button(
        "project",
        esc(p || "All projects"),
        "project-chip",
        `data-project="${esc(p)}" aria-pressed="${project === p}"`,
      );
    const html =
      '<span class="scope-label">Project</span>' +
      ["", ...visible].map(chip).join("") +
      (overflow
        ? button("pick-project", 'Find project <span aria-hidden="true">⌄</span>', "project-picker")
        : "");
    if (projectMarkup !== html) {
      $("projects").innerHTML = html;
      projectMarkup = html;
    }
  }

  function projectPicker() {
    dialog(
      "Find a project",
      '<label class="sr" for="project-search">Search projects</label><input type="search" class="field" id="project-search" placeholder="Search projects" autofocus><div id="project-results"></div>',
    );
    const input = $("project-search");
    const filter = () => {
      const matches = projects.filter((p) => p.toLowerCase().includes(input.value.toLowerCase()));
      $("project-results").innerHTML =
        matches
          .map((p) =>
            button(
              "project",
              `<span>${esc(p)}</span><small>${projectCounts.get(p) || 0} open</small>`,
              "picker-option",
              `data-project="${esc(p)}" aria-pressed="${p === project}"`,
            ),
          )
          .join("") || '<p class="muted">No matching projects.</p>';
    };
    filter();
    input.oninput = filter;
    input.onkeydown = (e) => {
      if (e.isComposing) return;
      const first = $("project-results").querySelector("button");
      if (e.key === "Enter" && first) {
        e.preventDefault();
        first.click();
      }
      if (e.key === "ArrowDown" && first) {
        e.preventDefault();
        first.focus();
      }
    };
  }
  function empty(title, detail = "", actions = "") {
    return `<div class="empty"><h2>${esc(title)}</h2><p>${esc(detail)}</p>${actions}</div>`;
  }
  function toast(message, canUndo = false) {
    clearTimeout(toastTimeout);
    if (embeddedCard && canUndo) {
      $("feedback").replaceChildren();
      return; // The decision receipt already has the status and its Undo button.
    }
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
        ? {
            method: "POST",
            headers: { ...spaceHeaders, "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          }
        : { headers: spaceHeaders },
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
        headers: {
          ...spaceHeaders,
          ...(!force && !offline && snapshotTag ? { "If-None-Match": snapshotTag } : {}),
        },
      });
      if (response.status === 304) return;
      if (!response.ok) throw new Error("Cannot read the board.");
      const next = await response.json();
      snapshotTag = response.headers.get("ETag") || "";
      const stamp = JSON.stringify([
        next.settings.boardId,
        next.cards,
        next.jobs,
        next.rules,
        next.sessions,
        view === "sources" ? next.settings : next.settings.heartbeat,
        next.sources,
        next.mode,
        next.cards.filter((c) => Date.parse(c.undoUntil) > Date.now()).map((c) => c.id),
      ]);
      data = next;
      if (force || signature !== stamp || offline) {
        signature = stamp;
        indexWorkspace();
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
    if (embeddedCard && id && id !== embeddedCard) {
      parent.postMessage({ workboard: "open", id }, location.origin);
      return;
    }
    view = next;
    selection = id;
    query = "";
    const target = id && data?.cards.find((c) => c.id === id);
    if (target && project && !inProject(target)) rememberProject(projectOf(target));
    $("search").value = "";
    mobileDetail = !!id;
    location.hash = next + (id ? "/" + encodeURIComponent(id) : "");
    render();
  }
  function fromHash() {
    const [name, raw] = location.hash.slice(1).split("/");
    let id = "";
    try {
      id = decodeURIComponent(raw || "");
    } catch {}
    if (Object.hasOwn(titles, name) && (view !== name || (id ? selection !== id : mobileDetail))) {
      view = name;
      selection = id || "";
      mobileDetail = !!id;
      query = "";
      $("search").value = "";
    }
    if (data) {
      const linkedProject = new URL(location.href).searchParams.get("project");
      if (linkedProject !== null && linkedProject !== project) rememberProject(linkedProject);
      const target = id && data.cards.find((c) => c.id === id);
      if (target) followCard(target);
      render();
    }
  }
  function navItem(name, label, count) {
    return `<button class="nav-item ${view === name ? "active" : ""}" data-view="${name}" ${view === name ? 'aria-current="page"' : ""}><span class="glyph icon-${name}" aria-hidden="true"></span>${label}${count ? `<span class="count">${count}</span>` : ""}</button>`;
  }
  function render() {
    if (!data) return;
    if (embeddedCard) {
      const card = data.cards.find((entry) => entry.id === embeddedCard);
      selection = embeddedCard;
      if (card) view = card.view;
      list = card ? [card] : [];
      $("content").setAttribute("aria-busy", "false");
      $("content").innerHTML = card
        ? `<article class="detail">${detail(card)}</article>`
        : empty("Decision unavailable");
      return;
    }
    const count = (name) => data.cards.filter((c) => c.view === name && inProject(c)).length;
    projectBar();
    $("nav").innerHTML =
      '<p class="nav-label">Workspace</p>' +
      navItem("inbox", "Decision inbox", count("inbox")) +
      navItem("snoozed", "Snoozed") +
      navItem("reference", "Reference") +
      navItem("jobs", "Jobs") +
      navItem("history", "History") +
      '<p class="nav-label">Manage</p>' +
      navItem("sources", "Sources") +
      navItem("preferences", "Preferences");
    $("workspace").textContent = data.mode === "demo" ? "Demo workspace" : "Local workspace";
    $("heading").textContent = titles[view];
    document.title = titles[view] + " · Work Board";
    $("summary").textContent = {
      inbox: `${count("inbox")} open ${count("inbox") === 1 ? "decision" : "decisions"} · ${data.cards.filter((c) => c.view === "inbox" && inProject(c) && (c.draft || activeDrafts.get(c.id)?.draft)).length} with drafts`,
      snoozed: "Decisions return to the inbox when their timer ends.",
      reference: "Updates sorted as information or noise. Move any item into the inbox.",
      history: "Recorded decisions, agent pickups, and outcomes.",
      preferences: "Your approvals and dismissals adjust the order within each priority.",
      sources: "Bring messages, invitations, and agent requests into this workspace.",
      jobs: "Track work in progress and see what each job needs.",
    }[view];
    $("controls").hidden = !views.has(view);
    $("content").setAttribute("aria-busy", "false");
    if (!views.has(view)) {
      $("main").classList.remove("reading");
      $("content").innerHTML = { jobs: jobsPanel, preferences: prefPanel, sources: sourcePanel }[view]();
      return;
    }
    list = data.cards.filter(
      (c) =>
        c.view === view &&
        inProject(c) &&
        [c.question, c.title, c.body, c.source, c.project, c.sender, c.draft, c.answer, c.outcome]
          .join(" ")
          .toLowerCase()
          .includes(query.toLowerCase()),
    );
    if (view === "history") list.sort((a, b) => b.answeredAt.localeCompare(a.answeredAt));
    if (view === "snoozed") list.sort((a, b) => a.snoozedUntil.localeCompare(b.snoozedUntil));
    $("main").classList.toggle("reading", Boolean(mobileDetail && list.length));
    if (!list.some((c) => c.id === selection)) {
      selection = list[0]?.id || "";
      if (location.hash.includes("/"))
        history.replaceState(null, "", "#" + view + (selection ? "/" + encodeURIComponent(selection) : ""));
    }
    if (!list.length) {
      const others = project ? data.cards.filter((c) => c.view === view && !inProject(c)).length : 0;
      const messages = {
        inbox: ["Your inbox is clear", "New decisions from your sources will appear here."],
        snoozed: ["Nothing snoozed", "Snooze an inbox decision to bring it back later."],
        reference: ["No reference items", "Informational updates appear here after intake."],
        history: ["No decisions yet", "Review an inbox item to see its outcome here."],
      };
      const [title, desc] = query
        ? ["No matches", "Try a different search."]
        : project
          ? [
              view === "inbox"
                ? `Inbox clear for ${project}`
                : `No ${titles[view].toLowerCase()} items for ${project}`,
              others ? `${others} ${others === 1 ? "item" : "items"} in other projects.` : messages[view][1],
            ]
          : messages[view];
      const action = query
        ? button("clear", "Clear filters")
        : project
          ? button("project", "Show all projects", "", 'data-project=""')
          : view === "inbox"
            ? button("sources", "Set up sources")
            : "";
      $("content").innerHTML = `<div class="panel">${empty(title, desc, action)}</div>`;
      return;
    }
    let previous = "",
      rows = "";
    const groups = new Map();
    for (const card of list) {
      const key = view === "inbox" ? card.threadKey || card.id : card.id;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(card);
    }
    for (const group of groups.values()) {
      const c = group[0];
      const selected = group.some((item) => item.id === selection);
      const n = group.length;
      if (view === "inbox" && previous !== c.priority) {
        rows += `<div class="grouphead"><span class="pip ${esc(c.priority)}"></span>${esc(names[c.priority])}</div>`;
        previous = c.priority;
      }
      rows += `<button class="queue-item ${selected ? "selected" : ""}" data-id="${esc(selected ? selection : c.id)}" aria-pressed="${selected}">
        <span class="row-meta">${mark(c.source)}${esc(c.source)} <span aria-hidden="true">·</span> ${esc(c.project)}</span>
        <strong>${esc(c.question)}</strong><span class="queue-note">${esc(view === "history" ? status(c) : c.sender || c.title)}</span>${n > 1 ? `<span class="thread-count">${n} open requests</span>` : ""}${group.some((item) => activeDrafts.has(item.id)) ? '<span class="thread-count">Draft in progress</span>' : ""}</button>`;
    }
    $("content").innerHTML =
      `<div class="board ${mobileDetail ? "open" : ""}"><section class="queue" aria-label="Decision list"><div class="queue-head"><b>${view === "inbox" ? "Review queue" : titles[view]}</b><span>${groups.size} ${view === "inbox" ? (groups.size === 1 ? "thread" : "threads") : groups.size === 1 ? "item" : "items"}</span></div>${rows}</section><article class="detail" aria-label="Selected decision">${detail(current())}</article></div>`;
  }
  function status(c) {
    if (c.decision === "dismiss") return "Dismissed";
    if (c.resolution === "unsent") return "Returned for review";
    if (c.pickedUp) return "Completed";
    if (c.canReconcile) return "Delivery unknown";
    if (c.deliveryError) return "Check delivery";
    const owner = data.sessions?.find((s) => s.id === c.sessionId)?.label || c.session || c.sessionId;
    if (c.claimedBy) return "Picked up by " + owner;
    if (c.decision === "send") return "Queued for delivery";
    if (Date.now() < Date.parse(c.undoUntil)) return "Answer saved · undo available";
    return "Answer saved · awaiting confirmation from " + owner;
  }

  function contextSeen(c) {
    const group = c.threadKey || c.id;
    if (!seenThreads.has(group)) seenThreads.set(group, latest(c).sequence);
    return activeDrafts.get(c.id)?.seen ?? seenThreads.get(group);
  }

  function newEdit(c) {
    return { version: c.version, seen: contextSeen(c), baseDraft: c.draft || "" };
  }

  function threadPanel(c, seen, openReview) {
    const events = threadOf(c);
    if (events.length < 2) return { menu: "", notice: "", activity: "" };
    const asks = events.filter((x) => x.view === "inbox");
    const unseen = openReview ? events.filter((x) => x.sequence > seen) : [];
    const menu =
      openReview && asks.length > 1
        ? `<label class="request-picker"><span aria-hidden="true">Request ${asks.findIndex((x) => x.id === c.id) + 1} of ${asks.length} ⌄</span><select id="request" aria-label="Open request">${asks.map((x, i) => `<option value="${esc(x.id)}" ${x.id === c.id ? "selected" : ""}>${i + 1} of ${asks.length} · ${esc(x.question)}</option>`).join("")}</select></label>`
        : "";
    const notice = unseen.length
      ? `<section class="context-change" aria-label="New thread messages"><strong>${unseen.length} new ${unseen.length === 1 ? "message" : "messages"} since you started</strong>${unseen.map((x) => `<p><b>${esc(x.sender || x.source)}</b> · ${esc(x.body || x.title)}</p>`).join("")}${button("read-thread", "Mark read and continue")}</section>`
      : "";
    const entries = [...events]
      .reverse()
      .map(
        (x) =>
          `<li><div><b>${esc(x.sender || x.source)}</b><small>${esc(new Date(x.askedAt).toLocaleString())}</small></div><p>${esc(x.body || x.title)}</p>${x.view === "history" ? `<small>${esc(status(x))} · ${esc(x.answer)}</small>` : ""}${x.id !== c.id && x.kind === "decision" ? button("open-card", x.view === "history" ? "View decision" : "View request", "quiet", `data-card="${esc(x.id)}"`) : ""}</li>`,
      )
      .join("");
    return {
      menu,
      notice,
      activity: `<details class="conversation"><summary>Thread activity <span>${events.length} items</span></summary><ol>${entries}</ol></details>`,
    };
  }

  function sourceEvidence(c) {
    const body = c.body || c.title;
    const quote = c.evidenceQuote && body.includes(c.evidenceQuote) ? c.evidenceQuote : body;
    const added = new Date(c.askedAt);
    const time = Number.isNaN(added.valueOf())
      ? ""
      : `<time datetime="${esc(c.askedAt)}">Added ${esc(added.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))}</time>`;
    return `<div class="evidence"><blockquote>${esc(quote)}</blockquote><div class="source-head">${mark(c.source)}${esc(c.sender || c.source)} ${time} ${link(c.link, "Open source")}</div>${body !== quote ? `<details class="details"><summary>Full message</summary><p class="source-body">${esc(body)}</p></details>` : ""}</div>`;
  }

  function choiceButtons(c, stale) {
    return c.options
      .map((choice, i) => {
        const label = typeof choice === "string" ? choice : choice.label;
        const detail = choice.detail || "";
        const recommended = c.recommendFirst && i === 0;
        const hint = [recommended ? "Recommended" : "", detail].filter(Boolean).join(". ");
        const body = `<kbd aria-hidden="true">${i + 1}</kbd><span class="choice-copy"><strong>${esc(label)}</strong>${detail ? `<small>${esc(detail)}</small>` : ""}</span>${recommended ? '<span class="recommended">Recommended</span>' : ""}`;
        return button(
          "select-choice",
          body,
          "choice" + (recommended ? " preferred" : ""),
          `data-index="${i}" aria-label="${esc(label)}" aria-description="${esc(hint)}" ${stale ? "disabled" : ""}`,
        );
      })
      .join("");
  }

  function selectedChoice(c, edit) {
    const option = c.options[edit?.choiceIndex];
    const label = typeof option === "string" ? option : option?.label;
    return label && label === edit?.choiceLabel ? { label, detail: option.detail || "" } : null;
  }
  function chooseAnswer(index) {
    const c = current();
    const option = c?.options[index];
    if (!option || view !== "inbox" || busy) return;
    const edit = activeDrafts.get(c.id) || newEdit(c);
    const label = typeof option === "string" ? option : option.label;
    activeDrafts.set(c.id, { ...edit, choiceIndex: index, choiceLabel: label });
    render();
    $("confirm-choice")?.focus();
  }
  function changeChoice() {
    const c = current(),
      edit = c && activeDrafts.get(c.id);
    if (!edit || edit.choiceIndex === undefined) return;
    const index = edit.choiceIndex;
    delete edit.choiceIndex;
    delete edit.choiceLabel;
    if (edit.answer || edit.note || edit.draft !== undefined || edit.remember) activeDrafts.set(c.id, edit);
    else activeDrafts.delete(c.id);
    render();
    document.querySelector('[data-action="select-choice"][data-index="' + index + '"]')?.focus();
  }
  function choiceConfirmation(choice, edit, stale) {
    return `<section class="choice-confirm" aria-labelledby="selected-answer"><span class="eyebrow">Selected answer</span><strong id="selected-answer">${esc(choice.label)}</strong>
      ${choice.detail ? `<p class="muted">${esc(choice.detail)}</p>` : ""}
      <label>Comment (optional)<textarea id="choice-comment" rows="2" maxlength="24000">${esc(edit.note || "")}</textarea></label>
      <div class="card-actions">${button("confirm-choice", "Confirm choice", "primary", `id="confirm-choice" data-index="${edit.choiceIndex}" ${stale ? "disabled" : ""}`)}
      ${button("change-choice", "Change choice", "quiet")}</div></section>`;
  }

  const responderName = (engine) => ({ claude: "Claude", codex: "Codex", owner: "card owner" })[engine];
  const questionKey = (c) => "workboard:question:" + workspaceId + ":" + c.id;
  function rememberQuestion(card, draft) {
    try {
      if (draft.text)
        sessionStorage.setItem(
          questionKey(card),
          JSON.stringify({ text: draft.text, engine: draft.engine, requestId: draft.requestId }),
        );
      else sessionStorage.removeItem(questionKey(card));
    } catch {}
  }
  function composer(c) {
    if (!composers.has(c.id)) {
      const draft = { text: "", engine: "owner", requestId: crypto.randomUUID(), sending: false };
      try {
        const previous = JSON.parse(sessionStorage.getItem(questionKey(c)));
        if (previous && typeof previous.text === "string") {
          draft.text = previous.text;
          if (previous.engine === "owner" || data.sources.chatEngines?.includes(previous.engine))
            draft.engine = previous.engine;
          if (typeof previous.requestId === "string") draft.requestId = previous.requestId;
        }
      } catch {}
      composers.set(c.id, draft);
    }
    return composers.get(c.id);
  }

  function conversation(c, reviewable, stale = false) {
    const messages = c.questions || [];
    const open = openChats.get(c.id) ?? (!reviewable && Boolean(messages.length));
    if (!open) return "";
    const draft = composer(c);
    const messagesHtml = messages
      .map((q) => {
        const author =
          q.engine === "owner"
            ? data.sessions?.find((s) => s.id === c.sessionId)?.label || c.session || c.sessionId
            : responderName(q.engine);
        const delayed = q.engine !== "owner" && Date.now() - Date.parse(q.askedAt) > 150000;
        let reply;
        if (q.answer) {
          reply = `<div class="chat-reply"><b>${esc(author)}</b><p>${esc(q.answer)}</p></div>`;
        } else {
          let status = "Asking " + author + "…";
          if (q.error) status = q.error;
          else if (c.status === "answered") status = "Decision closed.";
          else if (q.nativeDelivery === "unconfirmed")
            status = "T3 Code did not confirm delivery. Open the session to check.";
          else if (q.nativeDelivery === "sent") status = "Question sent to " + author + ".";
          else if (q.engine === "owner") status = "Question queued for " + author + "’s next check.";
          else if (delayed) status = "The reply did not finish. You can ask again.";
          reply = `<p class="muted">${esc(status)}</p>`;
        }
        return `<li><div class="chat-question"><b>You</b><p>${esc(q.question)}</p>${reviewable ? button("message-answer", "Send this as my answer", "quiet", `data-question="${esc(q.id)}" ${stale ? "disabled" : ""}`) : ""}
        </div>${reply}</li>`;
      })
      .join("");
    return `<section class="discussion" aria-label="Card conversation"><div class="choice-heading"><h3>Card conversation</h3>${button("close-chat", reviewable ? "Back to answer" : "Close", "quiet")}</div>
      ${messagesHtml ? `<ol>${messagesHtml}</ol>` : ""}${
        reviewable
          ? `<form id="ask-form"><label for="question">Your question</label>
        <textarea id="question" required maxlength="2000" placeholder="What do you need to know?">${esc(draft.text)}</textarea>
        <div class="chat-controls"><select id="responder" aria-label="Question responder">${[...(data.sources.chatEngines || []), "owner"].map((engine) => `<option value="${engine}" ${engine === draft.engine ? "selected" : ""}>${engine === "owner" ? "Owner · " + esc(data.sessions?.find((s) => s.id === c.sessionId)?.label || c.session || c.sessionId) : "New " + responderName(engine) + " chat"}</option>`).join("")}</select>
        <button id="ask-question" class="primary" type="submit" ${draft.sending || !draft.text.trim() ? "disabled" : ""}>Ask ${esc(responderName(draft.engine))}</button></div>
        </form>`
          : ""
      }</section>`;
  }

  async function askQuestion() {
    const c = current(),
      draft = composer(c);
    if (draft.sending || !draft.text.trim()) return;
    draft.sending = true;
    const sentId = draft.requestId;
    $("ask-question").disabled = true;
    try {
      await api("/api/ask", {
        id: c.id,
        requestId: draft.requestId,
        engine: draft.engine,
        question: draft.text,
        draft: activeDrafts.get(c.id)?.draft ?? c.draft ?? "",
      });
      if (draft.requestId === sentId) {
        draft.text = "";
        draft.requestId = crypto.randomUUID();
        rememberQuestion(c, draft);
      }
    } catch (err) {
      toast(err.message);
    } finally {
      draft.sending = false;
      await refresh(true);
      if (embedded) parent.postMessage({ workboard: "changed" }, location.origin);
      if (selection === c.id) $("question")?.focus({ preventScroll: true });
    }
  }
  function answerComposer(c, working, stale) {
    const text = working?.answer ?? working?.note ?? "";
    const history = c.questions?.length || 0;
    return `<div class="answer-compose"><label for="custom-answer">Your answer</label>
      <textarea id="custom-answer" rows="2" maxlength="24000" placeholder="Write your decision…">${esc(text)}</textarea>
      <div class="chat-controls">${button("other", "Send answer", "primary", stale || !text.trim() ? "disabled" : "")}
      ${button("open-chat", history ? "View conversation (" + history + ")" : "Ask a question", "quiet")}</div></div>`;
  }
  function detail(c) {
    const open = c.status === "open",
      reviewable = open && view === "inbox",
      working = activeDrafts.get(c.id);
    const draft = working?.draft ?? c.draft ?? "",
      note = working?.note ?? "";
    const seen = reviewable ? contextSeen(c) : latest(c).sequence;
    const newMessages = reviewable && latest(c).sequence > seen;
    const editConflict =
      working && working.version !== c.version && (!newMessages || working.baseDraft !== (c.draft || ""));
    const stale = editConflict || newMessages;
    const thread = threadPanel(c, seen, reviewable);
    const ownerSession = data.sessions?.find((s) => s.id === c.sessionId);
    const sessionAction =
      !embeddedCard && ownerSession?.url
        ? `<a class="quiet" href="${esc(ownerSession.url)}"${ownerSession.url.startsWith("https:") ? ' target="_blank" rel="noopener noreferrer"' : ""}>Open session ↗</a>`
        : !embeddedCard && ownerSession
          ? button("copy-session", "Copy session ID", "quiet")
          : "";
    const sendable =
      reviewable && data.sources.replies && c.replyProvider && c.sessionId === data.sources.owner;
    const sendAction = sendable
      ? button(
          "send",
          "Send reply",
          "primary",
          !draft.trim() || note.trim() || working?.answer?.trim() || stale ? "disabled" : "",
        )
      : "";
    const chosen = selectedChoice(c, working);
    const asking = openChats.get(c.id) === true;
    const awaitingAgent =
      c.decision === "approve" && !c.pickedUp && !c.claimedBy && !c.deliveryError && !c.resolution;
    const pickupText = awaitingAgent
      ? Date.now() < Date.parse(c.undoUntil)
        ? "Your session can pick up this answer after the 30-second Undo window."
        : ownerSession?.pickupAt && ["claude", "codex"].includes(ownerSession.harness)
          ? "Send a message in the linked chat to trigger its next pickup check."
          : "The answer is ready for the session’s next pickup check."
      : "";
    const decision =
      view === "history"
        ? `<div class="draft-box"><div class="eyebrow">${esc(status(c))}</div><p class="text-block">${esc(c.answer)}</p>${c.deliveryError && !c.pickedUp ? `<p>Check the provider before retrying. ${esc(c.deliveryError)}</p>` : ""}${c.handoff?.draft ? `<p class="text-block">${esc(c.handoff.draft)}</p>` : ""}${c.note ? `<p class="receipt-note"><strong>Your comment</strong><span class="text-block">${esc(c.note)}</span></p>` : ""}${pickupText ? `<p class="hint">${esc(pickupText)}</p>` : ""}${c.outcome && c.outcome !== c.answer ? `<p>${esc(c.outcome)}</p>` : ""}</div>`
        : "";
    const localHeader = embeddedCard
      ? thread.menu
      : button("back", "← List", "back") +
        `<span class="badge ${esc(c.priority)}"><span class="pip ${esc(c.priority)}"></span>${esc(names[c.priority])}</span><span class="muted">${esc(c.project)}</span>${sessionAction}${thread.menu}`;
    return `${localHeader ? `<div class="detail-top">${localHeader}</div>` : ""}
      <h2>${esc(c.question)}</h2>
      ${sourceEvidence(c)}
      ${c.blocks ? `<p class="impact"><b>Holds up</b> ${esc(c.blocks)}</p>` : c.reason && c.reason !== "The source asks for a decision." ? `<p class="reason">${esc(c.reason)}</p>` : ""}
      ${thread.notice}
      ${reviewable && (c.draft || working?.draft !== undefined) ? `<div class="draft-box"><label class="draft-title" for="draft">Draft reply</label>${c.destination ? `<div class="muted">To ${esc(c.destination)}</div>` : ""}<textarea id="draft" maxlength="24000" aria-label="Draft reply">${esc(draft)}</textarea><label class="details"><input type="checkbox" id="remember" ${working?.remember ? "checked" : ""}> Use this draft as a writing example for ${esc(c.project)} · ${esc(c.source)}</label></div>` : ""}
      ${editConflict ? `<div class="context-change"><strong>The saved decision changed.</strong><p>Current board draft</p><p class="text-block">${esc(c.draft || "No draft")}</p>${button("rebase", "Use my edits", "", newMessages ? "disabled" : "")} ${button("discard", "Discard edits")}</div>` : ""}
      ${decision}
      ${c.canReconcile ? button("reconcile", "Resolve delivery", "primary") : ""}
      ${c.newReview ? `<p><a href="#${esc(data.cards.find((x) => x.id === c.newReview)?.view || "inbox")}/${esc(c.newReview)}">Open fresh review</a></p>` : ""}
      ${
        reviewable
          ? `<div class="choose">${
              chosen
                ? choiceConfirmation(chosen, working, stale)
                : `${c.options.length ? `<div class="choice-heading"><strong>Choose an answer</strong></div>${choiceButtons(c, stale)}` : ""}
                   ${asking ? conversation(c, true, stale) : answerComposer(c, working, stale)}`
            }</div>
        ${sendable && !chosen ? `<div class="native-send">${sendAction}<small>To ${esc(c.destination)} · 30 seconds to undo</small></div>` : ""}
        <div class="card-foot"><span>${button("snooze", "◷ Snooze 1h", "quiet", stale && working ? "disabled" : "")} ${button("dismiss", "Dismiss", "quiet")} ${data.sources.engine !== "rules" ? button("suggest", "Draft with " + (data.sources.engine === "claude" ? "Claude" : "Codex"), "quiet", stale ? "disabled" : "") : ""} ${!c.draft && working?.draft === undefined ? button("edit", "Add draft", "quiet") : ""}${button("save", "Save draft", "quiet", (stale ? "disabled " : "") + (draft.trim() && draft !== c.draft ? "" : "hidden"))}</span><span id="edit-state">${working ? (activeDrafts.restored.has(c.id) ? "Restored from this browser" : draftStatus()) : ""}</span>${!editConflict ? button("discard", "Discard edits", "quiet", working ? "" : "hidden") : ""}</div>`
          : ""
      }
      ${!reviewable && c.questions?.length && openChats.get(c.id) === false ? button("open-chat", "Show conversation") : ""}
      ${reviewable ? "" : conversation(c, false)}
      ${thread.activity}
      ${c.thread || c.destination ? '<details class="details"><summary>Handoff details</summary><p>Owner · ' + esc(c.sessionId) + "</p><p>Destination · " + esc(c.destination || c.source) + "</p><p>Thread · " + esc(c.thread || c.eventId) + "</p></details>" : ""}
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
    for (const j of data.jobs.filter(inProject)) {
      const stale =
        Date.now() - Date.parse(j.updatedAt) > 7 * 86400000 && !["done", "backlog"].includes(j.stage);
      const group = stale ? "Stale" : groups[j.stage] || "Waiting for others";
      if (!bins.has(group)) bins.set(group, []);
      bins.get(group).push(j);
    }
    const heart = !project && data.settings.heartbeat ? JSON.parse(data.settings.heartbeat) : null;
    let html = heart
      ? `<div class="panel"><p>Last pickup · ${esc(heart.owner)} · ${esc(new Date(heart.checkedAt).toLocaleString())}</p><p class="muted">${esc(heart.note)}</p></div>`
      : "";
    if (!bins.size)
      return (
        html +
        `<div class="panel">${project ? empty("No jobs for " + project, "", button("project", "Show all projects", "", 'data-project=""')) : empty("No jobs yet", "Agents can post job updates with the workboard job command.", button("sources", "View setup"))}</div>`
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
        .map((j) => {
          const id = /\bcard ([\w.~-]+)/.exec(j.waitingOn || "")?.[1];
          const ask = id && data.cards.find((c) => c.id === id && projectOf(c) === projectOf(j));
          return `<div class="list-row"><div><div class="eyebrow">${esc(projectOf(j))} · ${esc(j.stage)}</div><h3>${esc(j.title)}</h3><p>${esc(j.lastChange)}</p><p class="muted">Next · ${esc(j.nextAction || "Unspecified")}</p>${j.waitingOn ? `<p class="muted">Waiting on ${esc(ask ? ask.question : j.waitingOn)}</p>` : ""}${ask ? button("open-card", "Open decision", "", `data-card="${esc(ask.id)}"`) : ""} ${link(j.link, "Open source")}</div></div>`;
        })
        .join("")}</section>`;
    }
    return html;
  }
  function prefPanel() {
    const rules = data.rules.filter((rule) => !project || rule.scope[0] === project);
    if (!rules.length)
      return `<div class="panel">${empty("No preferences yet", "Approve or dismiss an item to start a preference for that source and project.")}</div>`;
    return `<section class="panel"><h2>Learned order</h2><p class="muted">Each approval adds one point. Each dismissal removes one. The limit is three points in either direction.</p>${rules.map((r) => `<div class="list-row"><div><h3>${esc(r.scope.join(" · "))}</h3><p class="muted">${r.approvals} approved · ${r.dismissals} dismissed · ${r.weight > 0 ? "+" : ""}${r.weight} points</p>${r.examples?.length ? `<details class="details"><summary>Writing examples (${r.examples.length})</summary>${r.examples.map((x) => `<p class="text-block">${esc(x)}</p>`).join("")}</details>` : ""}</div>${button("forget", "Forget", "", `data-index="${data.rules.indexOf(r)}"`)}</div>`).join("")}</section>`;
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
    if (embeddedCard && id !== embeddedCard) {
      parent.postMessage({ workboard: "open", id }, location.origin);
      return;
    }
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
    const edit = activeDrafts.get(c.id) || newEdit(c);
    edit[field] ??= field === "draft" ? c.draft || "" : "";
    activeDrafts.set(c.id, edit);
    render();
    $(field)?.focus();
  }
  async function review(action, index = 0, explicit = null, messageAnswer) {
    const c = explicit || current();
    if (!c || busy) return;
    const edit = activeDrafts.get(c.id);
    if (["approve", "draft", "send"].includes(action) || (action === "snooze" && edit)) {
      if (contextSeen(c) !== latest(c).sequence || (edit && edit.version !== c.version)) {
        toast("Review the changed item first.");
        return;
      }
    }
    const payload = { id: c.id, version: c.version, action };
    if (action === "approve" || action === "send") {
      payload.seen = latest(c).eventId;
      const option = c.options[index];
      payload.answer =
        action === "send"
          ? "Send reply"
          : index === -1
            ? (messageAnswer ?? edit?.answer ?? edit?.note)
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
      if (embedded) parent.postMessage({ workboard: "changed" }, location.origin);
      if (["approve", "dismiss", "send"].includes(action)) {
        undo = { id: r.id, version: r.version, until: r.undoUntil };
        toast(
          action === "send"
            ? "Reply queued. Delivery starts in 30 seconds."
            : action === "approve"
              ? "Answer saved. You have 30 seconds to undo."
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
      if (
        edit &&
        (action === "snooze" || action === "draft") &&
        (edit.answer || edit.note || edit.remember)
      ) {
        activeDrafts.set(c.id, { ...edit, version: r.version, baseDraft: r.draft || "" });
      } else {
        activeDrafts.delete(c.id);
      }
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
      const edit = activeDrafts.get(c.id) || newEdit(c);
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
      `<form id="create"><label>Decision question<input class="field" name="title" required maxlength="500" autofocus></label><label>Context<textarea name="body" maxlength="24000"></textarea></label>
      <details class="new-choices"><summary>Add choices</summary><div id="choice-fields"></div>${button("add-choice", "Add another choice")}
        <label><input type="checkbox" name="recommend"> Recommend the first choice</label><label>What does this decision hold up?<input class="field" name="blocks" maxlength="1000"></label></details>
      <label>Project<input class="field" name="project" maxlength="160" value="${esc(project || "Personal")}"></label><label>Priority<select name="priority"><option value="today">Today</option><option value="now">Now</option><option value="later">Later</option></select></label><button class="primary" type="submit">Add to inbox</button><p id="form-error" role="alert"></p></form>`,
    );
    const addChoice = () => {
      const box = $("choice-fields"),
        n = box.children.length + 1;
      if (n > 6) return;
      box.insertAdjacentHTML(
        "beforeend",
        `<div><label>Choice ${n}<input class="field" name="choice" maxlength="240"></label><label>What happens with choice ${n}?<input class="field" name="consequence" maxlength="1200"></label></div>`,
      );
      if (n === 6) $("create").querySelector('[data-action="add-choice"]').hidden = true;
    };
    addChoice();
    addChoice();
    $("create").querySelector('[data-action="add-choice"]').onclick = addChoice;
    $("create").onsubmit = async (e) => {
      e.preventDefault();
      const submit = e.submitter;
      submit.disabled = true;
      try {
        const fields = new FormData(e.target);
        const choices = fields
          .getAll("choice")
          .map((label, i) => ({ label: label.trim(), detail: fields.getAll("consequence")[i].trim() }));
        if (choices.some((o) => o.detail && !o.label)) throw new Error("Give each consequence a choice.");
        const r = await api("/api/new", {
          title: fields.get("title"),
          body: fields.get("body"),
          blocks: fields.get("blocks"),
          project: fields.get("project"),
          priority: fields.get("priority"),
          options: choices.filter((o) => o.label),
          recommendFirst: fields.has("recommend") && Boolean(choices[0].label),
        });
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
  compact.addEventListener("change", () => {
    if (data) projectBar();
  });
  document.addEventListener("change", (e) => {
    if (e.target.id === "request") choose(e.target.value);
    if (e.target.id === "responder") {
      const draft = composer(current());
      draft.engine = e.target.value;
      draft.requestId = crypto.randomUUID();
      rememberQuestion(current(), draft);
      $("ask-question").textContent = "Ask " + responderName(draft.engine);
    }
  });
  document.addEventListener("submit", (e) => {
    if (e.target.id !== "ask-form") return;
    e.preventDefault();
    askQuestion();
  });
  function draftStatus() {
    return activeDrafts.storageAvailable ? "Saved in this browser" : "Unsaved in this tab";
  }
  document.addEventListener("input", (e) => {
    if (e.target.id === "question") {
      const draft = composer(current());
      draft.text = e.target.value;
      $("ask-question").disabled = draft.sending || !draft.text.trim();
      draft.requestId = crypto.randomUUID();
      rememberQuestion(current(), draft);
      return;
    }
    if (e.target.id === "remember") {
      const c = current(),
        edit = activeDrafts.get(c.id) || newEdit(c);
      edit.remember = e.target.checked;
      activeDrafts.set(c.id, edit);
      return;
    }
    if (e.target.id === "choice-comment") {
      const c = current(),
        edit = activeDrafts.get(c.id);
      if (selectedChoice(c, edit)) {
        activeDrafts.set(c.id, { ...edit, answer: edit.answer ?? edit.note ?? "", note: e.target.value });
        $("edit-state").textContent = draftStatus();
      }
      return;
    }
    if (!["draft", "custom-answer"].includes(e.target.id)) return;
    const c = current(),
      edit = activeDrafts.get(c.id) || newEdit(c);
    edit[e.target.id === "custom-answer" ? "answer" : "draft"] = e.target.value;
    activeDrafts.set(c.id, edit);
    // Keep the cursor in place as contextual actions become available.
    const save = document.querySelector('[data-action="save"]'),
      other = document.querySelector('[data-action="other"]');
    save.hidden = !edit.draft?.trim() || edit.draft === c.draft;
    if (other)
      other.disabled =
        !(edit.answer ?? edit.note ?? "").trim() ||
        edit.version !== c.version ||
        contextSeen(c) !== latest(c).sequence;
    const send = document.querySelector('[data-action="send"]');
    if (send)
      send.disabled =
        !(edit.draft ?? c.draft)?.trim() ||
        !!edit.note?.trim() ||
        !!edit.answer?.trim() ||
        edit.version !== c.version ||
        contextSeen(c) !== latest(c).sequence;
    const discard = document.querySelector('[data-action="discard"]');
    if (discard) discard.hidden = false;
    $("edit-state").textContent = draftStatus();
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
    if (act === "pick-project") projectPicker();
    if (act === "project") {
      if ($("dialog").open) $("dialog").close();
      selectProject(b.dataset.project);
      return;
    }
    if (act === "copy-session") {
      const id = current()?.sessionId;
      if (!id) return;
      try {
        await navigator.clipboard.writeText(id);
        toast("Session ID copied.");
      } catch {
        dialog("Session ID", `<input id="copy-owner" aria-label="Session ID" readonly value="${esc(id)}">`);
        $("copy-owner").select();
      }
      return;
    }
    if (act === "open-card") {
      const card = data.cards.find((x) => x.id === b.dataset.card);
      if (card) setView(card.view, card.id);
    }
    if (act === "open-chat" || act === "close-chat") {
      openChats.set(selection, act === "open-chat");
      render();
      if (act === "open-chat") $("question")?.focus();
      else if ($("custom-answer")) $("custom-answer").focus();
      else document.querySelector('[data-action="open-chat"]')?.focus();
    }
    if (act === "message-answer") {
      const message = current()?.questions?.find((q) => q.id === b.dataset.question);
      if (message) await review("approve", -1, null, message.question);
    }
    if (act === "read-thread") {
      const c = current(),
        edit = activeDrafts.get(c.id),
        sequence = latest(c).sequence;
      seenThreads.set(c.threadKey || c.id, sequence);
      if (edit) {
        edit.seen = sequence;
        if (edit.baseDraft === (c.draft || "")) edit.version = c.version;
        activeDrafts.set(c.id, edit);
      }
      render();
    }
    if (act === "close") $("dialog").close();
    if (act === "suggest") suggestDialog(current());
    if (act === "reconcile") reconcileDialog(current());
    if (act === "retry") await refresh(true);
    if (act === "sources") setView("sources");
    if (act === "clear") {
      query = "";
      $("search").value = "";
      render();
    }
    if (act === "back") {
      mobileDetail = false;
      history.replaceState(null, "", "#" + view);
      render();
    }
    if (act === "edit") editor("draft");
    if (act === "select-choice") chooseAnswer(idx);
    if (act === "change-choice") changeChoice();
    if (act === "confirm-choice" || act === "other") await review("approve", act === "other" ? -1 : idx);
    if (["dismiss", "snooze", "undo", "review"].includes(act)) await review(act);
    if (act === "send") await review("send");
    if (act === "save") await review("draft");
    if (act === "undo-last" && undo) await review("undo", 0, undo);
    if (act === "discard") {
      activeDrafts.delete(selection);
      render();
    }
    if (act === "rebase") {
      activeDrafts.set(selection, {
        ...activeDrafts.get(selection),
        version: current().version,
        baseDraft: current().draft || "",
      });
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
      e.key === "Escape" &&
      !e.isComposing &&
      !$("dialog").open &&
      document.querySelector(".choice-confirm")
    ) {
      e.preventDefault();
      changeChoice();
      return;
    }
    if (e.key === "Escape" && embeddedCard && !e.defaultPrevented && !$("dialog").open && !e.isComposing) {
      e.preventDefault();
      if (e.target.closest(".discussion")) document.querySelector('[data-action="close-chat"]')?.click();
      else parent.postMessage({ workboard: "close" }, location.origin);
      return;
    }
    if (
      e.defaultPrevented ||
      e.isComposing ||
      e.repeat ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey ||
      $("dialog").open ||
      e.target.closest("input,textarea,select,[contenteditable],.discussion")
    )
      return;
    if (e.key === "/") {
      if (views.has(view)) {
        e.preventDefault();
        if (compact.matches && mobileDetail) {
          mobileDetail = false;
          render();
        }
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
    if (key === "o") {
      if (compact.matches && !mobileDetail) setView("inbox", selection);
      if (openChats.get(selection)) document.querySelector('[data-action="close-chat"]')?.click();
      $("custom-answer")?.focus();
    }
    if (key === "e") editor("draft");
    if (key === "s") review("snooze");
    if (key === "x") review("dismiss");
    if (key === "a" && current().options.length === 1)
      document.querySelector('[data-action="select-choice"]')?.click();
    if (/^[1-6]$/.test(key))
      document
        .querySelector('[data-action="select-choice"][data-index="' + (Number(key) - 1) + '"]')
        ?.click();
  });
  window.addEventListener("message", (e) => {
    if (
      !embeddedCard ||
      e.source !== parent ||
      e.origin !== location.origin ||
      e.data?.workboard !== "shortcut" ||
      !/^[1-6oz]$/.test(e.data.key)
    )
      return;
    document.body.dispatchEvent(
      new KeyboardEvent("keydown", { key: e.data.key, bubbles: true, cancelable: true }),
    );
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
