const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");

const { chromium } = require(path.join(process.env.PLAYWRIGHT_DIRECTORY, "node_modules", "playwright"));
const targetUrl = new URL(process.env.DEMO_TARGET_URL);
const evidenceDirectory = process.env.DEMO_EVIDENCE_DIRECTORY;
const expectedSource = process.env.DEMO_SOURCE_COMMIT;
const firstStageTile = { x: 240, y: 330, column: 2, row: 2, canvasWidth: 800, canvasHeight: 600 };

async function nextEngineEvent(page, name, after = -1) {
    const handle = await page.waitForFunction(
        ({ name, after }) => window.demoAcceptanceEvents.find(
            detail => (detail.event === name || detail.event === "error") && detail.sequence > after,
        ),
        { name, after },
        { timeout: 25000, polling: 50 },
    ).catch(error => {
        throw new Error(`Engine did not emit "${name}" after event ${after}`, { cause: error });
    });
    const observation = await handle.jsonValue();
    await handle.dispose();
    assert.notEqual(observation.event, "error", `Native trial failed: ${observation.message}`);
    console.log(`Engine ${name}`, JSON.stringify(observation));
    return observation;
}

function assertSuccessfulResponse(responses, url, mimeType) {
    const response = responses.find(candidate => candidate.url === url.href && candidate.status === 200);
    assert(response, `No HTTP 200 for ${url.href}`);
    if (mimeType) {
        assert.equal(response.contentType.split(";")[0], mimeType, `Unexpected MIME type for ${url.href}`);
    }
}

async function main() {
    const report = {
        url: targetUrl.href,
        setup: "New Chromium context, default cache and storage, no selected local files.",
        passed: false,
        fileChooserCount: 0,
        engineEvents: [],
        responses: [],
        failedRequests: [],
        browserErrors: [],
        console: [],
    };
    await fs.mkdir(evidenceDirectory, { recursive: true });

    let browser;
    let page;
    try {
        browser = await chromium.launch({
            headless: true,
            args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        });
        const context = await browser.newContext({
            viewport: { width: 1000, height: 760 },
            serviceWorkers: "block",
        });
        page = await context.newPage();
        page.on("filechooser", () => report.fileChooserCount++);
        page.on("pageerror", error => report.browserErrors.push(error.message));
        page.on("console", message => report.console.push({ type: message.type(), text: message.text() }));
        page.on("requestfailed", request => report.failedRequests.push({
            url: request.url(),
            error: request.failure()?.errorText,
        }));
        page.on("response", response => report.responses.push({
            url: response.url(),
            status: response.status(),
            contentType: response.headers()["content-type"] ?? "",
        }));
        await page.addInitScript(() => {
            window.demoAcceptanceEvents = [];
            window.addEventListener("pvz-trial", event => {
                window.demoAcceptanceEvents.push({
                    ...event.detail,
                    sequence: window.demoAcceptanceEvents.length,
                });
            });
        });

        const homepage = await page.goto(targetUrl.href, { waitUntil: "domcontentloaded" });
        assert.equal(homepage.status(), 200);
        const buildInfo = await page.request.get(new URL("build-info.json", targetUrl).href);
        assert.equal(buildInfo.status(), 200);
        report.sourceCommit = (await buildInfo.json()).sourceCommit;
        assert.equal(report.sourceCommit, expectedSource, "The served build must match the preview source commit");
        const start = page.getByRole("button", { name: "开始试玩" });
        await start.waitFor({ state: "visible" });
        await page.getByText("导入自己的 GOTY 素材", { exact: true }).waitFor({ state: "visible" });

        const assetDirectory = new URL("demo/", targetUrl);
        const manifestUrl = new URL("manifest.json", assetDirectory);
        const [manifestResponse] = await Promise.all([
            page.waitForResponse(response => response.url() === manifestUrl.href),
            start.click(),
        ]);
        assert.equal(manifestResponse.status(), 200);
        const manifest = await manifestResponse.json();
        assert(Array.isArray(manifest.files) && manifest.files.length > 0, "Missing demo assets in the manifest");

        const ready = await nextEngineEvent(page, "ready");
        const canvas = page.locator("#canvas");
        await canvas.waitFor({ state: "visible" });
        const bounds = await canvas.boundingBox();
        assert(bounds && bounds.width > 0 && bounds.height > 0, "Native game canvas has no display area");
        await page.mouse.click(
            bounds.x + bounds.width * firstStageTile.x / firstStageTile.canvasWidth,
            bounds.y + bounds.height * firstStageTile.y / firstStageTile.canvasHeight,
        );

        const planting = await nextEngineEvent(page, "plant", ready.sequence);
        const enemy = await nextEngineEvent(page, "spawn", planting.sequence);
        const projectile = await nextEngineEvent(page, "fire", enemy.sequence);
        const impact = await nextEngineEvent(page, "hit", projectile.sequence);
        assert.equal(planting.column, firstStageTile.column);
        assert.equal(planting.row, firstStageTile.row);
        assert.equal(enemy.row, planting.row, "The enemy must enter the occupied lane");
        assert.equal(projectile.row, planting.row, "The projectile must come from the planted lane");
        assert.equal(impact.row, enemy.row, "The impact must hit an enemy in that lane");
        assert(impact.value > 0, "A projectile hit must deal positive damage");
        assert.equal(report.fileChooserCount, 0, "The demo must never open a file chooser");
        assert.deepEqual(report.browserErrors, [], "Uncaught browser exceptions");
        assertSuccessfulResponse(report.responses, new URL("pvz-portable.js", targetUrl));
        assertSuccessfulResponse(report.responses, new URL("pvz-portable.wasm", targetUrl), "application/wasm");
        for (const asset of manifest.files) {
            const url = new URL(asset, assetDirectory);
            assert(url.href.startsWith(assetDirectory.href), `Demo asset outside the site path: ${asset}`);
            assertSuccessfulResponse(report.responses, url);
        }

        await page.screenshot({ path: path.join(evidenceDirectory, "original-first-stage.png") });
        report.observations = { ready, planting, enemy, projectile, impact };
        report.passed = true;
    } catch (error) {
        report.error = error.stack;
        console.error("Browser console:", JSON.stringify(report.console));
        if (page) {
            await page.screenshot({ path: path.join(evidenceDirectory, "browser-failure.png"), timeout: 5000 }).catch(() => {});
        }
        throw error;
    } finally {
        if (page) {
            report.engineEvents = await page.evaluate(() => window.demoAcceptanceEvents).catch(() => []);
        }
        await browser?.close();
        await fs.writeFile(path.join(evidenceDirectory, "browser-report.json"), JSON.stringify(report, null, 2));
        if (process.env.GITHUB_STEP_SUMMARY) {
            const result = report.passed
                ? "Passed. Opened the site, clicked the demo entrance, placed a plant, saw an enemy spawn, and verified a projectile hit."
                : `Failed. ${report.error?.split("\n")[0] ?? "Check the browser job log."}`;
            await fs.appendFile(process.env.GITHUB_STEP_SUMMARY, `\n### Browser acceptance\n\n${targetUrl.href}\n\n${result}\n`);
        }
        console.log("Observed native events:", JSON.stringify(report.engineEvents));
        console.log("Failed requests:", JSON.stringify(report.failedRequests));
        console.log("Browser errors:", JSON.stringify(report.browserErrors));
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
