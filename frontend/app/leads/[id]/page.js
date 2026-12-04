'use client';

import { useCallback, useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { fetchApi } from '@/lib/api';
import Card from '@/components/ui/Card';
import Button from '@/components/ui/Button';
import { ChevronLeft, MapPin, Star } from 'lucide-react';

export default function LeadDetailPage() {
  const params = useParams();
  const router = useRouter();
  const leadId = params.id;
  const [lead, setLead] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadLead = useCallback(async () => {
    try {
      setError('');
      const result = await fetchApi(`/leads/${leadId}`);
      setLead(result?.data || result);
    } catch (err) {
      console.error('Erro ao carregar dados do lead:', err);
      setError(err.message || 'Não foi possível carregar os dados do lead.');
    } finally {
      setLoading(false);
    }
  }, [leadId]);

  useEffect(() => {
    loadLead();
  }, [loadLead]);

  if (loading) {
    return (
      <div className="bg-gray-900/60 rounded-2xl border border-gray-700/50 p-6 h-40 animate-pulse-soft" />
    );
  }

  if (error || !lead) {
    return (
      <div className="space-y-4 text-center py-16">
        <p className="text-sm text-rose-400">{error || 'Lead não encontrado.'}</p>
        <div className="flex justify-center gap-3">
          <Button variant="secondary" onClick={() => router.back()}>
            Voltar
          </Button>
          {error && <Button onClick={loadLead}>Tentar novamente</Button>}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 animate-fade-in">
      <button
        onClick={() => router.back()}
        className="flex items-center gap-2 text-sm text-gray-400 hover:text-cyan-400 transition-colors font-medium"
      >
        <ChevronLeft size={16} />
        Voltar à campanha
      </button>

      <h1 className="text-2xl font-bold text-gray-100">Dados do lead</h1>

      <Card>
        <div className="space-y-5">
          <h2 className="text-xl font-semibold text-gray-100">{lead.name}</h2>

          <div className="flex items-start gap-2 text-sm text-gray-300">
            <MapPin size={18} className="mt-0.5 shrink-0 text-cyan-400" />
            <span>{lead.address || lead.city || 'Endereço não informado'}</span>
          </div>

          <div className="flex items-center gap-2 text-sm text-gray-300">
            <Star size={18} className="fill-yellow-400 text-yellow-400" />
            <span>
              {lead.google_rating != null
                ? `${lead.google_rating} estrelas no Google`
                : 'Sem avaliação no Google'}
            </span>
          </div>
        </div>
      </Card>

    </div>
  );
}
