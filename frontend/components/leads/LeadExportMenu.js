'use client';

import { useState } from 'react';
import { ChevronDown, DollarSign, Download } from 'lucide-react';
import { getApiUrl } from '@/lib/api';

export default function LeadExportMenu({ campaignId, disabled = false, compact = false }) {
  const [isOpen, setIsOpen] = useState(false);

  const exportUrl = (includeAnalysis) =>
    getApiUrl(`/campaigns/${campaignId}/leads/export?include_analysis=${includeAnalysis}`);

  return (
    <div className="relative" onClick={(event) => event.stopPropagation()}>
      <button
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        disabled={disabled}
        aria-label="Opções de exportação da planilha"
        aria-expanded={isOpen}
        aria-haspopup="menu"
        className={`inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.045] font-semibold text-gray-200 shadow-sm transition-all hover:border-cyan-300/20 hover:bg-white/[0.08] hover:text-white disabled:cursor-not-allowed disabled:opacity-50 ${
          compact ? 'p-2' : 'px-4 py-2.5 text-sm'
        }`}
      >
        <Download size={14} />
        {!compact && <span>Exportar planilha</span>}
        <ChevronDown size={14} />
      </button>

      {isOpen && (
        <div
          role="menu"
          className="absolute right-0 z-30 mt-2 w-64 overflow-hidden rounded-xl border border-gray-700 bg-gray-900 p-1.5 shadow-2xl"
        >
          <a
            href={exportUrl(true)}
            target="_blank"
            rel="noopener noreferrer"
            role="menuitem"
            onClick={() => setIsOpen(false)}
            className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-gray-200 transition-colors hover:bg-gray-800 hover:text-white"
          >
            <DollarSign size={16} className="shrink-0 text-emerald-400" />
            <span>Exportar com análise da IA</span>
          </a>
          <a
            href={exportUrl(false)}
            target="_blank"
            rel="noopener noreferrer"
            role="menuitem"
            onClick={() => setIsOpen(false)}
            className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-gray-200 transition-colors hover:bg-gray-800 hover:text-white"
          >
            <Download size={16} className="shrink-0 text-cyan-400" />
            <span>Exportar sem análise da IA</span>
          </a>
        </div>
      )}
    </div>
  );
}
