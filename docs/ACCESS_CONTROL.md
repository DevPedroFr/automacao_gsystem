# Usuários e níveis de acesso

## Contas e persistência de senhas

As contas são armazenadas na tabela `auth_users` do banco configurado em `DATABASE_URL`. As senhas são guardadas somente como hashes scrypt. O arquivo definido por `USERS_FILE_PATH` (no Docker, `/data/users.json`) é importado uma única vez durante a primeira inicialização como fonte de contas legadas:

```json
[
  {
    "username": "usuario",
    "password_hash": "HASH_GERADO_PELO_SCRIPT",
    "access_level": "spy_car"
  }
]
```

Valores permitidos para `access_level`:

| Valor | Acesso |
| --- | --- |
| `spy_car` | Campanhas e CRM da Spy car |
| `g_system` | Campanhas e CRM da G-System |
| `diretoria` | Acesso completo às campanhas e ao CRM das duas empresas |

Para provisionar contas antes da primeira inicialização, gere hashes com `python scripts/generate_password_hash.py` no diretório `backend_python`. Depois da importação inicial, o banco é a fonte oficial: alterações manuais no arquivo JSON não modificam as contas.

`backend_python/users.example.json` é somente um modelo.

### Persistência em produção

O banco configurado em `DATABASE_URL` precisa ser persistente (PostgreSQL gerenciado em produção). Após a importação inicial, redefinições e trocas de senha são gravadas nesse banco e sobrevivem à recriação do container; `/data/users.json` deixa de ser usado para autenticação. Um SQLite armazenado apenas dentro do container não oferece essa garantia.

Após alterar uma senha temporária, a sessão é atualizada automaticamente; não é necessário sair e entrar de novo.

## Chave de sessão

Configure `AUTH_SECRET` no `backend_python/.env` com uma chave aleatória longa. Para gerar uma, execute:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Mantenha o valor em segredo e não o envie no chat. Reinicie o backend após configurar a chave. As sessões expiram após 12 horas.

## Escopo dos dados

Campanhas novas criadas por usuários Spy car ou G-System pertencem automaticamente à empresa do usuário. A Diretoria escolhe a empresa no formulário de nova campanha. Os leads gerados herdam a empresa da campanha; as listas, consultas, exportações e métricas do CRM respeitam esse escopo.

Os registros que já existiam quando o isolamento foi implantado foram atribuídos à G-System, conforme definido para esta instalação. Usuários da Diretoria podem consultar, alterar e excluir campanhas/CRM de ambas as empresas. As configurações globais e a migração do banco também são restritas à Diretoria.

O endpoint de pré-visualização de landing pages permanece público para permitir o compartilhamento dos sites gerados; os demais endpoints de campanhas e leads exigem sessão autenticada.
