import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { ecYearLabel, relabelYears, YEAR_SELECT } from '../ui/staff-ui/overrides/src/oan/widgets/ecYear.ts';

const root = new URL('../', import.meta.url);
const popup = readFileSync(new URL('ui/staff-ui/overrides/src/oan/widgets/calendarPopup.ts', root), 'utf8');

test('every era name the browsers give becomes EC (G2R-920)', () => {
  for (const label of ['2019 AA', '2019 AM', '2019 ERA1', '2019 ERA0', '2019 A.M.', '2019 ዓ.ም', ' 2019 AA ']) {
    assert.equal(ecYearLabel(label), '2019 EC', label);
  }
});

test('a label that is already EC, a bare year or another text is left alone', () => {
  for (const label of ['2019 EC', '2019', '', 'Year', 'Meskerem 2019', '2019 Ethiopian calendar (2026)']) {
    assert.equal(ecYearLabel(label), label, label);
  }
});

const text = (value) => ({ nodeType: 3, nodeValue: value });
const option = (node) => ({ firstChild: node, childNodes: node ? [node] : [] });

test('only the Year options are relabelled, in their own text node, once', () => {
  const nodes = [text('2018 AA'), text('2019 AA'), text('2020 EC')];
  const asked = [];
  const fakePopup = {
    querySelectorAll(selector) {
      asked.push(selector);
      return nodes.map(option);
    },
  };
  assert.equal(relabelYears(fakePopup), 2);
  assert.deepEqual(nodes.map((n) => n.nodeValue), ['2018 EC', '2019 EC', '2020 EC']);
  assert.deepEqual(asked, [`${YEAR_SELECT} option`]);
  assert.equal(YEAR_SELECT, 'select[aria-label="Year"]');
  // A second pass (the observer seeing its own change) writes nothing.
  assert.equal(relabelYears(fakePopup), 0);
});

test('an option without a single text node is skipped', () => {
  const fakePopup = { querySelectorAll: () => [option(null), { firstChild: { nodeType: 1, nodeValue: null }, childNodes: [{}] }] };
  assert.equal(relabelYears(fakePopup), 0);
});

test('the open calendar popup relabels its years and stops watching when it closes', () => {
  assert.match(popup, /import \{ relabelYears \} from '\.\/ecYear';/);
  assert.match(popup, /years\.observe\(popup, \{ childList: true, subtree: true, characterData: true \}\)/);
  assert.match(popup, /years\.disconnect\(\)/);
});
