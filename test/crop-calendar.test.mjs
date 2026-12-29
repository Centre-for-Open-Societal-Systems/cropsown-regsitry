import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { calendarCells, calendarWindow, plantingToHarvest, refinedDates, zoneOfPlace } from '../ui/staff-ui/overrides/src/oan/widgets/cropCalendar.ts';
import { seasonWindow } from '../ui/staff-ui/overrides/src/oan/widgets/seasonDates.ts';

const root = new URL('../', import.meta.url);
const read = (path) => readFileSync(new URL(path, root), 'utf8');
const sections = read('cropsown-extension/src/openg2p_registry_cropsown_extension/meta_data/register-metadata/g2p_register_sections.sql');
const hook = read('ui/staff-ui/overrides/src/oan/widgets/useSeasonDates.ts');

// ATI's calendar for Semen Gojjam (ET0313), Meher, and Amhara's irrigated wheat, as Master Data's
// CROP_CALENDAR values hold them.
const value = (zone, season, crop, ps, pd, hs, hd) => ({
  value_code: `CAL_${zone}_${crop}_${season}`.toUpperCase(),
  attributes: { zone, season, crop, region: zone.slice(0, 4), planting_start_month: ps, planting_start_day: pd, harvest_end_month: hs, harvest_end_day: hd },
});
const CALENDAR = [
  value('ET0313', 'SEASON_MEHER', 'maize', 4, 15, 11, 30),
  value('ET0313', 'SEASON_MEHER', 'teff', 7, 9, 12, 30),
  value('ET0313', 'SEASON_MEHER', 'wheat', 6, 25, 12, 15),
  value('ET0305', 'SEASON_IRRIGATION', 'wheat', 10, 28, 2, 28),
  value('ET0305', 'SEASON_IRRIGATION', 'onion', 10, 10, 3, 10),
  { value_code: 'NO_HARVEST', attributes: { zone: 'ET0313', season: 'SEASON_BELG', crop: 'food_barley', planting_start_month: 2, planting_start_day: 20 } },
];

const season = {
  'widget-id': 'cs_planning_details_table-dlg-2-season',
  'column-key': 'season',
  'oan-season-dates': { start: 'start_gc', end: 'end_gc', year: 'x.crop_year', crop: 'commodity', land: ['region', 'zone', 'woreda', 'kebele'] },
};

test('the crop and land cells are the same row dialog cells; the list is CROP_CALENDAR unless named', () => {
  assert.deepEqual(calendarCells(season), {
    crop: 'cs_planning_details_table-dlg-2-commodity',
    land: {
      region: 'cs_planning_details_table-dlg-2-region', zone: 'cs_planning_details_table-dlg-2-zone',
      woreda: 'cs_planning_details_table-dlg-2-woreda', kebele: 'cs_planning_details_table-dlg-2-kebele',
    },
    list: 'CROP_CALENDAR',
  });
  assert.equal(calendarCells({ ...season, 'oan-season-dates': { ...season['oan-season-dates'], calendar: 'OTHER' } }).list, 'OTHER');
  // A mark without crop or land, or a cell outside a row dialog, has no calendar part.
  assert.equal(calendarCells({ ...season, 'oan-season-dates': { start: 'start_gc', end: 'end_gc' } }), null);
  assert.equal(calendarCells({ ...season, 'widget-id': 'season' }), null);
});

test('with a crop, the window is that crop’s planting start to end of harvest in its zone and season', () => {
  assert.deepEqual(calendarWindow(CALENDAR, { zone: 'ET0313', season: 'SEASON_MEHER', crop: 'maize' }), {
    window: { start_month: 4, start_day: 15, end_month: 11, end_day: 30 }, source: 'crop',
  });
  assert.deepEqual(calendarWindow(CALENDAR, { zone: 'ET0313', season: 'SEASON_MEHER', crop: 'teff' }).window,
    { start_month: 7, start_day: 9, end_month: 12, end_day: 30 });
});

test('without a crop, or with one the zone has no value for, the window is the zone’s for the season', () => {
  const zone = { window: { start_month: 4, start_day: 15, end_month: 12, end_day: 30 }, source: 'zone' };
  assert.deepEqual(calendarWindow(CALENDAR, { zone: 'ET0313', season: 'SEASON_MEHER' }), zone);
  assert.deepEqual(calendarWindow(CALENDAR, { zone: 'ET0313', season: 'SEASON_MEHER', crop: 'sesame' }), zone);
});

test('a zone window that runs past the year end is one window', () => {
  // Irrigation: onion 10 Oct → 10 Mar and wheat 28 Oct → 28 Feb make one window 10 Oct → 10 Mar.
  assert.deepEqual(calendarWindow(CALENDAR, { zone: 'ET0305', season: 'SEASON_IRRIGATION' }).window,
    { start_month: 10, start_day: 10, end_month: 3, end_day: 10 });
  // seasonWindow puts a window that ends before it starts into the next year.
  assert.deepEqual(seasonWindow({ start_month: 10, start_day: 10, end_month: 3, end_day: 10 }, 2026), { start: '2026-10-10', end: '2027-03-10' });
});

test('the zone window does not depend on the season’s own dates', () => {
  // ATI's eight Meher crops in Semen Gojjam: maize and sorghum are planted in April, before the 1 June a
  // season placeholder had; the window is still 15 Apr → 30 Dec.
  const gojjam = [
    value('ET0313', 'SEASON_MEHER', 'maize', 4, 15, 11, 30), value('ET0313', 'SEASON_MEHER', 'sorghum', 4, 20, 12, 15),
    value('ET0313', 'SEASON_MEHER', 'rice', 6, 8, 11, 30), value('ET0313', 'SEASON_MEHER', 'faba_bean', 6, 15, 11, 30),
    value('ET0313', 'SEASON_MEHER', 'field_pea', 6, 15, 11, 30), value('ET0313', 'SEASON_MEHER', 'finger_millet', 6, 25, 12, 5),
    value('ET0313', 'SEASON_MEHER', 'wheat', 6, 25, 12, 15), value('ET0313', 'SEASON_MEHER', 'teff', 7, 9, 12, 30),
  ];
  assert.deepEqual(calendarWindow(gojjam, { zone: 'ET0313', season: 'SEASON_MEHER' }).window,
    { start_month: 4, start_day: 15, end_month: 12, end_day: 30 });
  // One value: its own window.
  assert.deepEqual(calendarWindow(gojjam.slice(0, 1), { zone: 'ET0313', season: 'SEASON_MEHER' }).window,
    { start_month: 4, start_day: 15, end_month: 11, end_day: 30 });
});

test('no window for a zone or season the calendar does not have, or values without both dates', () => {
  assert.equal(calendarWindow(CALENDAR, { zone: 'ET0417', season: 'SEASON_MEHER', crop: 'maize' }), null);
  assert.equal(calendarWindow(CALENDAR, { zone: 'ET0313', season: 'SEASON_BELG', crop: 'food_barley' }), null);
  assert.equal(calendarWindow(CALENDAR, { zone: '', season: 'SEASON_MEHER' }), null);
  assert.equal(calendarWindow([], { zone: 'ET0313', season: 'SEASON_MEHER' }), null);
  assert.equal(plantingToHarvest({ planting_start_month: 2, planting_start_day: 30, harvest_end_month: 7, harvest_end_day: 20 }), null);
});

test('the zone of a place is the chain’s unit at the zone level', () => {
  const place = { geo_code_hierarchy_json: { hierarchy: [
    { level_mnemonic: 'country', level_value_id: 'ET' }, { level_mnemonic: 'region', level_value_id: 'ET04' },
    { level_mnemonic: 'zone', level_value_id: 'ET0417' }, { level_mnemonic: 'woreda', level_value_id: 'ET041703' },
    { level_mnemonic: 'kebele', level_value_id: '41703888023' },
  ] } };
  assert.equal(zoneOfPlace(place), 'ET0417');
  assert.equal(zoneOfPlace({ geo_code_hierarchy_json: null }), null);
  assert.equal(zoneOfPlace(null), null);
});

test('a new zone or crop moves only dates the fill gave, never typed ones', () => {
  const seasonDays = { start: '2026-03-15', end: '2026-12-30' };
  const maize = { start: '2026-04-15', end: '2026-11-30' };
  // The season's own dates, and empty dates, move.
  assert.deepEqual(refinedDates({ before: seasonDays, window: maize, start: '2026-03-15', end: '2026-12-30' }), maize);
  assert.deepEqual(refinedDates({ before: seasonDays, window: maize, start: '', end: null }), maize);
  // A typed date stays; the other one moves.
  assert.deepEqual(refinedDates({ before: seasonDays, window: maize, start: '2026-05-01', end: '2026-12-30' }), { end: '2026-11-30' });
  // Nothing to do when the row already holds the window, or there is no window.
  assert.equal(refinedDates({ before: seasonDays, window: maize, start: '2026-04-15', end: '2026-11-30' }), null);
  assert.equal(refinedDates({ before: seasonDays, window: null, start: '', end: '' }), null);
});

test('the four season tables name their crop and the land cells, and the hook reads them', () => {
  const marks = [...sections.matchAll(/"oan-season-dates": (\{[^}]*\})/g)].map((m) => JSON.parse(m[1]));
  assert.equal(marks.length, 4);
  assert.deepEqual(marks.map((m) => m.crop).sort(), ['commodity', 'commodity', 'primary_commodity', 'primary_commodity']);
  for (const mark of marks) assert.deepEqual(mark.land, ['region', 'zone', 'woreda', 'kebele']);
  assert.match(hook, /calendarWindow\(/);
  assert.match(hook, /\[season, cropYear, dataSourceRequestHandler, held, crop, landKey\]/);
});
