'use client';

import { Download } from 'lucide-react';
import { getApiUrl } from '@/lib/api';

export default function LeadExportMenu({ campaignId, disabled = false, compact = false }) {
  return (
    <a
      href={getApiUrl(`/campaigns/${campaignId}/leads/export`)}
      target="_blank"
      rel="noopener noreferrer"
      aria-disabled={disabled}
      title="Exportar dados básicos dos leads"
      onClick={(event) => {
        event.stopPropagation();
        if (disabled) event.preventDefault();
      }}
      className={`inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.045] font-semibold text-gray-200 shadow-sm transition-all hover:border-cyan-300/20 hover:bg-white/[0.08] hover:text-white ${
        compact ? 'p-2' : 'px-4 py-2.5 text-sm'
      } ${disabled ? 'cursor-not-allowed opacity-50' : ''}`}
    >
      <Download size={14} />
      {!compact && <span>Exportar planilha</span>}
    </a>
  );
}
