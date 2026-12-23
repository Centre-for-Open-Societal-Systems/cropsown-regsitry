// "EC" in the Ethiopian year picker (G2R-920, RC09).
//
// The widget library's MultiCalendarDatePicker lists the years in its Year select
// with the browser's own era name for the Ethiopic calendar ("2019 AM", "2019 AA",
// "2019 ERA1", "2019 ዓ.ም", by browser and language). People here write "2019 EC". Only the
// option text changes: the option value, the chosen date and what is stored stay
// the same. A label that is already "EC", or is not a year followed by one era
// word, is left alone.

export const YEAR_SELECT = 'select[aria-label="Year"]';

const YEAR_WITH_ERA = /^\s*(\d{1,4})\s+[\p{L}.]{1,6}\d?\s*$/u;

export function ecYearLabel(label: string): string {
    const match = YEAR_WITH_ERA.exec(label);
    return match ? `${match[1]} EC` : label;
}

type TextLike = { nodeType: number; nodeValue: string | null };
type OptionLike = { firstChild: TextLike | null; childNodes: ArrayLike<unknown> };
type RootLike = { querySelectorAll(selector: string): ArrayLike<OptionLike> };

const TEXT_NODE = 3;

// Relabels the year options under root; returns how many it changed. The option's
// own text node is edited, not replaced, so React keeps updating the node it made
// when the list moves to other years; writing only what differs keeps an observer
// that calls this from seeing its own change again.
export function relabelYears(root: RootLike): number {
    let changed = 0;
    const options = root.querySelectorAll(`${YEAR_SELECT} option`);
    for (let i = 0; i < options.length; i += 1) {
        const text = options[i].firstChild;
        if (!text || text.nodeType !== TEXT_NODE || options[i].childNodes.length !== 1) continue;
        const label = ecYearLabel(text.nodeValue ?? '');
        if (label !== text.nodeValue) {
            text.nodeValue = label;
            changed += 1;
        }
    }
    return changed;
}
