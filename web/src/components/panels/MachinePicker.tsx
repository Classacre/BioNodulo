import type { ComputeRates } from '@bionodulo/contract';
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { sameSize, sizeText, type Machine, type Size } from '../../features/cloudRuns/machines';
import { specCreditsPerHour } from '../../utils/computeSpec';
import '../../i18n/locales/en-surfaces/compute';

interface MachinePickerProps {
  /** The machines the plan may use. */
  machines: readonly Machine[];
  rates: ComputeRates;
  value: Size;
  onPick: (machine: Size) => void;
}

/** One machine to choose, each with its price: a row for every number of vCPU, with the memory it comes with side by side. */
export default function MachinePicker({ machines, rates, value, onPick }: MachinePickerProps) {
  const { t } = useTranslation();
  const name = useId();
  const perHour = t('compute.creditsPerHour');
  const vcpus = [...new Set(machines.map(machine => machine.vcpu))].sort((a, b) => a - b);
  const columns = { display: 'grid', gridTemplateColumns: '64px minmax(0, 1fr)', alignItems: 'center', gap: 6 } as const;
  return (
    <div role="radiogroup" aria-label={t('compute.machine')} style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12 }}>
      <div aria-hidden style={{ ...columns, color: 'var(--muted)', fontSize: 11 }}>
        <span>{t('compute.vcpu')}</span>
        <span>{t('compute.machinePrices')}</span>
      </div>
      {vcpus.map(vcpu => (
        <div key={vcpu} style={columns}>
          <span aria-hidden style={{ whiteSpace: 'nowrap' }}>{vcpu} vCPU</span>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 4 }}>
            {machines.filter(machine => machine.vcpu === vcpu).sort((a, b) => a.ramGb - b.ramGb).map(machine => {
              const chosen = sameSize(machine, value);
              const credits = specCreditsPerHour({ kind: 'custom', vcpu, ramGb: machine.ramGb }, rates).toLocaleString();
              return (
                <label
                  key={machine.ramGb}
                  style={{
                    display: 'flex', alignItems: 'center', gap: 6, padding: '4px 6px', borderRadius: 6, cursor: 'pointer',
                    border: `1px solid ${chosen ? 'var(--accent)' : 'var(--border)'}`,
                    background: chosen ? 'var(--accent-soft)' : 'transparent',
                  }}
                >
                  <input
                    type="radio"
                    name={name}
                    checked={chosen}
                    onChange={() => onPick({ vcpu, ramGb: machine.ramGb })}
                    aria-label={`${sizeText(machine)}, ${credits} ${perHour}`}
                    style={{ margin: 0, flex: 'none', accentColor: 'var(--accent)' }}
                  />
                  <span style={{ display: 'flex', flexDirection: 'column', lineHeight: 1.3, whiteSpace: 'nowrap' }}>
                    <strong>{machine.ramGb} GB</strong>
                    <span style={{ color: 'var(--muted)', fontSize: 11 }}>{credits}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
