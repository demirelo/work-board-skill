import { esc, harnessName, icon, sessionChoices, sessionLink } from "./items.js";

// Directions come from the board in creation order. Compare activity as a reply can arrive later.
export function latestDirection(sessions, directions) {
  const owners = new Set(sessions.map((s) => s.id));
  let latest;
  let time = "";
  for (const d of directions) {
    const activity = d.repliedAt || d.receivedAt || d.createdAt;
    if (owners.has(d.owner) && activity >= time) {
      latest = d;
      time = activity;
    }
  }
  return latest;
}

function directionStep(s, d, demo) {
  const name = "“" + s.label + "”";
  if (d.reply)
    return {
      title: "Read the session’s reply",
      body: name + " replied. Open Directions to read the reply.",
      action: "Read reply",
    };
  if (d.receivedAt)
    return {
      title: "Your session picked up the direction",
      body:
        name +
        " acknowledged your request. Look under Directions for a reply or in Inbox for a decision card.",
      action: "View direction",
    };
  if (d.nativeDelivery === "unconfirmed")
    return {
      title: "Check delivery in T3 Code",
      body: "Open " + name + " in T3 Code. Check whether your message arrived before you send it again.",
      action: "View direction",
      open: true,
    };
  if (d.nativeDelivery === "sent")
    return {
      title: "T3 Code accepted your direction",
      body:
        "Follow the conversation in " +
        name +
        ". Replies the session posts to Work Board appear under Directions.",
      action: "View direction",
    };
  if (demo)
    return {
      title: "Your sample direction is on the board",
      body: "Open " + name + " to see the direction you queued.",
      action: "View direction",
    };
  if (!usesLocalPickup(s))
    return {
      title: "Give the session its local board instructions",
      body:
        "Copy the instructions for " +
        name +
        " into its chat on this computer. Then ask it to check its queued directions.",
      action: "Get instructions",
      setup: true,
    };
  return {
    title: "Ask the session to pick up your direction",
    body:
      "With pickup enabled, open " +
      name +
      " in " +
      harnessName(s) +
      " and send “Check the local Work Board.” Read its reply under Directions here.",
    action: "View direction",
    open: true,
  };
}

export function sessionGuide(sessions, direction, decision, demo) {
  let title, body, action;
  if (decision) {
    title = "Review a decision";
    body = decision.title;
    action = '<button class="primary" data-guide-card="' + esc(decision.id) + '">Review card</button>';
  } else if (direction) {
    const session = sessions.find((s) => s.id === direction.owner);
    const step = directionStep(session, direction, demo);
    title = step.title;
    body = step.body;
    action =
      (step.open && sessionLink(session, "Open " + harnessName(session))) ||
      '<button class="primary" ' +
        (step.setup ? "data-posting-help" : "data-session") +
        '="' +
        esc(session.id) +
        '">' +
        esc(step.action) +
        "</button>";
  } else {
    title = "Ask for a decision card";
    body =
      "Choose a session. You can edit the request before you send it. Read replies under the session name and decision cards in Inbox.";
    action = '<button class="primary" data-ask-session>Ask a session</button>';
  }
  return (
    '<aside class="session-guide" aria-label="Session guide"><div class="guide-copy"><h3>' +
    esc(title) +
    "</h3><p>" +
    esc(body) +
    '</p><button class="plain guide-help" data-posting-help>How sessions post here</button></div><div class="guide-action">' +
    action +
    '</div><button class="guide-hide" data-hide-guide aria-label="Hide session guide" title="Hide session guide">' +
    icon("close") +
    "</button></aside>"
  );
}

// Show the next action on the receipt too, while the session details are open.
export function pickupHint(session, direction, demo) {
  if (!direction || direction.reply || direction.receivedAt) return "";
  return '<p class="pickup-hint">' + esc(directionStep(session, direction, demo).body) + "</p>";
}

export function usesLocalPickup(s) {
  return (
    ["codex", "claude", "antigravity", "gemini"].includes(s.harness) &&
    /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(s.id) &&
    !s.url?.includes("hostId=") &&
    harnessName(s) !== "Claude Desktop"
  );
}

export function deliveryHelp(s, connections, demo) {
  if (!s) return "Choose a session to see how it will receive your request.";
  if (demo) return "Queue a sample direction on this board.";
  if (s.canSend) return "Send this request directly to the selected T3 Code thread.";
  const pickup = usesLocalPickup(s) && connections?.find((c) => c.harness === s.harness);
  const app = harnessName(s);
  if (pickup && !pickup.error && !pickup.disabled) {
    if (!pickup.configured)
      return (
        "Queue the request, then enable " +
        app +
        " in Pickup settings. Send a message in the original session to trigger pickup."
      );
    return (
      "Queue the request, then send a message in " +
      app +
      " so this session checks Work Board." +
      (s.harness === "codex" ? " Trust the Work Board hook in /hooks if prompted." : "")
    );
  }
  return usesLocalPickup(s)
    ? "Queue the request, then check Pickup settings and send a message in the original session."
    : "Queue the request, then open How sessions post here to copy the local posting instructions into this session.";
}

export function showPostingHelp({ sessions, demo, owner = "", api, showMenu }) {
  if (demo) {
    showMenu(
      "How sessions post here",
      "<p>The demo uses sample sessions. On your personal board, import a session and enable pickup in its app to receive decision cards in Inbox.</p>",
    );
    return;
  }
  const apps = [...new Set(sessions.filter(usesLocalPickup).map((s) => s.harness))];
  const direct = sessions.some((s) => s.canSend);
  const manual = sessions.some((s) => !usesLocalPickup(s) && !s.canSend);
  showMenu(
    "How sessions post here",
    '<div class="posting-help"><p>New decision questions go to this local Inbox. Each session gets the address of this board and its own session ID.</p>' +
      (apps.length
        ? "<section><h3>" +
          esc(apps.map(harnessName).join(" · ")) +
          "</h3><p data-pickup-summary>Check Pickup settings for these apps.</p><p>Send a normal message in a linked session. Select the session name on this board. <strong>Pickup checked</strong> confirms that the hook ran.</p></section>"
        : "") +
      (direct
        ? "<section><h3>T3 Code</h3><p>Choose <strong>Send direction</strong> beside the thread, then <strong>Send to T3 Code</strong>. That message tells the thread where to post future decisions.</p></section>"
        : "") +
      (manual
        ? "<p>For a session with manual pickup, paste its instructions into the original chat. The session needs access to this computer’s board files.</p>"
        : "") +
      '<details class="posting-manual"><summary>Get instructions for one session</summary><label>Session<select name="setup-owner">' +
      '<option value="">Choose a session</option>' +
      Object.entries(sessionChoices(sessions))
        .map(([id, label]) => '<option value="' + esc(id) + '">' + esc(label) + "</option>")
        .join("") +
      '</select></label><textarea readonly rows="5" aria-label="Local posting instructions" hidden></textarea><button data-copy-setup hidden>Copy instructions</button><small role="status"></small></details></div>',
  );
  const panel = document.querySelector("#menu-body .posting-help");
  if (apps.length)
    api("/api/import/pickup", {})
      .then(({ connections }) => {
        if (!panel.isConnected) return;
        const on = apps.filter((h) =>
          connections.some((c) => c.harness === h && c.configured && !c.disabled && !c.error),
        );
        const off = apps.filter((h) => !on.includes(h));
        panel.querySelector("[data-pickup-summary]").textContent = [
          on.length && "Pickup is configured for " + on.map(harnessName).join(", ") + ".",
          off.length && "Open Pickup settings to set up " + off.map(harnessName).join(", ") + ".",
          on.includes("codex") && "Review and trust the Work Board hook in Codex /hooks.",
        ]
          .filter(Boolean)
          .join(" ");
      })
      .catch(() => {});
  const details = panel.querySelector("details");
  const select = details.querySelector("select");
  const value = details.querySelector("textarea");
  const button = details.querySelector("button");
  const status = details.querySelector('[role="status"]');
  select.value = owner || (sessions.length === 1 ? sessions[0].id : "");
  async function load() {
    const id = select.value;
    value.hidden = button.hidden = true;
    value.value = "";
    status.textContent = "";
    if (!id) return;
    status.textContent = "Reading instructions…";
    try {
      const result = await api("/api/session/instructions", { owner: id });
      if (!panel.isConnected || select.value !== id) return;
      value.value = result.instructions;
      value.hidden = button.hidden = false;
      status.textContent = "Paste these instructions into the selected session on this computer.";
    } catch (err) {
      if (select.value === id) status.textContent = err.message;
    }
  }
  select.onchange = load;
  details.ontoggle = () => {
    if (details.open) load();
  };
  if (owner) details.open = true;
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(value.value);
      status.textContent = "Copied. Paste the instructions into the selected session.";
    } catch {
      value.focus();
      value.select();
      status.textContent = "Copy the selected text, then paste it into the session.";
    }
  };
}
