'use client';

import { useEffect, useState } from 'react';
import { AlertCircle, KeyRound, ShieldCheck, Users } from 'lucide-react';
import { fetchApi } from '@/lib/api';
import Card from '@/components/ui/Card';

const accessLabels = {
  spy_car: 'Spy Car',
  g_system: 'G-System',
  diretoria: 'Diretoria',
  superadmin: 'Superadmin',
};

export default function UserManagementPage() {
  const [users, setUsers] = useState([]);
  const [selectedUsername, setSelectedUsername] = useState('');
  const [temporaryPassword, setTemporaryPassword] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  useEffect(() => {
    let active = true;
    fetchApi('/auth/users')
      .then((response) => {
        if (!active) return;
        const accountList = response.data || [];
        setUsers(accountList);
        setSelectedUsername((current) => current || accountList[0]?.username || '');
      })
      .catch((error) => {
        if (active) setErrorMessage(error.message || 'Não foi possível carregar as contas.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const handleReset = async (event) => {
    event.preventDefault();
    setErrorMessage('');
    setSuccessMessage('');
    setSaving(true);
    try {
      const response = await fetchApi(
        `/auth/users/${encodeURIComponent(selectedUsername)}/reset-password`,
        {
          method: 'POST',
          body: JSON.stringify({ temporary_password: temporaryPassword }),
        },
      );
      setSuccessMessage(response.data?.message || 'Senha temporária definida.');
      setTemporaryPassword('');
      setUsers((current) => current.map((account) => (
        account.username === selectedUsername
          ? { ...account, must_change_password: true }
          : account
      )));
    } catch (error) {
      setErrorMessage(error.message || 'Não foi possível redefinir a senha.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6 pb-12">
      <header>
        <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-100">
          <Users size={23} className="text-cyan-200" />
          Gerenciar usuários
        </h1>
        <p className="mt-1 text-sm text-gray-400">
          Consulte contas e redefina senhas. Senhas atuais não podem ser visualizadas.
        </p>
      </header>

      {errorMessage && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-500/20 bg-rose-500/10 p-4 text-sm text-rose-300">
          <AlertCircle size={17} className="shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}
      {successMessage && (
        <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-4 text-sm text-emerald-300">
          {successMessage} A pessoa deverá alterá-la ao entrar.
        </div>
      )}

      <Card>
        <h2 className="mb-4 flex items-center gap-2 text-lg font-semibold text-white">
          <ShieldCheck size={18} className="text-cyan-200" />
          Contas cadastradas
        </h2>
        {loading ? (
          <p className="text-sm text-gray-400">Carregando contas...</p>
        ) : users.length === 0 ? (
          <p className="text-sm text-gray-400">Nenhuma conta encontrada.</p>
        ) : (
          <ul className="divide-y divide-white/[0.06]">
            {users.map((account) => (
              <li key={account.username} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span className="font-medium text-gray-100">{account.username}</span>
                <span className="text-xs text-gray-400">{accessLabels[account.access_level] || account.access_level}</span>
                <span className={`rounded-full border px-2.5 py-1 text-xs ${
                  account.must_change_password
                    ? 'border-amber-400/20 bg-amber-400/10 text-amber-200'
                    : 'border-emerald-400/20 bg-emerald-400/10 text-emerald-200'
                }`}>
                  {account.must_change_password ? 'Troca pendente' : 'Senha atualizada'}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card>
        <h2 className="mb-4 flex items-center gap-2 text-lg font-semibold text-white">
          <KeyRound size={18} className="text-cyan-200" />
          Redefinir senha
        </h2>
        <form onSubmit={handleReset} className="space-y-4">
          <label className="block text-sm font-medium text-gray-300">
            Conta
            <select
              required
              value={selectedUsername}
              onChange={(event) => setSelectedUsername(event.target.value)}
              className="mt-2 w-full rounded-xl border border-gray-700 bg-gray-950 px-4 py-3 text-sm text-white focus:border-cyan-400 focus:outline-none"
            >
              {users.map((account) => (
                <option key={account.username} value={account.username}>{account.username}</option>
              ))}
            </select>
          </label>
          <label className="block text-sm font-medium text-gray-300">
            Nova senha temporária
            <input
              type="password"
              required
              minLength={12}
              autoComplete="new-password"
              value={temporaryPassword}
              onChange={(event) => setTemporaryPassword(event.target.value)}
              className="mt-2 w-full rounded-xl border border-gray-700 bg-gray-950 px-4 py-3 text-sm text-white focus:border-cyan-400 focus:outline-none"
            />
          </label>
          <p className="text-xs text-gray-500">Mínimo de 12 caracteres. A senha temporária não será exibida novamente e exigirá troca no próximo acesso.</p>
          <button
            type="submit"
            disabled={saving || loading || !selectedUsername}
            className="rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-5 py-3 text-sm font-bold text-white transition hover:from-cyan-400 hover:to-blue-500 disabled:opacity-50"
          >
            {saving ? 'Redefinindo...' : 'Definir senha temporária'}
          </button>
        </form>
      </Card>
    </div>
  );
}
