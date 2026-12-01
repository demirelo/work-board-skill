import { dateLabel, esc, harnessName, icon } from "./items.js";

const nameOf = (h) => (h === "gemini" ? "Gemini CLI" : harnessName(h));
const selectable = (s, includeLinked = false) =>
  !s.conflict && !s.archived && (!s.linked || (includeLinked && !!s.folder));
const groupKey = (s) => s.folder || "";
const currentT3 = (s) => ["Active in T3 Code", "Pinned in T3 Code"].includes(s.t3Section);

function suggestedSelection(sessions) {
  const choices = sessions.filter((s) => selectable(s));
  const open = choices.filter((s) => s.active || currentT3(s));
  if (open.length) return new Set(open.map((s) => s.key));
  const projects = new Set(),
    keys = new Set();
  for (const s of choices) {
    if (projects.has(groupKey(s))) continue;
    projects.add(groupKey(s));
    keys.add(s.key);
    if (keys.size === 3) break;
  }
  return keys;
}

export function makeImporter({ api, showMenu, closeMenu, refresh, openSessions }) {
  const body = document.getElementById("menu-body");
  function openPage(title, html) {
    showMenu(title, '<div class="import-flow">' + html + "</div>");
    return body.firstElementChild;
  }
  function showError(container, error) {
    const node = container.querySelector('[role="alert"]');
    if (node) node.textContent = error.message;
  }
  function waiting(title, text) {
    return openPage(title, '<p class="import-loading" aria-busy="true" role="status">' + esc(text) + "</p>");
  }

  async function open(demo = false, initialHarness = "", includeHistory = false, previous = []) {
    const loader = waiting("Import sessions", "Looking for local sessions…");
    try {
      const preview = await api("/api/import/preview", { includeT3History: includeHistory });
      if (!loader.isConnected || !body.closest("dialog").open) return;
      picker(preview, demo, initialHarness, includeHistory, previous);
    } catch (err) {
      if (!loader.isConnected) return;
      loader.innerHTML =
        '<p role="alert"></p><div class="import-actions"><button data-link>Link manually</button><button data-import>Try again</button></div>';
      showError(loader, err);
    }
  }

  function picker(preview, demo, initialHarness, includeHistory, previous) {
    const all = preview.sessions,
      selected = new Set(previous.filter((k) => all.some((s) => s.key === k)));
    const available = preview.sources.filter((s) => s.status === "available");
    const unreadable = preview.sources
      .filter((s) => s.status === "unavailable")
      .map((s) => nameOf(s.harness));
    const filters = available
      .map((s) => '<option value="' + esc(s.harness) + '">' + esc(nameOf(s.harness)) + "</option>")
      .join("");
    const panel = openPage(
      "Import sessions",
      '<p class="import-intro">' +
        (demo
          ? "Explore sample sessions in this demo."
          : "Choose sessions from this computer. Their conversations stay in the original app.") +
        "</p>" +
        (all.length
          ? '<div class="import-filters"><input type="search" placeholder="Search sessions or projects" aria-label="Search sessions or projects" autofocus><select aria-label="Harness"><option value="">All harnesses</option>' +
            filters +
            '</select><select aria-label="Session activity"><option value="">Current and recent</option><option value="open">Open now</option></select></div>'
          : "") +
        (all.length
          ? '<div class="import-selection"><span role="status" data-selection></span><button type="button" class="plain" data-suggest></button></div>'
          : "") +
        (available.some((s) => s.harness === "t3")
          ? '<button type="button" class="plain import-history" data-t3-history></button>'
          : "") +
        '<div class="import-results" aria-label="Sessions by project"></div>' +
        (unreadable.length
          ? '<p class="import-note">Could not read the local index for ' +
            esc(unreadable.join(", ")) +
            ".</p>"
          : "") +
        (all.length
          ? '<label class="import-follow"><input type="checkbox" name="follow"' +
            (all.some((s) => !s.conflict && !s.archived && s.folder) ? "" : " disabled") +
            "><span>Follow these project folders<small>Link new or resumed sessions. T3 Code updates while the board is open. Other harnesses use session pickup.</small></span></label>"
          : "") +
        '<p role="alert"></p><div class="import-actions"><button class="plain" data-link>Link manually</button><button class="primary" data-apply>Import selected</button></div>',
    );
    const list = panel.querySelector(".import-results"),
      submit = panel.querySelector("[data-apply]");
    const [search, harness, activity] = panel.querySelectorAll(
      ".import-filters input,.import-filters select",
    );
    if (harness && available.some((source) => source.harness === initialHarness))
      harness.value = initialHarness;
    if (!all.length) {
      submit.hidden = true;
      const retry = document.createElement("button");
      retry.dataset.import = "";
      retry.textContent = "Scan again";
      submit.after(retry);
    }
    const history = panel.querySelector("[data-t3-history]");
    if (history) {
      history.textContent = includeHistory
        ? "Hide settled and migrated T3 history"
        : "Show recent T3 history";
      history.onclick = () => open(demo, "t3", !includeHistory, [...selected]);
    }
    const follow = panel.querySelector("[name=follow]");
    const expanded = new Set();
    const pageSize = 6;
    const suggest = panel.querySelector("[data-suggest]");
    let visible = [],
      groups = [];
    if (suggest)
      suggest.onclick = () => {
        if (selected.size) selected.clear();
        else for (const key of suggestedSelection(visible)) selected.add(key);
        draw();
      };
    function buttons() {
      submit.disabled = !selected.size;
      if (suggest) {
        const suggested = suggestedSelection(visible);
        const hidden = selected.size - visible.filter((s) => selected.has(s.key)).length;
        const status = selected.size
          ? selected.size + " selected" + (hidden ? " · " + hidden + " outside this filter" : "")
          : harness?.value === "t3" && !includeHistory
            ? visible.length + (visible.length === 1 ? " current thread" : " current threads")
            : visible.length + (visible.length === 1 ? " session" : " sessions");
        panel.querySelector("[data-selection]").textContent = status;
        const kind = visible.some((s) => currentT3(s) && selectable(s))
          ? "current"
          : visible.some((s) => s.active && selectable(s))
            ? "open"
            : "recent";
        suggest.textContent = selected.size
          ? "Clear selection"
          : "Select " + suggested.size + " " + kind + (suggested.size === 1 ? " session" : " sessions");
        suggest.hidden = !selected.size && !suggested.size;
      }
      submit.textContent =
        "Import " +
        (selected.size ? selected.size + (selected.size === 1 ? " session" : " sessions") : "selected");
      if (selected.size && [...selected].every((k) => all.find((s) => s.key === k)?.linked))
        submit.textContent = "Follow selected folders";
      for (const input of list.querySelectorAll("[data-group]")) {
        const eligible = groups[Number(input.dataset.group)][1].filter((s) => selectable(s, follow?.checked));
        const n = eligible.filter((s) => selected.has(s.key)).length;
        input.checked = !!n && n === eligible.length;
        input.indeterminate = !!n && n !== eligible.length;
        input.disabled = !eligible.length;
      }
    }
    function draw() {
      if (history) history.hidden = !!harness && harness.value !== "t3";
      if (activity) {
        activity.hidden = harness?.value === "t3";
        if (activity.hidden) activity.value = "";
      }
      const query = search?.value.trim().toLowerCase() || "";
      visible = all.filter(
        (s) =>
          (!harness?.value || s.harness === harness.value) &&
          (!activity?.value || s.active) &&
          (!query ||
            [s.label, s.project, s.folder, s.id, nameOf(s.harness)].some((v) =>
              v.toLowerCase().includes(query),
            )),
      );
      const byProject = new Map();
      for (const s of visible) {
        const k = groupKey(s);
        if (!byProject.has(k)) byProject.set(k, []);
        byProject.get(k).push(s);
      }
      groups = [...byProject.entries()];
      list.innerHTML =
        groups
          .map(
            ([path, entries], i) =>
              '<section class="import-project"><div class="import-project-head"><label><input type="checkbox" data-group="' +
              i +
              '" aria-label="Select sessions in ' +
              esc(path || entries[0].project) +
              '"><strong>' +
              esc(entries[0].project) +
              '</strong></label><span title="' +
              esc(path) +
              '">' +
              esc(path) +
              "</span></div>" +
              (query || expanded.has(path) ? entries : entries.slice(0, pageSize))
                .map((s) => {
                  const status = s.conflict
                    ? "ID in use"
                    : s.archived
                      ? "Archived"
                      : s.linked
                        ? "Linked"
                        : s.active
                          ? "Open now"
                          : s.t3Section || dateLabel(s.observedAt);
                  return (
                    '<label class="import-row"><input type="checkbox" data-key="' +
                    esc(s.key) +
                    '" aria-label="' +
                    esc(s.label) +
                    '"' +
                    (selected.has(s.key) ? " checked" : "") +
                    (selectable(s, follow?.checked) ? "" : " disabled") +
                    '><span class="import-name" title="' +
                    esc(s.label) +
                    '">' +
                    esc(s.label) +
                    "</span><small>" +
                    esc(nameOf(s.harness)) +
                    '</small><small class="import-when"' +
                    (s.active ? " data-active" : "") +
                    ">" +
                    esc(status) +
                    "</small></label>"
                  );
                })
                .join("") +
              (!query && entries.length > pageSize
                ? '<button class="plain import-more" data-more="' +
                  i +
                  '" aria-expanded="' +
                  expanded.has(path) +
                  '">' +
                  (expanded.has(path)
                    ? "Show fewer sessions"
                    : "Show " + (entries.length - pageSize) + " more sessions") +
                  "</button>"
                : "") +
              "</section>",
          )
          .join("") ||
        '<div class="import-empty"><strong>' +
          (all.length ? "No matching sessions" : "No recent sessions found") +
          "</strong><p>" +
          (all.length
            ? "Try another search or filter."
            : "Open a session in Codex, Claude Code, T3 Code, Antigravity, or Gemini CLI and scan again.") +
          "</p></div>";
      buttons();
    }
    follow?.addEventListener("change", () => {
      if (!follow.checked) for (const s of all) if (s.linked) selected.delete(s.key);
      draw();
    });
    search?.addEventListener("input", draw);
    harness?.addEventListener("change", draw);
    activity?.addEventListener("change", draw);
    list.addEventListener("click", (e) => {
      const b = e.target.closest("[data-more]");
      if (!b) return;
      const k = groups[Number(b.dataset.more)][0];
      if (expanded.has(k)) expanded.delete(k);
      else expanded.add(k);
      draw();
      list.querySelector('[data-more="' + b.dataset.more + '"]')?.focus({ preventScroll: true });
    });
    list.addEventListener("change", (e) => {
      const field = e.target;
      if (field.hasAttribute("data-key")) {
        if (field.checked) selected.add(field.dataset.key);
        else selected.delete(field.dataset.key);
      } else if (field.hasAttribute("data-group")) {
        for (const s of groups[Number(field.dataset.group)][1].filter((s) =>
          selectable(s, follow?.checked),
        )) {
          if (field.checked) selected.add(s.key);
          else selected.delete(s.key);
        }
        for (const item of list.querySelectorAll("[data-key]")) item.checked = selected.has(item.dataset.key);
      }
      buttons();
    });
    submit.onclick = async () => {
      if (!selected.size) return;
      submit.disabled = true;
      const target = document.createElement("span");
      panel.append(target);
      try {
        const result = await api("/api/import/apply", {
          token: preview.token,
          keys: [...selected],
          follow: !!follow?.checked,
        });
        result.projects = [...new Set(all.filter((s) => selected.has(s.key)).map((s) => s.project))];
        await refresh(true);
        if (target.isConnected && body.closest("dialog").open) await settings(result);
      } catch (err) {
        if (!target.isConnected) return;
        showError(panel, err);
        if (!panel.querySelector("[data-import]")) {
          const again = document.createElement("button");
          again.dataset.import = "";
          again.textContent = "Scan again";
          panel.querySelector(".import-actions").prepend(again);
        }
        buttons();
      } finally {
        target.remove();
      }
    };
    draw();
  }

  async function settings(result) {
    const loader = waiting("Session pickup", "Reading pickup settings…");
    try {
      const info = await api("/api/import/pickup", {});
      if (loader.isConnected && body.closest("dialog").open) connections(info, result);
    } catch (err) {
      if (loader.isConnected) {
        loader.innerHTML = '<p role="alert"></p><button data-pickup>Try again</button>';
        showError(loader, err);
      }
    }
  }

  function connections(info, result) {
    const imported = result && result.added + result.existing;
    const intro = imported ? imported + (imported === 1 ? " session linked." : " sessions linked.") : "";
    const ordered = result
      ? info.connections.filter((c) => result.harnesses.includes(c.harness))
      : info.connections;
    const panel = openPage(
      "Session pickup",
      (intro ? '<p class="import-receipt" role="status">' + icon("check") + esc(intro) + "</p>" : "") +
        '<p class="import-intro">' +
        (info.demo
          ? "The demo uses sample sessions. Open a personal board to enable pickup."
          : result?.harnesses.includes("t3") && result.harnesses.length === 1
            ? "Open Sessions to ask a T3 Code thread for a decision card."
            : "Enable pickup for each app you use. When you send a message in a linked session, it can check Work Board for requests.") +
        "</p>" +
        ordered
          .map(
            (c) =>
              '<div class="pickup-row"><div><strong>' +
              esc(nameOf(c.harness)) +
              "</strong><small>" +
              esc(c.file) +
              "</small>" +
              (c.error || c.disabled
                ? "<small>" + esc(c.error || "Hooks are disabled in this harness.") + "</small>"
                : "") +
              (c.configured
                ? "<small>" +
                  (c.harness === "codex"
                    ? "Configured · Review and trust this hook in /hooks."
                    : "Configured · Reopen the session if the harness asks to reload.") +
                  "</small>"
                : "") +
              '</div><button data-toggle="' +
              esc(c.harness) +
              '" aria-label="' +
              (c.configured ? "Disable " : "Enable ") +
              esc(nameOf(c.harness)) +
              ' pickup"' +
              (c.error || (!c.configured && c.disabled) ? " disabled" : "") +
              ">" +
              (c.configured ? "Disable" : "Enable") +
              "</button></div>",
          )
          .join("") +
        (info.folders.length
          ? '<details class="followed"><summary>Followed folders (' +
            info.folders.length +
            ")</summary>" +
            info.folders
              .map(
                (f, i) =>
                  '<div class="pickup-row"><div><strong>' +
                  esc(f.project) +
                  "</strong><small>" +
                  esc(nameOf(f.harness)) +
                  " · " +
                  esc(f.folder) +
                  '</small></div><button data-unfollow="' +
                  i +
                  '">Stop following</button></div>',
              )
              .join("") +
            "</details>"
          : "") +
        (imported && !info.demo
          ? '<p class="import-note">Select <strong>View linked sessions</strong> to ask for a decision card.</p>'
          : "") +
        '<p role="alert"></p><div class="import-actions"><button class="plain" data-import>Import sessions</button><button class="primary" data-finish>' +
        (imported ? "View linked sessions" : "Done") +
        "</button></div>",
    );
    panel.onclick = async (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.hasAttribute("data-finish")) {
        closeMenu();
        if (imported) openSessions(result.projects);
        return;
      }
      if (!b.hasAttribute("data-toggle") && !b.hasAttribute("data-unfollow")) return;
      const buttons = panel.querySelectorAll("[data-toggle],[data-unfollow]");
      const enabled = [...buttons].filter((button) => !button.disabled);
      enabled.forEach((button) => {
        button.disabled = true;
      });
      try {
        let updated;
        if (b.dataset.toggle) {
          const c = info.connections.find((c) => c.harness === b.dataset.toggle);
          updated = await api("/api/import/pickup", { harness: c.harness, enabled: !c.configured });
        } else {
          const { harness, folder } = info.folders[Number(b.dataset.unfollow)];
          await api("/api/import/unfollow", { harness, folder });
          updated = await api("/api/import/pickup", {});
        }
        if (!panel.isConnected || !body.closest("dialog").open) return;
        connections(updated, result);
        body.querySelector('[data-toggle="' + (b.dataset.toggle || "") + '"]')?.focus();
      } catch (err) {
        showError(panel, err);
        enabled.forEach((button) => {
          button.disabled = false;
        });
      }
    };
  }
  return { open, settings };
}
