import { esc, icon, stages, priority, progressMark, dateLabel, harnessName, sessionAction } from "./items.js";
import { readyToArchive } from "./session-actions.js";

const $ = (id) => document.getElementById(id);
const options = (values, selected) =>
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
    .join("");
const formEnd = '<div class="form-end"><button class="primary" type="submit">Save changes</button></div>';

export class ItemDrawer {
  constructor({ mutate, close, space }) {
    Object.assign(this, { mutate, closeRoute: close, space });
    this.dialog = $("item-drawer");
    this.body = $("drawer-body");
    this.id = "";
    this.tab = "";
    this.stamp = "";
    this.dirty = false;
    this.sending = false;
    $("close-drawer").onclick = () => this.closeRoute();
    this.dialog.oncancel = (e) => {
      e.preventDefault();
      this.closeRoute();
    };
    this.dialog.addEventListener("click", (e) => {
      if (e.target === this.dialog && e.clientX < this.dialog.getBoundingClientRect().left) this.closeRoute();
      const tab = e.target.closest("[data-tab]");
      if (tab) {
        this.tab = tab.dataset.tab;
        this.dirty = false;
        this.stamp = "";
        this.render(this.item);
      }
      if (e.target.closest("[data-reload-item]")) {
        this.dirty = false;
        this.stamp = "";
        this.render(this.item);
      }
    });
    $("save-item").onclick = () => this.change("save", { saved: !this.item.saved });
    this.body.addEventListener("input", () => {
      this.dirty = true;
    });
    this.body.addEventListener("change", (e) => {
      if (e.target.dataset.part)
        this.change("toggle", { subtask: e.target.dataset.part, done: e.target.checked });
    });
    this.body.addEventListener("submit", (e) => {
      e.preventDefault();
      const form = e.target,
        values = Object.fromEntries(new FormData(form));
      if (form.dataset.form === "fields") {
        if ("effort" in values) values.effort = values.effort ? Number(values.effort) : null;
        this.change("fields", { fields: values }, form);
      } else if (values.text?.trim()) this.change(form.dataset.form, { text: values.text.trim() }, form);
    });
  }
  async change(action, params, form = null) {
    if (this.sending) return;
    const item = this.item,
      version = form ? Number(form.dataset.version) : item.version;
    this.sending = true;
    try {
      await this.mutate({ id: item.id, version, action, ...params });
      if (this.id === item.id) {
        this.dirty = false;
        this.stamp = "";
        this.render(this.item);
      }
    } catch (error) {
      $("drawer-error").hidden = false;
      $("drawer-error").innerHTML = esc(error.message) + " <button data-reload-item>Load latest</button>";
      if (action === "toggle") {
        this.dirty = false;
        this.stamp = "";
        this.render(this.item, true);
      }
    } finally {
      this.sending = false;
    }
  }
  hide() {
    if (this.dialog.open) this.dialog.close();
    this.body.replaceChildren();
    this.id = "";
    this.stamp = "";
    this.dirty = false;
  }
  render(item, keepError = false) {
    if (!item) {
      this.hide();
      return;
    }
    const fresh = this.id !== item.id;
    if (fresh) {
      this.dirty = false;
      this.tab = item.card ? "decision" : "details";
      this.id = item.id;
      this.stamp = "";
    }
    this.item = item;
    const dialog = this.dialog;
    if (!dialog.open) {
      dialog.showModal();
      $("close-drawer").focus({ preventScroll: true });
    }
    $("item-project").textContent = item.project;
    $("item-kind").textContent = item.card
      ? "Decision · " + ({ now: "Now", today: "Today", later: "Later" }[item.priority] || "Today")
      : "Task";
    $("item-title").textContent = item.title;
    const save = $("save-item");
    save.setAttribute("aria-label", item.saved ? "Remove from Saved" : "Save item");
    save.setAttribute("aria-pressed", String(item.saved));
    save.innerHTML = icon(item.saved ? "bookmark" : "bookmark_border");
    const session = item.session;
    $("item-info").innerHTML =
      "<span>" +
      progressMark(item.stage) +
      esc(stages[item.stage]) +
      "</span>" +
      (item.card
        ? '<span class="owner" title="' +
          esc(item.card.sessionId) +
          '">' +
          icon("layers") +
          esc(
            session
              ? harnessName(session) + " · " + session.label
              : (item.card.session && item.card.session !== item.card.sessionId
                  ? item.card.session + " · "
                  : "") + "Session not linked",
          ) +
          "</span>"
        : "") +
      (session
        ? sessionAction(session)
        : item.card?.sessionId
          ? '<button class="copy-session" data-copy="' +
            esc(item.card.sessionId) +
            '" title="Copy the pickup ID for this unlinked session">Copy session ID</button>'
          : "");
    if (session && item.stage === "done" && readyToArchive(session)) {
      const button = document.createElement("button");
      button.dataset.archive = session.id;
      button.textContent = "Archive session";
      $("item-info").append(button);
    }
    const tabs = {
      ...(item.card ? { decision: "Decision" } : {}),
      details: "Details",
      subtasks: "Subtasks",
      comments: "Comments",
      activity: "Activity",
    };
    $("drawer-tabs").innerHTML = Object.entries(tabs)
      .map(
        ([key, title]) =>
          '<button data-tab="' +
          key +
          '" aria-pressed="' +
          (key === this.tab) +
          '">' +
          title +
          ((key === "comments" || key === "subtasks") && item[key].length
            ? " <small>" + item[key].length + "</small>"
            : "") +
          "</button>",
      )
      .join("");
    const stamp =
      this.tab +
      "|" +
      item.id +
      "|" +
      (this.tab === "decision" ? "" : item.version + "|" + (item.card?.version || 0));
    if (
      this.stamp === stamp ||
      (!fresh && this.dirty && this.body.querySelector("form") && this.stamp.startsWith(this.tab + "|"))
    )
      return;
    this.stamp = stamp;
    if (!keepError) $("drawer-error").hidden = true;
    if (this.tab === "decision") {
      const url = new URL("/review", location.href);
      url.searchParams.set("embed", "card");
      url.searchParams.set("space", this.space);
      url.hash = item.card.view + "/" + encodeURIComponent(item.id);
      const frame = document.createElement("iframe");
      frame.src = url;
      frame.title = "Decision review";
      frame.className = "decision-frame";
      this.body.replaceChildren(frame);
    } else if (this.tab === "details") {
      const field = (title, name, type, value, extra = "") =>
        "<label>" +
        title +
        '<input name="' +
        name +
        '" type="' +
        type +
        '" value="' +
        esc(value) +
        '" ' +
        extra +
        "></label>";
      let html = '<form data-form="fields" data-version="' + item.version + '" class="edit-form">';
      if (!item.card)
        html +=
          field("Title", "title", "text", item.title, 'required maxlength="500"') +
          '<label>Description<textarea name="description" maxlength="8000">' +
          esc(item.description) +
          "</textarea></label>";
      html += '<div class="field-grid">';
      if (!item.card)
        html +=
          field("Project", "project", "text", item.project, 'required maxlength="160"') +
          '<label>Priority<select name="priority">' +
          options(priority, item.priority) +
          "</select></label>";
      if (!item.card || item.card.view === "inbox")
        html +=
          '<label>Status<select name="stage">' +
          options(item.card ? { todo: stages.todo, doing: stages.doing } : stages, item.stage) +
          "</select></label>";
      html +=
        field("Assignee", "assignee", "text", item.assignee, 'maxlength="160"') +
        field("Due date", "due", "date", item.due) +
        field("Estimate (minutes)", "effort", "number", item.effort, 'min="1" max="100000"');
      this.body.innerHTML = html + "</div>" + formEnd + "</form>";
    } else if (this.tab === "subtasks") {
      this.body.innerHTML =
        (item.subtasks.length
          ? '<ul class="checklist">' +
            item.subtasks
              .map(
                (s) =>
                  '<li><label><input type="checkbox" data-part="' +
                  esc(s.id) +
                  '" ' +
                  (s.done ? "checked" : "") +
                  "><span>" +
                  esc(s.text) +
                  "</span></label></li>",
              )
              .join("") +
            "</ul>"
          : '<p class="drawer-empty">No subtasks yet.</p>') +
        '<form data-form="subtask" data-version="' +
        item.version +
        '" class="inline-form"><input name="text" aria-label="Subtask title" placeholder="Add a subtask" required maxlength="500"><button type="submit">Add</button></form>';
    } else if (this.tab === "comments") {
      this.body.innerHTML =
        (item.comments.length
          ? '<ol class="comments">' +
            item.comments
              .map(
                (c) =>
                  "<li><b>" +
                  esc(c.author) +
                  "</b> <time>" +
                  esc(dateLabel(c.at, true)) +
                  "</time><p>" +
                  esc(c.text) +
                  "</p></li>",
              )
              .join("") +
            "</ol>"
          : '<p class="drawer-empty">No comments yet.</p>') +
        '<form data-form="comment" data-version="' +
        item.version +
        '" class="edit-form"><label>Comment<textarea name="text" placeholder="Add a comment. Use @me for a mention." required maxlength="4000"></textarea></label><div class="form-end"><button type="submit" class="primary">Add comment</button></div></form>';
    } else {
      const entries = [...item.activity];
      if (item.card) {
        entries.push({ text: "Decision requested", at: item.card.askedAt });
        if (item.card.answeredAt)
          entries.push({ text: "Decision recorded · " + (item.card.answer || ""), at: item.card.answeredAt });
        for (const q of item.card.questions || []) {
          entries.push({ text: "Asked a card question", at: q.askedAt });
          if (q.answeredAt) entries.push({ text: "Received a card reply", at: q.answeredAt });
        }
      }
      entries.sort((a, b) => (b.at || "").localeCompare(a.at || ""));
      this.body.innerHTML =
        '<ol class="activity">' +
        entries
          .map(
            (a) => "<li><span>" + esc(a.text) + "</span><time>" + esc(dateLabel(a.at, true)) + "</time></li>",
          )
          .join("") +
        "</ol>";
    }
  }
}
