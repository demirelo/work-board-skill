const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");

// Exercise the single-file artifact with the public shape of its host API.
// Only the in-memory fixture below receives writes.
module.exports = async function checkArtifact(browser, root) {
  const html = readFileSync(join(root, "assets/board.html"), "utf8");
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 800 } });
  try {
    await ctx.route("**/*", (route) =>
      route.fulfill(
        route.request().resourceType() === "document"
          ? { contentType: "text/html", body: html }
          : { contentType: "text/css", body: "" },
      ),
    );
    await ctx.addInitScript(() => {
      const events = { needs: [], jobs: [] },
        subscriptions = { needs: new Set(), jobs: new Set() };
      const now = new Date().toISOString();
      events.needs = [
        {
          id: "a-review",
          project: "Alpha",
          question: "Publish the note?",
          priority: "now",
          options: ["Publish", "Hold"],
          status: "open",
          sessionId: "writer",
        },
        {
          id: "a-guide",
          harness: "codex",
          sessionUrl: "codex://threads/aaaaaaaa-1111-4111-9111-111111111111",
          project: "Alpha",
          question: "Add the guide?",
          options: ["Add it"],
          status: "open",
          sessionId: "writer",
        },
        {
          id: "b-review",
          project: "Beta",
          question: "Reserve the hall?",
          options: ["Reserve it"],
          status: "open",
          sessionId: "planner",
        },
      ];
      events.jobs = [
        {
          id: "a-publish",
          project: "Alpha",
          title: "Publish update",
          stage: "needs-answer",
          waitingOn: "you: card a-guide",
          updatedAt: now,
        },
      ];
      const snapshot = (name) => ({ docs: events[name].map((row) => ({ id: row.id, data: () => row })) });
      const db = {
        collection: (name) => ({
          onSnapshot: (fn) => {
            subscriptions[name].add(fn);
            fn(snapshot(name));
            return () => subscriptions[name].delete(fn);
          },
          get: async () => snapshot(name),
          doc: (id) => ({
            update: async (patch) => {
              Object.assign(
                events[name].find((row) => row.id === id),
                patch,
              );
              subscriptions[name].forEach((fn) => fn(snapshot(name)));
            },
          }),
        }),
        doc: () => ({
          onSnapshot: (fn) => {
            fn({ exists: false });
            return () => {};
          },
          get: async () => ({ exists: false }),
        }),
      };
      window.claude = {
        use: async (type) =>
          type === "db"
            ? db
            : type === "user"
              ? { canEdit: () => !location.search.includes("viewer") }
              : null,
      };
      window.testCards = events.needs;
      window.replyToTestQuestion = () => {
        const card = events.needs.find((n) => n.hasQuestions);
        const field = Object.keys(card).find((k) => k.startsWith("q_"));
        card["a_" + field.slice(2)] = { text: "The setup guide is ready.", at: now, sessionId: "writer" };
        subscriptions.needs.forEach((fn) => fn(snapshot("needs")));
      };
    });
    const page = await ctx.newPage(),
      errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const origin = "http://artifact.test/";
    const scope = page.getByRole("group", { name: "Filter by project" });
    const nav = (name) =>
      page
        .getByRole("navigation")
        .getByRole("button", { name: new RegExp(name) })
        .click();
    await page.goto(origin + "#project=alpha");
    await scope.getByRole("button", { name: "alpha", pressed: true }).waitFor();
    assert.equal(await page.locator(".ask-row").count(), 2);
    await nav("Jobs");
    await page.getByRole("link", { name: "Answer on the card" }).last().click();
    assert.equal(
      await page.getByRole("link", { name: "Open session" }).getAttribute("href"),
      "codex://threads/aaaaaaaa-1111-4111-9111-111111111111",
    );
    await page.getByRole("button", { name: "Other", exact: true }).click();
    await page.getByLabel("Ask a follow-up").fill("Is the guide ready?");
    await page.getByRole("button", { name: "Ask card owner" }).click();
    await page.getByText("Waiting for a reply…").waitFor();
    await page.getByText("Decision stays open.", { exact: true }).waitFor();
    assert.equal(await page.evaluate(() => window.testCards.find((c) => c.id === "a-guide").status), "open");
    const question = page.getByLabel("Ask a follow-up");
    await question.fill("Who owns the guide?");
    await question.evaluate((input) => input.setSelectionRange(4, 8));
    await page.evaluate(() => window.replyToTestQuestion());
    await page.getByText("The setup guide is ready.").waitFor();
    assert.deepEqual(
      await question.evaluate((input) => [
        document.activeElement === input,
        input.selectionStart,
        input.selectionEnd,
      ]),
      [true, 4, 8],
    );
    assert.equal(await question.inputValue(), "Who owns the guide?");
    await page.getByRole("button", { name: "Prepare as my answer" }).click();
    assert.equal(await page.getByPlaceholder("Your answer").inputValue(), "Is the guide ready?");
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await page.getByRole("button", { name: "Add it", exact: true }).click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await nav("History");
    await page.getByText("Your choice: Add it").waitFor();
    const result = await page.evaluate(() => window.testCards);
    assert.equal(result.find((c) => c.id === "a-guide").pickedUp, false);
    assert.equal(result.find((c) => c.id === "a-review").status, "open");
    await scope.getByRole("button", { name: "beta" }).click();
    await page.getByText("No history for beta.").waitFor();
    await nav("Inbox");
    await page.setViewportSize({ width: 375, height: 780 });
    await page.getByRole("button", { name: /Reserve the hall/ }).click();
    await page.getByRole("button", { name: "Reserve it" }).waitFor();
    await page.getByRole("button", { name: "← List" }).click();
    await page.getByRole("button", { name: /Reserve the hall/ }).waitFor();
    await page.reload();
    await scope.getByRole("button", { name: "beta", pressed: true }).waitFor();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.goto(origin + "?viewer#card-a-review");
    await page.locator("#card-a-review").waitFor();
    assert.equal(await page.getByRole("button", { name: "Publish", exact: true }).count(), 0);
    assert.deepEqual(errors, []);
    console.log(
      "Passed artifact project links, mobile reading, editor confirmation, history, and read-only access with a simulated host.",
    );
  } finally {
    await ctx.close();
  }
};
