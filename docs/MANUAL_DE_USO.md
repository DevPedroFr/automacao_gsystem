# Manual de uso da plataforma

## 1. Objetivo da plataforma

A **Automação de Leads** centraliza a prospecção comercial e o acompanhamento de oportunidades. A plataforma permite:

- criar campanhas para buscar empresas em um nicho e cidade;
- visualizar leads encontrados e suas avaliações no Google;
- consultar dados públicos das empresas;
- adicionar leads selecionados ao CRM;
- acompanhar cada oportunidade em um pipeline comercial;
- registrar contatos e observações;
- configurar webhooks para integrações com n8n ou Make.com;
- gerenciar contas de acesso, quando autorizado.

---

## 2. Acesso ao sistema

1. Abra a tela de login da plataforma.
2. Informe o usuário e a senha.
3. Clique em **Entrar na Automação**.

### Primeiro acesso ou senha temporária

Quando o administrador definir uma senha temporária, o sistema solicitará que a pessoa crie uma nova senha no primeiro acesso.

1. Informe a senha atual ou temporária.
2. Informe a nova senha.
3. Repita a nova senha para confirmar.
4. Clique em **Salvar nova senha**.

A nova senha deve ter pelo menos 12 caracteres. Após a alteração, a sessão é atualizada e você continua conectado.

### Encerrar a sessão

Use a opção **Encerrar sessão** no menu lateral. Em dispositivos móveis, a navegação é apresentada na barra inferior.

---

## 3. Perfis de acesso

- **G-System:** visualiza e trabalha somente com os dados da G-System.
- **Spy Car:** visualiza e trabalha somente com os dados da Spy Car.
- **Diretoria:** pode consultar dados das duas empresas e escolher a empresa ao criar campanhas.
- **Superadmin:** possui os acessos da diretoria e pode consultar contas e redefinir senhas.

Os menus exibidos podem variar conforme o perfil:

- apenas diretoria e superadmin podem acessar **Configurações**;
- somente o superadmin pode acessar **Usuários**.

---

## 4. Dashboard

O **Dashboard** apresenta um resumo da operação:

- **Contatados:** leads que estão na etapa Contatado;
- **Interessados:** leads que estão na etapa Interessado;
- **Fechados:** leads que estão na etapa Fechado;
- **Pagos:** leads que estão na etapa Pago;
- **Taxa de conversão:** relação entre leads fechados e contatados;
- quantidade de campanhas totais, em processamento, concluídas e pausadas;
- quantidade de leads encontrados;
- lista das campanhas recentes.

Use os botões **Abrir CRM** e **Campanhas** para acessar diretamente essas áreas.

Os indicadores são atualizados automaticamente a cada 15 segundos.

---

## 5. Campanhas

### 5.1 Criar uma campanha

1. Acesse **Campanhas** no menu.
2. Clique em **Ativar Nova Campanha**.
3. Preencha:
   - **Nicho / Segmento:** tipo de empresa desejada. Exemplo: `Clínicas Odontológicas`;
   - **Localização:** cidade e estado. Exemplo: `São Paulo, SP`;
   - **Nota mínima:** nível mínimo de avaliação no Google;
   - **Status de funcionamento:** somente empresas abertas ou todos os resultados;
   - **Palavras-chave negativas:** termos que devem excluir resultados, separados por vírgula. Exemplo: `franquia, hospital, prefeitura`.
4. Usuários de diretoria devem selecionar também a empresa proprietária da campanha.
5. Clique no botão para criar e iniciar a campanha.

### 5.2 Acompanhar uma campanha

A lista de campanhas permite:

- buscar por nicho ou localização;
- filtrar por processando, concluída, pausada ou com falha;
- alternar entre visualização em cartões e tabela;
- atualizar os dados manualmente;
- abrir os leads da campanha;
- ativar ou reativar uma campanha;
- pausar uma campanha;
- excluir uma campanha;
- exportar os leads em Excel.

Campanhas em processamento são atualizadas automaticamente.

Os status principais são:

- **Processando:** a busca está em andamento;
- **Concluída:** a coleta terminou;
- **Pausada:** a automação foi interrompida;
- **Falhou:** houve erro na execução.

### 5.3 Pausar, reativar ou excluir

- **Pausar:** mantém os leads já encontrados.
- **Reativar:** executa novamente o radar e retoma a busca.
- **Excluir:** remove a campanha e todos os leads associados. Esta ação exige confirmação.

---

## 6. Leads

Abra uma campanha e clique nela para ver todos os leads encontrados.

A tabela apresenta o nome da empresa, endereço e avaliação no Google.

### 6.1 Selecionar leads

É possível:

- marcar leads individualmente;
- usar **Selecionar todos**;
- clicar em **Obter dados dos selecionados** para iniciar a pesquisa pública em lote.

Durante a pesquisa em lote, o sistema informa qual lead está sendo processado. Se uma consulta falhar, os leads restantes não serão processados até a próxima tentativa.

### 6.2 Obter dados de uma empresa

No campo de ações da tabela:

1. Clique em **Obter dados**.
2. Consulte endereço, avaliação e informações públicas encontradas na web.
3. Caso a pesquisa ainda não tenha sido feita, clique em **Pesquisar dados públicos**.

As informações podem incluir dados institucionais, contatos, responsáveis e fontes públicas disponíveis. A pesquisa só é iniciada após a solicitação do usuário.

### 6.3 Exportar leads

Na tela da campanha, clique em **Exportar Excel**. O arquivo será baixado com os leads encontrados.

### 6.4 Adicionar lead ao CRM

Em uma campanha, clique em **Adicionar ao CRM** na linha do lead.

- o botão muda para **Já está no CRM** após a inclusão;
- somente leads adicionados aparecem no pipeline do CRM;
- o lead permanece associado à empresa correspondente ao usuário.

---

## 7. CRM

O **CRM** organiza os leads em etapas comerciais.

As etapas disponíveis são:

1. **Novo**
2. **Contatado**
3. **Interessado**
4. **Fechado (Ganho)**
5. **Pago**
6. **Perdido**

### 7.1 Mover um lead

Arraste o cartão do lead até outra coluna. A alteração de etapa é salva automaticamente.

Se o arraste não estiver disponível, atualize a página e tente novamente. Os usuários não devem excluir ou criar leads diretamente no CRM; eles devem ser adicionados a partir de uma campanha.

### 7.2 Filtrar por empresa

Usuários de diretoria podem escolher no filtro **Empresa**:

- G-System;
- Spy Car;
- Ambas.

Usuários vinculados a uma empresa veem somente os leads dessa empresa.

### 7.3 Abrir registros de um lead

Clique no cartão do lead para abrir a página de registros.

Nesta tela é possível:

- visualizar o nome e a cidade do lead;
- adicionar uma nova observação;
- consultar o histórico de contatos;
- conferir alterações automáticas de etapa;
- identificar a pessoa que fez cada registro;
- consultar a data e hora de cada ação.

Para adicionar um registro:

1. Digite a observação no campo **Novo registro**.
2. Clique em **Salvar registro**.

---

## 8. Configurações e integrações

Esta área aparece somente para usuários de diretoria e superadmin.

### 8.1 Configurar um webhook

Informe a URL de um webhook criado no n8n, Make.com ou plataforma compatível.

O sistema pode enviar mensagens automaticamente quando:

- uma campanha é concluída;
- um diagnóstico de lead é gerado.

Os eventos são enviados no formato JSON.

### 8.2 Salvar o webhook

1. Cole a URL no campo **URL do Webhook**.
2. Clique em **Salvar Configurações**.

### 8.3 Testar o webhook

Clique em **Enviar Webhook de Teste**.

- em caso de sucesso, será exibida a confirmação de conexão;
- em caso de falha, a plataforma mostrará a mensagem e os detalhes retornados pela URL.

Não compartilhe o endereço do webhook publicamente, pois ele pode receber dados da operação.

### 8.4 Integração direta por API

Na página de configurações também estão disponíveis exemplos de endpoints para integrações externas. O uso por sistemas externos exige autorização e configuração adequada da API.

---

## 9. Gerenciamento de usuários

Esta área aparece somente para o perfil superadmin.

### Consultar contas

A tela **Gerenciar usuários** mostra:

- nome de usuário;
- nível de acesso;
- situação da senha;
- contas que aguardam troca de senha.

O sistema não permite consultar a senha atual.

### Redefinir uma senha

1. Acesse **Usuários** no menu.
2. Selecione a conta no campo **Conta**.
3. Informe uma nova senha temporária com pelo menos 12 caracteres.
4. Clique em **Definir senha temporária**.

A pessoa deverá informar essa senha temporária no próximo acesso e criar uma senha pessoal.

---

## 10. Recomendações de uso

- use nichos específicos para obter resultados mais relevantes;
- adicione cidade e estado na localização;
- use palavras-chave negativas para evitar empresas fora do público desejado;
- mantenha apenas as campanhas necessárias e exclua campanhas antigas com cautela;
- adicione ao CRM somente leads que serão acompanhados pela equipe;
- registre contatos e próximos passos no histórico do lead;
- mova os leads pelas etapas conforme a conversa comercial avança;
- revise periodicamente os leads em **Novo** e **Contatado**;
- não divulgue senhas ou URLs privadas de webhook.

---

## 11. Problemas comuns

### Não consigo entrar

- confira o nome de usuário e a senha;
- confirme se a conta possui uma troca de senha pendente;
- solicite ao superadmin uma nova senha temporária.

### A campanha ficou em processamento

- aguarde a atualização automática;
- use o botão de atualizar;
- abra a campanha e verifique eventuais mensagens de erro.

### A campanha falhou

Abra a campanha e leia o detalhe exibido em **Falha ao processar campanha**. A mensagem pode indicar indisponibilidade de serviço externo, falta de chave de integração ou problema na consulta.

### Não aparecem resultados no CRM

Confirme se os leads foram realmente adicionados pela campanha. Somente leads com a opção **Adicionar ao CRM** aparecem no pipeline.

### Usuários de diretoria não veem o filtro de empresa

Confirme se o perfil está configurado como diretoria. Perfis G-System e Spy Car recebem somente os dados da empresa correspondente.
