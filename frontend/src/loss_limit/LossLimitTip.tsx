/** A Settings > Loss limits label with its rule in a hover tip (the v4 mockup: two words a row, the rule on hover). */
import { Info } from 'lucide-react';
import type { ReactNode } from 'react';

export function LossLimitTip({ label, tip, children }: { label: ReactNode; tip: string; children?: ReactNode }) {
  return (
    <span className="loss-limit-tip" tabIndex={0}>
      {label}
      <Info className="loss-limit-tip-icon" aria-hidden="true" size={14} />
      <span className="loss-limit-tip-text" role="tooltip">{tip}</span>
      {children}
    </span>
  );
}
