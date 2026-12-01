/* Run with Node 20+, playwright-core, and CHROME_PATH. Uses a temporary board. */
const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const { mkdtempSync, mkdirSync, writeFileSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { resolve, join } = require("node:path");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright-core");

async function main() {
  const root = resolve(__dirname, ".."),
    dir = mkdtempSync(join(tmpdir(), "workboard-browser-"));
  const inbox = join(dir, "incoming");
  mkdirSync(inbox);
  const command = ["-m", "workboard", "--db", join(dir, "test.sqlite3")];
  const cli = (args, input) =>
    JSON.parse(execFileSync("python3", [...command, ...args], { cwd: root, input, encoding: "utf8" }));
  let server,
    browser,
    errors = [];
  try {
    cli(["ingest", "examples/inbox.json"]);
    cli(
      ["job", "atlas-build", "--version", "0"],
      JSON.stringify({
        title: "Run the build",
        stage: "ci",
        sessionId: "ci-owner",
        lastChange: "Build started.",
      }),
    );
    server = spawn("python3", [...command, "serve", "--port", "0", "--watch", inbox], {
      cwd: root,
      stdio: ["ignore", "pipe", "inherit"],
    });
    const lines = createInterface({ input: server.stdout });
    const url = await new Promise((resolve, reject) => {
      lines.once("line", (line) => resolve(line.match(/http:\/\/\S+/)[0]));
      server.once("exit", (code) => reject(new Error("server exit " + code)));
    });
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH, headless: true });
    const page = await browser.newPage({ viewport: { width: 1365, height: 900 }, colorScheme: "light" });
    page.on("pageerror", (error) => errors.push(error.message));
    const state = async () => (await page.request.get(url + "/api/state")).json();
    const nav = (name) => page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
    const heading = (text) => page.getByRole("heading", { name: text, exact: true }).waitFor();
    const focusBody = () => page.evaluate(() => document.activeElement.blur());
    await page.goto(url + "/review");
    await heading("Approve the launch note?");
    await page.locator("#draft").fill("Please publish the revised release note.");
    await page.getByLabel("Use this draft as a writing example", { exact: false }).check();
    await page.getByRole("button", { name: "Approve draft", exact: true }).click();
    await page.getByRole("button", { name: "Confirm choice" }).click();
    await page.getByRole("button", { name: "Undo", exact: true }).waitFor();
    const approved = (await state()).cards.find((c) => c.decision === "approve");
    assert.equal(approved.handoff.draft, "Please publish the revised release note.");
    assert.equal(approved.handoff.destination, "#launch · Northstar");
    await nav("Preferences");
    await page.getByText("Writing examples (1)").click();
    await page.getByText("Please publish the revised release note.", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await heading("Approve the launch note?");
    assert.deepEqual((await state()).rules, []);
    await focusBody();
    await page.keyboard.press("s");
    await nav("Snoozed");
    await heading("Approve the launch note?");
    await page.getByRole("button", { name: "Return to inbox" }).click();
    await heading("Nothing snoozed");
    await nav("Reference");
    await page.getByRole("button", { name: "Move to inbox" }).click();
    await heading("No reference items");
    await nav("Jobs");
    await heading("Run the build");
    await page.getByRole("button", { name: "New decision" }).click();
    await page.getByLabel("Decision question").fill("Choose a review date?");
    await page.getByLabel("Context", { exact: true }).fill("The team needs a date.");
    await page.getByRole("button", { name: "Add to inbox" }).click();
    await heading("Choose a review date?");
    const custom = page.getByLabel("Your answer", { exact: true });
    await custom.fill("Thursday afternoon");
    await page.reload();
    await custom.waitFor();
    assert.equal(await custom.inputValue(), "Thursday afternoon");
    await page.getByRole("button", { name: "Send answer", exact: true }).click();
    await nav("History");
    await heading("Choose a review date?");
    assert.equal(
      (await state()).cards.find((c) => c.question === "Choose a review date?").answer,
      "Thursday afternoon",
    );

    await page
      .getByRole("navigation")
      .getByRole("button", { name: /Decision inbox/ })
      .click();
    await page.getByLabel("Search decisions").fill("no-match-example");
    await heading("No matches");
    await page.getByRole("button", { name: "Clear filters" }).click();
    const projectBar = page.getByRole("group", { name: "Filter by project" });
    await projectBar.getByRole("button", { name: "Studio", exact: true }).click();
    assert.equal(await page.locator(".queue-item").count(), 1);
    await projectBar.getByRole("button", { name: "All projects", exact: true }).click();
    await page.getByRole("button", { name: "Keyboard shortcuts" }).click();
    await page.getByRole("dialog").waitFor();
    await page.keyboard.press("Escape");

    // Two tabs review the same version. The later write must never replace the first.
    const other = await browser.newPage();
    await page.locator(".queue-item").filter({ hasText: "Approve the launch note?" }).click();
    await other.goto(page.url());
    await other.getByRole("heading", { name: "Approve the launch note?", exact: true }).waitFor();
    await page.locator("#draft").fill("First tab saved this.");
    await other.locator("#draft").fill("Second tab kept its edit.");
    await page.getByRole("button", { name: "Save draft" }).click();
    await other
      .getByRole("button", { name: "Save draft" })
      .click({ timeout: 1500 })
      .catch(() => {});
    await other.getByRole("button", { name: "Use my edits" }).waitFor();
    assert.equal(await other.locator("#draft").inputValue(), "Second tab kept its edit.");
    assert.equal(
      (await state()).cards.find((c) => c.question === "Approve the launch note?").draft,
      "First tab saved this.",
    );
    await other.close();

    const mobile = await browser.newPage({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      colorScheme: "dark",
    });
    mobile.on("pageerror", (err) => errors.push(err.message));
    await mobile.goto(url + "/review");
    await mobile.locator(".queue-item").first().click();
    await mobile.locator(".board.open .detail h2").waitFor();
    assert(await mobile.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await mobile.getByRole("button", { name: "← List", exact: true }).click();
    assert(await mobile.locator(".queue").isVisible());
    await mobile.close();

    const events = Array.from({ length: 20 }, (_, i) => ({
      source: "Replay",
      eventId: String(i),
      project: "Keyboard replay",
      title: "Review item " + (i + 1) + "?",
      options: ["Accept"],
    }));
    writeFileSync(join(inbox, "replay.json"), JSON.stringify(events));
    await projectBar.getByRole("button", { name: "Find project" }).click({ timeout: 25000 });
    await page.getByRole("searchbox", { name: "Search projects" }).fill("Keyboard replay");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: /Keyboard replay/ })
      .click();
    await focusBody();
    const started = Date.now();
    for (let i = 0; i < 20; i++) {
      const response = page.waitForResponse((r) => r.url().endsWith("/api/review") && r.ok());
      await page.keyboard.press("1");
      await page.keyboard.press("Enter");
      await response;
      await page.waitForFunction((n) => document.querySelectorAll(".queue-item").length !== n, 20 - i);
    }
    const result = await state();
    assert.equal(
      result.cards.filter((c) => c.project === "Keyboard replay" && c.answer === "Accept").length,
      20,
    );
    assert.deepEqual(errors, []);
    console.log(
      "Desktop, two-tab conflict, mobile dark mode, watched intake, and keyboard replay passed. 20 synthetic approvals in " +
        ((Date.now() - started) / 1000).toFixed(1) +
        " s.",
    );
    await require("./thread_browser.cjs")(browser, url + "/review", cli);
    await require("./artifact_browser.cjs")(browser, root);
    await require("./workspace_browser.cjs")(browser, url, cli);
    await require("./import_browser.cjs")(browser, root);
    await require("./session_actions_browser.cjs")(browser, root);
  } finally {
    if (browser) await browser.close();
    if (server && server.exitCode === null) {
      const closed = new Promise((r) => server.once("exit", r));
      server.kill("SIGTERM");
      await closed;
    }
    rmSync(dir, { force: true, recursive: true });
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
