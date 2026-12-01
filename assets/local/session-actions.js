import { esc, harnessName, sessionLink } from "./items.js";

const body = () => document.getElementById("menu-body");
const option = (value, label = value) => '<option value="' + esc(value) + '">' + esc(label) + "</option>";
const options = (values) => values.map((x) => option(x)).join("");
const errors = '<small role="status" aria-live="polite"></small>';
function pending(s) {
  return Object.entries(s.work || {}).filter(([key, count]) => key !== "completed" && count);
}
export function readyToArchive(s) {
  return !s.archivedAt && !!s.work?.completed && !pending(s).length;
}
function pendingText(s) {
  const names = {
    decisions: ["open decision", "open decisions"],
    jobs: ["open job", "open jobs"],
    questions: ["unanswered question", "unanswered questions"],
    queued: ["queued direction", "queued directions"],
    handoffs: ["pending handoff", "pending handoffs"],
  };
  return pending(s)
    .map(([key, n]) => n + " " + names[key][Number(n !== 1)])
    .join(", ");
}

export function sessionActions({
  api,
  showMenu,
  closeMenu,
  refresh,
  notify,
  getData,
  getProject,
  submitForm,
  openCard,
  viewSessions,
}) {
  function menu(anchor) {
    showMenu(
      "New",
      '<div class="new-options"><button data-new-card>Decision card</button><button data-new-session>Session</button></div>',
      anchor,
    );
  }
  function card() {
    const data = getData(),
      scope = getProject(),
      projects = [...new Set([...data.sessions, ...data.tasks, ...data.cards].map((x) => x.project))].filter(
        Boolean,
      );
    showMenu(
      "New decision card",
      '<form id="new-card-form" class="edit-form"><label>Decision question<input name="title" maxlength="500" required autofocus placeholder="What needs a decision?"></label><label>Project<input name="project" list="new-projects" value="' +
        esc(scope || "Personal") +
        '" maxlength="160" required></label><datalist id="new-projects">' +
        options(projects) +
        '</datalist><label>Card owner<select name="owner" aria-label="Card owner"></select></label><details class="optional-fields"><summary>Choices and context</summary><label>Choices · one per line<textarea name="choices" rows="2"></textarea></label><label>Context<textarea name="body" maxlength="8000"></textarea></label></details>' +
        errors +
        '<button type="submit" class="primary">Create card</button></form>',
    );
    const form = body().querySelector("form");
    const owners = () => {
      const previous = form.owner.value;
      form.owner.innerHTML =
        option("", "Personal inbox") +
        data.sessions
          .filter((s) => !s.archivedAt && s.project === form.project.value)
          .map((s) => option(s.id, s.label + " · " + harnessName(s)))
          .join("");
      if ([...form.owner.options].some((o) => o.value === previous)) form.owner.value = previous;
    };
    owners();
    form.project.addEventListener("input", owners);
    const token = crypto.randomUUID();
    submitForm(form.id, async (v) => {
      const choices = v.choices
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean);
      if (choices.length > 6) throw Error("Use up to six choices.");
      const result = await api("/api/new", {
        title: v.title,
        body: v.body,
        owner: v.owner,
        project: v.project,
        options: choices,
        requestId: token,
      });
      closeMenu();
      await refresh(true);
      openCard(result.id);
    });
  }
  async function start() {
    showMenu("New session", '<p aria-busy="true" data-loading>Checking installed harnesses…</p>');
    const loading = body().firstElementChild;
    let cat;
    try {
      cat = await api("/api/session/options", {});
    } catch (e) {
      if (loading.isConnected) loading.textContent = e.message;
      return;
    }
    if (!loading.isConnected || !loading.closest("dialog").open) return;
    if (!cat.harnesses.length) {
      showMenu("New session", "<p>Install a supported harness on this computer to start a session.</p>");
      return;
    }
    const scope = getProject(),
      candidates = cat.projects.filter((p) => p.name === scope);
    const current = candidates.length === 1 ? candidates[0].folder : "";
    showMenu(
      "New session",
      '<form id="launch-form" class="edit-form"><label>First message<textarea name="prompt" placeholder="What should this session work on?" maxlength="12000" required autofocus></textarea></label><label>Harness<select name="harness" aria-label="Harness">' +
        cat.harnesses.map((h) => option(h, harnessName(h))).join("") +
        '</select></label><label>Project folder<input name="folder" list="launch-projects" value="' +
        esc(current) +
        '" placeholder="Choose or enter a folder" required></label><datalist id="launch-projects">' +
        cat.projects.map((p) => option(p.folder, p.name)).join("") +
        '</datalist><small data-launch-default hidden></small><details class="optional-fields"><summary>Model and thinking effort</summary><label data-provider>Provider<select name="provider" aria-label="Provider"></select></label><label>Model<input name="model" list="launch-models" placeholder="Harness default" maxlength="140"></label><datalist id="launch-models"></datalist><label data-effort>Thinking effort<select name="effort" aria-label="Thinking effort"></select></label></details>' +
        errors +
        '<button type="submit" class="primary"></button></form>',
    );
    const form = body().querySelector("form"),
      token = crypto.randomUUID();
    form.provider.innerHTML =
      option("", "Automatic") +
      Object.entries(cat.providers)
        .map(([id, v]) =>
          option(id, id === "claudeAgent" ? "Claude Code" : id === v.driver ? harnessName(id) : id),
        )
        .join("");
    function driver() {
      return cat.providers[form.provider.value]?.driver || form.provider.value;
    }
    function effort() {
      const h = form.harness.value,
        d = h === "t3" ? driver() : h;
      const kind = ["claudeAgent", "claude-code"].includes(d) ? "claude" : d;
      const levels =
        h === "t3" && !["codex", "claude"].includes(kind)
          ? []
          : (d === "codex" && cat.codexEfforts[form.model.value]) || cat.efforts[kind] || [];
      const prev = form.effort.value;
      form.effort.innerHTML = option("", "Harness default") + options(levels);
      if (levels.includes(prev)) form.effort.value = prev;
      form.querySelector("[data-effort]").hidden = !levels.length || (h === "t3" && !form.model.value);
    }
    function projectDefault() {
      const hint = form.querySelector("[data-launch-default]"),
        h = form.harness.value;
      const folder = form.folder.value.trim().replace(/\/+$/, "");
      const native = cat.t3Projects
        .filter((p) => folder === p.folder || folder.startsWith(p.folder + "/"))
        .sort((a, b) => b.folder.length - a.folder.length)[0];
      hint.hidden = h !== "t3" || !!form.provider.value || !native || native.hasDefault;
      hint.textContent = native?.lastUsed
        ? "Uses the last T3 Code model · " + native.lastUsed.model
        : "Choose a provider and model for this project's first session.";
      if (!hint.hidden && !native.lastUsed) form.querySelector("details").open = true;
    }
    function model() {
      const h = form.harness.value;
      form.model.value = "";
      form.effort.value = "";
      form.model.disabled = h === "t3" && !form.provider.value;
      form.querySelector("#launch-models").innerHTML = options(
        h === "t3" ? cat.providers[form.provider.value]?.models || [] : cat.models[h] || [],
      );
      effort();
      projectDefault();
    }
    function harness() {
      const h = form.harness.value;
      form.provider.value = "";
      form.querySelector("#launch-projects").innerHTML = (h === "t3" ? cat.t3Projects : cat.projects)
        .map((p) => option(p.folder, p.name))
        .join("");
      form.querySelector("[data-provider]").hidden = h !== "t3";
      form.querySelector('[type="submit"]').textContent = cat.demo
        ? "Create sample session"
        : h === "t3"
          ? "Start in T3 Code"
          : "Open " + harnessName(h) + " in Terminal";
      model();
    }
    harness();
    form.folder.oninput = projectDefault;
    form.harness.onchange = harness;
    form.provider.onchange = model;
    form.model.oninput = effort;
    submitForm(form.id, async (v) => {
      const match =
        cat.projects.find((p) => p.folder === v.folder && (!scope || p.name === scope)) ||
        cat.projects.find((p) => p.folder === v.folder);
      const project = scope || match?.name || "";
      const result = await api("/api/session/start", {
        requestId: token,
        harness: v.harness,
        folder: v.folder,
        project,
        prompt: v.prompt,
        provider: v.provider || "",
        model: v.model || "",
        effort: v.effort || "",
      });
      await refresh(true);
      if (!form.isConnected || !form.closest("dialog").open) return;
      if (result.state === "starting") {
        showMenu(
          "Session launch",
          "<p>The launch is in progress. Check the harness before starting another session.</p>",
        );
        return;
      }
      if (result.owner) {
        const s = getData().sessions.find((s) => s.id === result.owner);
        showMenu(
          cat.demo ? "Sample session created" : "Session started",
          '<div class="session-detail"><p>' +
            esc(s?.label || "Linked session") +
            "</p><p>" +
            esc(harnessName(v.harness)) +
            " · " +
            esc(s?.project || v.folder) +
            '</p><div class="session-actions">' +
            (s ? sessionLink(s) : "") +
            '<button data-session="' +
            esc(result.owner) +
            '">View on board</button></div></div>',
        );
      } else
        showMenu(
          "Terminal opened",
          '<div class="session-detail"><p>' +
            esc(harnessName(v.harness)) +
            " will open in " +
            esc(v.folder) +
            ". Enabled pickup links the new session on its first turn. You can also import it.</p><button data-import>Import sessions</button></div>",
        );
    });
  }
  async function archive(id, nativeOnly = false) {
    showMenu("Session archive", '<p data-loading aria-busy="true">Checking session…</p>');
    const loading = body().firstElementChild;
    let info;
    try {
      info = await api("/api/session/archive-info", { id });
    } catch (e) {
      if (loading.isConnected) loading.textContent = e.message;
      return;
    }
    if (!loading.isConnected || !loading.closest("dialog").open) return;
    const s = info.session,
      restore = !!s.archivedAt || nativeOnly,
      verb = restore ? "Restore" : "Archive",
      work = pendingText(s);
    const canNative = info.native && (restore ? !!s.nativeArchived : !work);
    if (nativeOnly && !canNative) {
      showMenu("Restore session", "<p>Open this session in its harness to restore it.</p>" + sessionLink(s));
      return;
    }
    showMenu(
      verb + " session",
      '<form id="archive-form" class="edit-form"><strong>' +
        esc(s.label) +
        "</strong><p>" +
        (nativeOnly
          ? "This session is active on the board. Restore it in " + esc(harnessName(s)) + " to resume work."
          : restore
            ? "Return this session to the active list."
            : "Move this session to Archived on the board. You can restore it later.") +
        "</p>" +
        (work && !restore
          ? "<small>Still on the board · " + esc(work) + ". Its owner can finish this work.</small>"
          : "") +
        (canNative && !nativeOnly
          ? '<label class="check-option"><input type="checkbox" name="native">Also ' +
            verb.toLowerCase() +
            " in " +
            esc(harnessName(info.native)) +
            "</label>"
          : "") +
        (canNative && info.native === "t3" && !restore
          ? "<small data-t3-effect hidden>A native archive blocks new messages to this thread until you restore it.</small>"
          : "") +
        (canNative && info.native === "t3" && !info.connected
          ? '<div data-connect hidden><button type="button" data-authorize>Connect T3 Code</button><small>Approve access in T3 Code, then return here.</small><button type="button" class="plain" data-check>Check connection</button></div>'
          : "") +
        errors +
        '<button type="submit" class="primary">' +
        verb +
        " on board</button></form>",
    );
    const form = body().querySelector("form"),
      choice = form.elements.namedItem("native"),
      submit = form.querySelector('[type="submit"]'),
      connect = form.querySelector("[data-connect]");
    function update() {
      const both = nativeOnly || !!choice?.checked;
      submit.textContent = nativeOnly
        ? "Restore in " + harnessName(s)
        : both
          ? verb + " in both"
          : verb + " on board";
      submit.disabled = both && info.native === "t3" && !info.connected;
      if (connect) connect.hidden = !both || info.connected;
      const effect = form.querySelector("[data-t3-effect]");
      if (effect) effect.hidden = !both;
    }
    if (choice) {
      choice.checked = restore && !!s.nativeArchived;
      choice.onchange = update;
    }
    if (connect) {
      const auth = connect.querySelector("button");
      auth.onclick = async () => {
        try {
          auth.disabled = true;
          const begun = await api("/api/t3/connect", {});
          const link = document.createElement("a");
          link.href = begun.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = "Continue in T3 Code";
          auth.replaceWith(link);
          link.click();
        } catch (e) {
          form.querySelector('[role="status"]').textContent = e.message;
          auth.disabled = false;
        }
      };
      const recheck = async () => {
        if (!form.isConnected || !form.closest("dialog").open) {
          window.removeEventListener("focus", recheck);
          return;
        }
        try {
          info.connected = (await api("/api/session/archive-info", { id })).connected;
          update();
        } catch (e) {
          form.querySelector('[role="status"]').textContent = e.message;
        }
      };
      connect.querySelector("[data-check]").onclick = recheck;
      window.addEventListener("focus", recheck);
      form
        .closest("dialog")
        .addEventListener("close", () => window.removeEventListener("focus", recheck), { once: true });
    }
    update();
    submitForm(form.id, async () => {
      await api("/api/session/archive", {
        id,
        action: restore ? "restore" : "archive",
        version: s.archiveVersion,
        native: nativeOnly || !!choice?.checked,
      });
      closeMenu();
      await refresh(true);
      viewSessions("active");
      notify(restore ? "Session restored." : "Session archived.");
    });
  }
  return { menu, card, start, archive };
}
