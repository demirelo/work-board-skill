/* Exercise launch and archive on an isolated demo with no native processes. */
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");

module.exports = async function sessionActionsBrowser(browser, root) {
  const server = spawn("python3", ["-m", "workboard", "serve", "--demo", "--port", "0"], {
    cwd: root,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const lines = createInterface({ input: server.stdout });
  const address = new Promise((resolve, reject) => {
    lines.once("line", (s) => resolve(s.match(/http:\/\/\S+/)[0]));
    server.once("exit", (code) => reject(Error("server exit " + code)));
  });
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 825 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(7000);
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  try {
    const url = await address;
    const dialog = page.locator("#menu-dialog"),
      button = (name) => dialog.getByRole("button", { name, exact: true });
    const state = async () => (await page.request.get(url + "/api/state")).json();
    await page.goto(url + "/?project=Atlas#sessions");
    await page.getByRole("button", { name: "New", exact: true }).click();
    await button("Session").click();
    const form = dialog.locator("#launch-form");
    await form.waitFor();
    assert.equal(await form.getByLabel("Project folder").inputValue(), "/examples/Atlas");
    await form.getByLabel("Harness", { exact: true }).selectOption("t3");
    assert.equal(await form.getByLabel("Model", { exact: true }).isVisible(), false);
    await form.getByLabel("First message").fill("Review the sample work");
    await form.getByText("Model and thinking effort").click();
    await form.getByLabel("Provider").selectOption("codex");
    await form.getByLabel("Model", { exact: true }).fill("test-model");
    await form.getByLabel("Thinking effort", { exact: true }).selectOption("high");
    await button("Create sample session").click();
    await dialog.getByRole("heading", { name: "Sample session created" }).waitFor();
    await button("View on board").click();
    await dialog.getByRole("heading", { name: "Review the sample work" }).waitFor();
    assert.ok(
      (await dialog.getByRole("link", { name: "Open session in T3 Code" }).getAttribute("href")).includes(
        "app.t3.codes/threads/sample/",
      ),
    );
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "New", exact: true }).click();
    await button("Decision card").click();
    const card = dialog.locator("#new-card-form");
    await card.getByLabel("Decision question").fill("Choose a sample date?");
    assert.equal(await card.getByLabel("Project", { exact: true }).inputValue(), "Atlas");
    const owner = (await state()).sessions.find((s) => s.label === "Review the sample work").id;
    await card.getByLabel("Card owner").selectOption(owner);
    await card.getByText("Choices and context").click();
    await card.getByLabel(/Choices ·/).fill("Monday\nTuesday");
    await button("Create card").click();
    await page.locator("#item-drawer").getByRole("heading", { name: "Choose a sample date?" }).waitFor();
    const saved = (await state()).cards.find((c) => c.question === "Choose a sample date?");
    assert.deepEqual(saved.options, ["Monday", "Tuesday"]);
    assert.equal(saved.sessionId, owner);
    await page.getByRole("button", { name: "Close details" }).click();
    await page.goto(url + "/?project=Atlas#sessions");
    const row = page.locator(".sessions-list article").filter({ hasText: "Review the sample work" });
    await row.locator("[data-session]").click();
    await button("Archive session").click();
    await dialog.getByText(/1 open decision/).waitFor();
    await button("Archive on board").click();
    await row.waitFor({ state: "hidden" });
    await page.getByRole("button", { name: /^Archived 1/ }).click();
    await page.reload();
    await row.getByRole("button", { name: "Restore" }).click();
    await button("Restore on board").click();
    await row.getByRole("button", { name: "Send direction" }).waitFor();
    assert.equal((await state()).cards.find((c) => c.id === saved.id).status, "open");
    await page.goto(url + "/?setup=import&harness=t3#sessions");
    await dialog.getByRole("combobox", { name: "Harness", exact: true }).waitFor();
    assert.equal(await dialog.getByRole("combobox", { name: "Harness", exact: true }).inputValue(), "t3");
    await dialog.getByText("Active in T3 Code", { exact: true }).waitFor();
    assert.equal(await dialog.locator("[data-key]:checked").count(), 0);
    await page.keyboard.press("Escape");
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 750 });
      await page.emulateMedia({ colorScheme: "dark" });
      await page.getByRole("button", { name: "New", exact: true }).click();
      await button("Session").click();
      await form.waitFor();
      assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await page.keyboard.press("Escape");
    }
    assert.deepEqual(errors, []);
    console.log(
      "New card, native launch options, current T3 sessions, project scope, archive, restore, and compact mobile layouts passed.",
    );
  } finally {
    await ctx.close();
    if (server.exitCode === null) {
      const closed = new Promise((r) => server.once("exit", r));
      server.kill("SIGTERM");
      await closed;
    }
  }
};
