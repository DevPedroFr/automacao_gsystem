'use client';

import { useState } from 'react';
import { AlertCircle, LockKeyhole, ShieldCheck } from 'lucide-react';
import { fetchApi } from '@/lib/api';

export default function ChangePasswordPage() {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [errorMessage, setErrorMessage] = useState('');
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setErrorMessage('');
    if (newPassword !== confirmation) {
      setErrorMessage('A confirmação não corresponde à nova senha.');
      return;
    }

    setSaving(true);
    try {
      await fetchApi('/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      const logoutResponse = await fetch('/api/auth', {
        method: 'DELETE',
        cache: 'no-store',
      });
      if (!logoutResponse.ok) {
        throw new Error('A senha foi alterada, mas não foi possível encerrar a sessão. Atualize a página para entrar novamente.');
      }
      window.location.replace('/login?passwordChanged=1');
    } catch (error) {
      setErrorMessage(error.message || 'Não foi possível alterar a senha.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-lg items-center justify-center">
      <section className="w-full rounded-3xl border border-white/[0.09] bg-[#0b1421]/85 p-6 shadow-2xl sm:p-8">
        <div className="mb-6 flex items-center gap-3">
          <span className="flex h-11 w-11 items-center justify-center rounded-xl border border-cyan-200/15 bg-cyan-300/[0.08] text-cyan-100">
            <ShieldCheck size={21} />
          </span>
          <div>
            <h1 className="text-xl font-semibold text-white">Atualize sua senha</h1>
            <p className="mt-1 text-sm text-gray-400">É necessário definir uma senha pessoal para continuar.</p>
          </div>
        </div>

        {errorMessage && (
          <div className="mb-5 flex items-center gap-2 rounded-xl border border-rose-500/20 bg-rose-500/10 p-3 text-sm text-rose-300">
            <AlertCircle size={16} className="shrink-0" />
            <span>{errorMessage}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <label className="block text-sm text-gray-300">
            Senha atual ou temporária
            <span className="relative mt-2 block">
              <LockKeyhole size={16} className="absolute left-3 top-3.5 text-gray-500" />
              <input
                type="password"
                required
                autoComplete="current-password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                className="w-full rounded-xl border border-gray-800 bg-gray-950/60 py-3 pl-10 pr-4 text-sm text-white focus:border-cyan-400 focus:outline-none"
              />
            </span>
          </label>

          <label className="block text-sm text-gray-300">
            Nova senha
            <input
              type="password"
              required
              minLength={12}
              autoComplete="new-password"
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              className="mt-2 w-full rounded-xl border border-gray-800 bg-gray-950/60 px-4 py-3 text-sm text-white focus:border-cyan-400 focus:outline-none"
            />
          </label>

          <label className="block text-sm text-gray-300">
            Confirme a nova senha
            <input
              type="password"
              required
              minLength={12}
              autoComplete="new-password"
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
              className="mt-2 w-full rounded-xl border border-gray-800 bg-gray-950/60 px-4 py-3 text-sm text-white focus:border-cyan-400 focus:outline-none"
            />
          </label>

          <p className="text-xs text-gray-500">Use pelo menos 12 caracteres. Você entrará novamente após salvar.</p>
          <button
            type="submit"
            disabled={saving}
            className="w-full rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-3 text-sm font-bold text-white transition hover:from-cyan-400 hover:to-blue-500 disabled:opacity-50"
          >
            {saving ? 'Salvando...' : 'Salvar nova senha'}
          </button>
        </form>
      </section>
    </div>
  );
}
