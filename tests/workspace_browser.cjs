const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");

module.exports = async function workspaceBrowser(browser, url, cli) {
  const project = "Workspace QA",
    owner = randomUUID(),
    terminal = "local-review";
  for (const [id, harness, label] of [
    [owner, "codex", "Checkout"],
    [terminal, "claude", "Release"],
  ]) {
    cli(["session", id, "--harness", harness, "--label", label, "--project", project]);
  }
  function post(id, title, name, priority = "today") {
    return cli(
      ["ingest", "--owner", id, "--project", project],
      JSON.stringify({ source: "Test", eventId: name, title, priority, options: ["Approve", "Revise"] }),
    ).ids[0];
  }
  const linked = post(owner, "Review checkout?", "linked", "now");
  post(terminal, "Review release?", "fallback");
  post("unknown", "Review timing?", "unlinked");
  const ctx = await browser.newContext({
    viewport: { width: 1260, height: 850 },
    permissions: ["clipboard-read", "clipboard-write"],
  });
  const page = await ctx.newPage(),
    errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  const launch = (name, options = {}) => page.getByRole("button", { name, exact: true, ...options });
  const drawer = page.locator("#item-drawer"),
    menu = page.locator("#menu-dialog");
  const frame = page.frameLocator(".decision-frame");
  const start = url + "/?project=" + encodeURIComponent(project) + "#inbox";
  const row = (title) => page.locator(".inbox-row").filter({ hasText: title });
  async function closeDrawer() {
    await launch("Close details").click();
    await drawer.waitFor({ state: "hidden" });
  }
  async function tab(name) {
    await drawer.getByRole("button", { name: new RegExp("^" + name) }).click();
  }
  async function state() {
    return (await page.request.get(url + "/api/state")).json();
  }
  try {
    await page.goto(start);
    await page.locator(".inbox-row").first().waitFor();
    assert.equal(await page.locator(".inbox-row").count(), 3);
    assert.equal(await page.locator("#scope-name").innerText(), project);
    const exact = "codex://threads/" + owner;
    assert.equal(await row("Review checkout?").getByRole("link").getAttribute("href"), exact);
    assert.equal(await row("Review checkout?").getByRole("button", { name: "Copy session ID" }).count(), 0);
    await row("Review release?").getByRole("button", { name: "Copy session ID" }).click();
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), terminal);
    assert.equal(await row("Review timing?").locator("a,button.copy-session").count(), 0);
    assert.equal(await drawer.isVisible(), false);
    await row("Review timing?").getByRole("button").click();
    await drawer.locator(".owner").filter({ hasText: "Session not linked" }).waitFor();
    await closeDrawer();
    await launch("Review next").click();
    assert.equal(await drawer.getByRole("link").getAttribute("href"), exact);
    assert.equal(await drawer.getByRole("button", { name: "Send direction" }).count(), 0);
    await frame.getByRole("button", { name: "Ask a question", exact: true }).click();
    await frame.getByLabel("Your question").fill("Does this affect mobile?");
    await frame.getByRole("button", { name: "Ask card owner" }).click();
    await frame.getByText("Question queued for Checkout’s next check.").waitFor();
    const card = (await state()).cards.find((c) => c.id === linked);
    assert.equal(card.status, "open");
    assert.equal(card.questions.length, 1);
    assert.equal(card.questions[0].engine, "owner");
    await frame.getByLabel("Your question").fill("Unsent follow-up");
    await frame.getByLabel("Your question").press("Escape");
    await frame.getByLabel("Your question").waitFor({ state: "hidden" });
    await frame.getByLabel("Your answer", { exact: true }).press("Escape");
    await drawer.waitFor({ state: "hidden" });
    assert.equal(await page.evaluate(() => document.activeElement.id), "next-decision");
    await row("Review checkout?").getByText("Waiting for Checkout", { exact: true }).waitFor();
    cli(["reply", card.questions[0].id, "--owner", owner, "--text", "Only the mobile checkout changes."]);
    await row("Review checkout?")
      .getByText("Reply from Checkout", { exact: true })
      .waitFor({ timeout: 8000 });
    await launch("Review next").click();
    await frame.getByRole("button", { name: "View conversation (1)" }).click();
    await frame.getByLabel("Your question").waitFor();
    assert.equal(await frame.getByLabel("Your question").inputValue(), "Unsent follow-up");
    await frame.getByText("Only the mobile checkout changes.", { exact: true }).waitFor();
    assert.equal((await state()).cards.find((c) => c.id === linked).status, "open");
    await launch("Close details").press("2");
    const comment = "Keep the current checkout open until the mobile build passes.";
    const commentBox = frame.getByLabel("Comment (optional)");
    await commentBox.fill(comment);
    assert.equal((await state()).cards.find((c) => c.id === linked).status, "open");
    await page.reload();
    await frame.getByRole("button", { name: "Change choice" }).click();
    await frame.getByRole("button", { name: "Approve", exact: true }).click();
    assert.equal(await commentBox.inputValue(), comment);
    await page.setViewportSize({ width: 390, height: 780 });
    await page.emulateMedia({ colorScheme: "dark" });
    await frame.getByRole("button", { name: "Confirm choice" }).click();
    const undo = frame.getByRole("button", { name: "Undo decision", exact: true });
    await undo.waitFor();
    await frame.getByText(comment, { exact: true }).waitFor();
    await frame.getByText(/after the 30-second Undo window/).waitFor();
    assert.equal(await frame.getByRole("button", { name: "Undo", exact: true }).count(), 0);
    await undo.scrollIntoViewIfNeeded();
    assert.ok(
      await undo.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return (
          document.documentElement.scrollWidth <= innerWidth &&
          el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
        );
      }),
    );
    const answered = (await state()).cards.find((c) => c.id === linked);
    assert.equal(answered.answer, "Approve");
    assert.equal(answered.note, comment);
    assert.equal(answered.handoff.answer, "Approve");
    assert.equal(answered.handoff.note, comment);
    await undo.click();
    await page.setViewportSize({ width: 1260, height: 850 });
    await page.emulateMedia({ colorScheme: "light" });
    await frame.getByRole("button", { name: "Revise", exact: true }).waitFor();
    await closeDrawer();
    await launch("All work").click();
    for (const display of ["List", "Table", "Board"]) {
      await launch(display).click();
      await page
        .locator(display === "Board" ? ".work-card" : display === "Table" ? "table" : ".work-list")
        .first()
        .waitFor();
      assert.equal(
        await page.locator("#canvas a").filter({ hasText: "Open session" }).first().getAttribute("href"),
        exact,
      );
    }
    await launch("Filter").click();
    await menu.getByLabel("Priority").selectOption("now");
    await menu.getByRole("button", { name: "Apply filters" }).click();
    assert.equal(await page.locator(".work-card").count(), 1);
    await launch("Filter").click();
    await menu.getByLabel("Priority").selectOption("");
    await menu.getByRole("button", { name: "Apply filters" }).click();
    await launch("Sort").click();
    await menu.getByRole("button", { name: "Title" }).click();
    await launch("Add task to In progress").click();
    await page.getByRole("textbox", { name: "Task title" }).fill("Review mobile spacing");
    await page.getByRole("textbox", { name: "Task title" }).press("Enter");
    await launch("Review mobile spacing").click();
    await drawer.getByLabel("Assignee").fill("Me");
    await drawer.getByLabel("Estimate (minutes)").fill("25");
    await launch("Save changes").click();
    await page.waitForFunction(() => document.querySelector("#drawer-body form")?.dataset.version === "2");
    await tab("Subtasks");
    await drawer.getByLabel("Subtask title").fill("Check 390 px");
    await drawer.getByRole("button", { name: "Add", exact: true }).click();
    await drawer.getByLabel("Check 390 px").check();
    await page.waitForFunction(() => document.querySelector("#drawer-body form")?.dataset.version === "4");
    await tab("Comments");
    await drawer.getByLabel("Comment", { exact: true }).fill("@me verify contrast");
    await launch("Add comment").click();
    await drawer.getByText("@me verify contrast", { exact: true }).waitFor();
    await launch("Save item").click();
    await launch("Remove from Saved").waitFor();
    await tab("Activity");
    await drawer.getByText("Completed subtask · Check 390 px").waitFor();
    await closeDrawer();
    for (const view of ["Saved", "Mentions", "My Work"]) {
      await launch(view).click();
      await launch("Review mobile spacing").waitFor();
    }
    await page.keyboard.press("Control+k");
    await menu.getByRole("searchbox").fill("Review mobile spacing");
    await menu.getByRole("searchbox").press("Enter");
    await drawer.getByRole("heading", { name: "Review mobile spacing" }).waitFor();
    await closeDrawer();
    await launch("Collapse sidebar").click();
    assert.ok(await page.locator("body.compact").count());
    await launch("Expand sidebar").click();
    await page.locator('[data-nav="sessions"]').click();
    const guide = page.getByRole("complementary", { name: "Session guide" });
    await guide.getByRole("button", { name: "Review card" }).click();
    await drawer.getByRole("heading", { name: "Review checkout?" }).waitFor();
    assert.equal(new URL(page.url()).searchParams.get("project"), project);
    await closeDrawer();
    await page.locator('[data-nav="sessions"]').click();
    const sessionRow = page.locator(".sessions-list article").filter({ hasText: "Checkout" });
    await sessionRow.getByRole("button", { name: "Send direction" }).click();
    assert.equal(await menu.getByLabel("To session").inputValue(), owner);
    await menu.getByLabel("Direction", { exact: true }).fill("Test mobile first.");
    await menu.getByRole("button", { name: "Queue direction" }).click();
    await menu.getByText(/Queued for pickup/).waitFor();
    const [direction] = cli(["directions", "--owner", owner]);
    cli(["direction-ack", direction.id, "--owner", owner, "--reply", "Mobile passed."]);
    await menu.getByText("Mobile passed.", { exact: true }).waitFor({ timeout: 8000 });
    await launch("Close dialog").click();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(start);
    await launch("Review next").waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await launch("Open navigation").click();
    await page.locator('[data-nav="saved"]').click();
    await launch("Review mobile spacing").waitFor();
    await page.setViewportSize({ width: 1260, height: 850 });
    await launch("Switch workspace").click();
    await menu.getByRole("button", { name: "Create workspace" }).click();
    await menu.getByLabel("Workspace name").fill("Isolated QA");
    await menu.getByRole("button", { name: "Create workspace" }).click();
    await page.getByRole("heading", { name: "Bring your sessions into Work Board" }).waitFor();
    assert.equal(await page.locator(".inbox-row").count(), 0);
    assert.equal(await page.locator("#workspace-name").innerText(), "Isolated QA");
    await launch("Switch workspace").click();
    await menu.getByRole("button", { name: "Personal workspace" }).click();
    await page.locator(".inbox-row").first().waitFor();
    assert.equal((await state()).tasks.filter((t) => t.title === "Review mobile spacing").length, 1);
    // A message sent in the question box can become the decision even if its owner has not replied.
    const customId = post(owner, "Start the next steps now?", "custom-decision");
    await page.goto(start + "/" + customId);
    const answerBox = frame.getByLabel("Your answer", { exact: true });
    await answerBox.waitFor();
    assert.ok(await frame.getByRole("button", { name: "Send answer", exact: true }).isDisabled());
    await frame.getByRole("button", { name: "Ask a question", exact: true }).click();
    const decisionText = "Finish the contracts first. Then update the apps.";
    await frame.getByLabel("Your question").fill(decisionText);
    await frame.getByRole("button", { name: "Ask card owner" }).click();
    const useMessage = frame.getByRole("button", { name: "Send this as my answer", exact: true });
    await useMessage.waitFor();
    const queued = cli(["questions", "--owner", owner]).filter((q) => q.card === customId);
    assert.equal(queued.length, 1);
    await useMessage.click();
    await frame.getByText("Answer saved · undo available", { exact: true }).waitFor();
    const resolved = (await state()).cards.find((c) => c.id === customId);
    assert.equal(resolved.handoff.answer, decisionText);
    assert.equal(resolved.handoff.owner, owner);
    assert.equal(cli(["questions", "--owner", owner]).filter((q) => q.card === customId).length, 0);
    assert.deepEqual(errors, []);
    console.log(
      "Passed workspace inbox, exact links, conditional fallback, question receipt, nested Escape, workspace isolation, task views and owner pickup.",
    );
  } finally {
    await ctx.close();
  }
};
