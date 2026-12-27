import { act, createElement } from 'react';
import { Provider } from 'react-redux';
import { afterEach, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { WidgetProvider, WidgetRenderer, createWidgetStore, setValues, widgetRegistry } from '@openg2p/registry-widgets';
import { EthiopianTwinWidget } from '../overrides/src/oan/widgets/EthiopianTwinWidget';

widgetRegistry.register({ widget: 'oan-ethiopian-twin', component: EthiopianTwinWidget as never });

const FARMER = 'fa120001-0000-4000-8000-000000000001';

function mount(config: Record<string, any>, initial: object = {}) {
    const store = createWidgetStore();
    const provider = createElement(WidgetProvider as never, { store }, createElement(WidgetRenderer as never, { config }));
    render(createElement(Provider as never, { store }, provider));
    const set = (values: object) => act(() => void store.dispatch(setValues(values as never)));
    set(initial);
    return { set, values: () => store.getState().widget.values as any };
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
    };
}

it.each([
    ['2023-09-10', '2015-13-05'],
    ['2023-09-12', '2016-01-01'],
    ['2023-09-11', '2015-13-06'],
    ['2022-09-11', '2015-01-01'],
    ['1984-08-06', '1976-11-30'],
])('a form twin fills %s as %s, changes, clears, and reopens stored values', (gregorian, ethiopian) => {
    const config = twin(`${FARMER}.birth_date_ec`, `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`);
    const { set, values } = mount(config, { [FARMER]: { birth_date: '2002-04-12' } });
    expect(values()[FARMER].birth_date_ec).toBe('1994-08-04');
    set({ [FARMER]: { birth_date: gregorian } });
    expect(values()[FARMER].birth_date_ec).toBe(ethiopian);
    set({ [FARMER]: { birth_date: null } });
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
    };
    const initial = { 'harvest-dlg-1-harvest_date': '2023-09-12' };
    const { values } = mount(config, initial);
    expect(values()['harvest-dlg-1-harvest_date_ec']).toBe('2016-01-01');
    const reopened = mount(config, values());
    expect(reopened.values()['harvest-dlg-1-harvest_date_ec']).toBe('2016-01-01');
});

it('fills, saves and reopens an Ethiopian twin in the intake form', () => {
    const config = twin(`${FARMER}.birth_date_ec`, `${FARMER}.birth_date`, `${FARMER}.birth_date_ec`);
    const { values } = mount(config, { [FARMER]: { birth_date: '2023-09-12' } });
    const reopened = mount(config, values());
    expect(reopened.values()[FARMER].birth_date_ec).toBe('2016-01-01');
});
