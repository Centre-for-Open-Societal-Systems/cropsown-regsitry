'use client';

import { useCallback } from 'react';
import { toast } from 'react-toastify';
import { openIntakeValues } from '../openIntake';
import { MISSING } from './IncidentTable';
import { incidentStop } from './incidentRules';
import { useSay } from './RowFill';

/** The intake form's action, except that Submit stops and names the lands that still need an incident. */
export function useIncidentStop<Args extends [unknown?, ('submit' | 'save')?, ...any[]]>(
    sections: unknown,
    action: (...args: Args) => Promise<boolean>,
): (...args: Args) => Promise<boolean> {
    const say = useSay();
    return useCallback(
        async (...args: Args) => {
            const missing = args[1] === 'submit' ? incidentStop(sections, openIntakeValues()) : [];
            if (!missing.length) return action(...args);
            toast.warn(`${say(...MISSING)} ${missing.join(', ')}`);
            return false;
        },
        [action, say, sections],
    );
}
