import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  DEFAULT_VIEW,
  SUBMISSIONS_VIEW_KEY,
  TOGGLE_ATTR,
  VIEW_TOGGLE_CSS,
  readView,
  storeView,
} from '../ui/staff-ui/overrides/src/oan/viewToggle.ts';

const root = new URL('../', import.meta.url);
const read = (path) => readFileSync(new URL(path, root), 'utf8');
const page = read('ui/staff-ui/overrides/src/app/[locale]/intake-form/[type]/page.tsx');
const toggle = read('ui/staff-ui/overrides/src/oan/ListCardToggle.tsx');

const memory = (initial = {}) => {
  const data = { ...initial };
  return { data, getItem: (k) => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = v; } };
};

test('Submissions open in List unless Card was chosen (G2R-918)', () => {
  assert.equal(DEFAULT_VIEW, 'list');
  assert.equal(readView(memory()), 'list');
  assert.equal(readView(memory({ [SUBMISSIONS_VIEW_KEY]: 'card' })), 'card');
  assert.equal(readView(memory({ [SUBMISSIONS_VIEW_KEY]: 'grid' })), 'list');
  assert.equal(readView(undefined), 'list');
  assert.equal(readView({ getItem: () => { throw new Error('blocked'); } }), 'list');
});

test('the choice is kept under the key the platform list reads', () => {
  const storage = memory();
  storeView('card', storage);
  assert.deepEqual(storage.data, { intakeFormListView: 'card' });
  assert.doesNotThrow(() => storeView('list', { setItem: () => { throw new Error('full'); } }));
});

test('the switch sits after the pagination and replaces the three-dot menu on this page only', () => {
  assert.match(VIEW_TOGGLE_CSS, new RegExp(`\\[${TOGGLE_ATTR}\\] \\{ order: 1; \\}`));
  assert.match(VIEW_TOGGLE_CSS, /\[data-oan-view-toggle\] ~ div:has\(> button\[aria-haspopup="true"\] > svg\.lucide-ellipsis-vertical\) \{ display: none; \}/);
  assert.match(toggle, /<style>\{VIEW_TOGGLE_CSS\}<\/style>/);
});

test('two buttons, the active one pressed and highlighted, one click to switch', () => {
  assert.match(toggle, /role="group"/);
  assert.match(toggle, /aria-pressed=\{active\}/);
  assert.match(toggle, /if \(!active\) onChange\(value\);/);
  assert.match(toggle, /t\.has\('list_view'\)/);
  assert.match(toggle, /t\.has\('card_view'\)/);
});

test('switching keeps search, sort and page: only the list is opened again in the new view', () => {
  assert.match(page, /<EntityListPage<IntakeFormSubmission>\s+key=\{view\}/);
  assert.match(page, /defaultView=\{view\}\s+viewStorageKey=\{SUBMISSIONS_VIEW_KEY\}/);
  assert.match(page, /<ListCardToggle view=\{view\} onChange=\{changeView\} \/>/);
  assert.match(page, /const changeView = \(next: ListView\) => \{\s+storeView\(next\);\s+setView\(next\);/);
  // search, sort and page are the page's own state, not the list's
  assert.match(page, /const \[searchQuery, setSearchQuery\] = useState/);
  assert.match(page, /const \[currentPage, setCurrentPage\] = useState\(1\)/);
});
