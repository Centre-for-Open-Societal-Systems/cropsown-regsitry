'use client';

import { useMemo, useRef } from 'react';
import type { SectionChanges } from '@openg2p/registry-widgets';
import { withCsrfHeaders } from '@/shared/utils/csrf';
import { afterSave, landLocation, registerOf, type Post } from './landLocation';

type Save = (changes: SectionChanges) => unknown;

const post: Post = (url, body, signal) =>
    fetch(url, {
        method: 'POST',
        credentials: 'include',
        headers: withCsrfHeaders('POST', { 'Content-Type': 'application/json' }),
        body: JSON.stringify(body),
        signal,
    });

/**
 * The section marked "oan-from-land" (see landLocation.ts): saved after each save of the rows it is filled
 * from, and left out of the steps of a form that is being filled in. Forms without the mark are unchanged.
 */
export function useLandPlace(sections: any[], loaded: Record<string, any> | undefined, editing: boolean, save: Save) {
    const target = useMemo(
        () => (editing ? sections.find((section) => Array.isArray(section?.['oan-from-land'])) : undefined), [editing, sections]);
    const steps = useMemo(() => (target ? sections.filter((section) => section !== target) : sections), [sections, target]);
    const rows = useRef<Record<string, any[]>>({}); // by section: its rows since its first save here
    const saved = useRef<Record<string, any> | undefined>(undefined); // the place since its first save here
    if (!target) return { save, steps };

    const sources: string[] = target['oan-from-land'];
    const rowsOf = (id: string): any[] => {
        const register = registerOf(sections.find((section) => section?.['section-id'] === id), 'dialog-table');
        return rows.current[id] ?? (register && loaded?.[register]?.records) ?? [];
    };
    const saveBoth = async (changes: SectionChanges) => {
        const id = String(changes.section_id);
        if (!sources.includes(id)) {
            await save(changes);
            return;
        }
        const now = afterSave(rowsOf(id), (changes.records ?? []) as any[]);
        const before = saved.current ?? loaded?.[registerOf(target, 'geo-hierarchy') ?? ''];
        // Asked while the rows are saved; it does not fail.
        const asked = landLocation(sources.flatMap((source) => (source === id ? now : rowsOf(source))), before, post);
        await save(changes);
        rows.current[id] = now;
        const place = await asked;
        await save({ section_id: target['section-id'], records: [place] } as unknown as SectionChanges);
        saved.current = place;
    };
    return { save: saveBoth, steps };
}
