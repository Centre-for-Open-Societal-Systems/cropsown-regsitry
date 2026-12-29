// Pure helpers for the crop-calendar refinement of the season dates (useSeasonDates.ts, G2R-923). Master
// Data's CROP_CALENDAR list (ATI's crop calendar) has one value per zone, crop and season, with each stage
// as a start and end month and day. A row's Start and End date are the season's window until the row's
// land gives a zone: then the zone's window for that season (earliest planting start to latest end of
// harvest of its crops), and once a crop is picked, that crop's planting start to end of harvest. A zone
// or crop the calendar has no value for keeps the season's dates.

type Row = Record<string, any>;

/** Master Data list read when the mark does not name one. */
export const CROP_CALENDAR = 'CROP_CALENDAR';

/** The month and day window of a season or a calendar value, as seasonWindow (seasonDates.ts) reads it. */
export type Window = { start_month: number; start_day: number; end_month: number; end_day: number };

/**
 * The calendar part of a Season column's "oan-season-dates" mark: {"crop": <column>, "land": [<columns>],
 * "calendar": <list>}, as widget ids of the same row dialog. Null without a crop or land column.
 */
export function calendarCells(config: Row): { crop: string | null; land: Record<string, string>; list: string } | null {
    const widgetId = String(config['widget-id'] ?? '');
    const column = String(config['column-key'] ?? '');
    const mark = config['oan-season-dates'];
    const land: unknown = mark?.land;
    if (!mark || !column || !widgetId.includes('-dlg-') || !widgetId.endsWith(`-${column}`)) return null;
    if (!mark.crop && !(Array.isArray(land) && land.length)) return null;
    const prefix = widgetId.slice(0, widgetId.length - column.length);
    const cells = Object.fromEntries((Array.isArray(land) ? land : []).map((name) => [String(name), `${prefix}${name}`]));
    return { crop: mark.crop ? `${prefix}${mark.crop}` : null, land: cells, list: String(mark.calendar || CROP_CALENDAR) };
}

const whole = (value: unknown) => (typeof value === 'number' ? value : Number(value));
const text = (value: unknown) => (value === null || value === undefined ? '' : String(value).trim());

function realDay(month: number, day: number): boolean {
    // A leap year: the dates are the same every year, and 29 February is a real day in some.
    return Number.isInteger(month) && Number.isInteger(day) && month >= 1 && month <= 12 && day >= 1
        && day <= new Date(Date.UTC(2024, month, 0)).getUTCDate();
}

// Day of a leap year, 0 to 365, and back.
const YEAR = 366;
const dayOfYear = (month: number, day: number) => (Date.UTC(2024, month - 1, day) - Date.UTC(2024, 0, 1)) / 86400000;
function monthDay(dayIndex: number): [number, number] {
    const date = new Date(Date.UTC(2024, 0, 1 + (((dayIndex % YEAR) + YEAR) % YEAR)));
    return [date.getUTCMonth() + 1, date.getUTCDate()];
}

/** The window from planting start to end of harvest of one calendar value, or null when either is missing. */
export function plantingToHarvest(attributes: unknown): Window | null {
    const a = (attributes ?? {}) as Row;
    const [sm, sd, em, ed] = [a.planting_start_month, a.planting_start_day, a.harvest_end_month, a.harvest_end_day].map(whole);
    if (!realDay(sm, sd) || !realDay(em, ed)) return null;
    return { start_month: sm, start_day: sd, end_month: em, end_day: ed };
}

/**
 * The calendar window for a row: the crop's own value in its zone and season, or with no crop (or a crop
 * the zone has no value for) the zone's window for the season: the earliest planting start and the latest
 * end of harvest of its values. The year is read from the largest gap between the planting starts, so a
 * season whose crops are planted around the year end (Irrigation, October) is one window, whatever dates
 * the season itself has. Null when the zone has no value for the season: the row keeps the season's dates.
 */
export function calendarWindow(
    values: Row[],
    row: { zone: unknown; season: unknown; crop?: unknown },
): { window: Window; source: 'crop' | 'zone' } | null {
    const zone = text(row.zone);
    const season = text(row.season);
    if (!zone || !season) return null;
    const found = values
        .map((value) => (value?.attributes ?? {}) as Row)
        .filter((attributes) => text(attributes.zone) === zone && text(attributes.season) === season)
        .map((attributes) => ({ crop: text(attributes.crop), window: plantingToHarvest(attributes) }))
        .filter((item): item is { crop: string; window: Window } => !!item.window);
    if (!found.length) return null;
    const crop = text(row.crop);
    const own = crop ? found.find((item) => item.crop === crop) : undefined;
    if (own) return { window: own.window, source: 'crop' };

    // The year starts after the largest gap between two planting starts.
    const starts = [...new Set(found.map(({ window: w }) => dayOfYear(w.start_month, w.start_day)))].sort((a, b) => a - b);
    let origin = starts[0];
    let widest = -1;
    starts.forEach((day, i) => {
        const next = starts[(i + 1) % starts.length];
        const gap = (next - day + YEAR) % YEAR || YEAR;
        if (gap > widest) {
            widest = gap;
            origin = next;
        }
    });
    const from = (month: number, day: number) => (dayOfYear(month, day) - origin + YEAR) % YEAR;
    // Each value's end is counted from its own start, so a harvest that ends past the year end is later.
    const spans = found.map(({ window: w }) => {
        const start = from(w.start_month, w.start_day);
        return { start, end: start + (dayOfYear(w.end_month, w.end_day) - dayOfYear(w.start_month, w.start_day) + YEAR) % YEAR };
    });
    const first = Math.min(...spans.map((span) => span.start));
    const last = Math.max(...spans.map((span) => span.end));
    const [sm, sd] = monthDay(origin + first);
    const [em, ed] = monthDay(origin + last);
    return { window: { start_month: sm, start_day: sd, end_month: em, end_day: ed }, source: 'zone' };
}

/** The zone code of a place as landLocation (landLocation.ts) gives it: the chain's unit at the zone level. */
export function zoneOfPlace(place: unknown): string | null {
    const chain = (place as Row | null)?.geo_code_hierarchy_json;
    const hierarchy: unknown = chain?.hierarchy;
    if (!Array.isArray(hierarchy)) return null;
    const zone = hierarchy.find((item: Row) => text(item?.level_mnemonic ?? item?.level).toLowerCase() === 'zone');
    return zone ? text(zone.level_value_id) || null : null;
}

const day = (value: unknown) => text(value).slice(0, 10);

/**
 * Start and End after the row's zone or crop changed (the season did not), or null to leave the row alone.
 * Only dates that are the earlier window's own, or empty, move to the new window: a date a person typed
 * is never replaced. `window` is the new window and `before` the one the row had, both as YYYY-MM-DD.
 */
export function refinedDates(row: {
    before: { start: string; end: string } | null;
    window: { start: string; end: string } | null;
    start: unknown;
    end: unknown;
}): { start?: string; end?: string } | null {
    if (!row.window) return null;
    const start = day(row.start);
    const end = day(row.end);
    const write: { start?: string; end?: string } = {};
    if (start !== row.window.start && (!start || start === row.before?.start)) write.start = row.window.start;
    if (end !== row.window.end && (!end || end === row.before?.end)) write.end = row.window.end;
    return Object.keys(write).length ? write : null;
}
