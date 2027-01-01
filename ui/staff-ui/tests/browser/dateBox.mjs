// Types dates with real key presses in a real browser, in the intake form, a row window and the edit window.
// Run it after every change to overrides/src/oan/widgets/dateEntry.ts:
//   APP=<staff UI with node_modules> PLAYWRIGHT=<folder of playwright-core> CHROME=<chrome> node tests/browser/dateBox.mjs [intake|row|edit|past]
// ONLY=<words of a case> runs some of them, ALL=1 lists the passed ones too. PACKAGE=<index.esm.js of another
// @openg2p/registry-widgets> runs them with that one: from 1.2.0 on, a date box is three boxes for its parts.
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const app = path.resolve(process.env.APP);
const overrides = path.resolve(here, '../../overrides/src');
const sectionsSql = path.resolve(here, '../../../../cropsown-extension/src/openg2p_registry_cropsown_extension/meta_data/register-metadata/g2p_register_sections.sql');
const load = (folder, name) => createRequire(path.join(folder, 'package.json'))(name);
const esbuild = load(app, 'esbuild');
const { chromium } = load(path.resolve(process.env.PLAYWRIGHT), path.resolve(process.env.PLAYWRIGHT));

// Extract unchanged date columns, their _ec twins, and cluster_status (when required to reveal the column)
// directly from g2p_register_sections.sql so the past group tests the seeded metadata verbatim.
function loadRealDateColumns() {
    const sql = fs.readFileSync(sectionsSql, 'utf8');
    const schemas = Array.from(sql.matchAll(/'(\{(?:[^']|'')*\})'/g)).map((found) => JSON.parse(found[1].replaceAll("''", "'")));
    const tables = [];
    const visit = (value) => {
        if (!value || typeof value !== 'object') return;
        if (value.widget === 'dialog-table') tables.push(value);
        Object.values(value).forEach(visit);
    };
    schemas.forEach(visit);
    const wanted = [
        ['actual_cultivation_date', false],
        ['sowing_date', true],
        ['observation_date', false],
        ['harvest_date', true],
        ['cluster_harvest_date', true],
        ['planned_date', false],
        ['establishing_date', false],
    ];
    const result = {};
    for (const [field, needsCluster] of wanted) {
        const table = tables.find((one) => one['widget-data-columns']?.some((col) => col['column-key'] === field));
        if (!table) throw new Error(`Cannot find seeded dialog-table column ${field}`);
        const byKey = new Map(table['widget-data-columns'].map((col) => [col['column-key'], col]));
        const cols = [];
        if (needsCluster) cols.push(byKey.get('cluster_status'));
        cols.push(byKey.get(field), byKey.get(`${field}_ec`));
        if (cols.some((col) => !col)) throw new Error(`Missing column definition for ${field} (or ${field}_ec / cluster_status)`);
        result[field] = cols;
    }
    return result;
}
const realDateColumns = loadRealDateColumns();

const out = fs.mkdtempSync(path.join(os.tmpdir(), 'date-box-'));
await esbuild.build({
    entryPoints: [path.join(here, 'dateBox.page.tsx')], bundle: true, outfile: path.join(out, 'app.js'), jsx: 'automatic', logLevel: 'error',
    define: { 'process.env.NODE_ENV': '"development"', 'process.env': '{}' }, nodePaths: [path.join(app, 'node_modules')],
    loader: { '.png': 'dataurl', '.svg': 'dataurl' }, tsconfigRaw: { compilerOptions: { jsx: 'react-jsx' } },
    plugins: [{ name: 'app', setup(build) {
        // Keep the test page and the separately installed widget package on the same React instance.
        build.onResolve({ filter: /^react(?:\/.*)?$/ }, (args) => ({ path: createRequire(path.join(app, 'package.json')).resolve(args.path) }));
        if (process.env.PACKAGE) build.onResolve({ filter: /^@openg2p\/registry-widgets$/ }, () => ({ path: path.resolve(process.env.PACKAGE) }));
        build.onResolve({ filter: /^virtual:crop-date-columns$/ }, () => ({ path: 'crop-date-columns', namespace: 'virtual' }));
        build.onLoad({ filter: /.*/, namespace: 'virtual' }, () => ({ contents: `export default ${JSON.stringify(realDateColumns)};`, loader: 'js' }));
        const stubs = { config: 'const c = { config: {} }; export const useRuntimeConfig = () => c;', image: 'export default () => null;' };
        build.onResolve({ filter: /RuntimeConfigContext$/ }, () => ({ path: 'config', namespace: 'stub' }));
        build.onResolve({ filter: /^next\/image$/ }, () => ({ path: 'image', namespace: 'stub' }));
        build.onLoad({ filter: /.*/, namespace: 'stub' }, (file) => ({ contents: stubs[file.path] }));
        // Our files lie over the platform's, as in the image.
        build.onResolve({ filter: /^(@\/|\.)/ }, (file) => {
            const from = [overrides, path.join(app, 'src')].find((base) => file.resolveDir.startsWith(base));
            if (!from && !file.path.startsWith('@/')) return undefined;
            const name = file.path.startsWith('@/') ? file.path.slice(2) : path.relative(from, path.resolve(file.resolveDir, file.path));
            for (const base of [overrides, path.join(app, 'src')]) for (const end of ['', '.ts', '.tsx', '/index.ts', '/index.tsx']) {
                const found = path.join(base, name + end);
                if (fs.existsSync(found) && fs.statSync(found).isFile()) return { path: found };
            }
            return undefined;
        });
    } }],
});
const page404 = '<!doctype html><link rel="stylesheet" href="/app.css"><style>.fixed[class*="z-[200]"]{position:fixed;z-index:200}</style><div id="root"></div><script src="/app.js"></script>';
const server = http.createServer((request, response) => {
    const file = path.join(out, path.basename(new URL(request.url, 'http://x').pathname) || 'none');
    response.setHeader('Content-Type', file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html');
    response.end(/\.(js|css)$/.test(file) ? (fs.existsSync(file) ? fs.readFileSync(file) : '') : page404);
}).listen(0, '127.0.0.1');
await new Promise((done) => server.once('listening', done));
const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true, args: ['--lang=en-GB'] });

let failed = 0, count = 0;
const FULL = 'Enter the full date';
const PLACES = ['intake', 'row', 'edit'];
const only = process.argv[2];

async function run(place, stored, title, steps, options = {}) {
    if (process.env.ONLY && !title.includes(process.env.ONLY)) return;
    const { field = '', cluster = '', clock = '', timezoneId } = options;
    const inWindow = place === 'row' || place === 'past' || place === 'past-edit';
    const isPast = place === 'past' || place === 'past-edit';
    const context = await browser.newContext({ locale: 'en-GB', ...(timezoneId ? { timezoneId } : {}), viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    if (clock) await page.clock.setFixedTime(new Date(clock));
    page.setDefaultTimeout(5000);
    const problems = [];
    page.on('pageerror', (error) => problems.push(`page error ${String(error).slice(0, 120)}`));
    const BOX = 'input[type="date"], input[placeholder="DD"]';
    const box = page.locator(inWindow ? `.dialog-table-modal :is(${BOX})` : place === 'edit' ? `.edit-controls-container >> xpath=ancestor::*[.//input[@type="date" or @placeholder="DD"]][1] >> ${BOX}` : BOX).first();
    const parts = async () => await box.getAttribute('placeholder') === 'DD';
    const inBox = async () => await parts() ? box.evaluate((day) => ['YYYY', 'MM', 'DD'].map((part) => day.parentElement.querySelector(`[placeholder="${part}"]`).value).filter(Boolean).join('-')) : box.inputValue();
    const saveButton = page.locator(inWindow ? '.dialog-table-modal .mt-6 button:last-child' : place === 'edit' ? '.edit-controls-buttons button:last-child' : '.intake-form-save-btn').first();
    const wait = () => page.waitForTimeout(60);
    const see = async (what, wanted, got) => { if (JSON.stringify(wanted) !== JSON.stringify(got)) problems.push(`${what}: ${JSON.stringify(got)}, not ${JSON.stringify(wanted)}`); };
    const saved = () => page.evaluate((where) => {
        if (where === 'row') return document.querySelector('.dialog-table-modal') ? undefined : (Object.values(window.store.getState().widget.values['date-box'].rows).at(-1).born ?? '');
        const last = window.saves.at(-1);
        if (!last) return undefined;
        const text = JSON.stringify(last);
        return /"born":(?:"([^"]*)"|null)/.exec(text)?.[1] ?? '';
    }, place);
    const act = {
        page, box, parts, see,
        row: () => page.evaluate(() => document.querySelector('.dialog-table-modal') ? undefined : Object.values(window.store.getState().widget.values['date-box'].rows).at(-1)),
        modalOpen: () => page.evaluate(() => document.querySelector('.dialog-table-modal') !== null),
        twin: async () => (await page.locator(`.dialog-table-modal [data-widget-id$="-${field}_ec"] .owt-text`).textContent())?.trim() ?? '',
        messages: async () => [...new Set(await page.locator('.owt-field-error').allTextContents())].join('|'),
        pickCluster: async (label) => {
            const container = page.locator('.dialog-table-modal [data-widget-id$="-cluster_status"]');
            const btn = container.locator('button').first();
            await btn.click();
            await page.getByText(label, { exact: true }).click();
            await wait();
        },
        day: async () => { const size = await box.boundingBox(); await page.mouse.click(size.x + (await parts() ? size.width / 2 : 16), size.y + size.height / 2); },
        type: (keys) => page.keyboard.type(keys, { delay: 12 }),
        over: async (keys) => { await act.day(); await act.type(keys); },
        press: async (...keys) => { for (const key of keys) await page.keyboard.press(key, { delay: 5 }); },
        empty: async () => { await act.day(); await act.press('Backspace', 'ArrowRight', 'Backspace', 'ArrowRight', 'Backspace'); },
        rename: async () => page.locator(inWindow ? '.dialog-table-modal input[type="text"]' : place === 'edit' ? '.edit-controls-container >> xpath=ancestor::*[.//input[@type="date" or @placeholder="DD"]][1] >> input[type="text"]' : 'input[type="text"]').first().fill('B'),
        leave: async () => { await page.mouse.click(3, 3); await wait(); },
        // Where the button is when the mouse goes down, as a person clicks: nothing waits for it to be enabled.
        save: async () => { const size = await saveButton.boundingBox(); await page.mouse.click(size.x + size.width / 2, size.y + size.height / 2, { delay: 40 }); await wait(); await wait(); },
        onSave: () => saveButton.evaluate((button) => document.activeElement === button),
        value: async (wanted) => see('box', wanted, await inBox()),
        message: async (wanted) => see('message', wanted, await act.messages()),
        sent: async (wanted) => see('sent', wanted, await saved()),
    };
    const extra = isPast ? `&field=${encodeURIComponent(field)}${cluster ? `&cluster=${encodeURIComponent(cluster)}` : ''}` : '';
    try {
        await page.goto(`http://127.0.0.1:${server.address().port}/?place=${place}&stored=${stored}${extra}`, { timeout: 30000 });
        if (place === 'edit' || place === 'past-edit') await page.getByRole('button', { name: /edit/i }).first().click();
        if (place === 'row') await page.getByRole('button', { name: /edit/i }).first().click();
        if (isPast) {
            await page.getByRole('button', { name: stored ? /edit/i : /add/i }).first().click();
            if (!stored && cluster) {
                await act.pickCluster(cluster === 'CLUSTERED' ? 'Clustered' : 'Independent');
            }
        }
        await box.waitFor();
        await steps(act);
    } catch (error) { problems.push(String(error).split('\n')[0]); }
    count++;
    const tag = isPast ? `${place} ${field}${stored ? ` (${stored})` : ''}${clock ? ` @${clock}` : ''}` : `${place}, ${stored || 'empty'}`;
    if (problems.length) { failed++; console.log(`FAIL ${tag}: ${title}\n     ${problems.join('\n     ')}`); } else if (process.env.ALL) console.log(`ok   ${tag}: ${title}`);
    await context.close();
}

const jobs = [];
for (const place of only ? PLACES.filter((one) => one === only) : PLACES) for (const stored of ['1985-10-05', '']) {
    const add = (title, steps) => jobs.push(() => run(place, stored, title, steps));
    const HALF = '220119';
    add('a full date, then Save', async (a) => { await a.over('12031987'); await a.leave(); await a.value('1987-03-12'); await a.message(''); await a.save(); await a.sent('1987-03-12'); });
    add('a full date, Save straight from the box', async (a) => { await a.over('12031987'); await a.save(); await a.sent('1987-03-12'); });
    add('half a date: the message, nothing sent', async (a) => {
        await a.over(HALF); await a.leave(); await a.value(stored); await a.message(FULL); await a.save(); await a.sent(undefined);
        // A grey Save, in the edit window of 1.2.0, lets the message go when it is pressed.
        await a.message(place === 'edit' && await a.parts() ? '' : FULL);
    });
    add('half a date, Save straight from the box', async (a) => { await a.over(HALF); await a.save(); await a.sent(undefined); await a.value(stored); await a.message(FULL); });
    add('half a date beside another change: one Save waits, the next goes through', async (a) => {
        await a.rename(); await a.over(HALF); await a.leave(); await a.message(FULL); await a.save(); await a.sent(undefined); await a.save(); await a.sent(stored);
    });
    add('half a date, left with the Tab key', async (a) => {
        await a.over(HALF); await a.press('Tab', 'Tab'); await a.page.waitForTimeout(100); await a.value(stored); await a.message(FULL); await a.save(); await a.sent(undefined);
    });
    add('half a date, left through the calendar button', async (a) => {
        if (!await a.parts()) return;
        await a.over(HALF); await a.box.locator('xpath=../button').click(); await a.leave(); await a.leave(); await a.value(stored); await a.message(FULL); await a.save(); await a.sent(undefined);
    });
    if (stored) add('half a date, then one picked in the calendar', async (a) => {
        if (!await a.parts()) return;
        await a.over(HALF); await a.box.locator('xpath=../button').click();
        await a.page.getByText('15', { exact: true }).last().click(); await a.page.getByRole('button', { name: 'common.ok' }).click();
        await a.leave(); await a.value('1985-10-15'); await a.message(''); await a.save(); await a.sent('1985-10-15');
    });
    if (place === 'edit') add('half a date, then Save with the keyboard alone', async (a) => {
        const parts = await a.parts();
        await a.rename(); await a.over(HALF); await a.press('Tab', 'Tab'); await a.page.waitForTimeout(100); await a.message(FULL);
        for (let time = 0; time < 20 && !await a.onSave(); time++) { await a.press('Tab'); await a.page.waitForTimeout(30); }
        await a.press('Enter'); await a.page.waitForTimeout(150);
        if (!parts) { await a.sent(undefined); for (let time = 0; time < 20 && !await a.onSave(); time++) await a.press('Tab'); await a.press('Enter'); await a.page.waitForTimeout(150); }
        await a.sent(stored);
    });
    for (const times of [1, 2]) {
        add(`the message ${times} time(s), then a whole new date at once`, async (a) => {
            for (let time = 0; time < times; time++) { await a.over(HALF); await a.leave(); await a.message(FULL); }
            await a.over('12031987'); await a.value('1987-03-12'); await a.leave(); await a.value('1987-03-12'); await a.message(''); await a.save(); await a.sent('1987-03-12');
        });
        add(`the message ${times} time(s), then a whole new date and Save straight from the box`, async (a) => {
            for (let time = 0; time < times; time++) { await a.over(HALF); await a.leave(); await a.message(FULL); }
            await a.over('22011990'); await a.save(); await a.sent('1990-01-22');
        });
    }
    add('the message after Save, then a whole new date', async (a) => { await a.over(HALF); await a.save(); await a.message(FULL); await a.over('12031987'); await a.leave(); await a.value('1987-03-12'); await a.message(''); await a.save(); await a.sent('1987-03-12'); });
    add('only the day deleted', async (a) => {
        if (!stored) { await a.over('12031987'); await a.leave(); }
        await a.day(); await a.press('Backspace'); await a.leave(); await a.value(stored || '1987-03-12'); await a.message(FULL);
    });
    add('all deleted, then left', async (a) => {
        if (!stored) await a.over('12031987');
        await a.empty(); await a.leave(); await a.value(''); await a.message('');
        if (stored) { await a.save(); await a.sent(''); }
    });
    add('all deleted, Save straight from the box', async (a) => {
        if (!stored) { await a.over('12031987'); await a.leave(); }
        await a.empty(); await a.save(); await a.message(''); if (stored) await a.sent('');
    });
    add('a date in the future', async (a) => { await a.over('12032090'); await a.leave(); await a.message('Date must be in the past'); await a.save(); await a.sent(undefined); });
    add('a future date, then a right one', async (a) => { await a.over('12032090'); await a.leave(); await a.over('12031987'); await a.leave(); await a.message(''); await a.save(); await a.sent('1987-03-12'); });
    // The platform drops the limits of a field in a row window.
    if (place !== 'row') add('a date that is too early', async (a) => { await a.over('12031700'); await a.leave(); await a.message('Date must be on or after 1900-01-01'); await a.save(); await a.sent(undefined); });
    add('cleared with the button in the calendar', async (a) => {
        if (!stored) { await a.over('12031987'); await a.leave(); }
        // The calendar opens on the grid of days; Clear is the next stop of the Tab key.
        if (await a.parts()) {
            await a.box.locator('xpath=../button').click();
            for (const name of ['common.clear', 'common.ok']) await a.page.getByRole('button', { name }).click();
        } else {
            await a.day(); await a.press('Alt+ArrowDown'); await a.page.waitForTimeout(700);
            await a.press('Tab', 'Enter');
        }
        await a.page.waitForTimeout(200);
        await a.leave(); await a.value(''); await a.message('');
        if (stored) { await a.save(); await a.sent(''); }
    });
}

// Real past-only date columns and their Ethiopian twins from g2p_register_sections.sql, in row windows
// inside both the intake form (past) and the edit / change-request form (past-edit).
if (!only || only === 'past') {
    const PAST_MSG = 'Date must be in the past';
    const PAST_FIELDS = [
        { field: 'actual_cultivation_date', cluster: '' },
        { field: 'sowing_date', cluster: 'INDEPENDENT' },
        { field: 'observation_date', cluster: '' },
        { field: 'harvest_date', cluster: 'INDEPENDENT' },
        { field: 'cluster_harvest_date', cluster: 'CLUSTERED' },
    ];
    const OPEN_FIELDS = [
        { field: 'planned_date', cluster: '' },
        { field: 'establishing_date', cluster: '' },
    ];
    const ethFmt = new Intl.DateTimeFormat('en-GB-u-ca-ethiopic', { timeZone: 'Africa/Addis_Ababa', year: 'numeric', month: '2-digit', day: '2-digit' });
    const gregFmt = new Intl.DateTimeFormat('en-CA', { timeZone: 'Africa/Addis_Ababa', year: 'numeric', month: '2-digit', day: '2-digit' });
    const addDays = (iso, days) => {
        const [y, m, d] = iso.split('-').map(Number);
        const dt = new Date(Date.UTC(y, m - 1, d + days));
        return dt.toISOString().slice(0, 10);
    };
    const ddmmyyyy = (iso) => { const [y, m, d] = iso.split('-'); return `${d}${m}${y}`; };
    const ethOf = (iso) => {
        const parts = Object.fromEntries(ethFmt.formatToParts(new Date(`${iso}T12:00:00Z`)).map((p) => [p.type, p.value]));
        return `${parts.year.replace(/\D/g, '')}-${parts.month}-${parts.day}`;
    };
    const todayEat = gregFmt.format(new Date());
    const tomorrowEat = addDays(todayEat, 1);
    const todayEth = ethOf(todayEat);
    const tomorrowEth = ethOf(tomorrowEat);

    for (const place of ['past', 'past-edit']) {
        for (const { field, cluster } of PAST_FIELDS) {
            const opts = { field, cluster, timezoneId: 'Africa/Addis_Ababa' };
            // (a) + (b): Tomorrow refused and Save holds window (note Ethiopian twin); Today accepted, Ethiopian twin matches, and saved.
            jobs.push(() => run(place, '', 'tomorrow refused and Save holds the window', async (a) => {
                await a.over(ddmmyyyy(tomorrowEat));
                await a.leave();
                await a.message(PAST_MSG);
                const twinShown = await a.twin();
                if (process.env.LOG_NOTES) console.log(`NOTE ${place} ${field} refused(${tomorrowEat}) twin=${JSON.stringify(twinShown)} expected_eth=${JSON.stringify(tomorrowEth)}`);
                await a.save();
                await a.see('modal open', true, await a.modalOpen());
            }, opts));
            jobs.push(() => run(place, '', 'today accepted, Ethiopian twin matches, and saved', async (a) => {
                await a.over(ddmmyyyy(todayEat));
                await a.leave();
                await a.message('');
                await a.see('twin', todayEth, await a.twin());
                await a.save();
                await a.see('modal open', false, await a.modalOpen());
                await a.see('saved', todayEat, (await a.row())?.[field] ?? '');
            }, opts));
            // (c): Stored row with future date opens; changed to past date saves; saving untouched is reported.
            jobs.push(() => run(place, '2090-03-12', 'stored future date changed to past date saves', async (a) => {
                await a.value('2090-03-12');
                await a.over('12031987');
                await a.leave();
                await a.message('');
                await a.see('twin', '1979-07-03', await a.twin());
                await a.save();
                await a.see('modal open', false, await a.modalOpen());
                await a.see('saved', '1987-03-12', (await a.row())?.[field] ?? '');
            }, opts));
            jobs.push(() => run(place, '2090-03-12', 'stored future date saved untouched', async (a) => {
                await a.value('2090-03-12');
                await a.page.waitForTimeout(100);
                const msgBefore = await a.messages();
                await a.save();
                const stillOpen = await a.modalOpen();
                const msgAfter = await a.messages();
                if (process.env.LOG_NOTES) console.log(`NOTE ${place} ${field} untouched future: msgBefore=${JSON.stringify(msgBefore)} stillOpen=${stillOpen} msgAfter=${JSON.stringify(msgAfter)}`);
                await a.see('modal open', true, stillOpen);
                await a.see('message', PAST_MSG, msgAfter);
            }, opts));
            // (d): Africa/Addis_Ababa midnight boundaries with clock set inside each case.
            for (const [clock, acceptIso, refuseIso, label] of [
                ['2027-01-01T21:10:00Z', '2027-01-02', '2027-01-03', '00:10 EAT'],
                ['2027-01-01T20:55:00Z', '2027-01-01', '2027-01-02', '23:55 EAT'],
            ]) {
                const cOpts = { ...opts, clock };
                jobs.push(() => run(place, '', `${label}: ${acceptIso} accepted`, async (a) => {
                    await a.over(ddmmyyyy(acceptIso));
                    await a.leave();
                    await a.message('');
                    await a.see('twin', ethOf(acceptIso), await a.twin());
                    await a.save();
                    await a.see('modal open', false, await a.modalOpen());
                    await a.see('saved', acceptIso, (await a.row())?.[field] ?? '');
                }, cOpts));
                jobs.push(() => run(place, '', `${label}: ${refuseIso} refused`, async (a) => {
                    await a.over(ddmmyyyy(refuseIso));
                    await a.leave();
                    await a.message(PAST_MSG);
                    await a.save();
                    await a.see('modal open', true, await a.modalOpen());
                }, cOpts));
            }
        }
        // (e): planned_date and establishing_date stay unrestricted and accept future dates.
        for (const { field, cluster } of OPEN_FIELDS) {
            jobs.push(() => run(place, '', 'accepts a future date', async (a) => {
                await a.over('12032090');
                await a.leave();
                await a.message('');
                await a.see('twin', ethOf('2090-03-12'), await a.twin());
                await a.save();
                await a.see('modal open', false, await a.modalOpen());
                await a.see('saved', '2090-03-12', (await a.row())?.[field] ?? '');
            }, { field, cluster, timezoneId: 'Africa/Addis_Ababa' }));
        }
    }
}

await Promise.all(Array.from({ length: Number(process.env.JOBS ?? 6) }, async () => { for (let job; (job = jobs.shift());) await job(); }));
await browser.close();
server.close();
fs.rmSync(out, { recursive: true, force: true });
console.log(`${count} cases, ${failed} failed`);
process.exit(failed ? 1 : 0);
