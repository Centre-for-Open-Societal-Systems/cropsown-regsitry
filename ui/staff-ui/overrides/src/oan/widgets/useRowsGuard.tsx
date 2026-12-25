'use client';

/*
 * Changing the farmer, crop year or season of an intake after rows were added: ask, then empty the
 * rows. They hold that farmer's lands and that season, so they do not fit another. "Keep" puts the
 * old value back. Used by the text and select overrides on these fields of the intake form only.
 */
import { useEffect, useRef, type ReactNode } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { setValues, useWidgetContext, type WidgetRootState } from '@openg2p/registry-widgets';
import ActionModal from '@/components/shared/ActionModal';
import { topValue, topWrite } from './farmRows';
import { CROP_SOWN_REGISTER } from './lookups';
import { useSay } from './RowFill';
import { asksFirst, emptyRows } from './rowRules';

const FIELDS = ['farmer_id', 'fayda_fan_id', 'crop_year', 'production_season'].map((name) => `${CROP_SOWN_REGISTER}.${name}`);

export function useRowsGuard(config: Record<string, any>): { asking: boolean; question: ReactNode } {
    const say = useSay();
    const dispatch = useDispatch();
    const { hostContext } = useWidgetContext() as { hostContext?: Record<string, unknown> };
    const path = String(config['widget-data-path'] ?? '');
    const name = path.slice(CROP_SOWN_REGISTER.length + 1);
    const guarded = FIELDS.includes(path) && !config['widget-readonly'] && !!hostContext && 'form_register_id' in hostContext;
    const values = useSelector((state: WidgetRootState) => (guarded ? (state.widget.values as Record<string, any>) : null));
    const value = values ? topValue(values, name) : undefined;
    // The value the rows were made with.
    const kept = useRef<unknown>(undefined);
    const asking = !!values && asksFirst(kept.current, value, values);
    useEffect(() => {
        if (!asking) kept.current = value;
    }, [asking, value]);

    return {
        asking,
        question: asking && values && (
            <ActionModal
                isOpen
                type="warning"
                title={say('oan_rows_change_title', 'Empty the rows?')}
                subtitle={say(
                    'oan_rows_change_text',
                    'The rows belong to the farmer, crop year and season entered before. If you change this, all rows are emptied.',
                )}
                confirmText={say('oan_rows_change_yes', 'Change and empty')}
                cancelText={say('oan_rows_change_no', 'Keep as it was')}
                onConfirm={() => dispatch(setValues(emptyRows(values) as never))}
                onClose={() => dispatch(setValues(topWrite(values, name, kept.current) as never))}
            />
        ),
    };
}
