# AUTOMAÇÃO DE LEADS — Referência da API REST

A API do backend é estruturada sobre o Node.js e o Express. Por padrão, a API é exposta na porta `3001` (configurável via variável de ambiente `PORT` no arquivo `.env`) e todos os endpoints respondem sob o prefixo `/api`. 

Todas as respostas JSON bem-sucedidas são envelopadas em um objeto `{ data: ... }` para manter a consistência de dados no cliente frontend.

---

## 📌 Tabela Resumo de Endpoints

| Método | Rota | Descrição |
| :--- | :--- | :--- |
| **GET** | `/api/campaigns` | Lista todas as campanhas criadas. |
| **GET** | `/api/campaigns/:id` | Detalhes de uma campanha específica. |
| **POST** | `/api/campaigns` | Cria uma campanha e dispara varredura assíncrona. |
| **GET** | `/api/campaigns/:id/stats` | Estatísticas acumuladas da campanha. |
| **GET** | `/api/campaigns/:campaignId/leads` | Lista leads da campanha com filtros e ordenação. |
| **GET** | `/api/leads/:id` | Detalhes de um lead (incluindo diagnóstico se houver). |
| **POST** | `/api/leads/:id/research` | Pesquisa dados públicos da empresa com Claude e retorna fontes. |
| **GET** | `/api/leads` | Lista leads do CRM; aceita `tenant_id` para filtrar a empresa (Diretoria). |
| **GET** | `/api/leads/:id/records` | Lista o histórico de registros e usuários responsáveis por um lead. |
| **POST** | `/api/leads/:id/records` | Adiciona uma anotação ao histórico do lead. |
| **GET** | `/api/campaigns/:campaignId/leads/export` | Exporta leads da campanha em planilha Excel. |
| **POST** | `/api/leads/:leadId/diagnostic` | Gera e salva o diagnóstico por IA para o lead. |
| **GET** | `/api/leads/:leadId/diagnostic` | Retorna o diagnóstico gerado de um lead. |

---

## 🔍 Detalhes por Endpoint

### 1. Campanhas

#### `GET /api/campaigns`
* **Descrição:** Retorna a lista completa de campanhas em ordem cronológica reversa (mais recente primeiro).
* **Parâmetros:** Nenhum.
* **Resposta de Sucesso (200 OK):**
  ```json
  {
    "data": [
      {
        "id": "741f6d19-96fe-4b6a-a7c8-98ef546b6068",
        "niche": "Clínicas Odontológicas",
        "location": "Curitiba, PR",
        "status": "completed",
        "total_leads": 12,
        "created_at": "2026-06-23T23:00:00.000Z",
        "updated_at": "2026-06-23T23:00:00.000Z"
      }
    ]
  }
  ```
* **Uso no Frontend:** Chamado na Home (`app/page.js`) para alimentar a tabela geral de campanhas.

#### `GET /api/campaigns/:id`
* **Descrição:** Retorna as informações de uma única campanha através do ID informado.
* **Parâmetros:** `id` (parâmetro de URL).
* **Resposta de Sucesso (200 OK):**
  ```json
  {
    "data": {
      "id": "741f6d19-96fe-4b6a-a7c8-98ef546b6068",
      "niche": "Clínicas Odontológicas",
      "location": "Curitiba, PR",
      "status": "completed",
      "total_leads": 12,
      "created_at": "2026-06-23T23:00:00.000Z",
      "updated_at": "2026-06-23T23:00:00.000Z"
    }
  }
  ```
* **Resposta de Erro (404 Not Found):**
  ```json
  { "error": "not_found", "message": "Campanha não encontrada" }
  ```
* **Uso no Frontend:** Usado no detalhamento da campanha (`app/campaigns/[id]/page.js`) para obter o nome do nicho, a localização e controlar o status (polling em caso de status `processing`).

#### `POST /api/campaigns`
* **Descrição:** Cria uma campanha no banco de dados com status inicial `processing` e dispara a rotina assíncrona do Worker em background.
* **Quantidade de leads:** Cada busca retorna no máximo 30 resultados. O contador mensal bloqueia chamadas do Google Places ao atingir 1.000 requisições; cada página e cada consulta de detalhes/fotos também é contabilizada. O alerta começa em 80% e o consumo pode ser consultado em `GET /api/settings/google-places-usage` (acesso de diretoria).
* **Payload (JSON Body):**
  ```json
  {
    "niche": "Clínicas Odontológicas",
    "location": "Curitiba, PR"
  }
  ```
* **Resposta de Sucesso (201 Created):**
  ```json
  {
    "data": {
      "id": "741f6d19-96fe-4b6a-a7c8-98ef546b6068",
      "niche": "Clínicas Odontológicas",
      "location": "Curitiba, PR",
      "status": "processing",
      "total_leads": 0,
      "created_at": "...",
      "updated_at": "..."
    }
  }
  ```
* **Resposta de Erro (400 Bad Request):**
  ```json
  { "error": "validation_error", "message": "Os campos \"niche\" e \"location\" são obrigatórios" }
  ```
* **Uso no Frontend:** Disparado pelo formulário do modal [`NewCampaignModal.js`](file:///c:/Users/55119/OneDrive/Documentos/AUTOMA%C3%87%C3%83O%20DE%20DIAGNOSTICO/frontend/components/campaigns/NewCampaignModal.js).

#### `GET /api/campaigns/:id/stats`
* **Descrição:** Retorna os dados analíticos compilados da campanha para renderização de gráficos.
* **Parâmetros:** `id` (parâmetro de URL).
* **Resposta de Sucesso (200 OK):**
  ```json
  {
    "data": {
      "total_leads": 12,
      "priority_a": 3,
      "priority_b": 6,
      "priority_c": 3,
      "avg_dms": 45.3,
      "avg_cos": 67.8
    }
  }
  ```
* **Uso no Frontend:** Alimenta os indicadores do CRM no dashboard principal (`app/page.js`): contatados, interessados, fechados, pagos e taxa de conversão (fechados ÷ contatados). Os números consideram somente leads adicionados ao CRM e são atualizados conforme o status comercial; o resumo das campanhas vem de `GET /api/campaigns`.

---

### 2. Leads

#### `GET /api/leads`
* **Descrição:** Lista os leads adicionados ao CRM. Cada lead inclui `last_record_at`, data do registro mais recente, ou `null` quando ainda não há registros.
* **Parâmetros:** `tenant_id` (opcional, `g_system` ou `spy_car`); o filtro por empresa só pode ser usado pela Diretoria.
* **Histórico:** A inclusão do lead no CRM e mudanças de etapa são registradas automaticamente.

#### `GET /api/leads/:id/records`
* **Descrição:** Retorna as anotações e eventos de etapa do lead, em ordem cronológica decrescente. Cada item inclui `created_by` e `created_at`.

#### `POST /api/leads/:id/records`
* **Descrição:** Adiciona uma anotação manual ao histórico do lead.
* **Payload (JSON Body):**
  ```json
  { "content": "Ligação realizada; combinado retorno na próxima semana." }
  ```

#### `GET /api/campaigns/:campaignId/leads`
* **Descrição:** Retorna a lista de leads gerada pela campanha especificada, permitindo filtros de busca e ordenação.
* **Parâmetros:**
  * `campaignId` (parâmetro de URL).
  * **Query Params (opcionais):**
    - `priority`: Filtro exato por prioridade (`A`, `B`, `C`).
    - `search`: Busca textual parcial e insensível ao caso pelo nome do lead.
    - `sort_by`: Campo de ordenação (`cos`, `dms`, `google_rating`, `name`, `priority`, `google_reviews_count`, `pagespeed_score`, `created_at`). Default: `cos`.
    - `sort_order`: Direção (`ASC` ou `DESC`). Default: `DESC`.
* **Resposta de Sucesso (200 OK):**
  ```json
  {
    "data": [
      {
        "id": "uuid-do-lead",
        "campaign_id": "741f6d19-96fe-4b6a-a7c8-98ef546b6068",
        "name": "Clínica Sorriso & Saúde",
        "category": "clínicas odontológicas",
        "phone": "(41) 98888-7777",
        "website": null,
        "address": "Rua XV de Novembro, 100",
        "city": "Curitiba, PR",
        "google_rating": 4.8,
        "google_reviews_count": 89,
        "has_website": 0,
        "pagespeed_score": null,
        "lcp_ms": null,
        "inp_ms": null,
        "cls": null,
        "has_instagram": 0,
        "has_facebook": 0,
        "social_last_post_days": null,
        "dms": 25,
        "cos": 84,
        "priority": "A",
        "created_at": "..."
      }
    ],
    "total": 1
  }
  ```
* **Uso no Frontend:** Consumido em [`app/campaigns/[id]/page.js`](file:///c:/Users/55119/OneDrive/Documentos/AUTOMA%C3%87%C3%83O%20DE%20DIAGNOSTICO/frontend/app/campaigns/%5Bid%5D/page.js) para popular a tabela interativa de leads daquela campanha específica.

#### `GET /api/leads/:id`
* **Descrição:** Retorna todas as informações detalhadas e scores calculados de um único lead, acoplando o diagnóstico (se houver).
* **Parâmetros:** `id` (parâmetro de URL do lead).
* **Resposta de Sucesso (200 OK):**
  ```json
  {
    "data": {
      "id": "uuid-do-lead",
      "campaign_id": "uuid-da-campanha",
      "name": "Clínica Sorriso & Saúde",
      "...outrosCamposLeads": "...",
      "diagnostic": null // ou Objeto Diagnóstico se já gerado
    }
  }
  ```
* **Uso no Frontend:** Chamado pela tela de detalhe de lead (`app/leads/[id]/page.js`) para alimentar os cards de PageSpeed, Google Rating, e Core Web Vitals.

#### `POST /api/leads/:id/research`
* **Descrição:** Pesquisa dados públicos para qualificação comercial com Claude, usando web search e web fetch.
* **Pré-requisito:** `ANTHROPIC_API_KEY` configurada no backend e Web Search e Web Fetch habilitados para a organização em [Claude Console > Settings > Capabilities](https://platform.claude.com/settings/capabilities); não é necessário configurar um agente separado. O modelo é fixo em `claude-haiku-5-5`.
* **Escopo:** Uma empresa por chamada. A pesquisa prioriza identificar telefone direto do dono/diretor usando fontes públicas; não usa busca de pessoa física, consulta de CPF ou dados vazados. Números de central são separados dos diretos.
* **Acionamento e consumo:** A pesquisa começa após solicitação explícita na ficha do lead ou seleção de leads na campanha. Cada empresa usa `claude-haiku-5-5`, esforço alto, até 20.000 tokens por resposta, no máximo 15 buscas e 4 páginas abertas (até 20.000 tokens por página). Respostas pausadas são continuadas até a conclusão. Resultados são reutilizados por 24 horas para evitar chamadas pagas repetidas.
* **Erro do provedor:** Se Web Search ou Web Fetch estiver desativado na organização, a Anthropic responde HTTP 400. O backend retorna a mensagem detalhada recebida para facilitar a correção da configuração.
* **Resposta de Sucesso (200 OK):** O corpo contém exatamente os campos abaixo. As fontes associadas a telefones são URLs encontradas nos resultados consultados.
  ```json
  {
    "empresa": "Empresa Exemplo",
    "cnpj": "12.345.678/0001-90",
    "razao_social": "EMPRESA EXEMPLO LTDA",
    "diretor": "Ana Silva",
    "cargo": "Sócio-Administrador",
    "confianca_nome": "alta",
    "telefone_diretor": {
      "numero": "(11) 99999-0000",
      "evidencia": "1: cadastro MEI com telefone da titular",
      "fonte": "https://example.com/cadastro"
    },
    "confianca": "alta",
    "email_diretor": null,
    "diretor_planilha": "Ana Silva (Sócio-Administrador)",
    "telefone_planilha": "(11) 99999-0000 [CNPJ] / (11) 3000-0000",
    "observacao": null,
    "outros_telefones": [
      {
        "numero": "(11) 3000-0000",
        "tipo": "central",
        "fonte": "https://example.com/contato"
      }
    ],
    "etapas_feitas": ["A1", "A2", "B1", "B2", "B3"]
  }
  ```
* **Uso no Frontend:** Iniciado pelo botão “Pesquisar dados públicos” na ficha do lead ou pela ação de coletar dados dos leads selecionados na campanha.

#### `GET /api/campaigns/:campaignId/leads/export`
* **Descrição:** Retorna uma planilha Excel `.xlsx`. Por padrão, pesquisa os dados públicos de cada lead sequencialmente (com intervalo de 2 segundos entre as consultas) e inclui nome, endereço, avaliação Google, diretor e telefone; resultados, inclusive parciais, são reutilizados do cache por até 24 horas. Se a pesquisa falhar ou ficar parcial, a exportação continua. Sem análise, exporta os campos básicos armazenados do lead sem chamar a IA.
* **Parâmetros:** `campaignId` (parâmetro de URL); `include_analysis` (query opcional, padrão `true`; use `false` para exportar os dados brutos).
* **Resposta de Sucesso (200 OK):**
  * Cabeçalho HTTP: `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
  * Corpo: Arquivo `.xlsx`; com análise inclui `Nome`, `Endereço`, `Avaliação Google`, `Diretor` e `Telefone`; sem análise inclui `Nome`, `Categoria`, `Endereço`, `Cidade`, `Telefone`, `Site` e `Avaliação Google`.
* **Uso no Frontend:** Acionado pelas opções de exportação na tela da campanha. O download é iniciado pelo navegador e pode continuar enquanto o usuário navega por outras telas.

---

### 3. Diagnósticos

#### `POST /api/leads/:leadId/diagnostic`
* **Descrição:** Inicia o gerador de diagnóstico (atualmente mockado via IA) para analisar os gaps do lead, criando e salvando os textos formatados em banco.
* **Parâmetros:** `leadId` (parâmetro de URL).
* **Resposta de Sucesso (201 Created):**
  ```json
  {
    "data": {
      "id": "uuid-do-diagnostico",
      "lead_id": "uuid-do-lead",
      "observed_facts": "• Avaliação Google: 4.8...\n• Site: ...",
      "inferences": "...",
      "recommendations": "...",
      "email_draft": "Assunto: ...\nCorpo: ...",
      "generated_at": "..."
    }
  }
  ```
* **Resposta de Erro (409 Conflict):**
  ```json
  { "error": "already_exists", "message": "Diagnóstico já gerado para este lead. Use GET para consultá-lo." }
  ```
* **Uso no Frontend:** Executado pelo botão "Gerar Diagnóstico com IA 🤖" na tela de detalhes do lead (`app/leads/[id]/page.js`).

#### `GET /api/leads/:leadId/diagnostic`
* **Descrição:** Consulta o banco em busca de um diagnóstico pré-gerado para o lead.
* **Parâmetros:** `leadId` (parâmetro de URL).
* **Resposta de Sucesso (200 OK):**
  ```json
  {
    "data": {
      "id": "uuid-do-diagnostico",
      "lead_id": "uuid-do-lead",
      "observed_facts": "...",
      "inferences": "...",
      "recommendations": "...",
      "email_draft": "...",
      "generated_at": "..."
    }
  }
  ```
* **Resposta de Erro (404 Not Found):**
  ```json
  { "error": "not_found", "message": "Diagnóstico ainda não gerado para este lead. Use POST para gerar." }
  ```
* **Uso no Frontend:** Carregado ao montar a página de detalhes do lead para decidir se renderiza as abas de diagnóstico ou se exibe o botão de geração.
