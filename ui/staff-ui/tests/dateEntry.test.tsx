import { act, createElement } from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { WidgetProvider, createWidgetStore, setError, setValues, widgetRegistry, type WidgetStore } from '@openg2p/registry-widgets';
import { createRoot, type Root } from 'react-dom/client';
import { installDateEntry } from '../overrides/src/oan/widgets/dateEntry';
import { translateValidationAction, translatingStore } from '../overrides/src/oan/validationMessages';

const ROOT = 'test-date-root';
let root: Root | undefined;
let host: HTMLElement | undefined;
function config() { return { widget: 'date', 'widget-id': 'start_date', 'widget-label': 'Start date', 'widget-data-path': `${ROOT}.start_date`, 'widget-type': 'input', 'widget-data-format': { calendar: 'gregory', inputMethod: 'picker', dateFormat: 'YYYY-MM-DD' }, 'widget-data-options': { minDate: '1900-01-01', maxDate: '2026-12-30' } }; }
async function mount(store: WidgetStore) {
  host = document.createElement('div'); document.body.append(host); root = createRoot(host);
  const DateWidget = widgetRegistry.getAll().find((item) => item.widget === 'date')?.component;
  await act(async () => root!.render(createElement(WidgetProvider as never, { store, t: (key: string) => key }, createElement('div', { 'data-widget-id': 'start_date' }, createElement(DateWidget as never, { config: config() })))));
  return host.querySelector<HTMLInputElement>('input[type="date"]')!;
}
function report(input: HTMLInputElement, value: string, badInput = false) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, value);
  // jsdom does not compute badInput for date controls, so this models the browser validity flag directly.
  Object.defineProperty(input, 'validity', { configurable: true, value: { badInput } });
  input.dispatchEvent(new Event('input', { bubbles: true }));
}
function saved(store: WidgetStore) { return (store.getState().widget.values as Record<string, Record<string, unknown>>)[ROOT]?.start_date; }
function translatedStore() { return translatingStore(createWidgetStore(), (key) => key === 'validation_date_full' ? 'Enter the full date' : undefined); }
afterEach(() => { act(() => root?.unmount()); document.body.replaceChildren(); root = undefined; host = undefined; });

describe('date entry', () => {
  it('holds every short-year event, then accepts a full year', async () => {
    const store = createWidgetStore(); installDateEntry(store, { fullDateMessage: 'Enter the full date', translateAction: (a) => translateValidationAction(a, (key) => key === 'validation_date_full' ? 'Enter the full date' : undefined) });
    act(() => store.dispatch(setValues({ [ROOT]: { start_date: '1980-01-02' } } as never)));
    const input = await mount(store);
    for (const year of ['0001', '0019', '0198']) { await act(async () => report(input, `${year}-10-05`)); expect(saved(store)).toBe('1980-01-02'); expect(input.value).toBe(`${year}-10-05`); }
    await act(async () => report(input, '1985-10-05')); expect(saved(store)).toBe('1985-10-05');
  });
  it('preserves a stored date when the day is deleted and shows the full-date error on leaving', async () => {
    const store = translatedStore(); installDateEntry(store, { fullDateMessage: 'validation_date_full', translateAction: (a) => translateValidationAction(a, (key) => key === 'validation_date_full' ? 'Enter the full date' : undefined) });
    act(() => store.dispatch(setValues({ [ROOT]: { start_date: '1985-10-05' } } as never)));
    const input = await mount(store);
    await act(async () => report(input, '', true)); expect(saved(store)).toBe('1985-10-05');
    await act(async () => input.dispatchEvent(new Event('focusout', { bubbles: true })));
    expect(saved(store)).toBe('1985-10-05'); expect(store.getState().widget.errors.start_date).toContain('Enter the full date');
    expect(host!.querySelector('.owt-field-error')?.textContent).toContain('Enter the full date');
    await act(async () => report(input, '1985-10-06'));
    expect(store.getState().widget.errors.start_date ?? []).toHaveLength(0);
  });
  it('drops duplicate range errors after translation and does not redraw forever', async () => {
    const translated = translatedStore(); installDateEntry(translated, { fullDateMessage: 'validation_date_full', translateAction: (a) => translateValidationAction(a, (key) => key === 'validation_date_full' ? 'Enter the full date' : undefined) });
    let translatedUpdates = 0; translated.subscribe(() => translatedUpdates++);
    await act(async () => translated.dispatch(setError({ widgetId: 'start_date', errors: ['validation_date_full'] })));
    expect(translated.getState().widget.errors.start_date).toContain('Enter the full date');
    const afterFirst = translatedUpdates;
    await act(async () => translated.dispatch(setError({ widgetId: 'start_date', errors: ['validation_date_full'] })));
    expect(translatedUpdates).toBe(afterFirst);
    const store = createWidgetStore();
    installDateEntry(store, { fullDateMessage: 'validation_date_full', translateAction: (a) => translateValidationAction(a, (key) => key === 'validation_date_full' ? 'Enter the full date' : undefined) });
    act(() => store.dispatch(setValues({ [ROOT]: { start_date: '2030-01-01' } } as never)));
    let updates = 0; store.subscribe(() => updates++);
    const input = await mount(store);
    expect(input.value).toBe('2030-01-01');
    expect(store.getState().widget.errors.start_date?.length).toBeGreaterThan(0);
    expect(updates).toBeLessThan(8);
  });
  it('keeps the stored date and blocks a save with an unfinished short year, then releases after an intentional clear', async () => {
    const store = createWidgetStore(); installDateEntry(store, { fullDateMessage: 'Enter the full date', translateAction: (a) => a });
    act(() => store.dispatch(setValues({ [ROOT]: { start_date: '1985-10-05' } } as never)));
    const input = await mount(store); const scope = document.createElement('div'); scope.className = 'intake-form-save-btn'; scope.innerHTML = '<button>Next</button>'; host!.append(scope);
    await act(async () => report(input, '0019-10-05')); await act(async () => input.dispatchEvent(new Event('focusout', { bubbles: true })));
    let savedClick = false; scope.querySelector('button')!.addEventListener('click', () => { savedClick = true; });
    await act(async () => scope.querySelector('button')!.click()); expect(savedClick).toBe(false);
    await act(async () => report(input, '', false)); await act(async () => scope.querySelector('button')!.click()); expect(savedClick).toBe(true); expect(saved(store)).toBeFalsy();
  });
});
