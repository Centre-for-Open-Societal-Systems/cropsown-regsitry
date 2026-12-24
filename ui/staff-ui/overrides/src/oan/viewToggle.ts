// The Submissions list's List/Card switch (G2R-918, CSR-005).
//
// OpenG2P's EntityListPage keeps the chosen view in its own state, read once from
// localStorage under its viewStorageKey, and offers it only in the three-dot menu.
// Crop's Submissions page shows a visible two-option switch beside pagination
// instead: it stores the view under the same key and gives the list a new key, so
// the list opens again in that view. Search, sort and page live in the page, so
// they are kept. Only this page hides the three-dot menu (VIEW_TOGGLE_CSS); every
// other list, and the user menu, are unchanged.

export type ListView = 'list' | 'card';

export const SUBMISSIONS_VIEW_KEY = 'intakeFormListView';
export const DEFAULT_VIEW: ListView = 'list';
export const TOGGLE_ATTR = 'data-oan-view-toggle';

type StorageLike = { getItem(key: string): string | null; setItem(key: string, value: string): void };

const browserStorage = (): StorageLike | undefined => {
    try {
        return typeof window === 'undefined' ? undefined : window.localStorage;
    } catch {
        return undefined;
    }
};

export function readView(storage: StorageLike | undefined = browserStorage(), key = SUBMISSIONS_VIEW_KEY): ListView {
    try {
        const saved = storage?.getItem(key);
        return saved === 'card' || saved === 'list' ? saved : DEFAULT_VIEW;
    } catch {
        return DEFAULT_VIEW;
    }
}

export function storeView(view: ListView, storage: StorageLike | undefined = browserStorage(), key = SUBMISSIONS_VIEW_KEY): void {
    try {
        storage?.setItem(key, view);
    } catch {
        // A browser that refuses storage still switches the view for this visit.
    }
}

// Hides the platform's three-dot menu that follows Crop's switch in the same
// toolbar (the menu's only items on this page are the two views), and puts the
// switch after the pagination.
export const VIEW_TOGGLE_CSS = `
[${TOGGLE_ATTR}] { order: 1; }
[${TOGGLE_ATTR}] ~ div:has(> button[aria-haspopup="true"] > svg.lucide-ellipsis-vertical) { display: none; }
`;
