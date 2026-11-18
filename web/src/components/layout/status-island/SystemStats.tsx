import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { apiGet } from '../../../api/client';
import { useSetting } from '../../../settings/store';
import {
  SYSTEM_STATS_POLL_HIDDEN_MS,
  SYSTEM_STATS_POLL_VISIBLE_MS,
  startVisibilityAwarePolling,
} from '../../../utils/pollingPolicy';

export interface SystemStatsResponse {
  system: {
    os: string;
    cpu_count: number;
    cpu_percent: number;
    cpu_temp_c: number | null;
    ram_total: number;
    ram_used: number;
    ram_free: number;
    ram_percent: number;
  };
  devices: Array<{
    index: number;
    name: string;
    type: string;
    vram_total: number;
    vram_used: number;
    vram_free: number;
    gpu_utilization: number;
    temperature_c: number | null;
  }>;
}

/**
 * Host CPU, RAM and GPU load from `/system_stats`, polled while the host can
 * answer (`available`) and the person asked to see it (more slowly while the
 * page is hidden). `errored` is true after a failed poll until the next one
 * succeeds.
 */
export function useSystemStats(available: boolean): { stats: SystemStatsResponse | null; errored: boolean } {
  const [stats, setStats] = useState<SystemStatsResponse | null>(null);
  const [errored, setErrored] = useState(false);
  const [wanted] = useSetting('bionodulo.ui.showSystemStats');
  const enabled = available && wanted;

  useEffect(() => {
    if (!enabled) {
      setStats(null);
      setErrored(false);
      return;
    }
    let active = true;
    const fetchStats = async () => {
      try {
        const data = await apiGet<SystemStatsResponse>('/system_stats');
        if (!active) return;
        setStats(data);
        setErrored(false);
      } catch {
        if (!active) return;
        setErrored(true);
      }
    };
    const stopPolling = startVisibilityAwarePolling(
      fetchStats,
      SYSTEM_STATS_POLL_VISIBLE_MS,
      SYSTEM_STATS_POLL_HIDDEN_MS,
    );
    return () => {
      active = false;
      stopPolling();
    };
  }, [enabled]);

  return { stats, errored };
}

function formatBytes(bytes: number, t: TFunction, language: string): string {
  const integer = new Intl.NumberFormat(language, { maximumFractionDigits: 0 });
  const decimal = new Intl.NumberFormat(language, {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) return t('workflowStats.sizeGB', { size: decimal.format(gb) });
  const mb = bytes / (1024 * 1024);
  return t('workflowStats.sizeMB', { size: integer.format(mb) });
}

type Meter = 'cpu' | 'ram' | 'gpu' | 'vram';

function Bar({ value, meter, label }: { value: number; meter: Meter; label: string }) {
  const pct = Math.min(100, Math.max(0, value));
  return (
    <div className="system-stats-line">
      <span className="system-stats-label">{label}</span>
      <div className="system-stats-track">
        <div className="system-stats-fill" data-meter={meter} style={{ width: `${pct}%` }} />
      </div>
      <span className="system-stats-value">{pct.toFixed(0)}%</span>
    </div>
  );
}

function tempLevel(c: number, warn: number, danger: number): 'ok' | 'warn' | 'danger' {
  if (c >= danger) return 'danger';
  if (c >= warn) return 'warn';
  return 'ok';
}

function Temperature({ celsius, warn, danger, label }: { celsius: number; warn: number; danger: number; label: string }) {
  return (
    <div className="system-stats-line">
      <span className="system-stats-label">{label}</span>
      <span className="system-stats-temp" data-level={tempLevel(celsius, warn, danger)}>
        {celsius.toFixed(0)}°C
      </span>
    </div>
  );
}

/** Host load in the full panel; `separated` draws a rule above it when other sections come first. */
export function SystemStats({ stats, separated }: { stats: SystemStatsResponse; separated: boolean }) {
  const { t, i18n } = useTranslation();
  const sys = stats.system;
  const gpu = stats.devices?.[0];
  return (
    <div className={`system-stats${separated ? ' is-separated' : ''}`}>
      <Bar value={sys.cpu_percent} meter="cpu" label={t('workflowStats.cpuLabel')} />
      {sys.cpu_temp_c !== null && sys.cpu_temp_c !== undefined && (
        <Temperature celsius={sys.cpu_temp_c} warn={65} danger={80} label={t('workflowStats.tempLabel')} />
      )}
      <Bar value={sys.ram_percent} meter="ram" label={t('workflowStats.ramLabel')} />
      <div className="system-stats-bytes">
        {formatBytes(sys.ram_used, t, i18n.language)} / {formatBytes(sys.ram_total, t, i18n.language)}
      </div>

      {gpu && (
        <>
          <div className="system-stats-device">{gpu.name}</div>
          <Bar value={gpu.gpu_utilization} meter="gpu" label={t('workflowStats.gpuLabel')} />
          <Bar value={(gpu.vram_used / Math.max(1, gpu.vram_total)) * 100} meter="vram" label={t('workflowStats.vramLabel')} />
          {gpu.temperature_c !== null && gpu.temperature_c !== undefined && (
            <Temperature celsius={gpu.temperature_c} warn={70} danger={80} label={t('workflowStats.tempLabel')} />
          )}
          <div className="system-stats-bytes">
            {formatBytes(gpu.vram_used, t, i18n.language)} / {formatBytes(gpu.vram_total, t, i18n.language)}
          </div>
        </>
      )}
    </div>
  );
}
