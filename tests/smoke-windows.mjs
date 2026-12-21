import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const [program, screenshot] = process.argv.slice(2);
assert.ok(program && process.platform === "win32", "Supply the packaged Windows EXE");

const tempRoot = await realpath(tmpdir());
const state = await mkdtemp(path.join(tempRoot, "agent-usage-smoke-"));
const codex = path.join(state, "codex");
const marker = path.join(state, "active-url.txt");
let app, socket, spawnError;

function localDay(offset) {
  const date = new Date();
  date.setHours(12, 0, 0, 0);
  date.setDate(date.getDate() + offset);
  return date;
}

function count(offset, model, input_tokens, cached_input_tokens, output_tokens) {
  const usage = {input_tokens, cached_input_tokens, output_tokens};
  return {type: "event_msg", timestamp: localDay(offset).toISOString(), payload: {
    type: "token_count", info: {model, last_token_usage: usage, total_token_usage: usage},
  }};
}

async function waitFor(action, description) {
  const deadline = Date.now() + 30000;
  let lastError;
  while (Date.now() < deadline) {
    if (spawnError) throw spawnError;
    if (app?.exitCode && app.exitCode !== 0) throw new Error(`Packaged app exited with ${app.exitCode}`);
    try {
      const value = await action();
      if (value) return value;
    } catch (error) { lastError = error; }
    await delay(180);
  }
  throw new Error(description, {cause: lastError});
}

async function request(url) {
  const response = await fetch(url, {signal: AbortSignal.timeout(2000)});
  assert.ok(response.ok, `Unexpected HTTP status ${response.status}`);
  return response.json();
}

async function testPort() {
  const configured = process.env.AGENT_USAGE_TEST_WEBVIEW_PORT;
  if (configured) {
    const port = Number(configured);
    assert.ok(Number.isInteger(port) && port >= 1024 && port <= 65535);
    return port;
  }
  const reservation = createServer().listen(0, "127.0.0.1");
  await new Promise((resolve, reject) => reservation.once("listening", resolve).once("error", reject));
  const port = reservation.address().port;
  await new Promise((resolve) => reservation.close(resolve));
  return port;
}

try {
  const sessions = path.join(codex, "sessions");
  await mkdir(sessions, {recursive: true});
  const records = [
    {type: "session_meta", payload: {id: "usage-fixture", cwd: path.join(state, "Demo project")}},
    count(-1, "gpt-6.2-sol-medium", 3_000, 2_000, 50),
    count(0, "gpt-6.2-sol-high", 300_000, 10_000, 100),
    count(0, "codex-auto-review", 19, 0, 1),
  ];
  await writeFile(path.join(sessions, "rollout-usage-fixture.jsonl"), records.map((row) => JSON.stringify(row)).join("\n"));

  const port = await testPort();
  app = spawn(path.resolve(program), ["--offline", "--state", state, "--codex-root", codex, "--gemini-root", path.join(state, "agy"),
    "--claude-root", path.join(state, "claude"), "--dsh-root", path.join(state, "dsh"), "--opencode-db", path.join(state,"opencode.db")], {
    windowsHide: true, stdio: "ignore", env: {
      ...process.env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${port} --disable-background-networking`,
    },
  });
  app.once("error", (error) => { spawnError = error; });
  const url = await waitFor(async () => (await readFile(marker, "utf8")).trim(), "Local dashboard failed to start");
  assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/[A-Za-z0-9_-]{32}\/$/);
  const snapshot = await waitFor(async () => (await request(new URL("api/data", url))).snapshot, "No usage snapshot");
  assert.equal(snapshot.sources.codex.read, 1);
  assert.equal(snapshot.sources.agy.state, "missing");
  assert.equal(snapshot.rows.length, 3);

  const page = await waitFor(async () => (await request(`http://127.0.0.1:${port}/json/list`)).find((entry) => entry.url === url),
    "The packaged dashboard did not load in WebView2");
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, {once: true});
    socket.addEventListener("error", reject, {once: true});
  });
  let nextId = 0;
  const pending = new Map();
  socket.addEventListener("message", (event) => {
    const {id, result, error} = JSON.parse(event.data);
    pending.get(id)?.(result, error);
  });
  function command(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++nextId;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`WebView2 did not answer ${method}`));
      }, 5000);
      pending.set(id, (result, error) => {
        clearTimeout(timer);
        pending.delete(id);
        if (error) reject(new Error(error.message));
        else resolve(result);
      });
      socket.send(JSON.stringify({id, method, params}));
    });
  }
  async function run(expression) {
    const response = await command("Runtime.evaluate", {expression, returnByValue: true});
    assert.ok(!response.exceptionDetails, response.exceptionDetails?.exception?.description || "Dashboard script failed");
    return response.result.value;
  }
  const click = (selector) => run(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const content = (selector) => run(`document.querySelector(${JSON.stringify(selector)}).textContent`);
  const select = (id, value) => run(`{
    const control = document.getElementById(${JSON.stringify(id)});
    control.value = ${JSON.stringify(value)};
    control.dispatchEvent(new Event("change"));
  }`);
  const closeCost = () => click("#cost-dialog button[type=submit]");

  await waitFor(() => run("Boolean(window.chrome?.webview && !document.querySelector('#total-cost').disabled)"), "Dashboard did not render usage");
  await command("Emulation.setDeviceMetricsOverride", {width: 560, height: 630, deviceScaleFactor: 1, mobile: false});
  await click("#license-open");
  await waitFor(() => run("document.querySelector('#license-text').dataset.loaded && document.querySelector('#third-party-text').dataset.loaded"), "License files missing");
  assert.match(await content("#license-text"), /LicenseRef-MITNC-1\.0/);
  assert.match(await content("#license-text"), /NO CLAUDE EXCLUSION/);
  assert.match(await content("#third-party-text"), /CCUSAGE LICENSE/);
  await click("#license-dialog button[type=submit]");
  await click("#range-toggle");
  assert.equal(await run(`(() => {
    const menu = document.querySelector('#range-options').getBoundingClientRect();
    const kpis = document.querySelector('.kpis').getBoundingClientRect();
    return menu.width > 0 && menu.right <= innerWidth && menu.bottom <= kpis.top;
  })()`), true);
  await click('#range-options [value="today"]');
  assert.equal(await content('#range-label'), '今天');
  assert.equal(await run("document.querySelector('#range-options').hidden"), true);
  await command("Emulation.clearDeviceMetricsOverride");
  assert.equal(await run("document.querySelector('[data-source=claude]').hidden"), true);
  assert.equal(await run("document.querySelector('[data-source=dsh]').hidden"), true);
  await click("#source-settings");
  const pickSource = (mode) => run(`(() => {
    const mode = document.querySelector('#source-settings-list select');
    mode.value = ${JSON.stringify(mode)};
    mode.dispatchEvent(new Event('change'));
  })()`);
  await pickSource("show");
  await waitFor(() => run("!document.querySelector('[data-source=claude]').hidden"), "Claude Code source did not appear");
  assert.equal((await request(new URL("api/data", url))).sourcePreferences.claude, "show");
  const checkPanels = async (width, count) => {
    await command("Emulation.setDeviceMetricsOverride", {width, height: 850, deviceScaleFactor: 1, mobile: false});
    const layout = await run(`(() => {
      const box = selector => document.querySelector(selector).getBoundingClientRect();
      const chart = box("#chart"), trend = box(".trend"), legend = box(".legend"), sources = box(".sources");
      return {
        sources: document.querySelectorAll(".source-item .source-health time").length,
        extraSpace: trend.bottom - legend.bottom,
        fillsTrack: Math.abs(chart.bottom - legend.top) < 1 && chart.height >= 212,
        aligned: innerWidth <= 650 ? sources.top >= trend.bottom : Math.abs(trend.bottom - sources.bottom) < 1,
        fits: [...document.querySelectorAll(".source-item")].every(x => x.scrollWidth <= x.clientWidth + 1)
      };
    })()`);
    assert.equal(layout.sources, count);
    assert.ok(layout.extraSpace <= 2 && layout.fillsTrack && layout.aligned && layout.fits, JSON.stringify(layout));
  };
  await checkPanels(1366, 3);
  await checkPanels(960, 3);
  await run(`(() => {
    const selector = document.querySelectorAll('#source-settings-list select')[1];
    selector.value = "show";
    selector.dispatchEvent(new Event('change'));
  })()`);
  await waitFor(() => run("!document.querySelector('[data-source=dsh]').hidden"), "DeepSeek Harness source did not appear");
  await checkPanels(960, 4);
  await checkPanels(560, 4);
  const showOC = mode => run("const ocSelect = document.querySelectorAll('#source-settings-list select')[2]; ocSelect.value='" + mode + "';ocSelect.dispatchEvent(new Event('change'))");
  await showOC("show");
  await waitFor(() => run("!document.querySelector('[data-source=opencode]').hidden"), "OpenCode source did not appear");
  await checkPanels(1366, 5);
  await checkPanels(560, 5);
  await run("ocSelect.value='auto';ocSelect.dispatchEvent(new Event('change'))");
  await waitFor(() => run("document.querySelector('[data-source=opencode]').hidden"), "OpenCode source did not hide");
  await command("Emulation.clearDeviceMetricsOverride");
  await run(`(() => {
    const selector = document.querySelectorAll('#source-settings-list select')[1];
    selector.value = "auto";
    selector.dispatchEvent(new Event('change'));
  })()`);
  await waitFor(() => run("document.querySelector('[data-source=dsh]').hidden"), "DeepSeek Harness did not hide");
  await pickSource("hide");
  await waitFor(() => run("document.querySelector('[data-source=claude]').hidden"), "Claude Code source did not hide");
  await click("#source-dialog button[type=submit]");
  await select("range", "today");
  await click("#total-cost");
  assert.equal(await content("#cost-amount"), "$1.1635");
  assert.equal(await content("#cost-priced"), "300,100");
  assert.equal(await content("#cost-unpriced"), "20");
  assert.match(await content("#cost-rates"), /gpt-6\.2-sol-high/);
  assert.match(await content("#cost-rates"), /codex-auto-review/);
  assert.match(await content("#cost-rates"), /单次输入 > 272,000/);
  assert.match(await content("#source-composition"), /找不到数据目录/);
  await closeCost();

  await select("range", "yesterday");
  await click("#table-body .cost-link");
  assert.equal(await content("#cost-amount"), "$0.0027");
  assert.match(await content("#cost-rates"), /gpt-6\.2-sol-medium/);
  assert.doesNotMatch(await content("#cost-rates"), /codex-auto-review/);
  await closeCost();
  await select("model-filter", "codex-auto-review");
  assert.match(await content("#source-composition"), /当前筛选范围内无用量/);
  await click("#clear");
  await select("range", "week");
  const monday = localDay(-((localDay(0).getDay() + 6) % 7));
  const localISO = (date) => [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map((value) => String(value).padStart(2, "0")).join("-");
  assert.equal(await content("#chart-caption"), `${localISO(monday)} 至 ${localISO(localDay(0))}`);
  await click("#clear");
  await click("[data-tab=projects]");
  await click("#table-body .cost-link");
  assert.equal(await content("#cost-amount"), "$1.1662");
  await closeCost();

  if (await run("!document.querySelector('#appearance').hidden")) {
    await click("#appearance");
    const themes = await run("document.documentElement.dataset.themes.split(' ')");
    const names = await run("document.documentElement.dataset.themePreviews.split(' ').filter(Boolean)");
    if (names.length) {
      await waitFor(() => run("Array.from(document.querySelectorAll('.theme-sample img')).every(img=>img.naturalWidth>0)"), "Preview missing");
    }
    assert.equal(await run("document.querySelectorAll('[data-theme-choice]').length"), themes.length);
    for (const id of themes) {
      await click("[data-theme-choice=" + id + "]");
      assert.equal(await run("document.documentElement.dataset.theme"), id);
      if (id !== "classic") {
        await waitFor(() => run("!!document.querySelector('.hero-art canvas, .hero-art img')"), "Missing artwork for " + id);
        await waitFor(() => run("document.querySelector('.seal use').getBBox().width > 0"), "Missing emblem for " + id);
      }
      await click("#appearance");
    }
    await click(themes.includes("flowers") ? "[data-theme-choice=flowers]" : "[data-theme-choice=classic]");
    assert.equal(await run("document.documentElement.dataset.theme"), themes.includes("flowers") ? "flowers" : "classic");
  }
  await click("#price-settings");
  await waitFor(() => run("document.querySelector('#price-model').options.length > 1"), "Price catalog missing");
  assert.equal(await run("document.querySelector('#price-auto').disabled"), true);
  await select("price-model", "gpt-6.3-astra");
  assert.equal(await run("document.querySelector('#price-output').placeholder"), "默认 40");
  assert.match(await content("#price-tier"), /272,000/);
  await select("price-model", "codex-auto-review");
  await run("document.querySelector('#price-input').value='1000'");
  await run("document.querySelector('#price-output').value='0'");
  await click("#price-save");
  await waitFor(() => run("!document.querySelector('#price-reset').disabled"), "Custom price not persisted");
  assert.equal((await request(new URL("api/prices", url))).custom["codex-auto-review"][0], 1000);
  await click("#price-dialog .cost-header button");
  await click("#total-cost");
  assert.equal(await content("#cost-amount"), "$1.1852");
  assert.match(await content("#cost-rates"), /自定义/);
  await closeCost();
  await click("#price-settings");
  await waitFor(() => run("!document.querySelector('#price-reset').disabled"), "Custom price did not reload");
  await click("#price-reset");
  await waitFor(() => run("!document.querySelector('#price-save').disabled && document.querySelector('#price-reset').disabled"), "Price did not reset");
  await click("#price-dialog .cost-header button");
  await click("#total-cost");
  assert.equal(await content("#cost-amount"), "$1.1662");
  await closeCost();
  await click("#source-settings");
  await click("#history-settings summary");
  await click("#history-keep");
  await waitFor(async () => !(await request(new URL("api/data", url))).snapshot.history.keep, "History not disabled");
  await waitFor(() => run("!document.querySelector('#history-keep').disabled"), "History still busy");
  await click("#history-keep");
  await waitFor(async () => (await request(new URL("api/data", url))).snapshot.history.keep, "History not enabled");
  await click("#source-dialog button[type=submit]");
  await click("[data-source=agy]");
  await select("agy-client", "cli");
  assert.match(await content("#source-composition"), /CLI/);
  await click("#clear");
  await click("#price-settings");
  await waitFor(() => run("!document.querySelector('#factor-save').disabled"), "Factor settings not ready");
  await click("#factor-settings summary");
  await run("document.querySelector('#factor-value').value='0.5'");
  await click("#factor-save");
  await waitFor(() => run("document.querySelector('#factor-list').textContent.includes('0.5')"), "Multiplier not saved");
  await click("#price-dialog .cost-header button");
  await click("#total-cost");
  assert.equal(await content("#cost-amount"), "$0.5831");
  assert.match(await content("#cost-rates"), /标准价/);
  await closeCost();

  if (screenshot) {
    await click("[data-tab=overview]");
    await click("#price-settings");
    await waitFor(() => run("!document.querySelector('#price-save').disabled"), "Price editor did not load");
    await select("price-model", "gpt-6.3-astra");
    const {data} = await command("Page.captureScreenshot", {format: "png"});
    await writeFile(screenshot, Buffer.from(data, "base64"));
    await click("#price-dialog .cost-header button");
  }

  // Add synthetic DBs to the isolated test tree while the packed app is running.
  const fixture = spawnSync("python", ["-B", "-c", [
    "import sys, sqlite3",
    "from pathlib import Path",
    "sys.path.insert(0, 'tests')",
    "from test_sources074 import antigravity_db, opencode_fixture",
    "root=Path(sys.argv[1])",
    "path=antigravity_db(root/'agy')",
    "target=root/'agy'/'antigravity-cli'/'conversations'/path.name",
    "target.parent.mkdir(parents=True)",
    "path.rename(target)",
    "db=sqlite3.connect(root/'opencode.db')",
    "opencode_fixture(db)",
    "db.close()",
  ].join("\n"), state], {windowsHide:true});
  assert.equal(fixture.status, 0, fixture.stderr?.toString());
  await rm(path.join(sessions, "rollout-usage-fixture.jsonl"));
  await click("#refresh");
  await waitFor(() => run("!document.querySelector('[data-source=opencode]').hidden"), "OpenCode not detected");
  await click("#clear");
  await select("range","all");
  await click("[data-source=opencode]");
  assert.match(await content("#tokens-info"), /403,756/);
  await click("[data-tab=sessions]");
  assert.match(await content("#table-body"), /Indexed title/);
  await click("[data-source=agy]");
  await select("agy-client","cli");
  assert.match(await content("#tokens-info"), /1,150/);
  await click("[data-source=codex]");
  assert.match(await content("#table-body"), /本机存档/);
  await click("#source-settings");
  await click("#history-clear");
  await click("#history-delete");
  await waitFor(() => run("document.querySelector('#total-tokens').textContent==='0'"), "Archive not cleared");
  await click("#source-dialog button[type=submit]");

  await run("setTimeout(() => document.querySelector('#quit').click(), 100)");
  await waitFor(() => app.exitCode === 0, "Packaged app did not shut down cleanly");
  await assert.rejects(readFile(marker), {code: "ENOENT"});
  console.log("Windows WebView2 smoke test passed: startup, pricing details, date controls, source status and shutdown.");
} finally {
  socket?.close();
  if (app?.pid && app.exitCode === null && app.signalCode === null) {
    spawnSync("taskkill.exe", ["/PID", String(app.pid), "/T", "/F"], {stdio: "ignore", windowsHide: true});
  }
  try {
    const resolved = await realpath(state);
    if (path.dirname(resolved) === tempRoot && path.basename(resolved).startsWith("agent-usage-smoke-")) {
      await rm(resolved, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
    }
  } catch (error) {
    console.warn("Could not clean the temporary smoke test directory:", error.message);
  }
}
