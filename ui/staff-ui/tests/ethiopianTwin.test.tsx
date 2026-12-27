import { act, createElement, useEffect } from 'react';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { Provider } from 'react-redux';
import { afterEach, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { SectionRenderer, WidgetProvider, WidgetRenderer, createWidgetStore, setValues, useWidgetEventBus, widgetRegistry } from '@openg2p/registry-widgets';
import { EthiopianTwinWidget } from '../overrides/src/oan/widgets/EthiopianTwinWidget';

widgetRegistry.register({ widget: 'oan-ethiopian-twin', component: EthiopianTwinWidget as never });

const FARMER = 'fa120001-0000-4000-8000-000000000001';

function seededSection(mnemonic: string) {
    const sql = readFileSync(resolve(process.cwd(), '../../..', 'cropsown-extension/src/openg2p_registry_cropsown_extension/meta_data/register-metadata/g2p_register_sections.sql'), 'utf8');
    const insert = sql.match(/INSERT INTO "public"\."g2p_register_sections" \(([^)]*)\)\s*VALUES/i);
    if (!insert || insert.index === undefined) throw new Error('Cannot find register section seed INSERT');
    const columns = insert[1].split(',').map((column) => column.trim().replace(/^"|"$/g, ''));
    let cursor = insert.index + insert[0].length;
    while (cursor < sql.length) {
        while (/\s|,/.test(sql[cursor] ?? '')) cursor += 1;
        if (sql[cursor] !== '(') break;
        cursor += 1;
        const values: string[] = [];
        while (cursor < sql.length) {
            while (/\s/.test(sql[cursor] ?? '')) cursor += 1;
            if (sql[cursor] === "'") {
                cursor += 1;
                let value = '';
                while (cursor < sql.length) {
                    if (sql[cursor] === "'" && sql[cursor + 1] === "'") {
                        value += "'";
                        cursor += 2;
                    } else if (sql[cursor] === "'") {
                        cursor += 1;
                        break;
                    } else {
                        value += sql[cursor++];
                    }
                }
                values.push(value);
            } else {
                const start = cursor;
                while (cursor < sql.length && sql[cursor] !== ',' && sql[cursor] !== ')') cursor += 1;
                values.push(sql.slice(start, cursor).trim());
            }
            while (/\s/.test(sql[cursor] ?? '')) cursor += 1;
            if (sql[cursor] === ')') {
                cursor += 1;
                break;
            }
            if (sql[cursor] !== ',') throw new Error('Malformed register section seed row');
            cursor += 1;
        }
        const row = Object.fromEntries(columns.map((column, index) => [column, values[index]]));
        if (row.section_mnemonic === mnemonic) {
            return {
                section: JSON.parse(row.section_ui_schema) as Record<string, any>,
                sectionRegisterId: row.section_register_id as string,
                sectionId: row.section_id as string,
            };
        }
        while (/\s/.test(sql[cursor] ?? '')) cursor += 1;
        if (sql[cursor] === ',') cursor += 1;
        else break;
    }
    throw new Error(`Cannot find seeded section ${mnemonic}`);
}

const SEEDED_FARMER = seededSection('cs_farmer_identity');
const SEEDED_HARVEST = seededSection('cs_harvest_details');

function mount(config: Record<string, any>, initial: object = {}) {
    const store = createWidgetStore();
    let eventBus: ReturnType<typeof useWidgetEventBus> = null;
    function EventBusProbe() {
        const bus = useWidgetEventBus();
        useEffect(() => { eventBus = bus; }, [bus]);
        return null;
    }
    store.dispatch(setValues(initial as never));
    const provider = createElement(WidgetProvider as never, { store }, createElement('div', null,
        createElement(WidgetRenderer as never, { config }), createElement(EventBusProbe)));
    render(createElement(Provider as never, { store }, provider));
    const set = (values: object, sourceChange?: { widgetId: string; value: unknown }) => act(() => {
        store.dispatch(setValues(values as never));
        if (sourceChange) {
            eventBus?.publish({ type: 'widget:change', ...sourceChange, timestamp: Date.now() });
        }
    });
    return { set, values: () => store.getState().widget.values as any };
}

function mountTwin(config: Record<string, any>, initial: object = {}) {
    const store = createWidgetStore();
    store.dispatch(setValues(initial as never));
    const provider = createElement(WidgetProvider as never, { store }, createElement(EthiopianTwinWidget as never, { config }));
    render(createElement(Provider as never, { store }, provider));
    return { values: () => store.getState().widget.values as any };
}

afterEach(cleanup);

function twin(widgetId: string, dateField: string, path?: string) {
    return {
        widget: 'oan-ethiopian-twin',
        'widget-id': widgetId,
        'column-key': widgetId.endsWith('_ec') ? widgetId.slice(widgetId.lastIndexOf('-') + 1) : 'date_ec',
        'widget-gregorian-field': dateField,
        'widget-data-path': path,
        'widget-readonly': true,
        'widget-twin-save': true,
    };
}

it.each([
    ['2023-09-10', '2015-13-05'],
    ['2023-09-12', '2016-01-01'],
    ['2023-09-11', '2015-13-06'],
    ['2022-09-11', '2015-01-01'],
    ['1984-08-06', '1976-11-30'],
])('a form twin fills %s as %s, changes, clears, and reopens stored values', (gregorian, ethiopian) => {
    const config = twin('birth_date_ec', `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`);
    const { set, values } = mount(config, { [FARMER]: { birth_date: null } });
    set({ [FARMER]: { birth_date: '2002-04-12' } }, { widgetId: 'birth_date', value: '2002-04-12' });
    expect(values()[FARMER].birth_date_ec).toBe('1994-08-04');
    set({ [FARMER]: { birth_date: gregorian } }, { widgetId: 'birth_date', value: gregorian });
    expect(values()[FARMER].birth_date_ec).toBe(ethiopian);
    set({ [FARMER]: { birth_date: null } }, { widgetId: 'birth_date', value: null });
    expect(values()[FARMER].birth_date_ec).toBeNull();
    const reopened = mount(config, { [FARMER]: { birth_date: gregorian, birth_date_ec: ethiopian } });
    expect(reopened.values()[FARMER].birth_date_ec).toBe(ethiopian);
});

it('fills, saves and reopens an Ethiopian twin in a table row dialog', () => {
    const config = {
        widget: 'oan-ethiopian-twin',
        'widget-id': 'harvest-dlg-1-harvest_date_ec',
        'column-key': 'harvest_date_ec',
        'widget-gregorian-field': 'harvest_date',
        'widget-readonly': true,
        'widget-twin-save': true,
    };
    const initial = { 'harvest-dlg-1-harvest_date': null };
    const { set, values } = mount(config, initial);
    set({ 'harvest-dlg-1-harvest_date': '2023-09-12' }, { widgetId: 'harvest-dlg-1-harvest_date', value: '2023-09-12' });
    expect(values()['harvest-dlg-1-harvest_date_ec']).toBe('2016-01-01');
    const reopened = mount(config, values());
    expect(reopened.values()['harvest-dlg-1-harvest_date_ec']).toBe('2016-01-01');
});

it('keeps an explicit null when staff clears a saved twin in a table row', () => {
    const config = {
        widget: 'oan-ethiopian-twin',
        'widget-id': 'harvest-dlg-2-harvest_date_ec',
        'column-key': 'harvest_date_ec',
        'widget-gregorian-field': 'harvest_date',
        'widget-readonly': true,
        'widget-twin-save': true,
    };
    const { set, values } = mount(config, {
        'harvest-dlg-2-harvest_date': '2023-09-12',
        'harvest-dlg-2-harvest_date_ec': '2016-01-01',
    });
    set({ 'harvest-dlg-2-harvest_date': null, 'harvest-dlg-2-harvest_date_ec': '2016-01-01' },
        { widgetId: 'harvest-dlg-2-harvest_date', value: null });
    expect(values()).toHaveProperty('harvest-dlg-2-harvest_date_ec', null);
});

it('updates a saved twin when staff changes the Gregorian date and changes it back', () => {
    const config = {
        widget: 'oan-ethiopian-twin',
        'widget-id': 'harvest-dlg-3-harvest_date_ec',
        'column-key': 'harvest_date_ec',
        'widget-gregorian-field': 'harvest_date',
        'widget-readonly': true,
        'widget-twin-save': true,
    };
    const { set, values } = mount(config, {
        'harvest-dlg-3-harvest_date': '2023-09-12',
        'harvest-dlg-3-harvest_date_ec': '2016-01-01',
    });
    set({ 'harvest-dlg-3-harvest_date': '2023-09-13', 'harvest-dlg-3-harvest_date_ec': '2016-01-01' },
        { widgetId: 'harvest-dlg-3-harvest_date', value: '2023-09-13' });
    expect(values()['harvest-dlg-3-harvest_date_ec']).toBe('2016-01-02');
    set({ 'harvest-dlg-3-harvest_date': '2023-09-12', 'harvest-dlg-3-harvest_date_ec': '2016-01-02' },
        { widgetId: 'harvest-dlg-3-harvest_date', value: '2023-09-12' });
    expect(values()['harvest-dlg-3-harvest_date_ec']).toBe('2016-01-01');
});

it.each([
    [
        twin('birth_date_ec', `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`),
        { [FARMER]: { birth_date: '2023-09-12' } },
        '2016-01-01',
    ],
    [
        {
            widget: 'oan-ethiopian-twin',
            'widget-id': 'harvest-dlg-8-harvest_date_ec',
            'column-key': 'harvest_date_ec',
            'widget-gregorian-field': 'harvest_date',
            'widget-readonly': true,
            'widget-twin-save': true,
        },
        { 'harvest-dlg-8-harvest_date': '2023-09-12' },
        '2016-01-01',
    ],
])('shows but does not add a missing twin to an untouched existing record', (config, initial, displayed) => {
    const before = structuredClone(initial);
    const { values } = mount(config, initial);
    expect(values()).toEqual(before);
    expect(document.body.textContent).toContain(displayed);
});

it.each([
    [twin('birth_date_ec', `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`),
        { [FARMER]: { birth_date: '2023-09-12', birth_date_ec: '2016-01-01' } }],
    [{
        widget: 'oan-ethiopian-twin',
        'widget-id': 'harvest-dlg-10-harvest_date_ec',
        'column-key': 'harvest_date_ec',
        'widget-gregorian-field': 'harvest_date',
        'widget-readonly': true,
        'widget-twin-save': true,
    }, { 'harvest-dlg-10-harvest_date': '2023-09-12', 'harvest-dlg-10-harvest_date_ec': '2016-01-01' }],
])('does not change an existing stored twin on reopen', (config, initial) => {
    const before = structuredClone(initial);
    const { values } = mountTwin(config, initial);
    expect(values()).toEqual(before);
});

it('saves a supported twin only after the Gregorian date changes', () => {
    const config = twin('birth_date_ec', `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`);
    const { set, values } = mount(config, { [FARMER]: { birth_date: '2023-09-12' } });
    expect(values()[FARMER].birth_date_ec).toBeUndefined();
    set({ [FARMER]: { birth_date: '2023-09-13' } }, { widgetId: 'birth_date', value: '2023-09-13' });
    expect(values()[FARMER].birth_date_ec).toBe('2016-01-02');
});

it('updates a saved form twin when staff changes the date and changes it back', () => {
    const config = twin('birth_date_ec', `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`);
    const { set, values } = mount(config, { [FARMER]: { birth_date: '2023-09-12', birth_date_ec: '2016-01-01' } });
    set({ [FARMER]: { birth_date: '2023-09-13', birth_date_ec: '2016-01-01' } },
        { widgetId: 'birth_date', value: '2023-09-13' });
    expect(values()[FARMER].birth_date_ec).toBe('2016-01-02');
    set({ [FARMER]: { birth_date: '2023-09-12', birth_date_ec: '2016-01-02' } },
        { widgetId: 'birth_date', value: '2023-09-12' });
    expect(values()[FARMER].birth_date_ec).toBe('2016-01-01');
});

it('keeps a display-only twin out of form state', () => {
    const config = {
        ...twin('planned_date_ec', `${FARMER}.planned_date`, `${FARMER}.planned_date_ec`),
        'widget-twin-save': false,
    };
    const { set, values } = mount(config, { [FARMER]: { planned_date: '2023-09-12' } });
    set({ [FARMER]: { planned_date: '2023-09-13' } }, { widgetId: 'planned_date', value: '2023-09-13' });
    expect(values()[FARMER].planned_date_ec).toBeUndefined();
    expect(document.body.textContent).toContain('2016-01-02');
});

it('does not retain the table dialog null placeholder for a missing saved twin', () => {
    const config = {
        widget: 'oan-ethiopian-twin',
        'widget-id': 'harvest-dlg-9-harvest_date_ec',
        'column-key': 'harvest_date_ec',
        'widget-gregorian-field': 'harvest_date',
        'widget-readonly': true,
        'widget-twin-save': true,
    };
    const { values } = mount(config, {
        'harvest-dlg-9-harvest_date': '2023-09-12',
        'harvest-dlg-9-harvest_date_ec': null,
    });
    expect(JSON.stringify(values())).toBe(JSON.stringify({ 'harvest-dlg-9-harvest_date': '2023-09-12' }));
    expect(document.body.textContent).toContain('2016-01-01');
});

it('fills, saves and reopens an Ethiopian twin in the intake form', () => {
    const config = twin('birth_date_ec', `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`);
    const { set, values } = mount(config, { [FARMER]: { birth_date: null } });
    set({ [FARMER]: { birth_date: '2023-09-12' } }, { widgetId: 'birth_date', value: '2023-09-12' });
    const reopened = mount(config, values());
    expect(reopened.values()[FARMER].birth_date_ec).toBe('2016-01-01');
});

function renderSeededSection(seed: ReturnType<typeof seededSection>, schemaData?: Record<string, any>) {
    const store = createWidgetStore();
    const saveCalls: unknown[] = [];
    const renderTree = (data?: Record<string, any>) => createElement(Provider as never, { store },
        createElement(WidgetProvider as never, { store, schemaData: data },
            createElement(SectionRenderer as never, {
                section: seed.section,
                sectionRegisterId: seed.sectionRegisterId,
                dbSectionId: seed.sectionId,
                schemaData: data,
                onSectionSave: (change: unknown) => { saveCalls.push(change); },
            })));
    const view = render(renderTree(schemaData));
    return {
        view,
        store,
        saveCalls,
        setData: (data?: Record<string, any>) => view.rerender(renderTree(data)),
    };
}

const farmerOldRecord = {
    [SEEDED_FARMER.sectionRegisterId]: { date_of_birth: '1990-01-02' },
};
const harvestOldRecord = {
    [SEEDED_HARVEST.sectionRegisterId]: {
        records: [{ internal_record_id: 'harvest-old', land_id: 'L1', commodity: 'CROP_TEFF', harvest_date: '2023-09-12', qty_harvested: 1 }],
    },
};

async function editSeededSection(rendered: ReturnType<typeof renderSeededSection>, seed: ReturnType<typeof seededSection>, openHarvestRow: boolean) {
    const sectionSelector = `[data-section-id="${seed.sectionId}"]`;
    expect(rendered.view.container.querySelector(sectionSelector)).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /edit/i }));
    await waitFor(() => expect(rendered.view.container.querySelector(sectionSelector)?.getAttribute('data-edit-mode')).toBe('true'));
    await waitFor(() => expect(document.querySelector(`[data-section-id="${seed.sectionId}-edit"]`)).not.toBeNull());
    if (openHarvestRow) {
        const rowEdit = await screen.findByRole('button', { name: /^edit$/i });
        fireEvent.click(rowEdit);
        await waitFor(() => expect(document.body.textContent).toContain('2016-01-01'));
    }
    await waitFor(() => expect(rendered.view.container.querySelector(sectionSelector)?.getAttribute('data-section-dirty')).toBe('false'));
    if (!openHarvestRow) {
        fireEvent.click(screen.getByRole('button', { name: /^save$/i }));
        await waitFor(() => expect(rendered.saveCalls).toHaveLength(0));
    }
    return rendered;
}

it.each(['loaded before render', 'loaded after first render'])('SectionRenderer keeps a Farmer birth date twin clean when an old record is %s', async (arrival) => {
    const rendered = renderSeededSection(SEEDED_FARMER, arrival === 'loaded before render' ? farmerOldRecord : undefined);
    if (arrival === 'loaded after first render') {
        rendered.setData(farmerOldRecord);
        await waitFor(() => expect(rendered.store.getState().widget.values[SEEDED_FARMER.sectionRegisterId]?.date_of_birth).toBe('1990-01-02'));
    }
    await editSeededSection(rendered, SEEDED_FARMER, false);
    expect(rendered.store.getState().widget.values[SEEDED_FARMER.sectionRegisterId]?.birth_date_ec).toBeUndefined();
    rendered.view.unmount();
});

it.each(['loaded before render', 'loaded after first render'])('SectionRenderer keeps an old Harvest row clean when it is %s', async (arrival) => {
    const rendered = renderSeededSection(SEEDED_HARVEST, arrival === 'loaded before render' ? harvestOldRecord : undefined);
    if (arrival === 'loaded after first render') {
        rendered.setData(harvestOldRecord);
        await waitFor(() => expect(rendered.store.getState().widget.values[SEEDED_HARVEST.sectionRegisterId]?.records?.[0]?.harvest_date).toBe('2023-09-12'));
    }
    await editSeededSection(rendered, SEEDED_HARVEST, true);
    expect(rendered.store.getState().widget.values[SEEDED_HARVEST.sectionRegisterId]?.records?.[0]?.harvest_date_ec).toBeUndefined();
    expect(rendered.saveCalls).toHaveLength(0);
    rendered.view.unmount();
});
