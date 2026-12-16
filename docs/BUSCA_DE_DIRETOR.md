# Busca de diretor

Tela **Busca de diretor** do painel: encontra o dono, titular ou sócio-administrador de cada lead e o telefone mais direto dessa pessoa, usando a Claude API.

## Como usar

1. Abra **Busca de diretor** no menu.
2. Suba a planilha do Google Maps (`.xlsx` com as colunas Nome, Endereço e Avaliação Google; Telefone e Site são usados quando existem) ou escolha uma campanha do painel.
3. Escolha o teto de buscas por lead (8, 10, 12 ou 15) e clique em **Iniciar busca**.
4. Acompanhe o progresso e o custo na tela. A busca continua no servidor mesmo com a página fechada.
5. Clique em **Baixar planilha**: abas `Leads` (com responsável) e `Sem nome`, colunas Nome, Endereço, Avaliação Google, Diretor e Telefone. Leads já pesquisados antes aparecem na aba `Já pesquisados`, com o resultado anterior e sem custo.

Ações extras:
- **Retomar**: continua os leads que ficaram pendentes ou deram erro (por exemplo, depois de um deploy no meio da busca).
- **Rodada 2 nos sem nome**: nova tentativa só para quem ficou sem nome ou sem telefone, partindo da tentativa anterior.
- **Cancelar**: para de iniciar novos leads (os que já estão em andamento terminam e são salvos).

## Configuração (EasyPanel → serviço do backend → Environment)

| Variável | Obrigatória | Padrão | Para que serve |
| --- | --- | --- | --- |
| `ANTHROPIC_API_KEY` | sim | — | Chave da Claude API (platform.claude.com → API keys). |
| `ANTHROPIC_MODEL` | não | `claude-haiku-5-5` | Modelo usado na pesquisa. |
| `ANTHROPIC_API_VERSION` | não | `2023-06-01` | Cabeçalho `anthropic-version`. |
| `DIRECTOR_SEARCH_CONCURRENCY` | não | `3` | Quantos leads são pesquisados ao mesmo tempo. |
| `DIRECTOR_SEARCH_MAX_LEADS` | não | `300` | Limite de leads por busca. |
| `DIRECTOR_PRICE_*` | não | preços do Haiku 5.5 | Ajustam a estimativa de custo mostrada na tela. |

Sem `ANTHROPIC_API_KEY` o painel continua funcionando; só a tela de busca mostra o aviso de chave não configurada.
Web search e web fetch precisam estar liberados na organização (Console → Settings → Capabilities).

## Como a pesquisa é feita

- Uma chamada à Messages API por empresa, com o prompt v3 (`backend_python/app/services/director_search/prompt.py`).
- Modelo Claude Haiku 5.5 com `effort: high`.
- Só as ferramentas de servidor `web_search` (teto escolhido na tela, localização Brasil) e `web_fetch` (até 4 páginas, 15 mil tokens cada).
- O custo mostrado é uma estimativa calculada pelo uso que a API devolve (tokens + US$ 0,01 por busca). O valor oficial fica no Console da Claude Platform.

## Código

- Backend: `backend_python/app/api/director_search.py` (rotas `/api/director-search/*`) e `backend_python/app/services/director_search/`.
- Tabela: `director_search_jobs` (criada automaticamente na inicialização).
- Frontend: `frontend/app/busca-diretor/page.js`.
- Testes: `backend_python/tests/test_director_search.py` (a Claude API é simulada).
