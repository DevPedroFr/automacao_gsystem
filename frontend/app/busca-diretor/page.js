'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Coins,
  Download,
  FileSpreadsheet,
  Loader2,
  PlayCircle,
  RefreshCw,
  Repeat,
  RotateCcw,
  Square,
  Upload,
  UserSearch,
} from 'lucide-react';
import { fetchApi, getApiUrl } from '@/lib/api';
import Card from '@/components/ui/Card';
import Badge from '@/components/ui/Badge';
import Button from '@/components/ui/Button';

const STATUS = {
  queued: { label: 'Na fila', variant: 'info' },
  processing: { label: 'Pesquisando', variant: 'info' },
  completed: { label: 'Concluída', variant: 'success' },
  cancelled: { label: 'Cancelada', variant: 'warning' },
  interrupted: { label: 'Interrompida', variant: 'warning' },
  failed: { label: 'Falhou', variant: 'danger' },
};

const LEAD_STATUS = {
  feito: 'text-emerald-300',
  erro: 'text-rose-300',
  pendente: 'text-gray-500',
  repetido: 'text-cyan-200',
};

const ACTIVE = ['queued', 'processing'];

function usd(value, digits = 2) {
  if (value === null || value === undefined) return '—';
  return `US$ ${Number(value).toFixed(digits)}`;
}

function formatDate(iso) {
  if (!iso) return '';
  const date = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);
  return date.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('Não consegui ler o arquivo.'));
    reader.readAsDataURL(file);
  });
}

export default function DirectorSearchPage() {
  const [status, setStatus] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [source, setSource] = useState('upload');
  const [file, setFile] = useState(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [campaignId, setCampaignId] = useState('');
  const [maxSearches, setMaxSearches] = useState(12);
  const [reusePrevious, setReusePrevious] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [expanded, setExpanded] = useState(null);
  const [details, setDetails] = useState({});
  const [actionLoading, setActionLoading] = useState({});

  const loadJobs = useCallback(async () => {
    try {
      const res = await fetchApi('/director-search/jobs');
      setJobs(res.data || []);
    } catch (err) {
      console.error('Erro ao carregar buscas:', err);
    }
  }, []);

  const loadDetails = useCallback(async (jobId) => {
    try {
      const res = await fetchApi(`/director-search/jobs/${jobId}`);
      setDetails((prev) => ({ ...prev, [jobId]: res.data }));
    } catch (err) {
      console.error('Erro ao carregar detalhes:', err);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      fetchApi('/director-search/status').catch(() => null),
      fetchApi('/campaigns').catch(() => null),
      fetchApi('/director-search/jobs').catch(() => null),
    ]).then(([statusRes, campaignsRes, jobsRes]) => {
      if (!active) return;
      setStatus(statusRes?.data || null);
      const list = campaignsRes?.data || campaignsRes?.campaigns || [];
      setCampaigns(Array.isArray(list) ? list : []);
      setJobs(jobsRes?.data || []);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  const hasActive = useMemo(() => jobs.some((job) => ACTIVE.includes(job.status)), [jobs]);

  useEffect(() => {
    if (!hasActive) return undefined;
    const interval = setInterval(() => {
      loadJobs();
      if (expanded) loadDetails(expanded);
    }, 5000);
    return () => clearInterval(interval);
  }, [hasActive, expanded, loadJobs, loadDetails]);

  useEffect(() => {
    if (!feedback) return undefined;
    const timer = setTimeout(() => setFeedback(null), 7000);
    return () => clearTimeout(timer);
  }, [feedback]);

  const pricePerSearch = status?.price_per_web_search_usd ?? 0.01;
  const selectedCampaign = campaigns.find((c) => c.id === campaignId);
  const ceilingPerLead = maxSearches * pricePerSearch;
  const campaignLeads = selectedCampaign?.total_leads || 0;

  const handleStart = async () => {
    if (source === 'upload' && !file) {
      setFeedback({ type: 'error', message: 'Escolha a planilha .xlsx do Google Maps.' });
      return;
    }
    if (source === 'campaign' && !campaignId) {
      setFeedback({ type: 'error', message: 'Escolha uma campanha.' });
      return;
    }
    setSubmitting(true);
    try {
      const body = { max_searches: maxSearches, reuse_previous: reusePrevious };
      if (source === 'upload') {
        body.filename = file.name;
        body.file_base64 = await readFileAsBase64(file);
      } else {
        body.campaign_id = campaignId;
      }
      const res = await fetchApi('/director-search/jobs', { method: 'POST', body: JSON.stringify(body) });
      const job = res.data;
      const repeatedNote = job.repeated ? ` ${job.repeated} já tinham sido pesquisados e foram reaproveitados sem custo.` : '';
      setFeedback({ type: 'success', message: `Busca iniciada: ${job.total} leads.${repeatedNote}` });
      setFile(null);
      setFileInputKey((key) => key + 1);
      await loadJobs();
      setExpanded(job.id);
      loadDetails(job.id);
    } catch (err) {
      setFeedback({ type: 'error', message: err.message || 'Não foi possível iniciar a busca.' });
    } finally {
      setSubmitting(false);
    }
  };

  const runAction = async (jobId, action) => {
    setActionLoading((prev) => ({ ...prev, [jobId]: action }));
    try {
      await fetchApi(`/director-search/jobs/${jobId}/${action}`, { method: 'POST' });
      await loadJobs();
      if (expanded === jobId) loadDetails(jobId);
    } catch (err) {
      setFeedback({ type: 'error', message: err.message || 'Não foi possível executar a ação.' });
    } finally {
      setActionLoading((prev) => ({ ...prev, [jobId]: null }));
    }
  };

  const toggleDetails = (jobId) => {
    if (expanded === jobId) {
      setExpanded(null);
      return;
    }
    setExpanded(jobId);
    loadDetails(jobId);
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-col justify-between gap-4 md:flex-row md:items-center">
        <div className="relative">
          <div className="absolute -left-4 top-1 h-12 w-1 rounded-full bg-gradient-to-b from-cyan-400 via-blue-500 to-purple-500" />
          <h1 className="bg-gradient-to-r from-white via-cyan-100 to-cyan-400 bg-clip-text text-3xl font-extrabold tracking-tight text-transparent md:text-4xl">
            Busca de diretor
          </h1>
          <p className="mt-1 text-sm text-gray-400">
            Encontra o dono ou sócio e o telefone mais direto de cada lead, com o Claude Haiku 5.5.
          </p>
        </div>
        <button
          type="button"
          onClick={loadJobs}
          className="self-start rounded-xl border border-white/10 bg-white/[0.045] p-3 text-gray-300 transition-colors hover:text-white md:self-auto"
          title="Atualizar"
        >
          <RefreshCw size={18} className={hasActive ? 'animate-spin text-cyan-300' : ''} />
        </button>
      </div>

      {feedback && (
        <div
          className={`rounded-xl border px-4 py-3 text-sm ${
            feedback.type === 'error'
              ? 'border-rose-300/20 bg-rose-500/10 text-rose-200'
              : 'border-emerald-300/20 bg-emerald-500/10 text-emerald-200'
          }`}
        >
          {feedback.message}
        </div>
      )}

      {!loading && status && !status.configured && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-300/20 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">
          <AlertCircle size={18} className="mt-0.5 shrink-0" />
          <span>
            A chave da Claude API ainda não está configurada. Adicione <code className="font-mono">ANTHROPIC_API_KEY</code> no .env do
            backend (EasyPanel) e reinicie o serviço.
          </span>
        </div>
      )}

      <Card hoverEffect={false}>
        <h2 className="mb-4 flex items-center gap-2 text-lg font-semibold text-white">
          <UserSearch size={18} className="text-cyan-300" /> Nova busca
        </h2>

        <div className="mb-4 flex flex-wrap gap-2">
          {[
            { value: 'upload', label: 'Subir planilha', icon: Upload },
            { value: 'campaign', label: 'Usar campanha do painel', icon: FileSpreadsheet },
          ].map(({ value, label, icon: Icon }) => (
            <button
              key={value}
              type="button"
              onClick={() => setSource(value)}
              className={`flex items-center gap-2 rounded-xl border px-4 py-2 text-sm font-medium transition-colors ${
                source === value
                  ? 'border-cyan-300/30 bg-cyan-400/10 text-cyan-100'
                  : 'border-white/10 bg-white/[0.03] text-gray-400 hover:text-gray-200'
              }`}
            >
              <Icon size={15} /> {label}
            </button>
          ))}
        </div>

        <div className="grid gap-4 md:grid-cols-3">
          <div className="md:col-span-2">
            {source === 'upload' ? (
              <label className="block">
                <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-gray-400">
                  Planilha do Google Maps (.xlsx)
                </span>
                <input
                  key={fileInputKey}
                  type="file"
                  accept=".xlsx"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                  className="block w-full rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-sm text-gray-200 file:mr-3 file:rounded-lg file:border-0 file:bg-cyan-400/15 file:px-3 file:py-1.5 file:text-cyan-100"
                />
                <span className="mt-1 block text-xs text-gray-500">Colunas usadas: Nome, Endereço, Avaliação Google (Telefone e Site, se houver).</span>
              </label>
            ) : (
              <label className="block">
                <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-gray-400">Campanha</span>
                <select
                  value={campaignId}
                  onChange={(e) => setCampaignId(e.target.value)}
                  className="w-full rounded-xl border border-white/10 bg-[#0c1522] px-3 py-2.5 text-sm text-gray-200"
                >
                  <option value="">Escolha uma campanha</option>
                  {campaigns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.niche} — {c.location} ({c.total_leads || 0} leads)
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>

          <label className="block">
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-gray-400">Buscas por lead (teto)</span>
            <select
              value={maxSearches}
              onChange={(e) => setMaxSearches(Number(e.target.value))}
              className="w-full rounded-xl border border-white/10 bg-[#0c1522] px-3 py-2.5 text-sm text-gray-200"
            >
              {(status?.allowed_max_searches || [8, 10, 12, 15]).map((n) => (
                <option key={n} value={n}>
                  {n} buscas{n === 12 ? ' (recomendado)' : n === 15 ? ' (mais completo)' : n === 8 ? ' (econômico)' : ''}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="mt-4 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div className="space-y-2 text-sm text-gray-400">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={reusePrevious}
                onChange={(e) => setReusePrevious(e.target.checked)}
                className="h-4 w-4 rounded border-white/20 bg-transparent"
              />
              Reaproveitar leads já pesquisados em buscas anteriores (sem custo)
            </label>
            <p className="flex items-center gap-2 text-xs text-gray-500">
              <Coins size={13} />
              Teto de buscas: {usd(ceilingPerLead)} por lead
              {source === 'campaign' && campaignLeads > 0 && <> · até {usd(ceilingPerLead * campaignLeads)} nesta campanha</>}
              . Leads fáceis param antes do teto.
            </p>
          </div>
          <Button onClick={handleStart} loading={submitting} disabled={status && !status.configured}>
            <PlayCircle size={16} /> Iniciar busca
          </Button>
        </div>
      </Card>

      <div className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-gray-400">Buscas</h2>
        {loading && <p className="text-sm text-gray-500">Carregando…</p>}
        {!loading && jobs.length === 0 && <p className="text-sm text-gray-500">Nenhuma busca ainda.</p>}

        {jobs.map((job) => {
          const info = STATUS[job.status] || { label: job.status, variant: 'default' };
          const done = job.processed || 0;
          const toResearch = job.to_research || 0;
          const percent = toResearch ? Math.min(100, Math.round((done / toResearch) * 100)) : 100;
          const isActive = ACTIVE.includes(job.status);
          const detail = details[job.id];
          const busy = actionLoading[job.id];
          const pending = toResearch - done + (job.failed || 0);
          const withoutName = done - (job.with_name || 0) - (job.failed || 0);

          return (
            <Card key={job.id} hoverEffect={false} padding="p-5">
              <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={info.variant}>{info.label}</Badge>
                    <span className="truncate font-semibold text-white">{job.source_name}</span>
                  </div>
                  <p className="mt-1 text-xs text-gray-500">
                    {formatDate(job.created_at)} · {job.created_by} · até {job.max_searches} buscas por lead · {job.model}
                  </p>
                  {job.error_message && <p className="mt-2 text-xs text-rose-300">{job.error_message}</p>}
                </div>

                <div className="flex flex-wrap gap-2">
                  <a
                    href={getApiUrl(`/director-search/jobs/${job.id}/download`)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.045] px-3 py-2 text-sm font-semibold text-gray-200 hover:text-white"
                  >
                    <Download size={14} /> Baixar planilha
                  </a>
                  {isActive && (
                    <Button variant="secondary" size="sm" loading={busy === 'cancel'} onClick={() => runAction(job.id, 'cancel')}>
                      <Square size={13} /> Cancelar
                    </Button>
                  )}
                  {!isActive && pending > 0 && (
                    <Button variant="secondary" size="sm" loading={busy === 'resume'} onClick={() => runAction(job.id, 'resume')}>
                      <RotateCcw size={13} /> Retomar
                    </Button>
                  )}
                  {!isActive && withoutName > 0 && (
                    <Button variant="secondary" size="sm" loading={busy === 'second-round'} onClick={() => runAction(job.id, 'second-round')}>
                      <Repeat size={13} /> Rodada 2 nos sem nome
                    </Button>
                  )}
                </div>
              </div>

              <div className="mt-4">
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
                  <div className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-sky-500 transition-all" style={{ width: `${percent}%` }} />
                </div>
                <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3 lg:grid-cols-6">
                  <Metric label="Processados" value={`${done}/${toResearch}`} />
                  <Metric label="Com nome" value={job.with_name} highlight />
                  <Metric label="Reaproveitados" value={job.repeated} />
                  <Metric label="Buscas" value={job.web_searches} />
                  <Metric label="Custo estimado" value={usd(job.cost_usd)} />
                  <Metric label="Por lead" value={usd(job.cost_per_lead_usd, 3)} />
                </div>
              </div>

              <button
                type="button"
                onClick={() => toggleDetails(job.id)}
                className="mt-4 flex items-center gap-1 text-xs font-semibold text-cyan-200/80 hover:text-cyan-100"
              >
                {expanded === job.id ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                {expanded === job.id ? 'Esconder leads' : 'Ver leads'}
              </button>

              {expanded === job.id && (
                <div className="mt-3 overflow-x-auto rounded-xl border border-white/[0.06]">
                  {!detail ? (
                    <p className="flex items-center gap-2 p-4 text-sm text-gray-500">
                      <Loader2 size={14} className="animate-spin" /> Carregando…
                    </p>
                  ) : (
                    <table className="w-full min-w-[720px] text-left text-xs">
                      <thead className="bg-white/[0.03] text-gray-400">
                        <tr>
                          <th className="px-3 py-2 font-semibold">Lead</th>
                          <th className="px-3 py-2 font-semibold">Diretor</th>
                          <th className="px-3 py-2 font-semibold">Telefone</th>
                          <th className="px-3 py-2 font-semibold">Situação</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.leads.map((lead) => (
                          <tr key={lead.idx} className="border-t border-white/[0.05] align-top">
                            <td className="px-3 py-2 text-gray-200">
                              {lead.nome}
                              {lead.cnpj && <span className="block text-[11px] text-gray-500">CNPJ {lead.cnpj}</span>}
                            </td>
                            <td className="px-3 py-2 text-gray-300">
                              {lead.diretor}
                              {lead.observacao && <span className="block text-[11px] text-gray-500">{lead.observacao}</span>}
                            </td>
                            <td className="px-3 py-2 text-gray-300">{lead.telefone}</td>
                            <td className={`px-3 py-2 ${LEAD_STATUS[lead.status] || 'text-gray-400'}`}>
                              {lead.status === 'repetido' ? `reaproveitado de ${lead.origem}` : lead.status}
                              {lead.erro && <span className="block text-[11px] text-rose-300/80">{lead.erro}</span>}
                              {lead.custo_usd ? (
                                <span className="block text-[11px] text-gray-500">
                                  {usd(lead.custo_usd, 3)} · {lead.buscas || 0} buscas
                                </span>
                              ) : null}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}
            </Card>
          );
        })}
      </div>
    </div>
  );
}

function Metric({ label, value, highlight = false }) {
  return (
    <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-gray-500">{label}</div>
      <div className={`mt-0.5 font-semibold ${highlight ? 'text-emerald-300' : 'text-gray-100'}`}>{value ?? '—'}</div>
    </div>
  );
}
