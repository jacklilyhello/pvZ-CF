const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');

const { chromium } = require(path.join(process.env.PLAYWRIGHT_DIRECTORY, 'node_modules', 'playwright'));
const target = new URL(process.env.GOTY_TARGET_URL);
const evidence = process.env.GOTY_EVIDENCE_DIRECTORY;
const sourceCommit = process.env.GOTY_SOURCE_COMMIT;
const fixturePak = 'Synthetic browser acceptance fixture only\n';
const fixtureProperties = '<SyntheticBrowserFixture/>\n';

async function openHome(page) {
    const response = await page.goto(target.href, { waitUntil: 'domcontentloaded' });
    assert.equal(response.status(), 200);
    await page.locator('#browse-folder-btn').waitFor({ state: 'visible' });
    await page.locator('#browse-zip-btn').waitFor({ state: 'visible' });
    assert.equal(await page.locator('#drop-zone.ready').count(), 0);
    assert.equal(await page.getByText(/Glasshouse Relay|温室防线|开始试玩/i).count(), 0);
}

async function chooseFolder(page, folder) {
    const [chooser] = await Promise.all([
        page.waitForEvent('filechooser'),
        page.locator('#browse-folder-btn').click(),
    ]);
    await chooser.setFiles(folder);
    await page.getByRole('button', { name: 'Start Game', exact: true }).waitFor({ state: 'visible' });
}

async function chooseZip(page, archive) {
    const [chooser] = await Promise.all([
        page.waitForEvent('filechooser'),
        page.locator('#browse-zip-btn').click(),
    ]);
    await chooser.setFiles(archive);
    await page.getByRole('button', { name: 'Start Game', exact: true }).waitFor({ state: 'visible' });
}

async function main() {
    assert.match(sourceCommit, /^[a-f0-9]{40}$/);
    await fs.mkdir(evidence, { recursive: true });
    const fixture = await fs.mkdtemp(path.join(os.tmpdir(), 'goty-web-fixture-'));
    const folder = path.join(fixture, 'files');
    const archive = path.join(fixture, 'fixture.zip');
    await fs.mkdir(path.join(folder, 'properties'), { recursive: true });
    await fs.writeFile(path.join(folder, 'main.pak'), fixturePak);
    await fs.writeFile(path.join(folder, 'properties', 'resources.xml'), fixtureProperties);
    execFileSync('python3', ['-c', `
import pathlib, sys, zipfile
with zipfile.ZipFile(sys.argv[2], 'w') as archive:
    for name in ('main.pak', 'properties/resources.xml'):
        archive.write(pathlib.Path(sys.argv[1]) / name, name)
`, folder, archive]);

    const report = {
        url: target.href,
        sourceCommit,
        scope: 'Synthetic file input, opt-in IndexedDB, GOTY launch bridge and native missing-manifest rejection. No original assets or gameplay.',
        passed: false,
        checks: [],
        browserErrors: [],
        outboundWrites: [],
        crossOriginRequests: [],
    };
    let browser;
    let page;
    try {
        browser = await chromium.launch({
            headless: true,
            args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
        });
        const context = await browser.newContext({ serviceWorkers: 'block' });
        context.on('request', request => {
            if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) {
                report.outboundWrites.push({ method: request.method(), url: request.url() });
            }
            const { origin, protocol } = new URL(request.url());
            if (['http:', 'https:'].includes(protocol) && origin !== target.origin) {
                report.crossOriginRequests.push(request.url());
            }
        });
        context.on('page', opened => opened.on('pageerror', error => report.browserErrors.push(error.message)));

        const info = await context.request.get(new URL('build-info.json', target).href);
        assert.equal(info.status(), 200);
        assert.equal((await info.json()).sourceCommit, sourceCommit, 'Pages must serve the verified artifact');
        for (const removed of ['demo/manifest.json', 'evidence/glasshouse-relay.png']) {
            assert.equal((await context.request.get(new URL(removed, target).href)).status(), 404, removed);
        }
        report.checks.push('Expected source commit served and removed trial URLs return 404');

        page = await context.newPage();
        const wasmPromise = page.waitForResponse(response => response.url() === new URL('pvz-portable.wasm', target).href);
        const jsZipPromise = page.waitForResponse(response => response.url() === new URL('jszip.min.js', target).href);
        await openHome(page);
        const [wasm, jsZip] = await Promise.all([wasmPromise, jsZipPromise]);
        assert.equal(wasm.status(), 200);
        assert.equal(wasm.headers()['content-type'].split(';')[0], 'application/wasm');
        assert.equal(jsZip.status(), 200);
        assert.match(jsZip.headers()['content-type'], /^(?:application|text)\/javascript(?:;|$)/);
        await page.evaluate(() => window.moduleReadyPromise);
        report.checks.push('Fresh session shows GOTY folder and ZIP entry points and initializes the WASM runtime');
        await page.screenshot({ path: path.join(evidence, 'goty-import.png') });

        assert.equal(await page.locator('#remember-resources').isChecked(), false);
        await chooseZip(page, archive);
        await page.close();
        page = await context.newPage();
        await openHome(page);
        assert.equal(await page.locator('#forget-resources').isVisible(), false);
        report.checks.push('ZIP import works with same-origin JSZip and does not persist without opt-in');

        await chooseFolder(page, folder);
        await page.locator('#remember-resources').check();
        await page.locator('#forget-resources').waitFor({ state: 'visible' });
        await page.close();
        page = await context.newPage();
        let restoredChoosers = 0;
        page.on('filechooser', () => { ++restoredChoosers; });
        const response = await page.goto(target.href, { waitUntil: 'domcontentloaded' });
        assert.equal(response.status(), 200);
        const launcher = page.getByRole('button', { name: 'Start Game', exact: true });
        await launcher.waitFor({ state: 'visible' });
        await page.locator('#forget-resources').waitFor({ state: 'visible' });
        assert.equal(restoredChoosers, 0);
        await page.screenshot({ path: path.join(evidence, 'goty-remembered.png') });
        report.checks.push('Explicit opt-in restores the launch-ready browser state without another file selection');

        // Capture the unchanged WASM entry point and its input bytes, then stop before gameplay.
        await page.evaluate(async () => {
            await window.moduleReadyPromise;
            if (typeof window.Module.callMain !== 'function' || !window.Module.FS) {
                throw new Error('Missing Emscripten launch or filesystem exports');
            }
            window.Module.callMain = args => {
                const decode = virtualPath => new TextDecoder().decode(window.Module.FS.readFile(virtualPath));
                window.gotyLaunchBridge = {
                    args,
                    pak: decode('/main.pak'),
                    properties: decode('/properties/resources.xml'),
                };
            };
        });
        await launcher.click();
        await page.waitForFunction(() => Boolean(window.gotyLaunchBridge));
        assert.deepEqual(await page.evaluate(() => window.gotyLaunchBridge), {
            args: [], pak: fixturePak, properties: fixtureProperties,
        });
        report.checks.push('Launch writes the restored bytes to the original VFS paths and calls the ordinary entry point without trial arguments');

        const freshContext = await browser.newContext({ serviceWorkers: 'block' });
        await openHome(await freshContext.newPage());
        await freshContext.close();
        report.checks.push('A separate browser context still requires its own initial import');

        await page.close();
        page = await context.newPage();
        await page.goto(target.href, { waitUntil: 'domcontentloaded' });
        const forget = page.locator('#forget-resources');
        await forget.waitFor({ state: 'visible' });
        await forget.click();
        await forget.waitFor({ state: 'hidden' });
        await page.reload({ waitUntil: 'domcontentloaded' });
        await page.locator('#browse-folder-btn').waitFor({ state: 'visible' });
        assert.equal(await page.locator('#drop-zone.ready').count(), 0);
        assert.deepEqual(report.outboundWrites, [], 'Unexpected network write from browser');
        assert.deepEqual(report.crossOriginRequests, [], 'Unexpected cross-origin resource request');
        assert.deepEqual(report.browserErrors, [], 'Uncaught browser errors');
        report.checks.push('Forgetting the resource pack persists across reload and the browser sent no network writes');

        // Invoke the real native entry point with no game manifest; it must report the error and exit.
        await fs.rename(path.join(folder, 'properties', 'resources.xml'), path.join(folder, 'properties', 'fixture.txt'));
        const nativeContext = await browser.newContext({ serviceWorkers: 'block' });
        page = await nativeContext.newPage();
        await openHome(page);
        await chooseFolder(page, folder);
        const [resourceError] = await Promise.all([
            page.waitForEvent('console', {
                predicate: message => message.text().includes('Please place main.pak and the properties/ folder'),
            }),
            page.getByRole('button', { name: 'Start Game', exact: true }).click(),
        ]);
        report.nativeResourceError = resourceError.text();
        await page.locator('#browse-folder-btn').waitFor({ state: 'visible' });
        report.checks.push('The real WASM startup rejected the synthetic pack with no resource manifest and returned to import');
        await nativeContext.close();
        report.passed = true;
    } catch (error) {
        report.error = error.stack;
        if (page) {
            await page.screenshot({ path: path.join(evidence, 'goty-browser-failure.png'), timeout: 5000 }).catch(() => {});
        }
        throw error;
    } finally {
        await browser?.close();
        await fs.rm(fixture, { recursive: true, force: true });
        await fs.writeFile(path.join(evidence, 'browser-report.json'), JSON.stringify(report, null, 2));
        if (process.env.GITHUB_STEP_SUMMARY) {
            const checks = report.checks.map(check => `- ${check}`).join('\n');
            await fs.appendFile(process.env.GITHUB_STEP_SUMMARY,
                `\n### GOTY browser acceptance\n\n${report.passed ? 'Passed' : 'Failed'} on ${target.href}\n\n${report.scope}\n\n${checks}\n`);
        }
        console.log(JSON.stringify(report, null, 2));
    }
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
