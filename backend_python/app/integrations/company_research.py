import json
import logging
import re
import unicodedata
from typing import Any, Optional
from urllib.parse import urlsplit

import anthropic
from pydantic import BaseModel, Field

from app.integrations.company_research_prompt import RESEARCH_SYSTEM_PROMPT

logger = logging.getLogger(__name__)
RESEARCH_MODEL = "claude-haiku-5-5"
RESEARCH_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "empresa": {"type": "string"},
        "cnpj": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "razao_social": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "diretor": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "cargo": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "confianca_nome": {"type": "string", "enum": ["alta", "media", "baixa"]},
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
        "diretor_planilha": {"type": "string"},
        "telefone_planilha": {"type": "string"},
        "observacao": {"anyOf": [{"type": "string"}, {"type": "null"}]},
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
        "empresa", "cnpj", "razao_social", "diretor", "cargo", "confianca_nome",
        "telefone_diretor", "confianca", "email_diretor", "diretor_planilha",
        "telefone_planilha", "observacao", "outros_telefones", "etapas_feitas",
    ],
    "additionalProperties": False,
}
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
        request = {
            "model": self.model,
            "max_tokens": 20000,
            "output_config": {
                "effort": "high",
                "format": {
                    "type": "json_schema",
                    "schema": RESEARCH_OUTPUT_SCHEMA,
                },
            },
            "system": RESEARCH_SYSTEM_PROMPT,
            "tools": [
                {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": 15,
                    "user_location": {"type": "approximate", "country": "BR"},
                },
                {
                    "type": "web_fetch_20250910",
                    "name": "web_fetch",
                    "max_uses": 4,
                    "max_content_tokens": 20000,
                },
            ],
        }
        messages = [{"role": "user", "content": content}]
        input_tokens = 0
        output_tokens = 0
        continuations = 0
        try:
            while True:
                response = self.client.messages.create(**request, messages=messages)
                usage = getattr(response, "usage", None)
                input_tokens += getattr(usage, "input_tokens", 0) or 0
                output_tokens += getattr(usage, "output_tokens", 0) or 0
                if getattr(response, "stop_reason", None) != "pause_turn":
                    break
                messages.append({"role": "assistant", "content": response.content})
                continuations += 1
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

        logger.info(
            "Pesquisa empresarial concluída (model=%s, input_tokens=%s, output_tokens=%s, continuations=%s, stop_reason=%s)",
            self.model,
            input_tokens,
            output_tokens,
            continuations,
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
            "empresa", "cnpj", "razao_social", "diretor", "cargo", "confianca_nome",
            "telefone_diretor", "confianca", "email_diretor", "diretor_planilha",
            "telefone_planilha", "observacao", "outros_telefones", "etapas_feitas",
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
        legal_name = response_text(payload["razao_social"], "razao_social", nullable=True)
        director = response_text(payload["diretor"], "diretor", nullable=True)
        role = response_text(payload["cargo"], "cargo", nullable=True)
        name_confidence = response_text(payload["confianca_nome"], "confianca_nome")
        if name_confidence not in {"alta", "media", "baixa"}:
            raise CompanyResearchError("Claude retornou um nível de confiança do nome inválido.")
        email = response_text(payload["email_diretor"], "email_diretor", nullable=True)
        spreadsheet_director = response_text(payload["diretor_planilha"], "diretor_planilha")
        spreadsheet_phones = response_text(payload["telefone_planilha"], "telefone_planilha")
        notes = response_text(payload["observacao"], "observacao", nullable=True)
        confidence = response_text(payload["confianca"], "confianca")
        if confidence not in {"alta", "media", "baixa"}:
            raise CompanyResearchError("Claude retornou um nível de confiança inválido.")

        source_urls = {source["url"] for source in cls._extract_sources(content)}

        def response_source(value, field, nullable=False):
            source = response_text(value, field, nullable=nullable)
            if source is not None and source not in source_urls:
                source_host = urlsplit(
                    source if "://" in source else f"//{source}"
                ).hostname
                source_host = (source_host or "").lower().removeprefix("www.")
                matching_urls = []
                if source_host:
                    for cited_url in sorted(source_urls):
                        cited_host = (urlsplit(cited_url).hostname or "").lower().removeprefix("www.")
                        if (
                            cited_host == source_host
                            or cited_host.endswith(f".{source_host}")
                        ):
                            matching_urls.append(cited_url)
                if not matching_urls:
                    raise CompanyResearchError(
                        f"A fonte informada em {field} não aparece nos resultados consultados."
                    )
                source = matching_urls[0]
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
        valid_steps = {
            "A1", "A2", "A3", "B1", "B2", "B3", "C1", "C2",
            "D1", "D2", "D3", "D4", "E1", "E2", "E3", "E4", "F1",
        }
        if (
            not isinstance(completed_steps, list)
            or any(not isinstance(step, str) or step not in valid_steps for step in completed_steps)
        ):
            raise CompanyResearchError("Claude retornou uma lista de etapas inválida.")
        required_steps = {"A1"}
        if cnpj:
            required_steps.add("B1")
        missing_required_steps = required_steps - set(completed_steps)
        if missing_required_steps:
            logger.warning(
                "Claude não confirmou as etapas obrigatórias %s; retornando os dados válidos encontrados",
                ", ".join(sorted(missing_required_steps)),
            )

        return {
            "empresa": company,
            "cnpj": cnpj,
            "razao_social": legal_name,
            "diretor": director,
            "cargo": role,
            "confianca_nome": name_confidence,
            "telefone_diretor": {
                "numero": phone_number,
                "evidencia": phone_evidence,
                "fonte": phone_source,
            },
            "confianca": confidence,
            "email_diretor": email,
            "diretor_planilha": spreadsheet_director,
            "telefone_planilha": spreadsheet_phones,
            "observacao": notes,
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
