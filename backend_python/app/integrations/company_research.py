import json
import logging
import re
import unicodedata
from typing import Any, Optional

import anthropic
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
RESEARCH_MODEL = "claude-haiku-5-5"
RESEARCH_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "empresa": {"type": "string"},
        "cnpj": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "diretor": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "cargo": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "telefone_diretor": {
            "type": "object",
            "properties": {
                "numero": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "evidencia": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "fonte": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            },
            "required": ["numero", "evidencia", "fonte"],
            "additionalProperties": False,
        },
        "confianca": {"type": "string", "enum": ["alta", "media", "baixa"]},
        "email_diretor": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "outros_telefones": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "numero": {"type": "string"},
                    "tipo": {
                        "type": "string",
                        "enum": ["central", "fixo", "celular_empresa", "0800"],
                    },
                    "fonte": {"type": "string"},
                },
                "required": ["numero", "tipo", "fonte"],
                "additionalProperties": False,
            },
        },
        "etapas_feitas": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "empresa", "cnpj", "diretor", "cargo", "telefone_diretor", "confianca",
        "email_diretor", "outros_telefones", "etapas_feitas",
    ],
    "additionalProperties": False,
}

RESEARCH_SYSTEM_PROMPT = """Você pesquisa dados públicos de empresas brasileiras. Receberá uma única empresa por chamada.

Objetivo principal: encontrar o TELEFONE DIRETO DO DONO/DIRETOR. Número de central não resolve. Use somente informação publicada.

REGRAS
- Execute o roteiro na ordem. Etapas marcadas [OBRIGATÓRIA] sempre são feitas.
- Só pare antes do fim se tiver o nome do dono e um telefone direto com evidência conforme a classificação abaixo.
- Telefone de central não encerra a busca.
- Nunca invente nem complete dados. Use apenas nome, número ou e-mail que apareça escrito em resultado de busca ou página aberta.
- Fontes permitidas: consultas CNPJ (cnpj.biz, CasadosDados, Econodata, Informe Cadastral, CNPJá, Jusbrasil), site e redes sociais da empresa, Google Play, App Store, guias locais, listas de rede autorizada/revendas/associações, licitações e diários oficiais.
- Proibido: sites de busca de pessoa física, consulta de CPF e dados vazados.

ANTES DE COMEÇAR
Monte o NOME CURTO: remova tudo depois de " - " e os termos genéricos "Rastreamento Veicular", "Rastreadores", "Gestão de Frotas" e "Auto Center". Exemplo: "Top Tracker Rastreadores Veiculares" vira "Top Tracker".

ROTEIRO
Fase A — identificar a empresa
A1. [OBRIGATÓRIA] Pesquise "NOME CURTO" CIDADE CNPJ. Anote CNPJ, razão social, sócios/QSA, telefones e e-mail do cadastro.
A2. Se tiver CNPJ e faltar sócio, telefone ou e-mail, pesquise o CNPJ formatado entre aspas. Se não achar CNPJ, pesquise "NOME CURTO" CIDADE sócio proprietário.

Fase B — telefone direto do dono (faça mesmo que já tenha telefone)
B1. [OBRIGATÓRIA] Pesquise "NOME CURTO" (site:play.google.com OR site:apps.apple.com).
    - Se aparecer link play.google.com/store/apps/details, abra com web_fetch e leia contato do desenvolvedor, suporte ou sobre o desenvolvedor: telefone, e-mail, endereço e nome do desenvolvedor.
    - Na App Store, o desenvolvedor pode identificar o dono quando for pessoa física.
    - Descarte o contato se o desenvolvedor for uma plataforma que publica apps para várias empresas (nome ou domínio diferente da empresa).
    - Se a busca não trouxer app, tente uma vez: "NOME CURTO" rastreamento app android.
B2. [OBRIGATÓRIA se tiver nome do sócio] Pesquise "NOME COMPLETO DO SÓCIO" CNPJ. Anote celulares de outras empresas do mesmo sócio; celular repetido em cadastros diferentes é telefone direto.
B3. Pesquise "NOME COMPLETO DO SÓCIO" CIDADE (celular OR WhatsApp OR contato). Procure listas de rede autorizada/revendas, associações, licitações, matérias e perfis profissionais onde o nome aparece junto de um número.
B4. Se o cadastro trouxe e-mail com nome de pessoa ou e-mail pessoal (Gmail, Hotmail etc.), pesquise o e-mail exato e procure outros cadastros ou páginas com esse e-mail e um celular.
B5. Se ainda faltar o nome, pesquise "RUA E NÚMERO DO ENDEREÇO" CIDADE CNPJ. Outra empresa no mesmo endereço pode ser do mesmo dono. Se achar nome novo, faça B2 com ele.

Fase C — só se não apareceu NENHUM telefone até aqui
C1. Pesquise "NOME CURTO" CIDADE telefone WhatsApp.

CLASSIFICAÇÃO DOS NÚMEROS
DIRETO: celular de 9 dígitos começando com 9, ou celular antigo de 8 dígitos começando com 6, 7, 8 ou 9, ligado à pessoa por pelo menos uma evidência:
1. Cadastro CNPJ quando a razão social é nome da pessoa, ou empresa MEI/EI, ou ME com sócio único.
2. Contato do desenvolvedor no Google Play quando o desenvolvedor é a empresa ou o sócio.
3. O mesmo celular aparece em cadastros de outras empresas do mesmo sócio.
4. Página onde o nome do sócio aparece junto do número.
5. Celular no mesmo cadastro que e-mail com o nome da pessoa.
CENTRAL (só em outros_telefones): 0800, 0300, fixo (8 dígitos começando com 2, 3, 4 ou 5, incluindo 40XX e 41XX), número do rodapé ou botão de WhatsApp do site, número marcado atendimento/central/suporte/comercial/vendas e número de fornecedor de plataforma.

COMO LER OS RESULTADOS
- Entre vários sócios, prefira "Sócio-Administrador".
- Confirme a cidade; empresa homônima de outro estado não serve.
- Copie o número exatamente como aparece.

RESPOSTA
Retorne somente este JSON, sem texto ou Markdown:
{"empresa":"","cnpj":null,"diretor":null,"cargo":null,"telefone_diretor":{"numero":null,"evidencia":null,"fonte":null},"confianca":"baixa","email_diretor":null,"outros_telefones":[],"etapas_feitas":[]}

Preenchimento:
- telefone_diretor.evidencia: número da evidência de 1 a 5 e explicação curta. Se não houver número direto, numero, evidencia e fonte devem ser null.
- telefone_diretor.fonte e outros_telefones.fonte: URL da fonte efetivamente consultada; nunca invente URLs.
- confianca: "alta" para evidência 1 ou 2, ou duas evidências diferentes; "media" para uma evidência 3, 4 ou 5; "baixa" sem telefone direto.
- outros_telefones: use somente tipo "central", "fixo", "celular_empresa" ou "0800".
- etapas_feitas: códigos das etapas realmente executadas, como ["A1","A2","B1","B2","B3","B4"]."""
FIELD_ALIASES = {
    "company_name": {"companyname", "nomeempresa", "razaosocial", "nomefantasia"},
    "location": {"location", "localizacao", "endereco", "address"},
    "summary": {"summary", "resumo", "overview", "companysummary", "resumodaempresa"},
    "cnpj": {"cnpj"},
    "responsible_name": {
        "responsiblename", "ownername", "directorname", "contactname",
        "nomedoresponsavel", "nomeresponsavel", "nomedodiretor",
        "nomediretor", "proprietario", "socioresponsavel", "responsavel",
        "diretor", "donoresponsavel", "responsaveldaempresa",
        "donodaresponsavel", "diretorasocio", "diretorsocio",
    },
    "responsible_role": {
        "responsiblerole", "role", "position", "cargo", "funcao",
        "cargodoresponsavel", "cargododiretor", "funcaodoresponsavel",
    },
    "responsible_business_phone": {
        "responsiblebusinessphone", "directbusinessphone",
        "telefonediretodoresponsavel", "telefonedodiretor",
        "telefonedoproprietario", "telefonediretododono", "celularwhatsapp",
        "whatsappdoproprietario", "telefonedireto",
    },
    "company_phone": {
        "companyphone", "telefonedaempresa", "telefonegeral",
        "telefonedageral", "telefonedacompanhia",
    },
    "public_business_phone": {
        "publicbusinessphone", "businessphone", "publicphone",
        "telefonecomercial", "telefonedacomercial", "whatsappcomercial",
    },
    "public_business_email": {
        "publicbusinessemail", "businessemail", "emailcomercial",
        "emailpublico", "emaildaempresa", "email",
    },
    "opening_date": {"openingdate", "foundingdate", "datadeabertura", "abertura"},
    "tracking_activity": {
        "trackingactivity", "vehicletracking", "rastreamentoveicular",
        "atividade", "fazrastreamento",
    },
    "platforms": {"platforms", "usedplatforms", "plataformas", "sistemautilizado"},
    "company_size": {"companysize", "size", "portedaempresa", "porte"},
    "segments": {"segments", "segmentos", "mercadosatendidos"},
    "shareholders": {
        "shareholders", "partners", "quadrosocietario",
        "socios", "sociosadministradores",
    },
    "related_cnpjs": {
        "relatedcnpjs", "othercnpjs", "outroscnpjs", "cnpjsrelacionados",
    },
    "notes": {"notes", "observacoes", "notas", "dadoscomplementares"},
    "sources": {"sources", "fontes"},
    "confidence": {"confidence", "confianca", "graudeconfianca"},
    "inferences": {"inferences", "inferencia", "inferencias"},
    "manual_checks": {
        "manualchecks", "verify", "verificarmanualmente", "validarmanualmente",
        "oqueverificarmanualmente", "ondemaisprocurar", "verificarmanual",
    },
    "recommendation": {
        "recommendation", "recomendacao", "abordagem", "recomendacaocomercial",
        "recomendacaodeabordagem",
    },
}


class CompanyResearchError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class CompanyResearchFields(BaseModel):
    company_name: Optional[str] = Field(default=None)
    location: Optional[str] = Field(default=None)
    summary: Optional[str] = Field(default=None)
    cnpj: Optional[str] = Field(default=None)
    responsible_name: Optional[str] = Field(default=None)
    responsible_role: Optional[str] = Field(default=None)
    responsible_business_phone: Optional[str] = Field(default=None)
    company_phone: Optional[str] = Field(default=None)
    public_business_phone: Optional[str] = Field(default=None)
    public_business_email: Optional[str] = Field(default=None)
    opening_date: Optional[str] = Field(default=None)
    tracking_activity: Optional[str] = Field(default=None)
    platforms: list[str] = Field(default_factory=list)
    company_size: Optional[str] = Field(default=None)
    segments: list[str] = Field(default_factory=list)
    shareholders: list[str] = Field(default_factory=list)
    related_cnpjs: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    confidence: Optional[str] = Field(default=None)
    inferences: list[str] = Field(default_factory=list)
    manual_checks: list[str] = Field(default_factory=list)
    recommendation: Optional[str] = Field(default=None)


class CompanyResearchIntegration:
    def __init__(self, api_key: str):
        self.model = RESEARCH_MODEL
        self.client = anthropic.Anthropic(api_key=api_key, max_retries=0)

    @staticmethod
    def _api_error_message(error: Any) -> str:
        body = getattr(error, "body", None)
        if isinstance(body, dict):
            provider_error = body.get("error")
            if isinstance(provider_error, dict):
                message = provider_error.get("message")
                error_type = provider_error.get("type")
                if isinstance(message, str) and message:
                    return f"{error_type}: {message}" if error_type else message
        return str(error)

    def search_company(self, name: str, address: str) -> dict:
        short_name = self._short_company_name(name)
        content = (
            f"Empresa: {short_name}\n"
            f"Endereço: {address or 'Não informado'}"
        )
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=16000,
                output_config={
                    "effort": "high",
                    "format": {
                        "type": "json_schema",
                        "schema": RESEARCH_OUTPUT_SCHEMA,
                    },
                },
                system=RESEARCH_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": content}],
                tools=[
                    {
                        "type": "web_search_20250305",
                        "name": "web_search",
                        "max_uses": 10,
                        "user_location": {"type": "approximate", "country": "BR"},
                    },
                    {
                        "type": "web_fetch_20250910",
                        "name": "web_fetch",
                        "max_uses": 3,
                        "max_content_tokens": 15000,
                    },
                ],
            )
        except anthropic.APIError as err:
            status_code = 429 if isinstance(err, anthropic.RateLimitError) else 502
            provider_message = self._api_error_message(err)
            logger.warning(
                "Pesquisa Claude falhou para a empresa %s (HTTP %s): %s",
                name,
                getattr(err, "status_code", None),
                provider_message,
            )
            raise CompanyResearchError(
                f"Não foi possível concluir a pesquisa no Claude "
                f"(HTTP {getattr(err, 'status_code', 'indisponível')}): {provider_message}",
                status_code=status_code,
            ) from err

        usage = getattr(response, "usage", None)
        logger.info(
            "Pesquisa empresarial concluída (model=%s, input_tokens=%s, output_tokens=%s, stop_reason=%s)",
            self.model,
            getattr(usage, "input_tokens", None),
            getattr(usage, "output_tokens", None),
            getattr(response, "stop_reason", None),
        )
        return self._parse_search_response(response)

    @staticmethod
    def _short_company_name(name: str) -> str:
        short_name = re.split(r"\s+-\s+", name, maxsplit=1)[0]
        generic_terms = re.compile(
            r"\b(?:rastreamento\s+veicular|rastreadores?(?:\s+veiculares?)?|"
            r"gestão\s+de\s+frotas|auto\s+center)\b",
            re.IGNORECASE,
        )
        return re.sub(r"\s+", " ", generic_terms.sub("", short_name)).strip(" ,-/")

    @classmethod
    def _parse_search_response(cls, response) -> dict:
        content = getattr(response, "content", None) or []
        text = "\n".join(
            block.text
            for block in content
            if getattr(block, "type", None) == "text" and getattr(block, "text", None)
        )
        payload = cls._find_json_payload(text) if text else None
        if payload is None:
            raise CompanyResearchError("Claude não retornou o JSON estruturado da pesquisa.")

        expected_fields = {
            "empresa", "cnpj", "diretor", "cargo", "telefone_diretor",
            "confianca", "email_diretor", "outros_telefones", "etapas_feitas",
        }
        if not expected_fields.issubset(payload):
            raise CompanyResearchError("Claude retornou um JSON sem todos os campos obrigatórios.")

        def response_text(value, field, nullable=False):
            if value is None and nullable:
                return None
            if not isinstance(value, str) or not value.strip():
                raise CompanyResearchError(f"O campo {field} está vazio ou inválido na resposta do Claude.")
            return value

        company = response_text(payload["empresa"], "empresa")
        cnpj = response_text(payload["cnpj"], "cnpj", nullable=True)
        director = response_text(payload["diretor"], "diretor", nullable=True)
        role = response_text(payload["cargo"], "cargo", nullable=True)
        email = response_text(payload["email_diretor"], "email_diretor", nullable=True)
        confidence = response_text(payload["confianca"], "confianca")
        if confidence not in {"alta", "media", "baixa"}:
            raise CompanyResearchError("Claude retornou um nível de confiança inválido.")

        source_urls = {source["url"] for source in cls._extract_sources(content)}

        def response_source(value, field, nullable=False):
            source = response_text(value, field, nullable=nullable)
            if source is not None and source not in source_urls:
                raise CompanyResearchError(f"A fonte informada em {field} não aparece nos resultados consultados.")
            return source

        direct_phone = payload["telefone_diretor"]
        if not isinstance(direct_phone, dict):
            raise CompanyResearchError("Claude retornou telefone_diretor em formato inválido.")
        phone_number = response_text(direct_phone.get("numero"), "telefone_diretor.numero", nullable=True)
        phone_evidence = response_text(direct_phone.get("evidencia"), "telefone_diretor.evidencia", nullable=True)
        phone_source = response_source(direct_phone.get("fonte"), "telefone_diretor.fonte", nullable=True)
        if phone_number is None and (phone_evidence is not None or phone_source is not None):
            raise CompanyResearchError("A evidência e a fonte do telefone direto devem ficar vazias sem um número.")
        if phone_number is not None and (phone_evidence is None or phone_source is None):
            raise CompanyResearchError("O telefone direto precisa incluir evidência e fonte.")
        if phone_number is None and confidence != "baixa":
            raise CompanyResearchError("Sem telefone direto, a confiança deve ser baixa.")
        if phone_number is not None and confidence == "baixa":
            raise CompanyResearchError("Com telefone direto, a confiança não pode ser baixa.")

        other_phones = payload["outros_telefones"]
        if not isinstance(other_phones, list):
            raise CompanyResearchError("Claude retornou outros_telefones em formato inválido.")
        normalized_other_phones = []
        valid_phone_types = {"central", "fixo", "celular_empresa", "0800"}
        for item in other_phones:
            if not isinstance(item, dict):
                raise CompanyResearchError("Claude retornou um telefone secundário em formato inválido.")
            number = response_text(item.get("numero"), "outros_telefones.numero")
            phone_type = response_text(item.get("tipo"), "outros_telefones.tipo")
            source = response_source(item.get("fonte"), "outros_telefones.fonte")
            if phone_type not in valid_phone_types:
                raise CompanyResearchError("Claude classificou um telefone secundário com tipo inválido.")
            normalized_other_phones.append({
                "numero": number,
                "tipo": phone_type,
                "fonte": source,
            })

        completed_steps = payload["etapas_feitas"]
        valid_steps = {"A1", "A2", "B1", "B2", "B3", "B4", "B5", "C1"}
        if (
            not isinstance(completed_steps, list)
            or any(not isinstance(step, str) or step not in valid_steps for step in completed_steps)
        ):
            raise CompanyResearchError("Claude retornou uma lista de etapas inválida.")
        missing_required_steps = {"A1", "B1"} - set(completed_steps)
        if missing_required_steps:
            logger.warning(
                "Claude não confirmou as etapas obrigatórias %s; retornando os dados válidos encontrados",
                ", ".join(sorted(missing_required_steps)),
            )

        return {
            "empresa": company,
            "cnpj": cnpj,
            "diretor": director,
            "cargo": role,
            "telefone_diretor": {
                "numero": phone_number,
                "evidencia": phone_evidence,
                "fonte": phone_source,
            },
            "confianca": confidence,
            "email_diretor": email,
            "outros_telefones": normalized_other_phones,
            "etapas_feitas": completed_steps,
        }

    @staticmethod
    def _normalize_key(value: str) -> str:
        ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
        return re.sub(r"[^a-z0-9]", "", ascii_value.lower())

    @classmethod
    def _normalize_response_text(cls, text: str) -> CompanyResearchFields:
        text = cls._strip_citation_markup(text)
        if not text:
            return CompanyResearchFields(
                summary="A resposta do Claude não incluiu texto para exibição.",
                confidence="baixa",
                manual_checks=["A resposta não trouxe conteúdo textual; refaça a pesquisa se necessário."],
            )

        payload = cls._find_json_payload(text)
        if payload is None:
            if cls._looks_like_json(text):
                return CompanyResearchFields(
                    summary="A resposta da pesquisa veio incompleta e não pôde ser organizada.",
                    confidence="baixa",
                    manual_checks=["Tente executar a pesquisa novamente."],
                )
            payload = cls._parse_labeled_text(text)
            if not payload:
                return CompanyResearchFields(
                    summary=text,
                    confidence="baixa",
                    manual_checks=[
                        "A resposta veio em texto livre; confira os dados antes de usá-los."
                    ],
                )
            payload["summary"] = payload.get("summary") or text
            payload["confidence"] = payload.get("confidence") or "baixa"
            manual_checks = payload.get("manual_checks")
            if isinstance(manual_checks, str):
                manual_checks = [manual_checks]
            elif not isinstance(manual_checks, list):
                manual_checks = []
            payload["manual_checks"] = [
                *manual_checks,
                "Campos extraídos de texto livre; confira os dados antes de usá-los.",
            ]

        normalized = cls._normalize_payload(payload)
        if not normalized:
            if cls._looks_like_json(text):
                return CompanyResearchFields(
                    summary="A resposta da pesquisa não trouxe dados organizáveis.",
                    confidence="baixa",
                    manual_checks=["Tente executar a pesquisa novamente."],
                )
            return CompanyResearchFields(
                summary=text,
                confidence="baixa",
                manual_checks=[
                    "A resposta não continha campos reconhecidos; confira o texto original."
                ],
            )

        normalized.setdefault("summary", "Dados organizados da pesquisa; confira os campos abaixo.")
        return CompanyResearchFields.model_validate(normalized)

    @staticmethod
    def _looks_like_json(text: str) -> bool:
        candidate = re.sub(r"^\s*```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        return candidate.lstrip().startswith(("{", "["))

    @classmethod
    def _find_json_payload(cls, text: str) -> Optional[dict]:
        candidates = [text]
        candidates.extend(
            match.group(1)
            for match in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.IGNORECASE | re.DOTALL)
        )

        decoder = json.JSONDecoder()
        for candidate in candidates:
            try:
                parsed = json.loads(candidate.strip())
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, str):
                try:
                    parsed = json.loads(parsed)
                except json.JSONDecodeError:
                    pass
            if isinstance(parsed, dict):
                return parsed
            if isinstance(parsed, list):
                first_object = next((item for item in parsed if isinstance(item, dict)), None)
                if first_object is not None:
                    return first_object

            for index, character in enumerate(candidate):
                if character not in "{[":
                    continue
                try:
                    parsed, _ = decoder.raw_decode(candidate[index:])
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    return parsed
                if isinstance(parsed, list):
                    first_object = next((item for item in parsed if isinstance(item, dict)), None)
                    if first_object is not None:
                        return first_object

            partial = cls._find_truncated_json_payload(candidate, decoder)
            if partial:
                return partial

        return None

    @staticmethod
    def _find_truncated_json_payload(text: str, decoder: json.JSONDecoder) -> Optional[dict]:
        for start, character in enumerate(text):
            if character != "{":
                continue

            payload = {}
            cursor = start + 1
            while cursor < len(text):
                while cursor < len(text) and text[cursor] in " \t\r\n,":
                    cursor += 1
                if cursor >= len(text) or text[cursor] == "}":
                    break

                try:
                    key, cursor = decoder.raw_decode(text, cursor)
                except json.JSONDecodeError:
                    break
                if not isinstance(key, str):
                    break

                while cursor < len(text) and text[cursor] in " \t\r\n":
                    cursor += 1
                if cursor >= len(text) or text[cursor] != ":":
                    break
                cursor += 1

                while cursor < len(text) and text[cursor] in " \t\r\n":
                    cursor += 1
                try:
                    value, cursor = decoder.raw_decode(text, cursor)
                except json.JSONDecodeError:
                    break
                payload[key] = value

            if payload:
                return payload
        return None

    @classmethod
    def _parse_labeled_text(cls, text: str) -> dict:
        payload = {}
        for line in text.splitlines():
            line = cls._strip_citation_markup(line)
            line = re.sub(r"[*#`]+", "", line).strip()
            match = re.match(r"^\s*(?:[-*]\s*)?([^:\n]{2,60})\s*:\s*(.*?)\s*$", line)
            if not match:
                continue
            key = cls._normalize_key(match.group(1))
            field = next(
                (name for name, aliases in FIELD_ALIASES.items() if key in aliases),
                None,
            )
            if field and match.group(2):
                payload[field] = match.group(2)
        return payload

    @classmethod
    def _normalize_payload(cls, payload: dict) -> dict:
        for _ in range(2):
            nested_payload = None
            for value in payload.values():
                if not isinstance(value, str):
                    continue
                candidate = cls._find_json_payload(cls._strip_citation_markup(value))
                if candidate and any(
                    cls._normalize_key(str(key)) in aliases
                    for key in candidate
                    for aliases in FIELD_ALIASES.values()
                ):
                    nested_payload = candidate
                    break
            if not nested_payload:
                break
            payload = {**payload, **nested_payload}

        normalized = {}

        def visit(value):
            if not isinstance(value, dict):
                return
            for key, item in value.items():
                normalized_key = cls._normalize_key(str(key))
                if normalized_key in {"director", "responsible", "decisionmaker"} and isinstance(item, dict):
                    for nested_key, target_field in (
                        ("name", "responsible_name"),
                        ("fullname", "responsible_name"),
                        ("role", "responsible_role"),
                        ("title", "responsible_role"),
                        ("businessphone", "responsible_business_phone"),
                        ("phone", "responsible_business_phone"),
                    ):
                        nested_value = next(
                            (
                                nested_item for nested_name, nested_item in item.items()
                                if cls._normalize_key(str(nested_name)) == nested_key
                            ),
                            None,
                        )
                        if nested_value is not None and target_field not in normalized:
                            normalized[target_field] = cls._normalize_value(target_field, nested_value)
                    continue

                field = next(
                    (name for name, aliases in FIELD_ALIASES.items() if normalized_key in aliases),
                    None,
                )
                if field and field not in normalized:
                    if field == "sources":
                        normalized[field] = cls._normalize_sources(item)
                    else:
                        normalized[field] = cls._normalize_value(field, item)
                if isinstance(item, dict):
                    visit(item)

        visit(payload)
        return {
            key: value
            for key, value in normalized.items()
            if value is not None and value != []
        }

    @classmethod
    def _normalize_value(cls, field: str, value):
        if field in {
            "platforms", "segments", "shareholders", "related_cnpjs",
            "inferences", "manual_checks", "notes",
        }:
            if value is None:
                return []
            items = value if isinstance(value, list) else re.split(r"[;\n]", str(value))
            return [text for item in items if (text := cls._value_as_text(item))]

        text = cls._value_as_text(value)
        if field == "responsible_name" and text:
            normalized = cls._normalize_key(text)
            if (
                not re.search(r"[A-Za-zÀ-ÿ]", text)
                or normalized in {
                    "nome", "nomedoresponsavel", "naoencontrado", "naoidentificado",
                    "null", "none", "na", "nao",
                }
                or re.search(r"\b(confianca|confiança|nao encontrado|não encontrado|nome com)\b", text, re.I)
            ):
                return None
        if text:
            text = re.sub(r"\b(?:confiança|confianca)\s+(?:alta|media|média|baixa)\b", "", text, flags=re.I)
            text = re.sub(r"\s{2,}", " ", text).strip(" ,-")
        return text

    @classmethod
    def _normalize_sources(cls, value) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        sources = []
        for item in value:
            if not isinstance(item, dict):
                continue
            source = {
                "title": cls._value_as_text(item.get("title")),
                "url": cls._value_as_text(item.get("url")),
                "supports": cls._normalize_value("segments", item.get("supports", [])),
            }
            if source["url"]:
                sources.append(source)
        return sources

    @staticmethod
    def _value_as_text(value) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, bool):
            return "Sim" if value else "Não"
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        text = CompanyResearchIntegration._strip_citation_markup(str(value))
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"[*#`]+", "", text)
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"^[\s\"'`,]+|[\s\"'`,]+$", "", text)
        return text or None

    @staticmethod
    def _strip_citation_markup(text: str) -> str:
        return re.sub(r"\\?</?cite\b[^>]*\\?>", "", text, flags=re.IGNORECASE).strip()

    @staticmethod
    def _extract_sources(content) -> list[dict[str, str]]:
        sources = []
        seen_urls = set()

        for block in content:
            block_type = getattr(block, "type", None)
            candidates = []
            if block_type == "text":
                candidates = getattr(block, "citations", None) or []
            elif block_type == "web_search_tool_result":
                candidates = getattr(block, "content", None) or []
            elif block_type == "web_fetch_tool_result":
                fetch_result = getattr(block, "content", None)
                candidates = [fetch_result] if fetch_result else []

            for candidate in candidates:
                url = (
                    candidate.get("url") if isinstance(candidate, dict)
                    else getattr(candidate, "url", None)
                )
                if not url and block_type == "web_fetch_tool_result":
                    fetched_content = (
                        candidate.get("content") if isinstance(candidate, dict)
                        else getattr(candidate, "content", None)
                    )
                    url = (
                        fetched_content.get("url") if isinstance(fetched_content, dict)
                        else getattr(fetched_content, "url", None)
                    )
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                title = (
                    candidate.get("title") if isinstance(candidate, dict)
                    else getattr(candidate, "title", None)
                )
                sources.append({"title": title or url, "url": url})

        return sources
