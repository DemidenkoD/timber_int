import { useId } from 'react';
import type { Mode } from '@/lib/api';

interface ModeSelectProps {
  mode: Mode;
  onChange: (mode: Mode) => void;
}

/**
 * Namespace control shared by both stockpile surfaces. LIVE and REPLAY rows
 * never mix (C-04); changing this value refetches every read on the page.
 */
export function ModeSelect({ mode, onChange }: ModeSelectProps) {
  const id = useId();
  return (
    <div className="flex items-center gap-1.5">
      <label
        htmlFor={id}
        className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-600"
      >
        Data namespace
      </label>
      <select
        id={id}
        value={mode}
        onChange={(event) => onChange(event.target.value === 'REPLAY' ? 'REPLAY' : 'LIVE')}
        className="min-h-8 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
      >
        <option value="LIVE">LIVE</option>
        <option value="REPLAY">REPLAY</option>
      </select>
    </div>
  );
}
