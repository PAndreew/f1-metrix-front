/* Run with a dev/preview server listening. npx playwright install chromium first.
   BASE_URL=http://localhost:5178 node tests/browser-smoke.cjs
   PLAYWRIGHT_MODULE may point at an existing compatible installation.
*/
const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.BROWSER_EXECUTABLE || undefined,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage();
  try {
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const base = process.env.BASE_URL || "http://localhost:5178";
    await page.goto(base);
    await page
      .getByRole("heading", { name: "F1 Metrix", exact: true })
      .waitFor();
    await page.evaluate(() => document.fonts.ready);
    const appearance = await page.evaluate(() => ({
      background: getComputedStyle(document.documentElement).backgroundColor,
      headingFont: getComputedStyle(document.querySelector("h1")).fontFamily,
      fontLoaded: document.fonts.check("16px Orbitron"),
      // The copyright sign is text, not an emoji.
      hasEmoji: /\p{Extended_Pictographic}/u.test(
        document.body.innerText.replace(/©/g, ""),
      ),
    }));
    assert.equal(appearance.background, "rgb(255, 255, 255)");
    assert.match(appearance.headingFont, /Orbitron/);
    assert.equal(appearance.fontLoaded, true);
    assert.equal(appearance.hasEmoji, false);
    await page
      .getByRole("link", { name: "f1metrics", exact: true })
      .first()
      .waitFor();
    // Menu links must not leave a section in the URL: a reload starts at the
    // top with only the rankings open.
    await page.locator(".menu-toggle").click();
    await page.locator('#menu a[href="#/method"]').click();
    await page.waitForFunction(
      () => document.querySelector("#section-method").open && scrollY > 0,
    );
    assert.equal(await page.evaluate(() => location.hash), "");
    await page.reload();
    await page.locator("#rows td.rank").first().waitFor();
    assert.deepEqual(
      await page.evaluate(() => [
        scrollY,
        [...document.querySelectorAll(".results-section[open]")].map(
          (e) => e.id,
        ),
      ]),
      [0, ["section-career"]],
    );
    // The Model page typesets its maths; section links return to the results.
    await page.locator(".menu-toggle").click();
    await page.locator('#menu a[href="#/model"]').click();
    await page.locator(".model-page .katex-display").first().waitFor();
    assert.equal(await page.locator(".katex-error").count(), 0);
    assert.equal(
      await page.locator(".page-head .pill").innerText(),
      "LLM generated",
    );
    await page.locator(".menu-toggle").click();
    await page.locator('#menu a[href="#/rankings"]').click();
    await page.locator("#rows td.rank").first().waitFor();
    await page.locator("#search").waitFor();
    // Driver dots highlight direct teammates without removing other drivers.
    await page.locator(".menu-toggle").click();
    await page.getByRole("link", { name: "Driver teammate graph" }).click();
    const graph = page.getByRole("group", { name: "Driver teammate graph" });
    const graphStatus = page.locator(".teammate-status");
    const norris = graph.getByRole("button", { name: "Lando Norris", exact: true });
    const oscar = graph.getByRole("button", { name: "Oscar Piastri", exact: true });
    const hamilton = graph.getByRole("button", { name: "Lewis Hamilton", exact: true });
    await norris.click();
    assert.equal(await norris.getAttribute("aria-pressed"), "true");
    assert.match(await oscar.getAttribute("class"), /is-neighbor/);
    assert.match(await hamilton.getAttribute("class"), /is-dimmed/);
    assert.equal(await graph.locator("line.is-active").count(), 1);
    assert.ok(await graph.locator("line.is-dimmed").count());
    assert.match(await graphStatus.innerText(), /Lando Norris · 1 direct teammate$/);
    await page.getByRole("button", { name: "Clear selection" }).click();
    assert.equal(await graph.locator(".is-dimmed").count(), 0);
    const season = page.getByRole("combobox", { name: "Teammate graph season" });
    await season.selectOption("all");
    assert.ok(await graph.getByRole("button").count() > 700);
    await page.getByRole("button", { name: "a driver in the teammate graph" }).click();
    await page.getByRole("searchbox", { name: "Search a driver in the teammate graph" }).fill("fangio");
    await page.keyboard.press("Enter");
    assert.match(await graphStatus.innerText(), /Juan Manuel Fangio · \d+ direct teammates/);

    // The latest article has a timing chart, model results and all 71 laps.
    await page.locator("#section-articles > summary").click();
    // The RSS feed is linked and served as a valid feed.
    const feedHref = await page
      .locator("#results-articles .rss-link")
      .getAttribute("href");
    const feed = await page.request.get(new URL(feedHref, base).href);
    assert.equal(feed.status(), 200);
    const xml = await feed.text();
    assert.match(xml, /<item>[\s\S]*#\/posts\/sao-paulo-2026[\s\S]*#\/posts\/driver-or-car/);
    await page.locator("#results-articles .read-more").click();
    await page.locator('#sp26-pace[aria-busy="false"]').waitFor();
    const modelTable = page.getByRole("table", { name: /simulated eligible-finisher ranks/ });
    assert.match(await modelTable.getByRole("row").nth(1).innerText(), /Lando Norris\s+6\.33\s+2–11\s+\+5\.33/);
    await page.getByText("Read all 71 laps and compare the podium’s times").click();
    const lapTable = page.getByRole("table", { name: "Race notes and recorded lap times" });
    assert.equal(await lapTable.locator("tbody tr").count(), 71);
    assert.match(await lapTable.locator("tbody tr").last().innerText(), /71\s+Norris wins by 14\.602/);
    // The previous article remains reachable and its champion picker works.
    await page.getByRole("link", { name: "All posts" }).click();
    await page.getByRole("link", { name: /^Driver or car\?/ }).click();
    await page.locator('#doc-scatter[aria-busy="false"]').waitFor();
    assert.equal(
      await page.locator(".page-head .pill").innerText(),
      "LLM generated",
    );
    await page.locator("#doc-pick .combo-button").click();
    await page.locator("#doc-pick .combo-search").fill("clark");
    await page.keyboard.press("Enter");
    await page.locator("#doc-tab-titles").click();
    await page.locator('#doc-titles[aria-busy="false"]').waitFor();
    assert.deepEqual(errors, []);
    await page.goto(base);
    await page.locator("#rows td.rank").first().waitFor();
    // Next Grand Prix countdown and details dialog.
    assert.match(
      await page.locator(".countdown").innerText(),
      /^(\d+d \d{2}:\d{2}:\d{2}|LIVE)$/,
    );
    await page.locator(".next-gp").click();
    assert.match(
      await page.locator("#gp-dialog").innerText(),
      /Track length[\s\S]*Typical race lap[\s\S]*First held/,
    );
    await page.keyboard.press("Escape");
    assert.equal(
      await page.locator("#gp-dialog").evaluate((d) => d.open),
      false,
    );
    // World champions filter: every row carries a trophy.
    await page.selectOption("#champions", "champions");
    await page.waitForFunction(() =>
      /of 35 drivers$/.test(document.querySelector("#count")?.textContent),
    );
    assert.equal(
      await page.locator("#rows tr").count(),
      await page.locator("#rows tr .trophy").count(),
    );
    await page.selectOption("#champions", "all");
    // Driver names open the Career tab with that driver's per-season curve.
    await page.locator("#search").fill("vettel");
    await page.waitForFunction(
      () => document.querySelectorAll("#rows tr").length === 1,
    );
    await page.locator("#rows .driver-link").click();
    await page.waitForFunction(
      () =>
        document.querySelector("#career-chart")?.getAttribute("aria-busy") ===
        "false",
    );
    assert.equal(
      await page.locator("#career-driver .combo-button").innerText(),
      "82. Sebastian Vettel",
    );
    // Pick from the searchable combo: open, type, choose.
    await page.locator("#career-compare .combo-button").click();
    await page.locator("#career-compare .combo-search").fill("webber");
    await page.locator('#career-compare li[data-value="mark-webber"]').click();
    await page.waitForFunction(() =>
      /Sebastian Vettel[\s\S]*Mark Webber/.test(
        document.querySelector("#career-legend")?.textContent,
      ),
    );
    // Hover across the whole chart; empty tooltips used to throw.
    const career = await page.locator("#career-chart").boundingBox();
    for (let x = career.x; x < career.x + career.width; x += 8)
      await page.mouse.move(x, career.y + career.height / 2);
    // Picking from the plain selects redraws the chart.
    await page.locator("#career-driver .combo-button").click();
    await page.locator("#career-driver .combo-search").fill("hamilton");
    await page.keyboard.press("Enter");
    await page.locator("#career-compare .combo-button").click();
    await page.locator('#career-compare li[data-value=""]').click();
    await page.waitForFunction(() =>
      /^Lewis Hamilton/.test(
        document.querySelector("#career-legend")?.textContent,
      ),
    );
    assert.deepEqual(errors, []);
    await page.locator("#tab-table").click();
    await page.locator("#search").fill("");
    await page.waitForFunction(
      () => document.querySelectorAll("#rows tr").length === 25,
    );
    await page.locator("#search").fill("alonso");
    await page.waitForFunction(
      () =>
        document.querySelector("#count")?.textContent ===
        "Showing 1–1 of 1 drivers",
    );
    assert.match(await page.locator("#rows").textContent(), /Fernando Alonso/);
    assert.equal(await page.locator("#page-select option").count(), 1);
    await page.locator("#search").fill("no_such_driver");
    await page.getByText("No matching drivers.").waitFor();
    await page.locator("#search").fill("");
    await page.waitForFunction(
      () => document.querySelectorAll("#rows tr").length === 25,
    );
    assert.match(await page.locator("#rows tr").first().textContent(), /^1\./);
    await page.locator('#pages [data-page="1"]').click();
    await page.waitForFunction(
      () => document.querySelector("#rows tr td")?.textContent === "26.",
    );
    assert.equal(await page.locator("#rows tr").count(), 25);
    await page.locator('[data-sort="name"]').click();
    await page.waitForFunction(
      () =>
        document.querySelector("#rankings [aria-sort]")?.textContent ===
        "Driver",
    );
    const names = await page.locator("#rows td.name").allTextContents();
    // SQLite orders by code point, as does Array#sort without a comparator.
    assert.deepEqual(names, [...names].sort());
    await page.locator('[data-sort="rank"]').click();
    await page.selectOption("#minimum", "200");
    await page.selectOption("#era", "active");
    await page.waitForFunction(
      () =>
        /^Showing \d+–\d+ of \d+ drivers$/.test(
          document.querySelector("#count")?.textContent,
        ) && document.querySelectorAll("#rows tr").length < 25,
    );
    for (const races of await page
      .locator("#rows td:nth-child(5)")
      .allTextContents())
      assert(Number(races) >= 200);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#download").click(),
    ]);
    assert.equal(download.suggestedFilename(), "f1metrix-filtered-drivers.csv");
    await page.selectOption("#minimum", "0");
    await page.selectOption("#era", "all");
    await page.waitForFunction(
      () => document.querySelectorAll("#rows tr").length === 25,
    );
    await page.locator("#tab-plot").click();
    await page.waitForFunction(
      () =>
        document.querySelector("#drivers-chart")?.getAttribute("aria-busy") ===
        "false",
    );
    assert(await page.locator("#panel-table").isHidden());
    // Hover animates colours; a broken animation config used to throw here
    // ("this._fn is not a function") and blank every chart.
    const plot = await page.locator("#drivers-chart").boundingBox();
    for (let y = plot.y + 20; y < plot.y + 300; y += 12)
      await page.mouse.move(plot.x + plot.width * 0.6, y);
    await page.waitForTimeout(500);
    assert.deepEqual(errors, []);
    await page.locator("#tab-trend").click();
    await page.waitForFunction(
      () =>
        document.querySelector("#trend-chart")?.getAttribute("aria-busy") ===
        "false",
    );
    assert.match(
      await page.locator("#trend-summary").innerText(),
      /Trend: scores (rise|fall) by \d+\.\d+ per decade/,
    );
    await page.locator("#tab-table").click();
    await page.locator("#rankings .info").first().click();
    assert.match(
      await page.locator("#hint-box").innerText(),
      /career strength/,
    );
    await page.keyboard.press("Escape");
    assert(await page.locator("#hint-box").isHidden());
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForFunction(
      () => document.documentElement.scrollWidth <= innerWidth,
      { timeout: 3000 },
    );
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Mobile page overflows viewport",
    );
    await page.screenshot({ path: "/tmp/f1metrix-mobile.png", fullPage: true });
    // Test article rendering with a clearly synthetic, intercepted fixture, never published data.
    await page.route("**/data/publication.json", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      data.articles = [
        {
          id: "test",
          date: "2026-01-01",
          title: "Synthetic test article",
          summary: "Only a browser test fixture.",
          status: "test fixture",
          sections: [
            {
              heading: "Test evidence",
              text: "Context matters.",
              sources: ["f1db"],
            },
          ],
          drivers: [
            {
              driverId: "a",
              assessment: "Insufficient evidence.",
              sources: ["f1db"],
            },
          ],
          evaluations: [
            {
              driverId: "a",
              name: "Test Driver",
              position: 1,
              expectedPosition: 1.5,
              low: 1,
              high: 2,
            },
          ],
          evidence: { limitations: ["Synthetic fixture only."] },
          generation: { model: "test", promptVersion: "test" },
          sources: [{ id: "f1db", url: "https://github.com/f1db/f1db" }],
        },
      ];
      await route.fulfill({ json: data });
    });
    await page.goto(base + "/#/article/test");
    await page.reload();
    await page
      .getByRole("heading", { name: "Synthetic test article" })
      .waitFor();
    await page.getByRole("heading", { name: "Test Driver" }).waitFor();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Article overflows mobile viewport",
    );
    assert.deepEqual(errors, []);
    console.log(
      "Browser smoke passed: SQLite/WASM, search, empty state, numbered pagination, sort, filters, CSV, plot tab, mobile layout, article chart.",
    );
  } catch (error) {
    console.error(
      "Browser state:",
      await page.evaluate(() => ({
        url: location.href,
        search: document.querySelector("#search")?.value,
        count: document.querySelector("#count")?.textContent,
        rows: document.querySelector("#rows")?.textContent,
      })),
    );
    await page.screenshot({
      path: "/tmp/f1metrix-browser-failure.png",
      fullPage: true,
    });
    throw error;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
