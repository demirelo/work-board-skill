const assert = require("node:assert/strict");
const { spawn, execSync, execFileSync } = require("node:child_process");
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
    const guide = page.getByRole("complementary", { name: "Session guide" });
    await guide.getByText("Ask for a decision card").waitFor();
    await btn("Hide session guide").click();
    assert.equal(await btn("Show guide").evaluate((b) => b === document.activeElement), true);
    await page.reload();
    await btn("Show guide").press("Enter");
    const ask = btn("Ask a session");
    assert.equal(await ask.evaluate((b) => b === document.activeElement), true);
    for (const width of [320, 390, 1190]) {
      await page.setViewportSize({ width, height: 820 });
      assert.ok(await guide.evaluate((g) => g.scrollWidth <= g.clientWidth + 1));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    }
    await guide.getByRole("button", { name: "How sessions post here" }).click();
    await dialog.getByText("Open Pickup settings to set up Claude Code.").waitFor();
    await dialog.getByText("Get instructions for one session").click();
    const owner = records[0].sessionId;
    await dialog.getByRole("combobox", { name: "Session", exact: true }).selectOption(owner);
    const setup = dialog.getByLabel("Local posting instructions");
    await setup.waitFor();
    assert.ok((await setup.inputValue()).includes("--owner=" + owner + " --project=Atlas"));
    assert.ok((await setup.inputValue()).includes("board.sqlite3"));
    await page.keyboard.press("Escape");
    await page.goto(url + "/#inbox");
    const activity = page.getByRole("group", { name: "Session activity" });
    await activity.getByText("2 linked sessions · 2 checked in").waitFor();
    await activity.getByText(/Latest check-in/).waitFor();
    await ask.click();
    const recipient = dialog.getByLabel("To session");
    assert.equal(await recipient.inputValue(), "");
    assert.ok(await recipient.evaluate((s) => s === document.activeElement));
    await recipient.selectOption(owner);
    await dialog.getByText(/then enable Claude Code in Pickup settings/).waitFor();
    const draft = dialog.getByLabel("Direction", { exact: true });
    assert.ok((await draft.inputValue()).includes("this local Work Board"));
    assert.deepEqual((await state()).directions, []);
    await draft.fill("Which launch decision do you need?");
    await btn("Queue direction").click();
    await dialog.getByText(/send “Check the local Work Board.”/).waitFor();
    const [queued] = (await state()).directions;
    assert.equal(queued.owner, owner);
    assert.equal(queued.text, "Which launch decision do you need?");
    await page.keyboard.press("Escape");
    await btn("View linked sessions").click();
    await guide.getByText("Ask the session to pick up your direction").waitFor();
    await guide.getByRole("button", { name: "View direction" }).click();
    await dialog.getByText(queued.text).waitFor();
    await page.keyboard.press("Escape");
    const ack = [
      "-m",
      "workboard",
      "--db",
      join(home, "board.sqlite3"),
      "direction-ack",
      queued.id,
      "--owner",
      owner,
    ];
    execFileSync("python3", ack, { cwd: root, env });
    await guide.getByText("Your session picked up the direction").waitFor({ timeout: 8000 });
    execFileSync("python3", [...ack, "--reply", "The release date is set."], { cwd: root, env });
    await guide.getByRole("button", { name: "Read reply" }).click({ timeout: 8000 });
    await dialog.getByText("The release date is set.", { exact: true }).waitFor();
    await page.goto(url + "/?project=Atlas#inbox");
    await btn("Read reply").click();
    await dialog.getByText("The release date is set.", { exact: true }).waitFor();
    await page.keyboard.press("Escape");
    execFileSync(
      "python3",
      [
        "-m",
        "workboard",
        "--db",
        join(home, "board.sqlite3"),
        "ingest",
        "--owner",
        owner,
        "--project",
        "Atlas",
      ],
      {
        cwd: root,
        env,
        input: JSON.stringify({
          source: "Session QA",
          eventId: "release-window",
          title: "Which release window?",
          kind: "decision",
          options: ["Monday", "Tuesday"],
        }),
      },
    );
    await page
      .locator(".inbox-row")
      .getByText("Which release window?", { exact: true })
      .waitFor({ timeout: 8000 });
    assert.equal(await activity.count(), 0);
    await page.goto(url + "/#sessions");
    await btn("Pickup settings").click();
    await btn("Enable Claude Code pickup").click();
    await btn("Disable Claude Code pickup").waitFor();
    const [capture] = JSON.parse(readFileSync(config)).hooks.PostToolUse;
    assert.equal(capture.matcher, "^mcp__ccd_turn__wrap_up$");
    await page.goto(url + "/?project=Atlas#inbox");
    await page.locator(".inbox-row").first().waitFor();
    const nativeQuestion = "Publish the update as a shareable page?";
    const input = JSON.stringify({
      session_id: owner,
      hook_event_name: "PostToolUse",
      tool_name: "mcp__ccd_turn__wrap_up",
      tool_use_id: "toolu_weekly",
      tool_input: {
        ask: nativeQuestion,
        recap: "The weekly update is ready.",
        actions: [{ label: "Yes, publish it" }, { label: "Chat is enough" }],
      },
    });
    const runHook = () => execSync(capture.hooks[0].command, { cwd: home, env, input, encoding: "utf8" });
    const receipt = runHook();
    assert.equal(runHook(), receipt);
    const nativeRow = page.locator(".inbox-row").filter({ hasText: nativeQuestion });
    await nativeRow.getByText(nativeQuestion, { exact: true }).click({ timeout: 8000 });
    await page
      .frameLocator(".decision-frame")
      .getByRole("button", { name: "Chat is enough", exact: true })
      .waitFor();
    const captured = (await state()).cards.filter((c) => c.question === nativeQuestion);
    assert.equal(captured.length, 1);
    assert.equal(captured[0].sessionId, owner);
    assert.equal(captured[0].status, "open");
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
