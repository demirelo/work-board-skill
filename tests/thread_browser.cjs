const assert = require("node:assert/strict");

module.exports = async function checkThreadReview(browser, url, cli) {
  const name = "Project 37";
  const otherProjects = Array.from(
    { length: 40 },
    (_, i) => "Project " + String(i + 1).padStart(2, "0"),
  ).filter((p) => p !== name);
  const event = { source: "Email", project: name, thread: "planning", sender: "Planning team" };
  const requests = [
    { ...event, eventId: "venue", title: "Book the room?", options: ["Book the room"] },
    {
      ...event,
      eventId: "reply",
      title: "Reply to the organizer?",
      draft: "Friday works.",
      options: ["Approve reply"],
    },
  ];
  const {
    ids: [a, b],
  } = cli(["ingest"], JSON.stringify(requests));
  cli(
    ["ingest"],
    JSON.stringify(
      otherProjects.map((project) => ({
        source: "Agent",
        project,
        eventId: "request",
        title: "Approve the plan?",
      })),
    ),
  );
  cli(
    ["job", "planning-room", "--version", "0"],
    JSON.stringify({
      title: "Reserve the room",
      project: name,
      stage: "needs-answer",
      sessionId: "room-owner",
      waitingOn: "you: card " + a,
      lastChange: "Requested a date.",
    }),
  );
  const ctx = await browser.newContext({
    viewport: { width: 375, height: 780 },
    isMobile: true,
    colorScheme: "dark",
  });
  try {
    const page = await ctx.newPage(),
      errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const scope = page.getByRole("group", { name: "Filter by project" });
    const nav = (text) =>
      page
        .getByRole("navigation")
        .getByRole("button", { name: new RegExp(text) })
        .click();
    const read = (id) => cli(["get", id]);
    await page.goto(url);
    await scope.getByRole("button", { name: "Find project" }).click();
    const search = page.getByRole("searchbox", { name: "Search projects" });
    await search.fill(name);
    await search.press("Enter");
    await scope.getByRole("button", { name, pressed: true }).waitFor();
    assert.equal(await page.locator(".queue-item").count(), 1);
    await page.getByText("2 open requests", { exact: true }).click();
    const stable = read(a);
    await page.getByRole("button", { name: "Other", exact: true }).click();
    await page.getByLabel("Question responder").selectOption("owner");
    await page.getByLabel("Ask a follow-up").fill("Who holds the room?");
    await page.getByRole("button", { name: "Ask card owner", exact: true }).click();
    await page.getByText("Waiting for local-inbox…").waitFor();
    const [message] = cli(["questions", "--owner", "local-inbox"]);
    cli(["reply", message.id, "--owner", "local-inbox", "--text", "The events team holds the room."]);
    await page.getByText("The events team holds the room.", { exact: true }).waitFor();
    await page.reload();
    await page.getByText("The events team holds the room.", { exact: true }).waitFor();
    assert.deepEqual(read(a), stable);
    await page.getByRole("button", { name: "Prepare as my answer" }).click();
    assert.equal(await page.locator("#note").inputValue(), "Who holds the room?");
    assert.deepEqual(read(a), stable);
    await page.locator("#note").fill("Please book it.");
    await page.getByLabel("Open request").selectOption(b);
    await page.getByLabel("Draft reply").fill("Thursday at 10 works for me.");
    await page.getByRole("button", { name: "Add note" }).click();
    await page.locator("#note").fill("Check the room first.");
    await page.getByLabel("Open request").selectOption(a);
    await page.getByRole("button", { name: "Book the room", exact: true }).click();
    await page.getByRole("button", { name: "Confirm choice" }).click();
    await page.getByRole("heading", { name: "Reply to the organizer?" }).waitFor();
    assert.equal(read(b).status, "open");
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await page.getByRole("heading", { name: "Book the room?" }).waitFor();
    await page.getByLabel("Open request").selectOption(b);

    const old = read(b);
    cli(
      ["ingest"],
      JSON.stringify({
        ...event,
        eventId: "date-change",
        title: "Room update",
        body: "The room is only available on Thursday.",
        kind: "fyi",
      }),
    );
    assert.throws(() =>
      cli([
        "review",
        b,
        "approve",
        "--version",
        String(old.version),
        "--seen",
        "reply",
        "--answer",
        "Approve reply",
      ]),
    );
    await page.reload();
    await page.getByText("1 new message since you started", { exact: true }).waitFor();
    await page.getByText("Restored from this browser", { exact: true }).waitFor();
    assert.equal(await page.getByLabel("Draft reply").inputValue(), "Thursday at 10 works for me.");
    assert.equal(await page.locator("#note").inputValue(), "Check the room first.");
    assert(await page.getByRole("button", { name: "Approve reply", exact: true }).isDisabled());
    await page.keyboard.press("1");
    assert.equal(read(b).status, "open");
    await page.getByRole("button", { name: "Mark read and continue" }).click();
    await page.getByRole("button", { name: "Approve reply", exact: true }).click();
    await page.getByRole("button", { name: "Confirm choice" }).click();
    await page.getByRole("heading", { name: "Book the room?" }).waitFor();
    const handoff = read(b).handoff;
    assert.equal(handoff.draft, "Thursday at 10 works for me.");
    assert.equal(handoff.note, "Check the room first.");
    assert.equal(handoff.seenEventId, "date-change");
    assert.equal(read(a).status, "open");
    await nav("History");
    await page.locator(".queue-item").click();
    await page.getByText("Thread activity").click();
    await page.locator(".conversation li").getByText("The room is only available on Thursday.").waitFor();
    await scope.getByRole("button", { name, pressed: true }).waitFor();
    await nav("Jobs");
    await page.reload();
    await page.getByRole("heading", { name: "Reserve the room" }).waitFor();
    await scope.getByRole("button", { name, pressed: true }).waitFor();
    await page.getByRole("button", { name: "Open decision" }).click();
    await page.getByRole("button", { name: "Dismiss", exact: true }).click();
    await page.getByRole("heading", { name: "Inbox clear for " + name }).waitFor();
    await page.getByText(/\d+ items in other projects/).waitFor();
    await page.getByRole("button", { name: "Show all projects" }).click();
    await scope.getByRole("button", { name: "All projects", pressed: true }).waitFor();
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    const position = await scope.boundingBox();
    assert(position.y >= 0 && position.y < 60);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole("button", { name: "New decision" }).click();
    await page.getByLabel("Decision question").fill("Which release window?");
    await page.getByLabel("Context", { exact: true }).fill("Operations can staff Friday or Monday.");
    await page.getByText("Add choices", { exact: true }).click();
    await page.getByLabel("Choice 1", { exact: true }).fill("Friday");
    await page.getByLabel("What happens with choice 1?").fill("Use the current release team.");
    await page.getByLabel("Choice 2", { exact: true }).fill("Monday");
    await page.getByLabel("What happens with choice 2?").fill("Wait for the next shift.");
    await page.getByLabel("Recommend the first choice").check();
    await page.getByLabel("What does this decision hold up?").fill("The release schedule");
    await page.getByRole("button", { name: "Add to inbox" }).click();
    await page.getByText("Recommended", { exact: true }).waitFor();
    await page.getByText("The release schedule", { exact: false }).waitFor();
    await page.getByRole("button", { name: "Monday", exact: true }).click();
    await page.getByRole("button", { name: "Confirm choice" }).click();
    await page.getByRole("button", { name: "Undo", exact: true }).waitFor();
    assert.equal(cli(["list"]).cards.find((c) => c.question === "Which release window?").answer, "Monday");
    await page.goto(url + "/?project=Project+01#inbox/" + a);
    await page.getByRole("heading", { name: "Book the room?" }).waitFor();
    await scope.getByRole("button", { name, pressed: true }).waitFor();
    await page.getByText("The events team holds the room.", { exact: true }).waitFor();
    assert.equal(new URL(page.url()).hash, "#history/" + a);
    assert.deepEqual(errors, []);
    console.log(
      "Passed mobile project selection, scoped Jobs and History, independent thread decisions, reload recovery, and stale approval checks.",
    );
  } finally {
    await ctx.close();
  }
};
