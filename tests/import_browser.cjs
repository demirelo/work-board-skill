const assert = require("node:assert/strict");
const { spawn, execSync } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { createInterface } = require("node:readline");

module.exports = async function importBrowser(browser, root) {
  const home = mkdtempSync(join(tmpdir(), "work board import ")),
    atlas = join(home, "Projects", "Atlas");
  const env = {
    ...process.env,
    HOME: home,
    CODEX_HOME: join(home, ".codex"),
    CLAUDE_CONFIG_DIR: join(home, ".claude"),
  };
  const registry = join(env.CLAUDE_CONFIG_DIR, "projects", "atlas");
  mkdirSync(registry, { recursive: true });
  const records = ["Review the launch", "Choose the release date"].map((label) => ({
    sessionId: randomUUID(),
    customTitle: label,
    projectPath: atlas,
    modified: new Date().toISOString(),
  }));
  writeFileSync(join(registry, "sessions-index.json"), JSON.stringify({ entries: records }));
  const config = join(env.CLAUDE_CONFIG_DIR, "settings.json");
  const original = {
    theme: "dark",
    hooks: { Stop: [{ hooks: [{ type: "command", command: "echo existing" }] }] },
  };
  writeFileSync(config, JSON.stringify(original));
  const server = spawn(
    "python3",
    ["-m", "workboard", "--db", join(home, "board.sqlite3"), "serve", "--port", "0"],
    { cwd: root, env, stdio: ["ignore", "pipe", "inherit"] },
  );
  const ctx = await browser.newContext({ viewport: { width: 1150, height: 810 } }),
    page = await ctx.newPage(),
    errors = [];
  page.on("pageerror", (err) => errors.push(err.message));
  try {
    const lines = createInterface({ input: server.stdout });
    const url = await new Promise((resolve, reject) => {
      lines.once("line", (s) => resolve(s.match(/http:\/\/\S+/)[0]));
      server.once("exit", (code) => reject(Error("server exit " + code)));
    });
    const btn = (name) => page.getByRole("button", { name, exact: true });
    const dialog = page.getByRole("dialog");
    const state = async () => (await page.request.get(url + "/api/state")).json();
    await page.goto(url);
    await btn("Import sessions").click();
    await dialog.getByRole("searchbox").waitFor();
    assert.ok(await dialog.getByRole("button", { name: "Import selected" }).isDisabled());
    await dialog.getByRole("button", { name: "Select 1 recent session" }).click();
    await dialog.getByRole("button", { name: "Clear selection" }).click();
    await dialog.getByRole("searchbox").fill("release");
    assert.equal(await dialog.locator("[data-key]").count(), 1);
    await dialog.getByRole("searchbox").fill("");
    await dialog.getByRole("combobox", { name: "Session activity" }).selectOption("open");
    await dialog.getByText("No matching sessions").waitFor();
    await dialog.getByRole("combobox", { name: "Session activity" }).selectOption("");
    await dialog.getByRole("checkbox", { name: "Select sessions in " + atlas }).check();
    await dialog.getByRole("checkbox", { name: "Choose the release date" }).uncheck();
    await dialog.getByRole("checkbox", { name: /Follow these project folders/ }).check();
    assert.deepEqual((await state()).sessions, []);
    await dialog.getByRole("button", { name: "Import 1 session" }).click();
    await dialog.getByText("1 session linked.").waitFor();
    assert.equal((await state()).sessions.length, 1);
    assert.deepEqual(JSON.parse(readFileSync(config)), original);
    await btn("Enable Claude Code pickup").click();
    await btn("Disable Claude Code pickup").waitFor();
    const enabled = JSON.parse(readFileSync(config));
    const cmd = enabled.hooks.UserPromptSubmit[0].hooks[0].command;
    const fire = (owner) =>
      JSON.parse(
        execSync(cmd, {
          cwd: home,
          env,
          input: JSON.stringify({ hook_event_name: "UserPromptSubmit", session_id: owner, cwd: atlas }),
          encoding: "utf8",
        }),
      );
    assert.ok(fire(records[0].sessionId).hookSpecificOutput.additionalContext.includes(records[0].sessionId));
    assert.deepEqual(fire(records[1].sessionId), {});
    const fresh = randomUUID();
    assert.ok(fire(fresh).hookSpecificOutput);
    await dialog.getByText("Followed folders (1)").click();
    await btn("Stop following").click();
    await dialog.getByText("Followed folders (1)").waitFor({ state: "hidden" });
    assert.deepEqual(fire(randomUUID()), {});
    await btn("Disable Claude Code pickup").click();
    await btn("Enable Claude Code pickup").waitFor();
    assert.deepEqual(JSON.parse(readFileSync(config)), original);
    await btn("View linked sessions").click();
    await page.locator(".sessions-list article").filter({ hasText: "Review the launch" }).waitFor();
    await page.goto(url + "/?setup=import#sessions");
    await dialog.getByRole("searchbox").waitFor();
    assert.ok(await dialog.getByRole("checkbox", { name: "Review the launch" }).isDisabled());
    await page.setViewportSize({ width: 375, height: 740 });
    await page.emulateMedia({ colorScheme: "dark" });
    assert.ok(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth));
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    assert.equal((await state()).sessions.length, 2);
    assert.ok(!page.url().includes("setup=import"));
    assert.deepEqual(errors, []);
    console.log(
      "Passed first-run import, project and activity filters, exact-owner pickup, skipped sessions, folder following, native settings, and mobile layout.",
    );
  } finally {
    await ctx.close();
    if (server.exitCode === null) {
      const closed = new Promise((r) => server.once("exit", r));
      server.kill();
      await closed;
    }
    rmSync(home, { recursive: true, force: true });
  }
};
