import { useEffect, useMemo } from 'react';
import { useAtom, useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import MachinePicker from './MachinePicker';
import { useComputeTerms } from '../../features/cloudRuns/computeRates';
import {
  computeAutoNote,
  MIN_GB_PER_VCPU,
  recommendComputeSpec,
  specFromRecommendation,
  type RecommenderEdge,
  type RecommenderNode,
} from '../../features/cloudRuns/computeSizing';
import { askedSizeAtom, covers, machineFor, sameSize, sizeText } from '../../features/cloudRuns/machines';
import { authUserAtom, cloudAccountReadyAtom, cloudConfigAtom, computeAutoAtom, computeSpecAtom } from '../../state/appAtoms';
import {
  clampGpuSpec,
  customComputeRate,
  gpuComputeRate,
  specCreditsPerHour,
  specGpuCount,
  specLabel,
  type ComputeSpec,
} from '../../utils/computeSpec';
import type { NodeMetadata } from '../../types';
import '../../i18n/locales/en-surfaces/cloudCharge';
import '../../i18n/locales/en-surfaces/compute';

interface ComputePanelProps {
  onClose: () => void;
  /** Active workflow graph — drives the auto-size recommendation. */
  nodes: RecommenderNode[];
  edges: RecommenderEdge[];
  objectInfo: Record<string, NodeMetadata | undefined>;
}

/**
 * Cloud compute selector embedded in the editor's left rail (signed-in only): a
 * GPU count (0 = CPU-only, 1-4 = A10 workers), and for a CPU run one of the
 * machines the website has. A GPU worker has sliders for its CPU and RAM, and so
 * has a CPU run where the website names no machines. While auto-size is on, the
 * size tracks the workflow (threads demand per concurrent stage, GPU-requiring
 * nodes) and any manual edit turns auto off. Where the machine is larger than
 * the need, the panel says so. Prices, machines and limits are the website's
 * (features/cloudRuns/computeRates).
 */
export default function ComputePanel({ onClose, nodes, edges, objectInfo }: ComputePanelProps) {
  const { t } = useTranslation();
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const [spec, setSpec] = useAtom(computeSpecAtom);
  const [auto, setAuto] = useAtom(computeAutoAtom);
  const { rates, caps, plan, machines, waiting } = useComputeTerms();
  const [asked, setAsked] = useAtom(askedSizeAtom);
  const accountUrl = cloudConfig?.accountUrl ?? null;
  const ready = useAtomValue(cloudAccountReadyAtom);
  const authUser = useAtomValue(authUserAtom);

  const creditsPerHour = specCreditsPerHour(spec, rates);
  const isGpu = spec.kind === 'gpu';
  const gpuCount = specGpuCount(spec, rates);

  const recommendation = useMemo(
    () => recommendComputeSpec(nodes, edges, objectInfo, rates),
    [nodes, edges, objectInfo, rates],
  );

  // Auto-size: follow the workflow until the user takes manual control.
  useEffect(() => {
    // Until the website has named its machines there is none to choose.
    if (!auto || waiting) return;
    const next = specFromRecommendation(recommendation, caps, rates, machines);
    setSpec(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto, recommendation, caps.maxVcpu, caps.maxRamGb, rates, machines, waiting]);

  /** What the run needs, or the person chose before, where its machine is another: one sentence that names both. */
  const sizeNote = () => {
    if (!machines?.length || isGpu) return null;
    const need = auto ? recommendation : asked ?? spec;
    const machine = machines.some(one => sameSize(one, spec)) ? spec : machines[machines.length - 1];
    if (sameSize(need, machine)) return null;
    const sizes = { need: sizeText(need), machine: sizeText(machine) };
    if (covers(machine, need)) return t(auto ? 'compute.needsNext' : 'compute.choseNext', sizes);
    return t(auto ? 'compute.needsLargest' : 'compute.choseLargest', sizes);
  };
  const note = sizeNote();

  const upgradeUrl = accountUrl ? `${accountUrl.replace(/\/+$/, '')}/pricing` : null;
  // An unknown plan has the limits of the free one, which every plan allows.
  const freeLimits = !plan || plan === 'free';

  /** Any manual edit: apply the change and stop tracking the workflow. */
  const applyManual = (next: ComputeSpec) => {
    setAuto(false);
    setAsked(null);
    setSpec(next);
  };

  const setCustom = (vcpu: number, ramGb: number) => {
    const machine = machines && (machineFor({ vcpu, ramGb }, machines) ?? machines[machines.length - 1]);
    if (machine) {
      applyManual({ kind: 'custom', vcpu: machine.vcpu, ramGb: machine.ramGb });
      return;
    }
    const clampedVcpu = Math.min(caps.maxVcpu, Math.max(1, vcpu));
    const clampedRam = Math.min(
      caps.maxRamGb,
      Math.max(clampedVcpu * MIN_GB_PER_VCPU, ramGb),
    );
    applyManual({ kind: 'custom', vcpu: clampedVcpu, ramGb: clampedRam });
  };

  const setGpu = (vcpu: number, ramGb: number, count: number) => {
    applyManual({
      kind: 'gpu', ...clampGpuSpec(Math.min(caps.maxVcpu, vcpu), Math.min(caps.maxRamGb, ramGb), count, rates),
    });
  };

  /** GPU count drives the mode: 0 = a CPU machine, 1-4 = A10 worker sliders. */
  const setGpuCount = (count: number) => {
    if (count <= 0) {
      // Keep sensible CPU dims when dropping the GPU: the machine that covers
      // them, or the same vCPU with the RAM floored at the minimum ratio and
      // the plan cap.
      setCustom(spec.vcpu, spec.ramGb);
      return;
    }
    setGpu(spec.vcpu, spec.ramGb, count);
  };

  const sliderRow = (
    label: string,
    value: number,
    min: number,
    max: number,
    step: number,
    onChange: (v: number) => void,
    formatValue?: (v: number) => string,
  ) => (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13 }}>
      <span style={{ display: 'flex', justifyContent: 'space-between' }}>
        <span>{label}</span>
        <strong>{formatValue ? formatValue(value) : value}</strong>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={e => onChange(Number(e.target.value))}
      />
    </label>
  );

  return (
    <div className="rail-panel">
      <div className="rail-panel-header">
        <span>{t('compute.title')}</span>
        <button className="btn btn-icon" onClick={onClose} title={t('common.close')} aria-label={t('common.close')}>
          <Icon name="close" size={14} />
        </button>
      </div>

      <div className="rail-panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 16, padding: 16 }}>
        {/* Auto-size: spec tracks the workflow until manually overridden */}
        <div style={{
          display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8,
          border: '1px solid var(--border, rgba(127,127,127,0.25))', borderRadius: 8, padding: '8px 12px',
        }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 12, fontWeight: 600 }}>
              {t('compute.autoSize')}
            </div>
            <div style={{ fontSize: 11, color: 'var(--muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={recommendation.basis}>
              {auto
                ? computeAutoNote(recommendation)
                : t('compute.autoOff')}
            </div>
          </div>
          <button
            className={`btn btn-sm ${auto ? 'btn-primary' : ''}`}
            onClick={() => { setAsked(null); setAuto(!auto); }}
            title={t('compute.autoTitle')}
          >
            {auto ? t('compute.autoOn') : t('compute.autoEnable')}
          </button>
        </div>

        {/* Current selection summary */}
        <div style={{ border: '1px solid var(--border, rgba(127,127,127,0.25))', borderRadius: 8, padding: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>{t('compute.selected')}</div>
              <div style={{ fontWeight: 600 }}>{specLabel(spec, rates)}</div>
            </div>
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontWeight: 600 }}>{creditsPerHour.toLocaleString()}</div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>{t('compute.creditsPerHour')}</div>
            </div>
          </div>
          {/* Always there, so that a screen reader hears it when it changes. */}
          <div role="status" style={note ? { marginTop: 8, fontSize: 12, textWrap: 'balance' } : undefined}>{note}</div>
          <div style={{ marginTop: 8, fontSize: 12, color: 'var(--muted)' }}>{t('cloudCharge.rule')}</div>
        </div>

        {/* GPU count first: 0 = a CPU machine, 1-4 = A10 workers with sliders. */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {sliderRow(
            t('compute.gpuCount'),
            gpuCount,
            0,
            freeLimits ? 1 : rates.gpu.maxGpuCount,
            1,
            setGpuCount,
            v => (v === 0 ? t('compute.none') : `×${v}`),
          )}

          {isGpu ? (
            <>
              {sliderRow(
                t('compute.vcpu'),
                spec.vcpu,
                rates.gpu.minVcpu,
                Math.min(rates.gpu.maxVcpu, caps.maxVcpu),
                1,
                v => setGpu(v, spec.ramGb, gpuCount),
              )}
              {sliderRow(
                t('compute.ram'),
                spec.ramGb,
                Math.max(rates.gpu.minRamGb, spec.vcpu * MIN_GB_PER_VCPU),
                Math.min(rates.gpu.maxRamGb, caps.maxRamGb),
                4,
                v => setGpu(spec.vcpu, v, gpuCount),
              )}
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                ≈ {Math.round(gpuComputeRate(spec.vcpu, spec.ramGb, gpuCount, rates) * 3600).toLocaleString()} {t('compute.creditsPerHour')}
                {' · '}
                {t('compute.gpuAutoMatch')}
              </div>
            </>
          ) : waiting ? (
            <div style={{ fontSize: 12, color: 'var(--muted)' }}>{t('compute.asking')}</div>
          ) : machines?.length ? (
            <MachinePicker machines={machines} rates={rates} value={spec} onPick={size => applyManual({ kind: 'custom', ...size })} />
          ) : (
            <>
              {sliderRow(
                t('compute.vcpu'),
                spec.vcpu,
                1,
                caps.maxVcpu,
                1,
                v => setCustom(v, spec.ramGb),
              )}
              {sliderRow(
                t('compute.ram'),
                spec.ramGb,
                spec.vcpu * MIN_GB_PER_VCPU,
                caps.maxRamGb,
                4,
                v => setCustom(spec.vcpu, v),
              )}
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                ≈ {Math.round(customComputeRate(spec.vcpu, spec.ramGb, rates) * 3600).toLocaleString()} {t('compute.creditsPerHour')}
              </div>
            </>
          )}
        </div>

        {freeLimits && (
            <div style={{
              border: '1px dashed var(--border, rgba(127,127,127,0.3))', borderRadius: 8, padding: 12,
              fontSize: 13, color: 'var(--muted)',
            }}>
              {plan ? t('compute.freeCap', { vcpu: caps.maxVcpu, ram: caps.maxRamGb })
                : ready || authUser?.kind === 'account' ? t('compute.planUnknown', { vcpu: caps.maxVcpu, ram: caps.maxRamGb })
                  : t('console.actions.cloudSignInRequired')}
              {plan && upgradeUrl && (
                <div style={{ marginTop: 8 }}>
                  <a className="btn btn-sm btn-primary" href={upgradeUrl} target="_blank" rel="noopener noreferrer">
                    {t('compute.upgrade')}
                  </a>
                </div>
              )}
            </div>
          )}
      </div>
    </div>
  );
}
