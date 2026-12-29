'use client';

/*
 * Season fills Start date and End date (G2R-923). A Season column marked "oan-season-dates" in a table
 * row dialog (Add crop planning, Add cultivation, the cluster rows) sets the row's Start and End date as
 * soon as a season is picked: the season's start and end month and day come from Master Data (the
 * CROP_SEASON value's attributes), the year from the record's crop year. Start and End stay editable:
 * Master Data may give a season no dates.
 *
 * A row opened for editing keeps the dates it has; it is filled when its dates are empty, and its
 * season's own dates follow a changed crop year. A changed season empties the previous season's dates
 * when it has none of its own. Typed dates of an unchanged season are never replaced (seasonDates.ts).
 * Used by the select override (CascadingSelectWidget); every select without the mark is unchanged.
 *
 * With "crop" and "land" in the mark (cropCalendar.ts), the window narrows once the row's land gives a zone
 * that Master Data's CROP_CALENDAR has values for: the zone's window for the season, then, once a crop is
 * picked, that crop's planting start to end of harvest. Only dates the fill gave move; a zone or crop with
 * no calendar value keeps the season's dates, and so does a failed or missing calendar.
 */
import { useEffect, useRef } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { getValueByPath, setValues, useWidgetContext, type WidgetRootState } from '@openg2p/registry-widgets';
import { useRow } from './RowFill';
import { attributeValues, datesCameWithSeason, seasonDateCells, seasonDates, seasonWindow } from './seasonDates';
import { calendarCells, calendarWindow, refinedDates, zoneOfPlace } from './cropCalendar';
import { landLocation } from './landLocation';
import { post } from './useLandPlace';

type Config = Record<string, any>;
type Handler = (service: string, endpoint: string, method: string, params: Record<string, unknown>) => Promise<unknown>;

const seasonLists = new Map<string, Promise<Record<string, any>[]>>();
function seasonList(request: Handler, source: Config): Promise<Record<string, any>[]> {
    const params = { page_size: 200, ...(source.params ?? {}) };
    const key = JSON.stringify([source.service, source.endpoint, params]);
    let list = seasonLists.get(key);
    if (!list) {
        list = request(source.service ?? 'attributes', source.endpoint ?? 'values', source.method ?? 'POST', params)
            .then(attributeValues);
        list.catch(() => seasonLists.delete(key));
        seasonLists.set(key, list);
    }
    return list;
}

// The zone of a land: its Zone cell when the land has one (the Master Data code, as the lands route gives
// it), else from its kebele up through Master Data's geography, once per land (landLocation.ts).
const zones = new Map<string, Promise<string | null>>();
function zoneOfLand(key: string, land: Record<string, unknown>): Promise<string | null> {
    const own = String(land.zone ?? '').trim();
    if (own) return Promise.resolve(own);
    let zone = zones.get(key);
    if (!zone) {
        zone = landLocation([land], undefined, post).then(zoneOfPlace);
        zone.catch(() => zones.delete(key));
        zones.set(key, zone);
    }
    return zone;
}

export function useSeasonDates(config: Config): void {
    const dispatch = useDispatch();
    const { schemaData, dataSourceRequestHandler } = useWidgetContext() as {
        schemaData?: Record<string, unknown>;
        dataSourceRequestHandler?: Handler;
    };
    const cells = seasonDateCells(config);
    const widgetId = String(config['widget-id'] ?? '');
    const values = useSelector((state: WidgetRootState) => state.widget.values as Record<string, unknown>);
    const season = cells ? values[widgetId] : undefined;
    const yearPath = cells?.yearPath ?? null;
    const cropYear = yearPath
        ? values['crop_year'] ?? getValueByPath(values, yearPath) ?? getValueByPath(schemaData ?? {}, yearPath)
        : undefined;
    const start = cells ? values[cells.start] : undefined;
    const end = cells ? values[cells.end] : undefined;

    // Dates that came with an earlier record are its own; the season fills again once they are gone.
    const row = useRow(config);
    const isFilled = useRef<(cell: string) => boolean>(() => false);
    isFilled.current = (cell) => !!row?.isFilled(cell);
    const held = !!cells && (isFilled.current(cells.start) || isFilled.current(cells.end));

    // The calendar part of the mark: the row's crop and the cells of its land.
    const calendar = cells ? calendarCells(config) : null;
    const crop = calendar?.crop ? String(values[calendar.crop] ?? '') : '';
    const landCells = calendar ? Object.entries(calendar.land) : [];
    const landKey = landCells.map(([, id]) => String(values[id] ?? '').trim()).join('|');

    // The season whose dates the row holds: the one it was opened with, then each one applied, with the
    // zone and crop the window was worked out for and that window.
    const seen = useRef<{ season: string; source?: string; window?: unknown } | null>(null);
    // The row as the last render left it, to tell dates set together with the season (a picked plan).
    const lastRender = useRef<{ season: unknown; start: unknown; end: unknown } | null>(null);
    useEffect(() => {
        if (!cells || !dataSourceRequestHandler) return;
        const chosen = String(season ?? '');
        if (!seen.current) seen.current = { season: chosen };
        const before = seen.current.season;
        const changed = before !== chosen;
        if (!chosen && !changed) return;
        if (changed && datesCameWithSeason(lastRender.current, { season, start, end })) {
            seen.current = { season: chosen };
            return;
        }
        const valueKey = String(config['widget-data-source']?.valueKey ?? 'value_code');
        const land = Object.fromEntries(landCells.map(([name, id]) => [name, values[id]]));
        const hasLand = landKey.replace(/\|/g, '') !== '';
        let current = true;
        Promise.all([
            seasonList(dataSourceRequestHandler, config['widget-data-source'] ?? {}),
            // Without the calendar (not in Master Data, or not answering) the season's dates stay.
            calendar
                ? seasonList(dataSourceRequestHandler, {
                    service: 'attributes', endpoint: 'values', method: 'POST',
                    params: { attribute_id: calendar.list, page_size: 1000 },
                }).catch(() => [])
                : Promise.resolve([]),
            calendar && hasLand ? zoneOfLand(landKey, land).catch(() => null) : Promise.resolve(null),
        ])
            .then(([list, calendarValues, zone]) => {
                if (!current) return;
                const attributesOf = (code: string) =>
                    list.find((value) => String(value?.[valueKey] ?? '') === code)?.attributes;
                const windowOf = (code: string) =>
                    calendarWindow(calendarValues, { zone, season: code, crop })?.window
                    ?? attributesOf(code);
                const source = `${zone ?? ''}|${crop}`;
                const sourceChanged = !changed && seen.current?.source !== undefined && seen.current.source !== source;
                const previous = seen.current?.window ?? attributesOf(before);
                const now = windowOf(chosen);
                seen.current = { season: chosen, source, window: now };
                const dates = sourceChanged
                    ? refinedDates({
                        before: seasonWindow(previous, cropYear),
                        window: seasonWindow(now, cropYear),
                        start,
                        end,
                    })
                    : seasonDates({ changed, previous, attributes: now, cropYear, start, end });
                if (!dates) return;
                const write: Record<string, unknown> = {};
                if (dates.start !== undefined && !isFilled.current(cells.start)) write[cells.start] = dates.start;
                if (dates.end !== undefined && !isFilled.current(cells.end)) write[cells.end] = dates.end;
                if (Object.keys(write).length) dispatch(setValues(write as never));
            })
            .catch(() => undefined); // the dates stay as they are; the season itself is kept
        return () => {
            current = false;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [season, cropYear, dataSourceRequestHandler, held, crop, landKey]);
    useEffect(() => {
        lastRender.current = { season, start, end };
    });
}
