import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { hiddenRowCells, rowParts, rowWindowColumns } from '../ui/staff-ui/overrides/src/oan/widgets/rowRules.ts';

const metadata = readFileSync(new URL('../cropsown-extension/src/openg2p_registry_cropsown_extension/meta_data/register-metadata/g2p_register_sections.sql', import.meta.url), 'utf8');
const schemas = [...metadata.matchAll(/'(\{(?:[^']|'')*\})'/g)].map((found) => JSON.parse(found[1].replaceAll("''", "'")));
const tables = [];
const walk = (node) => {
  if (!node || typeof node !== 'object') return;
  if (Array.isArray(node['widget-data-columns'])) tables.push(node['widget-data-columns']);
  Object.values(node).forEach(walk);
};
schemas.forEach(walk);

function columnsOf(stage) {
  const own = { sowing: 'area_sown', harvest: 'area_harvested' }[stage];
  const matches = tables.filter((columns) => columns.some((column) => column['column-key'] === own) && rowParts(columns).length);
  assert.equal(matches.length, 1, stage);
  return matches[0];
}

function shows(options, values) {
  const rules = options?.actions ?? (options?.action && options?.condition ? [options] : []);
  let visible = true;
  for (const rule of rules) {
    const { field, operator, value } = rule.condition ?? {};
    const current = values?.[field];
    const match = operator === 'notEmpty'
      ? current !== null && current !== undefined && current !== ''
      : operator === 'contains'
        ? (typeof current === 'string' ? current.includes(value) : Array.isArray(current) && current.includes(value))
        : false;
    if (rule.action === 'show') visible = match;
    if (rule.action === 'hide') visible = !match;
  }
  return visible;
}

// Mirrors the dialog reset effect: condition.field and widget-reset-when are watched;
// a changed field empties its dependents, and changes are processed until stable.
function resetEffect(columns, row, baseline) {
  const watched = new Set();
  for (const column of columns) {
    const field = column['widget-data-options']?.condition?.field;
    if (typeof field === 'string') watched.add(field);
    if (typeof column['widget-reset-when'] === 'string') watched.add(column['widget-reset-when']);
  }
  let changed;
  let rounds = 0;
  do {
    changed = false;
    assert.ok(++rounds < columns.length + 2, 'reset effect settles');
    for (const field of watched) {
      const previous = baseline[field];
      const current = row[field];
      baseline[field] = current;
      if (previous === undefined || previous === null || previous === '' || previous === current) continue;
      for (const column of columns) {
        const key = column['column-key'];
        if (!key || key === field) continue;
        if (column['widget-data-options']?.condition?.field === field || column['widget-reset-when'] === field) {
          if (row[key] !== null && row[key] !== undefined) {
            row[key] = null;
            changed = true;
          }
        }
      }
    }
  } while (changed);
}

const statuses = {
  both: ['CLUSTERED', 'INDEPENDENT'],
  clustered: ['CLUSTERED'],
  independent: ['INDEPENDENT'],
  none: [],
};
const changes = [
  ['both', 'clustered'], ['both', 'independent'],
  ['clustered', 'independent'], ['independent', 'clustered'],
  ['clustered', 'both'], ['independent', 'both'],
  ['both', 'none'], ['clustered', 'none'], ['independent', 'none'],
];

function changeRow(columns, from, to, protect) {
  const visibleColumns = protect ? rowWindowColumns(columns, {}, shows) : columns;
  const row = Object.fromEntries(columns.map((column) => [column['column-key'], `kept:${column['column-key']}`]));
  row.cluster_status = statuses[from];
  for (const key of hiddenRowCells(columns, row, shows)) row[key] = null;
  const wasVisible = new Set(columns.filter((column) => shows(column['widget-data-options'], row)).map((column) => column['column-key']));
  const resetColumns = protect ? rowWindowColumns(columns, row, shows) : visibleColumns;
  const baseline = Object.fromEntries(columns.flatMap((column) => {
    const field = column['widget-data-options']?.condition?.field;
    return typeof field === 'string' ? [[field, row[field]]] : [];
  }));
  for (const column of columns) {
    const field = column['widget-reset-when'];
    if (typeof field === 'string' && !(field in baseline)) baseline[field] = row[field];
  }
  row.cluster_status = statuses[to];
  resetEffect(resetColumns, row, baseline);
  for (const key of hiddenRowCells(resetColumns, row, shows)) row[key] = null;
  const visible = new Set(resetColumns.filter((column) => shows(column['widget-data-options'], row)).map((column) => column['column-key']));
  const lost = [...wasVisible].filter((key) => key !== 'cluster_status' && visible.has(key) && row[key] !== `kept:${key}`);
  const stale = [...resetColumns].map((column) => column['column-key']).filter((key) => key !== 'cluster_status' && !visible.has(key) && row[key] !== null);
  return { lost, stale };
}

test('Sowing and Harvest status changes keep visible values and empty newly hidden values', () => {
  const lostOnOldCode = [];
  for (const stage of ['sowing', 'harvest']) {
    const columns = columnsOf(stage);
    assert.equal(columns.some((column) => column['widget-reset-when'] === 'cluster_status'), false, `${stage}: no reset-when dependency on cluster_status`);
    for (const [from, to] of changes) {
      const old = changeRow(columns, from, to, false);
      if (old.lost.length) lostOnOldCode.push(`${stage} ${from}->${to}: ${old.lost.join(', ')}`);
      const actual = changeRow(columns, from, to, true);
      assert.deepEqual(actual.lost, [], `${stage} ${from}->${to}: visible values lost`);
      assert.deepEqual(actual.stale, [], `${stage} ${from}->${to}: hidden values remain`);
    }
  }
  assert.ok(lostOnOldCode.length, 'the old reset rules must reproduce the value loss');
  console.log(`Old rules lose visible values: ${lostOnOldCode.join('; ')}`);
});
