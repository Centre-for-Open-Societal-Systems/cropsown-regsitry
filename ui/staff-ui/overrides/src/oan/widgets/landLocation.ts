// The place of the crop record, taken from the lands of its rows. A form section marked
// "oan-from-land": [section ids] is linked to the form but not shown (IntakeFormSections.tsx): it is saved
// with the place of the first row that has one, read from the named sections in their order.
import { masterDataChain, type GeoLevel, type GeoValue, type HierarchyEntry } from './geoChain';

type Row = Record<string, any>;
export type Post = (url: string, body: Row, signal: AbortSignal) => Promise<{ status: number; json(): Promise<unknown> }>;
type Chain = { hierarchy: HierarchyEntry[]; lowest_level_value_id: string };

const LEVELS = ['region', 'zone', 'woreda', 'kebele'];
const ABOVE = LEVELS.slice(0, -1);
const LIMIT = 5000;
const FULL_LIST_LIMIT = 20000;
export const SUBMIT_WAIT_LIMIT = FULL_LIST_LIMIT + 5000;
const CHILD_PAGE_SIZE = 500;
const ALL_PAGE_SIZE = 50000;
const filled = (value: unknown) => value !== null && value !== undefined && String(value).trim() !== '';
const asText = (value: unknown) => (filled(value) ? String(value).trim() : null);
const normName = (value: unknown) => String(value ?? '').trim().replace(/\s+/g, ' ').toLowerCase();

type LevelIndex = { byId: Map<string, GeoValue>; byName: Map<string, GeoValue | null> };
// Per-client cache of full (unfiltered) level lists so a second save on the same page skips reloading them.
const fullLevelCache = new WeakMap<Post, Map<string, LevelIndex>>();

const indexLevel = (values: GeoValue[]): LevelIndex => {
    const byId = new Map<string, GeoValue>();
    const byName = new Map<string, GeoValue | null>();
    for (const item of values) {
        byId.set(String(item.level_value_id), item);
        const name = normName(item.level_value_mnemonic);
        if (name) byName.set(name, byName.has(name) ? null : item);
    }
    return { byId, byName };
};

// The register a section saves to: of its table, or of its place.
export function registerOf(section: unknown, widget: 'dialog-table' | 'geo-hierarchy'): string | undefined {
    if (!section || typeof section !== 'object') return undefined;
    const node = section as Row;
    if (node.widget === widget) {
        const path = node['widget-data-path'];
        return String(typeof path === 'string' ? path : path?.value ?? '').split('.')[0] || undefined;
    }
    for (const value of Object.values(node)) {
        const found = registerOf(value, widget);
        if (found) return found;
    }
    return undefined;
}

// The rows a table has after a save. It sends all of them; one that was added and removed again is not
// among them, and the server deletes rows that are not sent.
export const rowsLeft = (sent: Row[]): Row[] => sent.filter((row) => row.edit_action !== 'DELETE');

// The server writes the levels and their names from the chain and leaves out what the chain has not:
// they are sent empty, so that nothing of an earlier place stays. When the kebele is not in the chain,
// kebele_name carries the land's name and kebele stays null.
const place = (chain: Chain | null, land?: Row, kebeleName?: string | null) => ({
    ...Object.fromEntries(LEVELS.flatMap((level) => [[level, null], [`${level}_name`, null]])),
    kebele_name: kebeleName ?? null,
    geo_lowest_level_value_id: chain?.lowest_level_value_id ?? null,
    geo_code_hierarchy_json: chain,
    latitude: chain ? asText(land?.latitude) : null,
    longitude: chain ? asText(land?.longitude) : null,
});

const chainOf = (stored: unknown): Chain | null => {
    try {
        const chain = typeof stored === 'string' ? JSON.parse(stored) : stored;
        return chain?.hierarchy?.length ? chain : null;
    } catch {
        return null;
    }
};

const entryOf = (level: GeoLevel, value: GeoValue): HierarchyEntry => ({
    level_id: level.level_id,
    level: level.level_mnemonic,
    level_mnemonic: level.level_mnemonic,
    level_value_id: value.level_value_id,
    level_value_mnemonic: value.level_value_mnemonic ?? value.level_value_id,
});

// True when the saved chain came from this same land (by code, by resolved kebele name, or by parent
// chain plus unmatched kebele_name), so it can be kept without asking Master Data again.
function sameSavedPlace(land: Row, saved: Row | undefined): { chain: Chain; kebeleName: string | null } | null {
    const kept = chainOf(saved?.geo_code_hierarchy_json);
    if (!kept) return null;
    const savedLowest = String(saved?.geo_lowest_level_value_id ?? kept.lowest_level_value_id ?? '');
    if (!savedLowest) return null;

    const byLevel = new Map<string, HierarchyEntry>();
    for (const item of kept.hierarchy) {
        if (item?.level_mnemonic) byLevel.set(item.level_mnemonic.toLowerCase(), item);
    }
    const aboveFilled = ABOVE.filter((level) => filled(land[level]));
    for (const level of aboveFilled) {
        const existing = byLevel.get(level);
        if (existing && String(existing.level_value_id) !== String(land[level]).trim()) return null;
    }

    const kebele = asText(land.kebele);
    const last = kept.hierarchy[kept.hierarchy.length - 1];
    const hasKebeleInChain = byLevel.has('kebele');
    const savedKebeleName = asText(saved?.kebele_name);

    if (kebele) {
        const kebeleNorm = normName(kebele);
        if (savedLowest === kebele && (hasKebeleInChain || !last?.level_mnemonic)) {
            return { chain: { ...kept, lowest_level_value_id: savedLowest }, kebeleName: null };
        }
        if (hasKebeleInChain && last?.level_mnemonic?.toLowerCase() === 'kebele' && normName(last.level_value_mnemonic) === kebeleNorm) {
            return { chain: { ...kept, lowest_level_value_id: savedLowest }, kebeleName: null };
        }
        if (!hasKebeleInChain && aboveFilled.length > 0) {
            const expectedParent = String(land[aboveFilled[aboveFilled.length - 1]]).trim();
            if (savedLowest === expectedParent && savedKebeleName && normName(savedKebeleName) === kebeleNorm) {
                return { chain: { ...kept, lowest_level_value_id: savedLowest }, kebeleName: kebele };
            }
        }
        return null;
    }

    const unit = String(land[aboveFilled[aboveFilled.length - 1]]).trim();
    if (savedLowest === unit && !savedKebeleName) {
        return { chain: { ...kept, lowest_level_value_id: unit }, kebeleName: null };
    }
    return null;
}

const isTruncated = (answer: any, values: unknown[], pageSize: number): boolean => {
    if (values.length === pageSize) return true;
    const pagination = answer?.pagination_response ?? answer?.response_body?.pagination_response ?? answer?.pagination;
    if (!pagination || typeof pagination !== 'object') return false;
    const pages = Number(pagination.number_of_pages);
    if (Number.isFinite(pages) && pages > 1) return true;
    const items = Number(pagination.number_of_items);
    if (Number.isFinite(items) && items > values.length) return true;
    return false;
};

/**
 * The place of the first row that has one, with the levels it has. A kebele that is a name instead of
 * a code is matched under its woreda when a level above is given, or across the country when only the
 * kebele is filled (only when unique). When the kebele is not in the chain, kebele_name carries it.
 * When Master Data fails or does not answer in time, no chain is returned and rows save all the same.
 * A place already saved for the same land is kept without asking.
 */
export async function landLocation(rows: Row[], saved: Row | undefined, post: Post, limit?: number) {
    const land = rows.find((row) => LEVELS.some((level) => filled(row?.[level])));
    if (!land) return place(null);

    const kebele = asText(land.kebele);
    const aboveLevels = ABOVE.filter((level) => filled(land[level]));
    const aboveCodes = aboveLevels.map((level) => String(land[level]).trim());
    const onlyKebele = Boolean(kebele) && aboveCodes.length === 0;

    const reused = sameSavedPlace(land, saved);
    if (reused) return place(reused.chain, land, reused.kebeleName);

    const stop = new AbortController();
    const readRaw = async (endpoint: string, body: Record<string, unknown>) => {
        const response = await post(`/api/master-data/${endpoint}`, { current_page: 1, ...body }, stop.signal);
        if (response.status !== 200) throw new Error('Master Data');
        return (await response.json()) as any;
    };
    const unwrap = (answer: any) => answer?.response_payload ?? answer?.response_body?.response_payload ?? answer;
    const readValues = async (
        level_id: string,
        parent_level_value_id: string,
        pageSize: number,
    ): Promise<{ values: GeoValue[]; complete: boolean }> => {
        const answer = await readRaw('geo-level-values', { page_size: pageSize, level_id, parent_level_value_id });
        const payload = unwrap(answer);
        if (!Array.isArray(payload)) throw new Error('Master Data');
        return { values: payload, complete: !isTruncated(answer, payload, pageSize) };
    };

    const childMemo = new Map<string, Promise<{ values: GeoValue[]; complete: boolean }>>();
    const fetchChildren = (levelId: string, parent: string) => {
        const key = `${levelId}|${parent}`;
        let pending = childMemo.get(key);
        if (!pending) {
            pending = readValues(levelId, parent, CHILD_PAGE_SIZE);
            childMemo.set(key, pending);
        }
        return pending;
    };
    const valuesOf = async (levelId: string, parent: string): Promise<GeoValue[]> => (await fetchChildren(levelId, parent)).values;

    const allValuesOf = async (levelId: string): Promise<LevelIndex | null> => {
        let cachedMap = fullLevelCache.get(post);
        const cached = cachedMap?.get(levelId);
        if (cached) return cached;
        const { values, complete } = await readValues(levelId, '', ALL_PAGE_SIZE);
        if (!complete) return null;
        const index = indexLevel(values);
        if (!cachedMap) {
            cachedMap = new Map();
            fullLevelCache.set(post, cachedMap);
        }
        cachedMap.set(levelId, index);
        return index;
    };

    const look = async (): Promise<{ chain: Chain | null; kebeleName: string | null }> => {
        const levels: GeoLevel[] = unwrap(await readRaw('get-all-g2p-geo-levels', { page_size: 100 }));
        if (!Array.isArray(levels)) return { chain: null, kebeleName: kebele };

        const kebeleLevel = levels.find((item) => item.level_mnemonic.toLowerCase() === 'kebele');

        // Case 3: only a kebele value (name or standalone code) with no levels above.
        if (onlyKebele && kebele) {
            if (!kebeleLevel) return { chain: null, kebeleName: kebele };
            const allKebeles = await allValuesOf(kebeleLevel.level_id);
            if (!allKebeles) return { chain: null, kebeleName: kebele };
            const matched = allKebeles.byId.get(kebele) ?? allKebeles.byName.get(normName(kebele)) ?? undefined;
            if (!matched) return { chain: null, kebeleName: kebele };

            const hierarchy: HierarchyEntry[] = [entryOf(kebeleLevel, matched)];
            let currentLevel: GeoLevel = kebeleLevel;
            let currentValue: GeoValue = matched;
            const seen = new Set([currentLevel.level_id]);
            while (currentLevel.parent_level_id) {
                if (seen.has(currentLevel.parent_level_id)) return { chain: null, kebeleName: kebele };
                const parentLevel = levels.find((item) => item.level_id === currentLevel.parent_level_id);
                if (!parentLevel) return { chain: null, kebeleName: kebele };
                const parentId = currentValue.parent_level_value_id;
                if (!filled(parentId)) return { chain: null, kebeleName: kebele };
                const parentValues = await allValuesOf(parentLevel.level_id);
                if (!parentValues) return { chain: null, kebeleName: kebele };
                const parentValue = parentValues.byId.get(String(parentId));
                if (!parentValue) return { chain: null, kebeleName: kebele };
                hierarchy.push(entryOf(parentLevel, parentValue));
                seen.add(parentLevel.level_id);
                currentLevel = parentLevel;
                currentValue = parentValue;
            }
            hierarchy.reverse();
            return { chain: { hierarchy, lowest_level_value_id: String(matched.level_value_id) }, kebeleName: null };
        }

        const codes = kebele ? [...aboveCodes, kebele] : aboveCodes;
        const unit = codes[codes.length - 1];

        // Case 1: the lowest filled level is a Master Data code.
        const direct = await masterDataChain(levels, valuesOf, unit, codes);
        if (direct.length) return { chain: { hierarchy: direct, lowest_level_value_id: unit }, kebeleName: null };
        if (!kebele) return { chain: null, kebeleName: null };

        // Case 2: kebele is not a code; resolve the lowest real unit above it and match kebele by name.
        for (let i = aboveCodes.length - 1; i >= 0; i--) {
            const parentCode = aboveCodes[i];
            const parentChain = await masterDataChain(levels, valuesOf, parentCode, aboveCodes.slice(0, i + 1));
            if (!parentChain.length) continue;
            const parentEntry = parentChain[parentChain.length - 1];
            if (kebeleLevel && (kebeleLevel.parent_level_id ?? null) === parentEntry.level_id) {
                const { values, complete } = await fetchChildren(kebeleLevel.level_id, parentEntry.level_value_id);
                if (complete) {
                    const wanted = normName(kebele);
                    const matches = values.filter((item) => normName(item.level_value_mnemonic) === wanted);
                    if (matches.length === 1) {
                        const matched = matches[0];
                        return {
                            chain: {
                                hierarchy: [...parentChain, entryOf(kebeleLevel, matched)],
                                lowest_level_value_id: String(matched.level_value_id),
                            },
                            kebeleName: null,
                        };
                    }
                }
            }
            return { chain: { hierarchy: parentChain, lowest_level_value_id: parentCode }, kebeleName: kebele };
        }
        return { chain: null, kebeleName: kebele };
    };

    const timeout = limit ?? (onlyKebele ? FULL_LIST_LIMIT : LIMIT);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<{ chain: Chain | null; kebeleName: string | null }>((resolve) => {
        timer = setTimeout(() => resolve({ chain: null, kebeleName: kebele }), timeout);
    });
    try {
        const result = await Promise.race([
            look().catch(() => ({ chain: null, kebeleName: kebele })),
            late,
        ]);
        return place(result.chain, land, result.kebeleName);
    } finally {
        clearTimeout(timer);
        stop.abort();
    }
}

/**
 * Serializes row+place saves so an earlier slow look-up can never overwrite a later save's place.
 * A failed save rejects its caller without blocking later saves. Submit while a save is running
 * waits for it (within `submitLimit`), submits once on success, and stops if it failed or ran late.
 */
export function createPlaceQueue(submitLimit = SUBMIT_WAIT_LIMIT) {
    let tail: Promise<void> = Promise.resolve();
    let active = 0;
    let lastError = false;
    let submitting = false;

    const enqueue = <T>(work: () => Promise<T>): Promise<T> => {
        active += 1;
        const result = tail.then(work);
        tail = result.then(
            () => { lastError = false; },
            () => { lastError = true; },
        ).finally(() => { active -= 1; });
        return result;
    };

    const submit = async (onSubmit: () => unknown): Promise<boolean> => {
        if (submitting) return false;
        if (active === 0) {
            await onSubmit();
            return true;
        }
        submitting = true;
        const deadline = Date.now() + submitLimit;
        let timer: ReturnType<typeof setTimeout> | undefined;
        try {
            while (active > 0) {
                const remaining = deadline - Date.now();
                if (remaining <= 0) return false;
                const outcome = await Promise.race([
                    tail.then(() => 'done' as const),
                    new Promise<'late'>((resolve) => { timer = setTimeout(() => resolve('late'), remaining); }),
                ]);
                clearTimeout(timer);
                timer = undefined;
                if (outcome === 'late') return false;
                if (active === 0 && lastError) return false;
            }
            // Let React commit cleared dirty flags after onSectionSave resolves.
            await new Promise((resolve) => setTimeout(resolve, 0));
            await onSubmit();
            return true;
        } finally {
            clearTimeout(timer);
            submitting = false;
        }
    };

    return { enqueue, submit };
}
