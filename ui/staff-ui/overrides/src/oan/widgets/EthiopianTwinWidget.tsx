'use client';

import { createElement, useEffect, useRef } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import {
    formatInCalendar,
    getValueByPath,
    useWidgetContext,
    setValue,
    setValueByPath,
    setValues,
    type WidgetRootState,
} from '@openg2p/registry-widgets';

/**
 * A read-only Ethiopian calendar value beside a Gregorian date. It follows the
 * field named by "widget-gregorian-field" and uses the same conversion and text
 * format as the Crop server's Ethiopian date helpers.
 */
export function EthiopianTwinWidget({ config }: { config: Record<string, any> }) {
    const dispatch = useDispatch();
    const { t } = useWidgetContext();
    const values = useSelector((state: WidgetRootState) => state.widget.values);
    const source = String(config['widget-gregorian-field']);
    const path = config['widget-data-path'] as string | undefined;
    const widgetId = String(config['widget-id']);
    // A table dialog's field has no data path: values are kept by widget id, which ends with the column key.
    const date = path
        ? getValueByPath(values, source)
        : values[widgetId.slice(0, -String(config['column-key']).length) + source];
    const twin = (date && formatInCalendar(String(date), 'ethiopic')) || null;
    const stored = (path ? getValueByPath(values, path) : values[widgetId]) || null;
    const previousSource = useRef<{ widgetId: string; date: unknown } | null>(null);
    const sourceChanged = !previousSource.current || previousSource.current.widgetId !== widgetId
        ? false
        : !Object.is(previousSource.current.date, date);
    if (!previousSource.current || previousSource.current.widgetId !== widgetId || sourceChanged) {
        previousSource.current = { widgetId, date };
    }
    // Existing records can predate their Ethiopian twin. Derive it for display
    // without making an untouched record dirty; write only after the source
    // date changes in this editing session, and only for schema-backed fields.
    const saveTwin = config['widget-twin-save'] === true && sourceChanged;

    useEffect(() => {
        // DialogTableWidget seeds every configured column with null, even when
        // an existing row never had that field. Remove that placeholder so an
        // untouched row stays byte-for-byte equivalent to its baseline.
        if (!saveTwin && !path && Object.prototype.hasOwnProperty.call(values, widgetId) && values[widgetId] === null) {
            dispatch(setValue({ widgetId, value: undefined as never }));
            return;
        }
        if (!saveTwin || stored === twin) return;
        dispatch(path ? setValues(setValueByPath({}, path, twin) as never) : setValue({ widgetId, value: twin }));
    }, [dispatch, path, saveTwin, stored, twin, values, widgetId]);

    const labelKey = String(config['widget-label'] ?? '');
    const label = (labelKey && t?.(labelKey)) || labelKey;
    return createElement(
        'div',
        { className: 'mb-[10px] TextDisplayWidget flex flex-col sm:flex-row sm:items-start' },
        label && createElement('div', {
            className: 'text-base owt-field-label font-medium md:min-w-[120px] sm:pr-4 mb-1 sm:mb-0',
            title: label,
        }, `${label}:`),
        createElement('div', { className: 'flex-1' },
            createElement('div', {
                className: 'text-base owt-text font-medium',
                title: twin ?? '',
            }, twin ?? '')),
    );
}
