import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { attributeValues, seasonDateCells, seasonWindow } from '../ui/staff-ui/overrides/src/oan/widgets/seasonDates.ts';

const root = new URL('../', import.meta.url);
const sections = readFileSync(
  new URL('cropsown-extension/src/openg2p_registry_cropsown_extension/meta_data/register-metadata/g2p_register_sections.sql', root),
  'utf8',
);
const select = readFileSync(new URL('ui/staff-ui/overrides/src/oan/widgets/CascadingSelectWidget.tsx', root), 'utf8');

const season = {
  'widget-id': 'cs_planning_details_table-dlg-2-season',
  'column-key': 'season',
  'oan-season-dates': { start: 'start_gc', end: 'end_gc', year: '6b06a95a-9a6c-5a33-a33d-c1625716c59c.crop_year' },
};
const MEHER = { start_month: 6, start_day: 1, end_month: 9, end_day: 30 };

test('the Start and End cells are the same row dialog cells of the named columns', () => {
  assert.deepEqual(seasonDateCells(season), {
    start: 'cs_planning_details_table-dlg-2-start_gc',
    end: 'cs_planning_details_table-dlg-2-end_gc',
    yearPath: '6b06a95a-9a6c-5a33-a33d-c1625716c59c.crop_year',
  });
});

test('outside a row dialog, or without the mark, nothing is filled', () => {
  assert.equal(seasonDateCells({ ...season, 'widget-id': 'season' }), null);
  assert.equal(seasonDateCells({ ...season, 'oan-season-dates': undefined }), null);
});

test('a season gets its start and end in the crop year', () => {
  assert.deepEqual(seasonWindow(MEHER, '2026'), { start: '2026-06-01', end: '2026-09-30' });
});

test('a season that runs past the year end ends in the next year', () => {
  assert.deepEqual(seasonWindow({ start_month: 10, start_day: 1, end_month: 1, end_day: 31 }, 2026),
    { start: '2026-10-01', end: '2027-01-31' });
});

test('29 February is the 28th in a year without it', () => {
  assert.deepEqual(seasonWindow({ start_month: 2, start_day: 29, end_month: 5, end_day: 31 }, '2027'),
    { start: '2027-02-28', end: '2027-05-31' });
  assert.equal(seasonWindow({ start_month: 2, start_day: 29, end_month: 5, end_day: 31 }, '2028').start, '2028-02-29');
});

test('without dates in Master Data, or without a crop year, nothing is filled', () => {
  assert.equal(seasonWindow(undefined, '2026'), null);
  assert.equal(seasonWindow({ start_month: 6 }, '2026'), null);
  assert.equal(seasonWindow({ ...MEHER, end_day: 31 }, '2026'), null); // 31 September is not a day
  assert.equal(seasonWindow(MEHER, ''), null);
  assert.equal(seasonWindow(MEHER, 'next year'), null);
});

test('the values list is found however the answer is wrapped', () => {
  const values = [{ value_code: 'SEASON_MEHER', attributes: MEHER }];
  assert.deepEqual(attributeValues(values), values);
  assert.deepEqual(attributeValues({ attribute_values: values }), values);
  assert.deepEqual(attributeValues({ response_payload: { attribute_values: values } }), values);
  assert.deepEqual(attributeValues(null), []);
});

test('every Season column that sits with Start and End dates fills them, and they are read-only', () => {
  const marks = sections.match(/"oan-season-dates": \{"start": "start_gc", "end": "end_gc", "year": "[^"]+"\}/g) ?? [];
  assert.equal(marks.length, 4);
  for (const key of ['start_gc', 'end_gc']) {
    const columns = sections.match(new RegExp(`"widget-readonly": (true|false),\\s*"widget-data-path": "${key}"`, 'g')) ?? [];
    assert.equal(columns.length, 4);
    assert.ok(columns.every((column) => column.includes('true')), key);
  }
});

test('the select override runs the season fill', () => {
  assert.match(select, /useSeasonDates\(config\)/);
});
