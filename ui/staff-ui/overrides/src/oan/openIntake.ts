// The values of the intake form on the screen. The platform's form keeps them in a store of its own
// and does not hand them to the page, whose Submit needs them (the "new" intake page).
type Store = { getState(): { widget?: { values?: Record<string, any> } } };

let open: Store | null = null;

/** Called while the form is shown; returns what ends it. */
export function keepOpenIntake(store: Store): () => void {
    open = store;
    return () => {
        if (open === store) open = null;
    };
}

export const openIntakeValues = (): Record<string, any> => open?.getState().widget?.values ?? {};
