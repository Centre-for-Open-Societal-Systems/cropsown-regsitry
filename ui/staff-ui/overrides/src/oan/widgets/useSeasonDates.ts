'use client';

/*
 * Season fills Start date and End date (G2R-923). A Season column marked "oan-season-dates" in a table
 * row dialog (Add crop planning, Add cultivation, the cluster rows) sets the row's Start and End date as
 * soon as a season is picked: the season's start and end month and day come from Master Data (the
 * CROP_SEASON value's attributes), the year from the record's crop year. Start and End are read-only in
 * the section, so the dates are the season's.
 *
 * A row opened for editing keeps the dates it has; it is filled only when its dates are empty. A season
 * without dates in Master Data, or no crop year yet, leaves the dates as they are. Used by the select
 * override (CascadingSelectWidget); every select without the mark is unchanged.
 */
import { useEffect, useRef } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { getValueByPath, setValues, useWidgetContext, type WidgetRootState } from '@openg2p/registry-widgets';
import { attributeValues, seasonDateCells, seasonWindow } from './seasonDates';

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

const empty = (value: unknown) => value === null || value === undefined || String(value).trim() === '';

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

    const seen = useRef<unknown>(undefined);
    useEffect(() => {
        if (!cells || !dataSourceRequestHandler) return;
        const first = seen.current === undefined;
        const changed = !first && seen.current !== season;
        seen.current = season;
        if (empty(season) || !(changed || (empty(start) && empty(end)))) return;
        const valueKey = String(config['widget-data-source']?.valueKey ?? 'value_code');
        let current = true;
        seasonList(dataSourceRequestHandler, config['widget-data-source'] ?? {})
            .then((list) => {
                const chosen = list.find((value) => String(value?.[valueKey] ?? '') === String(season));
                const window = seasonWindow(chosen?.attributes, cropYear);
                if (current && window) dispatch(setValues({ [cells.start]: window.start, [cells.end]: window.end } as never));
            })
            .catch(() => undefined); // the dates stay as they are; the season itself is kept
        return () => {
            current = false;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [season, cropYear, dataSourceRequestHandler]);
}
