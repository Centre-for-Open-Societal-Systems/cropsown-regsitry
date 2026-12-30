import { setError } from '@openg2p/registry-widgets';

type DateStore = {
    dispatch: (action: unknown) => unknown;
    getState: () => { widget: { errors?: Record<string, string[]> } };
};
type Options = { translateAction: (action: unknown) => unknown; fullDateMessage: string };

const wrapped = new WeakSet<object>();
const unfinished = new WeakSet<HTMLInputElement>();
let active: { store: DateStore; options: Options } | undefined;
let listenersInstalled = false;

function equalMessages(a: unknown, b: unknown): boolean {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length &&
        a.every((message, index) => message === b[index]);
}

function parts(action: unknown): { type?: unknown; payload?: { widgetId?: unknown; errors?: unknown } } {
    return action as { type?: unknown; payload?: { widgetId?: unknown; errors?: unknown } };
}

/** Install before any date widget renders; compare errors after registry translation. */
export function installDateEntry(store: DateStore, options: Options): void {
    active = { store, options };
    if (!wrapped.has(store)) {
        const original = store.dispatch.bind(store);
        store.dispatch = (action: unknown) => {
            const translated = options.translateAction(action);
            const value = parts(translated);
            const id = value.payload?.widgetId;
            if (value.type === 'widget/setError' && typeof id === 'string' &&
                equalMessages(store.getState().widget.errors?.[id], value.payload?.errors)) return translated;
            return original(translated);
        };
        wrapped.add(store);
    }
    if (listenersInstalled || typeof document === 'undefined') return;
    listenersInstalled = true;
    document.addEventListener('input', holdUnfinished, true);
    document.addEventListener('change', holdUnfinished, true);
    document.addEventListener('focusout', reportUnfinished, true);
    document.addEventListener('click', guardSave, true);
}

function dateInput(target: EventTarget | null): HTMLInputElement | null {
    return target instanceof HTMLInputElement && target.type === 'date' ? target : null;
}

function isUnfinished(input: HTMLInputElement): boolean {
    return /^0\d{3}-/.test(input.value) || (input.value === '' && input.validity.badInput);
}

function idOf(input: HTMLInputElement): string | undefined {
    return input.closest<HTMLElement>('[data-widget-id]')?.dataset.widgetId;
}

function setFullDateError(input: HTMLInputElement): void {
    const current = active;
    const id = idOf(input);
    if (!current || !id) return;
    queueMicrotask(() => {
        if (unfinished.has(input) && input.isConnected && active === current)
            current.store.dispatch(setError({ widgetId: id, errors: [current.options.fullDateMessage] }));
    });
}

function holdUnfinished(event: Event): void {
    const input = dateInput(event.target);
    if (!input) return;
    if (isUnfinished(input)) {
        unfinished.add(input);
        event.stopImmediatePropagation();
    } else {
        unfinished.delete(input);
    }
}

function reportUnfinished(event: Event): void {
    const input = dateInput(event.target);
    if (!input || (!unfinished.has(input) && !isUnfinished(input))) return;
    unfinished.add(input);
    setFullDateError(input);
}

function saveKind(button: Element): { scope: Element; whole?: boolean } | undefined {
    const next = button.closest('.intake-form-save-btn');
    if (next) return { scope: next.closest('.intake-form-accordion-item') ?? next.parentElement ?? document };
    const edit = button.closest('.edit-controls-container .edit-controls-buttons');
    if (edit && edit.lastElementChild === button) return { scope: button.closest('.section') ?? document };
    const dialog = button.closest('.dialog-table-modal');
    if (dialog && button.parentElement?.classList.contains('mt-6') && button.parentElement.lastElementChild === button)
        return { scope: dialog };
    const parent = button.parentElement;
    if (parent?.classList.contains('pt-2') && parent.classList.contains('gap-3') && parent.lastElementChild === button)
        return { scope: document, whole: true };
    if (document.querySelector('.intake-form-accordion-content') &&
        button.parentElement?.matches('div.flex.gap-4.w-full.justify-center') &&
        button.parentElement.lastElementChild === button && button.closest('.fixed.inset-0'))
        return { scope: document, whole: true };
    return undefined;
}

function cancel(event: Event): void {
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
}

function blockDateErrors(event: Event, store: DateStore, scope: Element): boolean {
    const before = document.activeElement;
    for (const field of Array.from(scope.querySelectorAll<HTMLElement>('[data-widget-id]'))) {
        const input = field.querySelector<HTMLInputElement>('input[type="date"]');
        if (!input) continue;
        if (unfinished.has(input) || isUnfinished(input)) {
            unfinished.add(input);
            setFullDateError(input);
            cancel(event);
            field.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
            input.focus({ preventScroll: true });
            return true;
        }
        const errors = store.getState().widget.errors?.[field.dataset.widgetId ?? ''];
        if (!errors?.length || !input.value || input.disabled || input.readOnly) continue;
        input.focus({ preventScroll: true });
        input.blur();
        if (!store.getState().widget.errors?.[field.dataset.widgetId ?? '']?.length) continue;
        cancel(event);
        field.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
        input.focus({ preventScroll: true });
        return true;
    }
    if (before instanceof HTMLElement && before !== document.activeElement) before.focus({ preventScroll: true });
    return false;
}

function guardSave(event: Event): void {
    const current = active;
    const button = (event.target as Element | null)?.closest?.('button');
    if (!current || !button) return;
    const match = saveKind(button);
    if (match) blockDateErrors(event, current.store, match.scope);
}

