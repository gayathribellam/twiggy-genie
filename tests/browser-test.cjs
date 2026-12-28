const { chromium } = require("playwright-core"),
  assert = require("node:assert/strict"),
  { spawn } = require("child_process");
require("node:fs").mkdirSync("browser-results", { recursive: true });
const server = spawn(
  process.platform === "win32"
    ? ".venv/Scripts/python.exe"
    : ".venv/bin/python",
  ["-m", "uvicorn", "backend.server:app", "--port", "18972", "--log-level", "error"],
  {
    env: { ...process.env, GENIE_OFFLINE: "1", GENIE_DB: ":memory:" },
    stdio: "inherit",
  },
);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  let b;
  try {
    b = await chromium.launch({ channel: "chrome", headless: true });
    const p = await b.newPage({ viewport: { width: 1340, height: 920 } });
    p.setDefaultTimeout(5500);
    const errors = [];
    p.on("pageerror", (e) => {
      errors.push(e.message);
      console.log(e.message);
    });
    p.on("console", (m) => {
      if (m.type() === "error") console.log(m.text());
    });
    const click = (s) => p.locator(s).first().click(),
      shot = (name) =>
        p.screenshot({ path: "browser-results/" + name + ".jpg", quality: 82 });
    for (let n = 0; n < 40; n++) {
      if (server.exitCode !== null) throw Error("Local test server exited");
      try {
        if ((await fetch("http://127.0.0.1:18972/")).ok) break;
      } catch {}
      await wait(250);
    }
    await p.goto("http://127.0.0.1:18972/");
    await p.waitForSelector(".card");
    await p.evaluate(() => document.fonts.ready);
    await shot("wide");
    for (const width of [320, 360, 390, 480, 540, 545, 760, 768, 960, 1300]) {
      await p.setViewportSize({ width, height: 850 });
      assert(
        await p.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            [...document.querySelectorAll("#filters button")].every(
              (b) => b.scrollWidth <= b.offsetWidth + 1,
            ),
        ),
        "overflow at " + width,
      );
    }
    await p.fill("#search", "dosa");
    await p.waitForSelector(".card");
    assert.match(await p.locator(".card").first().innerText(), /dosa/i);
    await p.fill("#search", "");
    await click('[data-filter="Veg only"]');
    assert.equal(await p.locator(".veg.nonveg").count(), 0);
    await p.selectOption("#sort", { index: 1 });
    let prices = await p.locator(".price").allTextContents();
    prices = prices.map((x) => Number(x.slice(1)));
    assert.deepEqual(
      prices,
      [...prices].sort((a, b) => a - b),
    );
    await click("#picks");

    await p.setViewportSize({ width: 390, height: 844 });
    await shot("mobile");
    assert.equal(await p.evaluate(() => document.body.scrollWidth), 390);
    await click("#venues");
    await click(".open");
    await p.waitForSelector("#panel .line");
    await click("#close");
    await click("#picks");
    await click("#account");
    await click("#demo");
    await p.waitForFunction(
      () => document.querySelector("#accountLabel").innerText === "Profile",
    );
    await p.waitForTimeout(500);
    await click(".fav");
    await p.waitForSelector(".fav.on");
    await click("#saved");
    await p.waitForSelector(".card");
    await click(".add button");
    await p.waitForSelector("#panel [data-ask=review]");
    await click("button[aria-label^=Increase]");
    await p.waitForFunction(
      () => document.querySelector("#count").textContent === "2",
    );
    await shot("cart");
    await click("button[aria-label^=Decrease]");
    await p.waitForFunction(
      () => document.querySelector("#count").textContent === "1",
    );
    await click("[data-ask=review]");
    await p.waitForSelector("[data-ask=yes]");
    await p.waitForTimeout(300);
    await shot("preview");
    await click("[data-ask=yes]");
    await p.waitForSelector("#tracking:not([hidden])", { state: "attached" });
    await click("#choices button");
    await p.waitForSelector(".step.done");
    await shot("order");
    await click("#close");
    console.log(
      "Mobile restaurant, demo, saved, cart, preview and checkout OK",
    );
    await p.setViewportSize({ width: 1280, height: 850 });
    await click("#chatToggle");
    await p.evaluate(() => {
      window.SpeechRecognition = class {
        start() {
          this.onresult({ results: [[{ transcript: "yes" }]] });
          this.onend();
        }
        abort() {}
      };
      window.speechSynthesis.speak = (u) => (window.lastSpeech = u.text);
    });
    await click("#send .mic");
    assert.equal(await p.inputValue("#reply"), "yes");
    assert.equal(await p.locator("#feed .user").count(), 2);
    await click("#read");
    await p.fill("#reply", "track order");
    await click("#send .orange");
    await p.waitForFunction(() => window.lastSpeech?.includes("PLACED"));
    await p.evaluate(() => {
      window.SpeechRecognition = class {
        start() {
          this.onerror({ error: "not-allowed" });
          this.onend();
        }
      };
    });
    await click("#send .mic");
    assert.match(await p.innerText("#notice"), /not-allowed/);
    console.log("Simulated voice transcript, readout and permission denial OK");
    await p.waitForFunction(
      () => document.querySelector("#feed").innerText.includes("Accepted"),
      null,
      { timeout: 38000 },
    );
    console.log("SSE accepted in chat");
    await click("#close");
    await click("#orders");
    p.on("dialog", (d) => d.accept());
    await click("[data-cancel]");
    await p.waitForSelector(".order strong");
    assert.match(await p.innerText(".order"), /Cancelled/);
    await click("#close");
    await click("#account");
    await click("#logout");
    await p.waitForSelector('#accountLabel:text("Sign in")');
    await click("#account");
    await click("#switch");
    await p.fill("[name=email]", "phase2@example.org");
    await p.fill("[name=password]", "phase2-testing");
    await p.selectOption("[name=city]", "Hyderabad");
    await click("#authForm .orange");
    await p.waitForFunction(
      () => document.querySelector("#accountLabel").innerText === "Profile",
    );
    await p.waitForSelector("#drawer", { state: "hidden" });
    assert.equal(await p.inputValue("#city"), "Hyderabad");
    await p.fill("#prompt", "a dessert under 150");
    assert.equal(await p.inputValue("#prompt"), "a dessert under 150");
    await click("#heroForm .orange");
    await p.waitForSelector("#choices button").catch(async (e) => {
      console.log(await p.innerText("#feed"));
      throw e;
    });
    await p.waitForTimeout(350);
    await click("#choices button");
    await p.waitForSelector('#choices button[data-ask="option 1"]');
    await p.waitForTimeout(350);
    await click("#choices button");
    await p.waitForSelector("#choices [data-ask=yes]");
    await shot("alt");
    assert.deepEqual(errors, []);
    console.log("Cancellation, signup and revised budget choices OK");
  } finally {
    if (b) await b.close();
    server.kill();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
