import {
  esc,
  icon,
  stages,
  priority,
  providers,
  harnessName,
  initials,
  dateLabel,
  itemsFrom,
  visibleItems,
  board,
  rows,
  decisionInbox,
  sessionAction,
  sessionChoices,
} from "./items.js";
import { ItemDrawer } from "./item-drawer.js";
import { makeImporter } from "./session-import.js";
import { sessionActions, readyToArchive } from "./session-actions.js";
import {
  latestDirection,
  sessionGuide,
  pickupHint,
  usesLocalPickup,
  deliveryHelp,
  showPostingHelp,
} from "./session-guide.js";

const $ = (id) => document.getElementById(id);
const titles = {
  inbox: "Inbox",
  work: "All work",
  mine: "My Work",
  mentions: "Mentions",
  saved: "Saved",
  sessions: "Sessions",
  decisions: "Decision inbox",
  jobs: "Jobs",
  history: "History",
  reference: "Reference",
  snoozed: "Snoozed",
  sources: "Sources",
  preferences: "Preferences",
};
const canvasViews = new Set(["work", "mine", "mentions", "saved"]);
const modes = { board: "Board", list: "List", table: "Table" };
const modeIcons = { board: "view_kanban", list: "view_list", table: "table_chart" };
const sortNames = { priority: "Priority", due: "Due date", recent: "Last updated", name: "Title" };
const params = new URL(location.href).searchParams;
const space = params.get("space") || "home";
let data = null,
  items = [],
  projects = [],
  tag = "",
  loadPromise,
  offline = false;
let view = "inbox",
  selected = "",
  project = params.get("project") || "",
  mode = "board",
  sort = "priority",
  stage = "",
  rank = "",
  quick = null,
  auxURL = "";
let restoreOpener = null,
  sessionDialog = "",
  currentOptions = [],
  toastTimer;
const root = $("canvas"),
  menu = $("menu-dialog");
const importer = makeImporter({
  api,
  showMenu,
  closeMenu,
  refresh,
  openSessions: (linkedProjects) => {
    if (project && !linkedProjects.includes(project)) {
      project = "";
      remember("project", "");
    }
    viewSessions("active");
  },
});
let startImport = params.get("setup") === "import";
let guideHidden = saved("hideSessionGuide") === "1";
let sessionTab = params.get("sessionState") === "archived" ? "archived" : "active";
function viewSessions(tab = "active") {
  sessionTab = tab;
  const url = new URL(location.href);
  if (tab === "archived") url.searchParams.set("sessionState", tab);
  else url.searchParams.delete("sessionState");
  history.replaceState(null, "", url);
  route("sessions");
}
const actions = sessionActions({
  api,
  showMenu,
  closeMenu,
  refresh,
  notify,
  getData: () => data,
  getProject: () => project,
  submitForm,
  openCard: openItem,
  viewSessions,
});
function remember(k, v) {
  try {
    localStorage.setItem("wb:" + space + ":" + k, v);
  } catch {}
}
function saved(k) {
  try {
    return localStorage.getItem("wb:" + space + ":" + k) || "";
  } catch {
    return "";
  }
}
function notify(message) {
  $("toast").textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    $("toast").textContent = "";
  }, 4000);
}
async function copy(value) {
  try {
    await navigator.clipboard.writeText(value);
    notify("Session ID copied.");
  } catch {
    showMenu("Session ID", '<input readonly aria-label="Session ID" value="' + esc(value) + '">');
    $("menu-body").querySelector("input").select();
  }
}
async function api(path, body) {
  const r = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: { "X-Workboard-Workspace": space, ...(body ? { "Content-Type": "application/json" } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const value = await r.json();
  if (!r.ok) throw Error(value.error || "The workspace could not save the change.");
  return value;
}
async function mutate(request) {
  const payload = { requestId: crypto.randomUUID(), ...request };
  try {
    return await api("/api/task", payload);
  } finally {
    await refresh(true);
  }
}
function closeItem() {
  const id = selected,
    opener = restoreOpener;
  route(view, "", true);
  restoreOpener = null;
  const target = opener?.id
    ? $(opener.id)
    : root.querySelector('[data-open="' + CSS.escape(opener?.item || id) + '"]');
  (target || $("main")).focus({ preventScroll: true });
}
const drawer = new ItemDrawer({ space, mutate, close: closeItem });
function readRoute() {
  const [name, raw] = location.hash.slice(1).split("/");
  view = Object.hasOwn(titles, name) ? name : "inbox";
  try {
    selected = decodeURIComponent(raw || "");
  } catch {
    selected = "";
  }
  if (selected && ["history", "reference", "snoozed"].includes(view)) view = "work";
  const filter = new URL(location.href).searchParams;
  project = filter.get("project") || "";
  sessionTab = filter.get("sessionState") === "archived" ? "archived" : "active";
}
function route(next, id = "", replace = false) {
  const url = new URL(location.href);
  url.hash = next + (id ? "/" + encodeURIComponent(id) : "");
  url.searchParams.set("project", project);
  history[replace ? "replaceState" : "pushState"](null, "", url);
  readRoute();
  quick = null;
  closeSide();
  render();
}
function selectProject(value) {
  project = value;
  remember("project", value);
  route(view === "inbox" || canvasViews.has(view) || view === "sessions" ? view : "inbox");
}
function openItem(id) {
  const active = document.activeElement;
  if (!selected) restoreOpener = { id: active.id, item: active.closest("[data-open]")?.dataset.open };
  const i = items.find((x) => x.id === id);
  if (!i) return;
  if (project && project !== i.project) project = i.project;
  route(canvasViews.has(view) || view === "inbox" ? view : "work", id);
}
function closeSide() {
  document.body.classList.remove("side-open");
  $("side-shade").hidden = true;
  $("mobile-menu").setAttribute("aria-expanded", "false");
}
function nav(key, symbol, label, count) {
  return (
    '<button data-nav="' +
    key +
    '" title="' +
    esc(label) +
    '" ' +
    (view === key ? 'aria-current="page"' : "") +
    ">" +
    icon(symbol) +
    '<span class="side-text">' +
    esc(label) +
    "</span>" +
    (count ? "<small>" + count + "</small>" : "") +
    "</button>"
  );
}
function paintNav() {
  const scoped = data.sessions.filter((s) => !project || s.project === project);
  const count = data.cards.filter((c) => c.view === "inbox" && (!project || c.project === project)).length;
  $("primary-nav").innerHTML =
    nav("inbox", "inbox", "Inbox", count) +
    nav("work", "dashboard", "All work") +
    nav("sessions", "layers", "Sessions", scoped.filter((s) => !s.archivedAt).length) +
    '<div class="side-section"><span class="side-text">Personal</span></div>' +
    nav("mine", "inbox", "My Work") +
    nav("mentions", "alternate_email", "Mentions") +
    nav("saved", "bookmark_border", "Saved");
  $("project-nav").innerHTML = projects
    .map(
      (p) =>
        '<button title="' +
        esc(p) +
        '" data-project="' +
        esc(p) +
        '" aria-pressed="' +
        (p === project) +
        '">' +
        icon("folder") +
        '<span class="side-text">' +
        esc(p) +
        "</span></button>",
    )
    .join("");
  $("scope-name").textContent = project || "All projects";
  $("workspace-name").textContent = data.sources.workspace || "Personal workspace";
  $("view-title").textContent = titles[view];
  document.title = titles[view] + " · Work Board";
  $("connection").innerHTML =
    '<span class="connection-dot"></span><span class="side-text">' +
    (offline ? "Reconnecting…" : data.mode === "demo" ? "Sample workspace" : "Local workspace") +
    "</span>";
  $("decisions").hidden = view === "inbox";
  $("send").hidden = view !== "sessions";
  $("new-task").hidden = view !== "work" && view !== "mine";
  $("next-decision").hidden = view !== "inbox" || !count;
  $("decision-count").textContent = count + " " + (count === 1 ? "decision" : "decisions");
}
function paintControls() {
  $("toolbar").hidden = !canvasViews.has(view);
  document.querySelector(".modes").innerHTML = Object.entries(modes)
    .map(
      ([key, title]) =>
        '<button data-mode="' +
        key +
        '" aria-pressed="' +
        (key === mode) +
        '">' +
        icon(modeIcons[key]) +
        title +
        "</button>",
    )
    .join("");
  $("filters").classList.toggle("applied", !!(rank || stage));
  $("filters").title = [priority[rank], stages[stage]].filter(Boolean).join(" · ") || "Filter work";
  $("sort").title = "Sort by " + sortNames[sort];
}
function sessionStrip() {
  const scoped = data.sessions.filter((s) => !s.archivedAt && (!project || s.project === project));
  if (!scoped.length) return "";
  return (
    '<div class="session-strip"><button class="strip-label" data-nav="sessions">Sessions</button>' +
    scoped
      .slice(0, 4)
      .map(
        (s) =>
          '<button data-session="' +
          esc(s.id) +
          '">' +
          icon("layers") +
          "<span>" +
          esc(s.label) +
          "</span><small>" +
          esc(harnessName(s)) +
          "</small></button>",
      )
      .join("") +
    (scoped.length > 4 ? '<button data-nav="sessions">+' + (scoped.length - 4) + "</button>" : "") +
    "</div>"
  );
}
function blank(title, detail, action = "") {
  return (
    '<section class="blank"><h2>' + esc(title) + "</h2><p>" + esc(detail) + "</p>" + action + "</section>"
  );
}
function inboxCheckIns(sessions) {
  if (!sessions.length) return "";
  const receipts = sessions.filter((s) => s.pickupAt);
  const latest = receipts.reduce((last, s) => (!last || s.pickupAt > last.pickupAt ? s : last), null);
  const count = sessions.length + (sessions.length === 1 ? " linked session" : " linked sessions");
  return (
    '<div class="inbox-checkins" role="group" aria-label="Session activity"><span>' +
    count +
    " · " +
    (receipts.length ? receipts.length + " checked in" : "No check-ins yet") +
    "</span>" +
    (latest
      ? "<span>Latest check-in · " +
        esc(dateLabel(latest.pickupAt, true)) +
        " · " +
        esc(latest.label) +
        "</span>"
      : "") +
    "</div>"
  );
}
function waiting() {
  return items.filter((i) => i.card?.view === "inbox" && (!project || i.project === project));
}
function render() {
  if (!data) return;
  paintNav();
  paintControls();
  const focused =
    root.contains(document.activeElement) && document.activeElement.closest(".quick-add")
      ? document.activeElement
      : null;
  const position = focused ? [focused.name, focused.selectionStart, focused.selectionEnd] : null;
  if (view === "inbox") {
    auxURL = "";
    const waitingItems = waiting();
    const firstRun = !project && !data.sessions.length && !data.cards.length && !data.tasks.length;
    const linked = data.sessions.filter((s) => !s.archivedAt && (!project || s.project === project));
    const firstDecision = linked.length && !data.cards.some((c) => !project || c.project === project);
    const direction = firstDecision && latestDirection(linked, data.directions);
    if (waitingItems.length) root.innerHTML = decisionInbox(waitingItems, project);
    else if (firstDecision) {
      let detail = "Decision cards appear here automatically when a session posts them.";
      let action = '<button class="primary" data-ask-session>Ask a session</button>';
      if (direction) {
        const owner = linked.find((s) => s.id === direction.owner);
        detail = direction.reply
          ? owner.label + " replied to your direction."
          : "Check your direction in Sessions. Decision cards appear here automatically.";
        action = direction.reply
          ? '<button data-session="' + esc(owner.id) + '">Read reply</button>'
          : "<button data-view-linked>View linked sessions</button>";
      }
      root.innerHTML = blank("No decisions yet", detail, action + inboxCheckIns(linked));
    } else
      root.innerHTML = blank(
        firstRun ? "Bring your sessions into Work Board" : "You’re all caught up",
        firstRun
          ? "Choose the sessions you want to steer from this inbox."
          : project
            ? "No open decisions for " + project + "."
            : "New decisions from your sessions will appear here.",
        linked.length
          ? inboxCheckIns(linked)
          : !project && !data.sessions.length
            ? '<button class="primary" data-import>Import sessions</button>'
            : "",
      );
  } else if (canvasViews.has(view)) {
    auxURL = "";
    const matches = visibleItems(items, { view, project, status: stage, rank, sort });
    const allowed = view === "work" || view === "mine";
    let body = "";
    if (!matches.length) {
      const desc =
        rank || stage
          ? "Try clearing the filters."
          : view === "saved"
            ? "Save an item from its detail panel."
            : view === "mentions"
              ? "Comments and descriptions that mention @me or @you appear here."
              : "Add a task or link an existing session.";
      body = blank(
        rank || stage
          ? "No matching work"
          : view === "saved"
            ? "No saved items"
            : view === "mentions"
              ? "No mentions"
              : project
                ? "No work for " + project
                : "No work yet",
        desc,
        rank || stage
          ? "<button data-clear>Clear filters</button>"
          : allowed
            ? '<button data-add="todo">' + icon("add") + "Add task</button>"
            : "",
      );
    } else body = mode === "board" ? board(matches, allowed) : rows(matches, mode === "table");
    root.innerHTML =
      (view === "work" ? sessionStrip() : "") +
      body +
      (matches.length && mode !== "board" && allowed
        ? '<button class="inline-trigger" data-add="todo">' + icon("add") + "Add task</button>"
        : "");
    if (quick) {
      mountQuick(false);
      const input = position && root.querySelector(".quick-add")?.elements.namedItem(position[0]);
      if (input) {
        input.focus({ preventScroll: true });
        input.setSelectionRange(position[1], position[2]);
      }
    }
  } else if (view === "sessions") {
    auxURL = "";
    const scoped = data.sessions.filter((s) => !project || s.project === project);
    const archived = scoped.filter((s) => s.archivedAt).length;
    const group = scoped.filter((s) => !!s.archivedAt === (sessionTab === "archived"));
    const tabs =
      archived || sessionTab === "archived"
        ? '<div class="session-tabs" role="group" aria-label="Session list">' +
          ["active", "archived"]
            .map(
              (k) =>
                '<button data-session-tab="' +
                k +
                '" aria-pressed="' +
                (k === sessionTab) +
                '">' +
                (k === "active" ? "Active" : "Archived") +
                " <small>" +
                (k === "active" ? scoped.length - archived : archived) +
                "</small></button>",
            )
            .join("") +
          "</div>"
        : "";
    const canGuide = sessionTab === "active" && group.length > 0;
    root.innerHTML =
      '<div class="section-head"><div class="session-heading"><h2>Linked sessions</h2>' +
      (canGuide && guideHidden ? '<button class="plain" data-show-guide>Show guide</button>' : "") +
      '</div><div class="session-tools"><button class="plain" data-pickup>Pickup settings</button><button data-link>Link manually</button><button ' +
      (canGuide && !guideHidden ? "" : 'class="primary" ') +
      "data-import>Import sessions</button></div></div>" +
      tabs +
      (canGuide && !guideHidden
        ? sessionGuide(
            group,
            latestDirection(group, data.directions),
            waiting().find((i) => group.some((s) => s.id === i.card.sessionId)),
            data.mode === "demo",
          )
        : "") +
      (group.length
        ? '<div class="sessions-list">' +
          group
            .map((s) => {
              const pending = data.directions.filter((d) => d.owner === s.id && !d.receivedAt).length;
              return (
                '<article><div class="session-mark">' +
                icon("layers") +
                '</div><div class="session-main"><button class="plain session-title" data-session="' +
                esc(s.id) +
                '">' +
                esc(s.label) +
                "</button><p>" +
                esc(harnessName(s)) +
                " · " +
                esc(s.project) +
                '</p></div><span class="session-time">' +
                (s.archivedAt
                  ? "Archived " + esc(dateLabel(s.archivedAt))
                  : readyToArchive(s)
                    ? '<button class="plain" data-archive="' + esc(s.id) + '">Ready to archive</button>'
                    : pending
                      ? pending + " queued"
                      : esc(sessionTime(s))) +
                "</span>" +
                sessionAction(s) +
                (s.archivedAt
                  ? '<button class="small-action" data-archive="' + esc(s.id) + '">Restore</button>'
                  : '<button class="small-action" data-direction="' +
                    esc(s.id) +
                    '">Send direction</button>') +
                "</article>"
              );
            })
            .join("") +
          "</div>"
        : blank(
            sessionTab === "archived" ? "No archived sessions" : "No linked sessions",
            sessionTab === "archived"
              ? "Sessions you archive appear here."
              : project
                ? "This project has no linked sessions."
                : "Choose Import sessions to find sessions on this computer.",
          ));
  } else {
    const u = new URL("/review", location.href);
    u.searchParams.set("embed", "panel");
    u.searchParams.set("space", space);
    u.searchParams.set("project", project);
    u.hash = view === "decisions" ? "inbox" : view;
    if (auxURL !== u.href) {
      auxURL = u.href;
      const frame = document.createElement("iframe");
      frame.src = u;
      frame.title = titles[view];
      frame.className = "panel-frame";
      root.replaceChildren(frame);
    }
  }
  if (selected) {
    const item = items.find((x) => x.id === selected);
    if (item) drawer.render(item);
    else {
      drawer.hide();
      notify("This item is unavailable in this workspace.");
    }
  } else drawer.hide();
  root.setAttribute("aria-busy", "false");
}
async function refresh(force = false) {
  if (loadPromise) {
    await loadPromise;
    if (!force) return;
  }
  loadPromise = (async () => {
    try {
      const r = await fetch("/api/state", {
        headers: { "X-Workboard-Workspace": space, ...(!force && tag ? { "If-None-Match": tag } : {}) },
      });
      if (r.status === 304) {
        if (offline) {
          offline = false;
          render();
        }
        return;
      }
      if (!r.ok) throw Error("Could not open this workspace.");
      const next = await r.json();
      tag = r.headers.get("ETag");
      data = next;
      offline = false;
      items = itemsFrom(data);
      projects = [
        ...new Set(
          [...items, ...data.cards, ...data.jobs, ...data.sessions].map((x) => x.project).filter(Boolean),
        ),
      ].sort((a, b) => a.localeCompare(b));
      const item = selected && items.find((i) => i.id === selected);
      if (item && project && item.project !== project) {
        project = item.project;
        const u = new URL(location.href);
        u.searchParams.set("project", project);
        history.replaceState(null, "", u);
      }
      render();
      if (sessionDialog && menu.open) showSession(sessionDialog, false);
      if (startImport) {
        startImport = false;
        const url = new URL(location.href);
        url.searchParams.delete("setup");
        url.searchParams.delete("harness");
        history.replaceState(null, "", url);
        importer.open(data.mode === "demo", params.get("harness"));
      }
    } catch (err) {
      offline = true;
      if (!data)
        root.innerHTML = blank("Workspace unavailable", err.message, "<button data-retry>Retry</button>");
      else paintNav();
    }
  })();
  try {
    await loadPromise;
  } finally {
    loadPromise = null;
  }
}
function showMenu(title, html, anchor = null) {
  sessionDialog = "";
  $("menu-title").textContent = title;
  $("menu-body").innerHTML = html;
  menu.classList.toggle("popover", !!anchor);
  if (!menu.open) menu.showModal();
  if (anchor) {
    const rect = anchor.getBoundingClientRect();
    const width = menu.getBoundingClientRect().width;
    menu.style.left = Math.max(8, Math.min(rect.left, innerWidth - width - 8)) + "px";
    menu.style.top =
      Math.max(8, Math.min(rect.bottom + 6, innerHeight - menu.getBoundingClientRect().height - 8)) + "px";
  } else {
    menu.style.left = "";
    menu.style.top = "";
  }
  const field = menu.querySelector("[autofocus]");
  if (field) field.focus();
}
function closeMenu() {
  sessionDialog = "";
  if (menu.open) menu.close();
}
function picker(title, choices, anchor = null) {
  showMenu(
    title,
    '<input id="pick-search" type="search" aria-label="Search ' +
      esc(title) +
      '" placeholder="Search…" autofocus><div id="choices" class="pick-list"></div>',
    anchor,
  );
  const input = $("pick-search");
  function paint() {
    const q = input.value.toLowerCase();
    currentOptions = choices.filter((x) => (x.label + " " + (x.note || "")).toLowerCase().includes(q));
    $("choices").innerHTML =
      currentOptions
        .slice(0, 100)
        .map(
          (v, i) =>
            '<button data-pick="' +
            i +
            '">' +
            icon(v.icon || "chevron_right") +
            "<span>" +
            esc(v.label) +
            "</span><small>" +
            esc(v.note || "") +
            "</small></button>",
        )
        .join("") || '<p class="muted">No matches.</p>';
  }
  input.oninput = paint;
  input.onkeydown = (e) => {
    if (e.key === "Enter" && currentOptions.length) {
      e.preventDefault();
      $("choices").querySelector("button").click();
    }
    if (e.key === "ArrowDown") {
      $("choices").querySelector("button")?.focus();
      e.preventDefault();
    }
  };
  paint();
}
function projectPicker() {
  picker(
    "Projects",
    [
      { label: "All projects", icon: "layers", run: () => selectProject("") },
      ...projects.map((p) => ({ label: p, icon: "folder", run: () => selectProject(p) })),
    ],
    $("project-menu"),
  );
}
function command() {
  picker("Quick search", [
    { label: "New decision card", icon: "add", note: "New", run: actions.card },
    { label: "New session", icon: "add", note: "New", run: actions.start },
    {
      label: "Import sessions",
      icon: "layers",
      note: "Sessions",
      run: () => importer.open(data.mode === "demo"),
    },
    ...Object.entries(titles).map(([key, label]) => ({
      label,
      icon: "dashboard",
      note: "View",
      run: () => route(key),
    })),
    ...projects.map((p) => ({ label: p, icon: "folder", note: "Project", run: () => selectProject(p) })),
    ...data.sessions.map((s) => ({
      label: s.label,
      note: harnessName(s),
      icon: "layers",
      run: () => showSession(s.id),
    })),
    ...items.map((i) => ({
      label: i.title,
      note: i.project,
      icon: i.card ? "inbox" : "check_circle",
      run: () => openItem(i.id),
    })),
  ]);
}
function selectBox(name, values, selected) {
  return (
    '<select name="' +
    name +
    '">' +
    Object.entries(values)
      .map(
        ([key, label]) =>
          '<option value="' +
          esc(key) +
          '" ' +
          (key === selected ? "selected" : "") +
          ">" +
          esc(label) +
          "</option>",
      )
      .join("") +
    "</select>"
  );
}
function submitForm(id, work) {
  const form = $(id);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const submit = form.querySelector('[type="submit"]');
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      await work(Object.fromEntries(new FormData(form)), form);
    } catch (err) {
      const status = form.querySelector('[role="status"]');
      if (status) status.textContent = err.message;
      else notify(err.message);
    } finally {
      submit.disabled = false;
    }
  };
}
function filters() {
  showMenu(
    "Filter work",
    '<form id="filter-form" class="edit-form"><label>Status' +
      selectBox("stage", { "": "Any status", ...stages }, stage) +
      "</label><label>Priority" +
      selectBox("rank", { "": "Any priority", ...priority }, rank) +
      '</label><button class="primary" type="submit">Apply filters</button></form>',
    $("filters"),
  );
  submitForm("filter-form", (v) => {
    stage = v.stage;
    rank = v.rank;
    closeMenu();
    render();
  });
}
function sorts() {
  picker(
    "Sort work",
    Object.entries(sortNames).map(([key, label]) => ({
      label,
      icon: key === sort ? "check" : "sort",
      run: () => {
        sort = key;
        remember("sort", key);
        render();
      },
    })),
    $("sort"),
  );
}
function mountQuick(focus) {
  const trigger =
    root.querySelector('[data-add="' + quick.stage + '"].inline-trigger') || root.querySelector("[data-add]");
  const q = quick;
  const form = document.createElement("form");
  form.className = "quick-add";
  form.innerHTML =
    '<input name="title" aria-label="Task title" placeholder="Task title" maxlength="500" required><div>' +
    (!project
      ? '<input name="project" aria-label="Task project" list="quick-projects" maxlength="160" placeholder="Project"><datalist id="quick-projects">' +
        projects.map((p) => '<option value="' + esc(p) + '">').join("") +
        "</datalist>"
      : "") +
    '<button type="button" data-cancel-add>Cancel</button><button class="primary" type="submit">Add</button></div><small role="status"></small>';
  if (trigger) trigger.replaceWith(form);
  else root.prepend(form);
  form.elements.title.value = q.title;
  if (form.elements.project) form.elements.project.value = q.project;
  form.oninput = () => {
    q.title = form.elements.title.value;
    q.project = project || form.elements.project?.value || "";
    q.token = crypto.randomUUID();
  };
  form.onkeydown = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      quick = null;
      render();
    }
  };
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    if (q.busy) return;
    q.busy = true;
    try {
      await api("/api/task", {
        requestId: q.token,
        action: "create",
        fields: {
          title: q.title,
          project: q.project.trim() || "Personal",
          stage: q.stage,
          priority: rank || "today",
        },
      });
      quick = null;
      await refresh(true);
      notify("Task added.");
    } catch (err) {
      form.querySelector("small").textContent = err.message;
    } finally {
      q.busy = false;
    }
  };
  if (focus) form.elements.title.focus();
}
function inlineAdd(stageKey) {
  quick = { stage: stageKey, title: "", project, token: crypto.randomUUID() };
  render();
  root.querySelector('.quick-add input[name="title"]')?.focus();
}
async function workspaceMenu() {
  const spaces = await api("/api/workspaces");
  picker(
    "Workspaces",
    [
      ...spaces.map((s) => ({
        label: s.name,
        icon: s.id === space ? "check" : "layers",
        run: () => {
          if (s.id !== space) goSpace(s.id);
        },
      })),
      { label: "Create workspace", icon: "add", run: newSpace },
    ],
    $("space-switch"),
  );
}
function goSpace(id) {
  const u = new URL("/", location.href);
  u.searchParams.set("space", id);
  u.hash = "inbox";
  location.assign(u);
}
function newSpace() {
  showMenu(
    "Create workspace",
    '<form class="edit-form" id="space-form"><label>Workspace name<input name="name" maxlength="80" required autofocus></label><small role="status"></small><button type="submit" class="primary">Create workspace</button></form>',
  );
  const token = crypto.randomUUID();
  submitForm("space-form", async (v) => {
    const s = await api("/api/workspaces", { name: v.name, requestId: token });
    goSpace(s.id);
  });
}
function linkSession() {
  const names = {
    codex: "Codex",
    claude: "Claude Code",
    antigravity: "Antigravity",
    gemini: "Gemini",
    t3: "T3 Code",
    other: "Other",
  };
  showMenu(
    "Link an existing session",
    '<form class="edit-form" id="link-form"><label>Harness' +
      selectBox("harness", names, "codex") +
      '</label><label>Session ID<input name="id" required maxlength="180" autofocus></label><label>Session name<input name="label" maxlength="160" required></label><label>Project<input name="project" value="' +
      esc(project) +
      '" required maxlength="160"></label><label>Session link <small>Optional</small><input name="url" placeholder="Paste a link copied from the harness"></label><small role="status"></small><button type="submit" class="primary">Link session</button></form>',
  );
  submitForm("link-form", async (v) => {
    if (!v.url) delete v.url;
    await api("/api/session", v);
    closeMenu();
    await refresh(true);
    showSession(v.id);
  });
}
function sessionTime(s) {
  if (s.pickupAt) return "Pickup checked " + dateLabel(s.pickupAt, true);
  if (s.importedActivity) return "Last activity " + dateLabel(s.importedActivity, true);
  return "Last contact " + dateLabel(s.seenAt, true);
}
function showSession(id, open = true) {
  const s = data.sessions.find((x) => x.id === id);
  if (!s) return;
  const msgs = data.directions
    .filter((d) => d.owner === id)
    .slice()
    .reverse();
  const content =
    '<div class="session-detail"><p>' +
    esc(harnessName(s)) +
    " · " +
    esc(s.project) +
    "</p><p>" +
    esc(sessionTime(s)) +
    '</p><div class="session-actions">' +
    sessionAction(s) +
    (s.archivedAt
      ? ""
      : '<button class="primary" data-direction="' + esc(s.id) + '">Send direction</button>') +
    '<button data-archive="' +
    esc(s.id) +
    '">' +
    (s.archivedAt ? "Restore session" : "Archive session") +
    "</button>" +
    (!s.archivedAt && s.nativeArchived
      ? '<button data-restore-harness="' + esc(s.id) + '">Restore in ' + esc(harnessName(s)) + "</button>"
      : "") +
    "</div>" +
    pickupHint(s, msgs[0], data.mode === "demo") +
    (msgs.length
      ? '<h3>Directions</h3><ol class="comments">' +
        msgs
          .map(
            (d) =>
              "<li><small>" +
              esc(
                d.reply
                  ? "Replied"
                  : d.receivedAt
                    ? "Received"
                    : d.nativeDelivery === "sent"
                      ? "Sent to T3 Code"
                      : d.nativeDelivery === "unconfirmed"
                        ? "Delivery unconfirmed"
                        : "Queued for pickup",
              ) +
              " · " +
              esc(dateLabel(d.createdAt, true)) +
              "</small><p>" +
              esc(d.text) +
              "</p>" +
              (d.reply ? '<p class="message-reply">' + esc(d.reply) + "</p>" : "") +
              "</li>",
          )
          .join("") +
        "</ol>"
      : "") +
    (s.archivedAt
      ? ""
      : '<button class="plain guide-help" data-posting-help="' +
        esc(s.id) +
        '">How sessions post here</button>') +
    "</div>";
  if (open) showMenu(s.label, content);
  else $("menu-body").innerHTML = content;
  sessionDialog = id;
}
const decisionRequest =
  "Use this local Work Board for this session’s decision questions. What decision do you need from me next? Post a card in Inbox with your options and recommendation. If you can keep going, reply here with your next step.";
function directionForm(owner = "", draft = "") {
  const sessions = data.sessions.filter(
    (s) => !s.archivedAt && (!project || s.project === project || s.id === owner),
  );
  if (!sessions.length) {
    showMenu(
      "Send direction",
      blank(
        "Link a session first",
        "Directions go to a specific session in its harness.",
        '<button class="primary" data-import>Import sessions</button> <button data-link>Link manually</button>',
      ),
    );
    return;
  }
  const token = crypto.randomUUID();
  const choices = sessionChoices(sessions);
  const selectedOwner = owner || (sessions.length === 1 ? sessions[0].id : "");
  const recipients = selectBox(
    "owner",
    selectedOwner ? choices : { "": "Choose a session", ...choices },
    selectedOwner,
  ).replace("<select ", selectedOwner ? "<select required " : "<select required autofocus ");
  showMenu(
    draft ? "Ask for a decision card" : "Send direction",
    '<form id="direction-form" class="edit-form"><label>To session' +
      recipients +
      '</label><label>Direction<textarea name="text" rows="4" placeholder="What should this session do next?" required maxlength="8000"' +
      (selectedOwner ? " autofocus" : "") +
      '></textarea></label><small data-delivery aria-live="polite"></small><small role="status"></small><button class="primary" type="submit">Queue direction</button></form>',
  );
  const form = $("direction-form");
  form.elements.text.value = draft;
  const demo = data.mode === "demo";
  let connections;
  const recipient = () => sessions.find((s) => s.id === form.elements.owner.value);
  const direct = () => !demo && recipient()?.canSend === true;
  const label = () => {
    form.querySelector('[type="submit"]').textContent = direct() ? "Send to T3 Code" : "Queue direction";
    form.querySelector("[data-delivery]").textContent = deliveryHelp(recipient(), connections, demo);
  };
  label();
  form.elements.owner.onchange = label;
  if (!demo && sessions.some(usesLocalPickup)) {
    api("/api/import/pickup", {})
      .then((info) => {
        if (form.isConnected && menu.open) {
          connections = info.connections;
          label();
        }
      })
      .catch(() => {}); // The manual pickup instructions also work when settings are unavailable.
  }
  submitForm("direction-form", async (v) => {
    const result = await api("/api/direction", { ...v, requestId: token, native: direct() });
    closeMenu();
    await refresh(true);
    showSession(v.owner);
    notify(
      result.nativeDelivery === "sent"
        ? "Sent to T3 Code."
        : result.nativeDelivery === "unconfirmed"
          ? "Saved on board. Check delivery in T3 Code."
          : "Direction queued for pickup.",
    );
  });
}
function toolsMenu() {
  picker(
    "Board tools",
    ["decisions", "jobs", "history", "snoozed", "reference", "sources", "preferences"].map((k) => ({
      label: titles[k],
      icon: k === "decisions" ? "inbox" : "segment",
      run: () => route(k),
    })),
    $("tools"),
  );
}
$("space-switch").onclick = () => workspaceMenu().catch((err) => notify(err.message));
$("tools").onclick = toolsMenu;
$("project-menu").onclick = () => {
  if (data) projectPicker();
};
$("command").onclick = () => {
  if (data) command();
};
$("new-entry").onclick = () => {
  if (data) actions.menu($("new-entry"));
};
$("new-task").onclick = () => inlineAdd(stage || "todo");
$("filters").onclick = filters;
$("sort").onclick = sorts;
$("send").onclick = () => {
  if (data) directionForm();
};
$("decisions").onclick = () => route("inbox");
$("next-decision").onclick = () => {
  const first = waiting()[0];
  if (first) openItem(first.id);
};
$("collapse").onclick = () => {
  const compact = document.body.classList.toggle("compact");
  remember("compact", compact ? "1" : "0");
  $("collapse").setAttribute("aria-label", compact ? "Expand sidebar" : "Collapse sidebar");
};
$("mobile-menu").onclick = () => {
  document.body.classList.add("side-open");
  $("side-shade").hidden = false;
  $("mobile-menu").setAttribute("aria-expanded", "true");
  $("space-switch").focus();
};
$("side-shade").onclick = closeSide;
$("menu-close").onclick = closeMenu;
menu.addEventListener("close", () => {
  if (!menu.open) sessionDialog = "";
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.hasAttribute("data-pick")) {
    const choice = currentOptions[Number(b.dataset.pick)];
    if (choice) {
      closeMenu();
      choice.run();
    }
  } else if (b.dataset.nav) route(b.dataset.nav);
  else if (b.hasAttribute("data-project")) selectProject(b.dataset.project);
  else if (b.dataset.open) openItem(b.dataset.open);
  else if (b.dataset.mode) {
    mode = b.dataset.mode;
    remember("mode", mode);
    quick = null;
    render();
  } else if (b.dataset.add) inlineAdd(b.dataset.add);
  else if (b.hasAttribute("data-cancel-add")) {
    quick = null;
    render();
  } else if (b.hasAttribute("data-clear")) {
    stage = "";
    rank = "";
    render();
  } else if (b.hasAttribute("data-hide-guide") || b.hasAttribute("data-show-guide")) {
    const hide = b.hasAttribute("data-hide-guide");
    guideHidden = hide;
    remember("hideSessionGuide", hide ? "1" : "0");
    render();
    root.querySelector(hide ? "[data-show-guide]" : ".guide-action > *")?.focus();
  } else if (b.hasAttribute("data-posting-help")) {
    showPostingHelp({
      sessions: data.sessions.filter((s) => !s.archivedAt && (!project || s.project === project)),
      demo: data.mode === "demo",
      owner: b.dataset.postingHelp,
      api,
      showMenu,
    });
  } else if (b.hasAttribute("data-view-linked")) viewSessions("active");
  else if (b.hasAttribute("data-ask-session")) directionForm("", decisionRequest);
  else if (b.dataset.guideCard) route("inbox", b.dataset.guideCard);
  else if (b.dataset.session) showSession(b.dataset.session);
  else if (b.dataset.direction) directionForm(b.dataset.direction);
  else if (b.hasAttribute("data-new-card")) actions.card();
  else if (b.hasAttribute("data-new-session")) actions.start();
  else if (b.dataset.archive) actions.archive(b.dataset.archive);
  else if (b.dataset.restoreHarness) actions.archive(b.dataset.restoreHarness, true);
  else if (b.dataset.sessionTab) viewSessions(b.dataset.sessionTab);
  else if (b.hasAttribute("data-import")) importer.open(data?.mode === "demo");
  else if (b.hasAttribute("data-pickup")) importer.settings();
  else if (b.hasAttribute("data-link")) linkSession();
  else if (b.dataset.copy) copy(b.dataset.copy);
  else if (b.hasAttribute("data-retry")) refresh(true);
});
document.addEventListener("keydown", (e) => {
  if (
    !menu.open &&
    drawer.dialog.open &&
    drawer.tab === "decision" &&
    !e.defaultPrevented &&
    !e.repeat &&
    !e.metaKey &&
    !e.ctrlKey &&
    !e.altKey &&
    !e.isComposing &&
    !e.target.closest("input,textarea,select,[contenteditable]") &&
    /^[1-6oz]$/i.test(e.key)
  ) {
    const review = drawer.body.querySelector(".decision-frame");
    if (review) {
      e.preventDefault();
      review.contentWindow.postMessage({ workboard: "shortcut", key: e.key.toLowerCase() }, location.origin);
      return;
    }
  }
  if (e.key === "Escape" && document.body.classList.contains("side-open")) closeSide();
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && data) {
    e.preventDefault();
    command();
  }
  if (menu.open && e.target.closest("#choices") && ["ArrowDown", "ArrowUp"].includes(e.key)) {
    e.preventDefault();
    const n = e.key === "ArrowDown" ? e.target.nextElementSibling : e.target.previousElementSibling;
    n?.focus();
  }
});
menu.addEventListener("click", (e) => {
  if (e.target === menu) {
    const r = menu.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) closeMenu();
  }
});
window.addEventListener("message", (e) => {
  if (e.origin !== location.origin) return;
  const frame = [...document.querySelectorAll("iframe")].find((f) => f.contentWindow === e.source);
  if (!frame) return;
  if (e.data?.workboard === "height" && Number.isFinite(e.data.height))
    frame.style.height = Math.max(140, Math.min(24000, e.data.height)) + "px";
  if (e.data?.workboard === "changed") refresh(true);
  if (e.data?.workboard === "open") openItem(e.data.id);
  if (e.data?.workboard === "close" && frame.classList.contains("decision-frame") && selected) closeItem();
});
window.addEventListener("popstate", () => {
  readRoute();
  render();
});
window.addEventListener("hashchange", () => {
  readRoute();
  render();
});
readRoute();
mode = Object.hasOwn(modes, saved("mode")) ? saved("mode") : "board";
sort = Object.hasOwn(sortNames, saved("sort")) ? saved("sort") : "priority";
if (!params.has("project") && saved("project")) {
  project = saved("project");
  const u = new URL(location.href);
  u.searchParams.set("project", project);
  history.replaceState(null, "", u);
}
document.body.classList.toggle("compact", saved("compact") === "1");
refresh();
setInterval(() => {
  if (!document.hidden) refresh();
}, 3000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh(true);
});
