export const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
export const icon = (name) => '<span class="mi" aria-hidden="true">' + name + "</span>";
export const stages = { todo: "To do", doing: "In progress", done: "Done" };
export const priority = { now: "High", today: "Normal", later: "Low" };
export const providers = {
  codex: "Codex",
  claude: "Claude Code",
  antigravity: "Antigravity",
  gemini: "Gemini",
  t3: "T3 Code",
};
export function harnessName(s) {
  if (typeof s === "string") return providers[s] || s;
  return s.url?.startsWith("claude://claude.ai/chat/") ? "Claude Desktop" : providers[s.harness] || s.harness;
}
export const initials = (s) =>
  String(s || "")
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0])
    .join("")
    .toUpperCase();
export function dateLabel(iso, withTime = false) {
  if (!iso) return "";
  const date = new Date(iso.length === 10 ? iso + "T12:00:00" : iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  });
}
export function itemsFrom(data) {
  const tasks = new Map(data.tasks.map((x) => [x.id, x]));
  const sessions = new Map(data.sessions.map((x) => [x.id, x]));
  const base = {
    stage: "todo",
    priority: "today",
    saved: false,
    subtasks: [],
    comments: [],
    activity: [],
    version: 0,
  };
  const native = data.tasks.filter((x) => x.kind === "task").map((x) => ({ ...base, ...x }));
  const decisions = data.cards.map((c) => {
    const task = tasks.get(c.id),
      session = sessions.get(c.sessionId);
    return {
      ...base,
      ...task,
      id: c.id,
      kind: "decision",
      title: c.question || c.title,
      project: c.project || "Personal",
      priority: c.priority,
      stage: c.view === "history" ? "done" : task?.stage || "todo",
      description: c.body || "",
      createdAt: c.askedAt,
      updatedAt: task?.updatedAt || c.answeredAt || c.askedAt,
      card: c,
      session,
    };
  });
  return [...decisions, ...native];
}
export function visibleItems(items, { view, project, status, rank, sort }) {
  const filtered = items.filter((item) => {
    if (
      (project && item.project !== project) ||
      (status && item.stage !== status) ||
      (rank && item.priority !== rank)
    )
      return false;
    if (view === "saved") return item.saved;
    if (view === "mentions")
      return [item.description, ...item.comments.map((c) => c.text)].some((text) =>
        /(^|[^\w@])@(me|you)\b/i.test(text || ""),
      );
    if (item.card && !["inbox", "history"].includes(item.card.view)) return false;
    if (view === "mine")
      return item.kind === "decision"
        ? item.card.view === "inbox"
        : !item.assignee || /^(me|you|@me)$/i.test(item.assignee);
    return true;
  });
  const byPriority = (a, b) =>
    Object.keys(priority).indexOf(a.priority) - Object.keys(priority).indexOf(b.priority);
  return filtered.sort((a, b) => {
    if (sort === "name") return a.title.localeCompare(b.title);
    if (sort === "recent")
      return (b.updatedAt || "").localeCompare(a.updatedAt || "") || a.title.localeCompare(b.title);
    if (sort === "due")
      return (
        (a.due || "9999").localeCompare(b.due || "9999") || byPriority(a, b) || a.title.localeCompare(b.title)
      );
    return (
      byPriority(a, b) ||
      (a.createdAt || "").localeCompare(b.createdAt || "") ||
      a.title.localeCompare(b.title)
    );
  });
}
export function progressMark(stage) {
  return '<span class="status-dot ' + esc(stage) + '" aria-hidden="true"></span>';
}
export function priorityMark(value) {
  return (
    '<span class="priority-mark ' +
    esc(value) +
    '" title="' +
    esc(priority[value]) +
    ' priority"><i></i><i></i><i></i></span>'
  );
}
export function avatar(name) {
  return name
    ? '<span class="avatar" title="' +
        esc(name) +
        '" aria-label="' +
        esc(name) +
        '">' +
        esc(initials(name)) +
        "</span>"
    : "";
}
function detailBits(item) {
  const bits = [];
  if (item.due) bits.push("<span>" + icon("calendar_today") + esc(dateLabel(item.due)) + "</span>");
  if (item.subtasks.length)
    bits.push(
      "<span>" +
        icon("checklist") +
        item.subtasks.filter((x) => x.done).length +
        "/" +
        item.subtasks.length +
        "</span>",
    );
  if (item.comments.length) bits.push("<span>" + icon("forum") + item.comments.length + "</span>");
  if (item.saved) bits.push('<span title="Saved">' + icon("bookmark") + "</span>");
  return bits.join("");
}
export function sessionChoices(sessions) {
  const labels = sessions.map((s) => s.label + " · " + harnessName(s) + " · " + s.project);
  return Object.fromEntries(
    sessions.map((s, i) => [
      s.id,
      labels.indexOf(labels[i]) === labels.lastIndexOf(labels[i]) ? labels[i] : labels[i] + " · " + s.id,
    ]),
  );
}
export function sessionLink(session, label = "") {
  if (!session?.url) return "";
  const external = session.url.startsWith("https:");
  return (
    '<a class="open-session" href="' +
    esc(session.url) +
    '" ' +
    (external ? 'target="_blank" rel="noopener noreferrer"' : "") +
    ' aria-label="' +
    esc(label || "Open session in " + harnessName(session)) +
    '">' +
    esc(label || "Open session") +
    ' <span aria-hidden="true">↗</span></a>'
  );
}
export function sessionAction(session) {
  if (!session) return "";
  return (
    sessionLink(session) ||
    '<button class="copy-session" data-copy="' +
      esc(session.id) +
      '" title="This session has no direct link" aria-description="This session has no direct link. Copy its ID for manual use.">Copy session ID</button>'
  );
}
function boardCard(item) {
  const tag = item.kind === "decision" ? (item.session ? harnessName(item.session) : item.card.source) : "";
  const owner = item.assignee || "";
  return (
    '<article class="work-card">' +
    '<span class="card-project">' +
    icon("folder") +
    "<span>" +
    esc(item.project) +
    "</span></span>" +
    '<button class="card-open" data-open="' +
    esc(item.id) +
    '" aria-label="' +
    esc(item.title) +
    '"><strong>' +
    esc(item.title) +
    '</strong></button><span class="card-meta">' +
    priorityMark(item.priority) +
    (item.kind === "decision" ? '<span class="decision-tag">' + icon("inbox") + "Decision</span>" : "") +
    detailBits(item) +
    '<span class="card-end">' +
    (tag ? esc(tag) : avatar(owner)) +
    "</span></span>" +
    sessionAction(item.session) +
    "</article>"
  );
}
function inboxOwner(item) {
  const owner =
    item.session?.label ||
    (item.card.session !== item.card.sessionId && item.card.session) ||
    item.card.source;
  const latest = item.card.questions?.at(-1);
  if (!latest) return owner;
  const author =
    latest.engine === "owner"
      ? item.session?.label || item.card.session || "card owner"
      : latest.engine === "claude"
        ? "Claude"
        : "Codex";
  if (latest.error) return "Reply unavailable";
  return (latest.answer ? "Reply from " : "Waiting for ") + author;
}
export function decisionInbox(items, project) {
  const groups = [
    ["now", "Now"],
    ["today", "Today"],
    ["later", "Later"],
  ];
  return (
    '<div class="inbox-list">' +
    groups
      .map(([key, label]) => {
        const group = items.filter((i) => i.priority === key);
        if (!group.length) return "";
        return (
          '<section class="inbox-group"><h2>' +
          label +
          " <small>" +
          group.length +
          '</small></h2><div class="inbox-rows">' +
          group
            .map((i) => {
              const sub = [...(!project ? [i.project] : []), inboxOwner(i)].filter(Boolean).join(" · ");
              return (
                '<article class="inbox-row"><button class="inbox-open" data-open="' +
                esc(i.id) +
                '"><strong>' +
                esc(i.title) +
                "</strong><small>" +
                esc(sub) +
                "</small></button>" +
                sessionAction(i.session) +
                "</article>"
              );
            })
            .join("") +
          "</div></section>"
        );
      })
      .join("") +
    "</div>"
  );
}
export function board(items, allowAdd) {
  return (
    '<div class="kanban">' +
    Object.entries(stages)
      .map(([key, label]) => {
        const rows = items.filter((x) => x.stage === key);
        return (
          '<section class="lane" aria-label="' +
          label +
          '"><div class="lane-head">' +
          progressMark(key) +
          "<h2>" +
          label +
          '</h2><span class="lane-count">' +
          rows.length +
          "</span>" +
          '</div><div class="lane-cards">' +
          rows.map(boardCard).join("") +
          "</div>" +
          (allowAdd
            ? '<button class="inline-trigger" data-add="' +
              key +
              '" aria-label="Add task to ' +
              label +
              '">' +
              icon("add") +
              "Add task</button>"
            : "") +
          "</section>"
        );
      })
      .join("") +
    "</div>"
  );
}
export function rows(items, table) {
  if (table)
    return (
      '<div class="table-wrap"><table><thead><tr>' +
      ["Work item", "Status", "Priority", "Project", "Owner", "Due", "Estimate"]
        .map((x) => '<th scope="col">' + x + "</th>")
        .join("") +
      "</tr></thead><tbody>" +
      items
        .map(
          (i) =>
            '<tr><td><button data-open="' +
            esc(i.id) +
            '">' +
            icon(i.kind === "decision" ? "inbox" : "check_circle") +
            "<strong>" +
            esc(i.title) +
            "</strong></button></td><td>" +
            progressMark(i.stage) +
            esc(stages[i.stage]) +
            "</td><td>" +
            priorityMark(i.priority) +
            esc(priority[i.priority]) +
            "</td><td>" +
            esc(i.project) +
            "</td><td>" +
            esc(i.session?.label || i.assignee || "—") +
            sessionAction(i.session) +
            "</td><td>" +
            esc(dateLabel(i.due) || "—") +
            "</td><td>" +
            (i.effort ? i.effort + " min" : "—") +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table></div>"
    );
  return (
    '<div class="work-list">' +
    Object.entries(stages)
      .map(([key, label]) => {
        const group = items.filter((i) => i.stage === key);
        return group.length
          ? "<section><h2>" +
              progressMark(key) +
              label +
              " <small>" +
              group.length +
              "</small></h2>" +
              group
                .map(
                  (i) =>
                    '<div class="row-wrap"><button class="work-row" data-open="' +
                    esc(i.id) +
                    '"><span class="row-kind">' +
                    icon(i.kind === "decision" ? "inbox" : "check_circle") +
                    "</span><strong>" +
                    esc(i.title) +
                    '</strong><span class="row-project">' +
                    esc(i.project) +
                    '</span><span class="row-date">' +
                    esc(dateLabel(i.due)) +
                    "</span>" +
                    priorityMark(i.priority) +
                    avatar(i.assignee) +
                    "</button>" +
                    sessionAction(i.session) +
                    "</div>",
                )
                .join("") +
              "</section>"
          : "";
      })
      .join("") +
    "</div>"
  );
}
