import asyncio
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.leads import research_lead
from app.core.auth import AuthenticatedUser
from app.db.database import Base
from app.db.models import Lead
from app.integrations.company_research import CompanyResearchError, CompanyResearchIntegration


class CompanyResearchTests(unittest.TestCase):
    user = AuthenticatedUser(username="test", access_level="g_system")

    @staticmethod
    def _research_payload(**overrides):
        payload = {
            "empresa": "Empresa Exemplo",
            "cnpj": "12.345.678/0001-90",
            "razao_social": "Empresa Exemplo Ltda",
            "diretor": "Ana Silva",
            "cargo": "Sócia-Administradora",
            "confianca_nome": "alta",
            "telefone_diretor": {
                "numero": "(11) 99999-0000",
                "evidencia": "1: cadastro MEI com telefone da titular",
                "fonte": "https://example.com/cadastro",
            },
            "confianca": "alta",
            "email_diretor": "ana@example.com",
            "diretor_planilha": "Ana Silva (Sócia-Administradora)",
            "telefone_planilha": "(11) 99999-0000 [CNPJ] / (11) 3000-0000",
            "observacao": None,
            "outros_telefones": [{
                "numero": "(11) 3000-0000",
                "tipo": "central",
                "fonte": "https://example.com/contato",
            }],
            "etapas_feitas": ["A1", "A2", "B1", "B2", "B3"],
        }
        payload.update(overrides)
        return payload

    @staticmethod
    def _research_response(payload, source_urls=(), fetch_urls=()):
        citations = [SimpleNamespace(url=url, title=url) for url in source_urls]
        content = [
            SimpleNamespace(
                type="text",
                text=json.dumps(payload, ensure_ascii=False),
                citations=citations,
            ),
            SimpleNamespace(type="server_tool_use", name="web_search"),
            SimpleNamespace(type="server_tool_use", name="web_search"),
        ]
        content.extend(
            SimpleNamespace(
                type="web_fetch_tool_result",
                content=SimpleNamespace(type="web_fetch_result", url=url, title=url),
            )
            for url in fetch_urls
        )
        return SimpleNamespace(content=content)

    def test_api_error_message_preserves_provider_reason(self):
        error = SimpleNamespace(body={
            "error": {
                "type": "invalid_request_error",
                "message": "Web search is not enabled for this organization",
            },
        })

        self.assertEqual(
            CompanyResearchIntegration._api_error_message(error),
            "invalid_request_error: Web search is not enabled for this organization",
        )

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_search_uses_haiku_tools_and_returns_exact_direct_phone_contract(self, client_factory):
        payload = self._research_payload()
        client_factory.return_value.messages.create.return_value = self._research_response(
            payload,
            ["https://example.com/contato"],
            ["https://example.com/cadastro"],
        )

        result = CompanyResearchIntegration("test-api-key").search_company(
            "Empresa Exemplo - Rastreamento Veicular",
            "Rua Central, São Paulo",
        )

        self.assertEqual(result, payload)
        request = client_factory.return_value.messages.create.call_args.kwargs
        self.assertEqual(request["model"], "claude-haiku-5-5")
        self.assertEqual(request["max_tokens"], 20000)
        self.assertEqual(request["output_config"]["effort"], "high")
        self.assertEqual(request["output_config"]["format"]["type"], "json_schema")
        schema = request["output_config"]["format"]["schema"]
        self.assertEqual(set(schema["properties"]), set(payload))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(request["tools"], [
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
        ])
        self.assertIn("Empresa Exemplo", request["messages"][0]["content"])
        self.assertNotIn("Rastreamento Veicular", request["messages"][0]["content"])
        self.assertIn("A1. [OBRIGATÓRIA]", request["system"])
        self.assertIn("Fase E", request["system"])
        self.assertIn("diretor_planilha", request["system"])
        self.assertIn("telefone direto", request["system"].lower())
        client_factory.return_value.messages.create.assert_called_once()
        self.assertEqual(client_factory.call_args.kwargs["max_retries"], 0)
        self.assertEqual(
            CompanyResearchIntegration._short_company_name("Top Tracker Rastreadores Veiculares"),
            "Top Tracker",
        )

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_search_continues_when_claude_pauses_mid_research(self, client_factory):
        payload = self._research_payload()
        source_urls = ["https://example.com/cadastro", "https://example.com/contato"]
        paused_response = self._research_response(payload, source_urls)
        paused_response.stop_reason = "pause_turn"
        final_response = self._research_response(payload, source_urls)
        client_factory.return_value.messages.create.side_effect = [
            paused_response,
            final_response,
        ]

        result = CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

        self.assertEqual(result, payload)
        calls = client_factory.return_value.messages.create.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1].kwargs["messages"][1]["content"], paused_response.content)

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_search_uses_one_call_when_no_direct_phone_is_found(self, client_factory):
        payload = self._research_payload(
            diretor=None,
            cargo=None,
            telefone_diretor={"numero": None, "evidencia": None, "fonte": None},
            confianca="baixa",
            email_diretor=None,
            outros_telefones=[],
            etapas_feitas=["A1", "A2", "B1", "B2", "B3", "C1", "C2", "D1", "E4", "F1"],
        )
        client_factory.return_value.messages.create.return_value = self._research_response(payload)

        result = CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

        self.assertEqual(result, payload)
        client_factory.return_value.messages.create.assert_called_once()

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_search_returns_valid_data_when_mandatory_steps_are_not_confirmed(self, client_factory):
        payload = self._research_payload(etapas_feitas=["B1"])
        client_factory.return_value.messages.create.return_value = self._research_response(
            payload,
            ["https://example.com/cadastro", "https://example.com/contato"],
        )

        result = CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

        self.assertEqual(result["diretor"], "Ana Silva")
        self.assertEqual(result["telefone_diretor"]["numero"], "(11) 99999-0000")
        self.assertEqual(result["etapas_feitas"], ["B1"])

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_b1_is_not_required_when_no_cnpj_was_found(self, client_factory):
        payload = self._research_payload(
            cnpj=None,
            diretor=None,
            cargo=None,
            telefone_diretor={"numero": None, "evidencia": None, "fonte": None},
            confianca="baixa",
            outros_telefones=[],
            etapas_feitas=["A1", "C1", "D3"],
        )
        client_factory.return_value.messages.create.return_value = self._research_response(payload)

        result = CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

        self.assertEqual(result["etapas_feitas"], ["A1", "C1", "D3"])

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_domain_only_source_is_resolved_to_a_cited_url(self, client_factory):
        payload = self._research_payload()
        payload["telefone_diretor"]["fonte"] = "cnpj.biz"
        client_factory.return_value.messages.create.return_value = self._research_response(
            payload,
            ["https://cnpj.biz/cadastro", "https://example.com/contato"],
        )

        result = CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

        self.assertEqual(
            result["telefone_diretor"]["fonte"],
            "https://cnpj.biz/cadastro",
        )

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_search_rejects_a_source_not_found_in_search_results(self, client_factory):
        payload = self._research_payload()
        payload["telefone_diretor"]["fonte"] = "https://invented.example/source"
        client_factory.return_value.messages.create.return_value = self._research_response(
            payload,
            ["https://example.com/contato"],
        )

        with self.assertRaisesRegex(CompanyResearchError, "não aparece nos resultados consultados"):
            CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

    @patch("app.integrations.company_research.anthropic.Anthropic")
    def test_search_rejects_a_response_without_structured_json(self, client_factory):
        client_factory.return_value.messages.create.return_value = SimpleNamespace(content=[])

        with self.assertRaisesRegex(CompanyResearchError, "JSON estruturado"):
            CompanyResearchIntegration("test-api-key").search_company("Empresa", "Endereço")

    def test_normalizes_prose_response_into_frontend_fields(self):
        response_text = (
            "Resumo: Empresa de rastreamento em São Paulo.\n"
            "Responsável: Ana Silva\n"
            "Cargo: Sócia-administradora\n"
            "Telefone direto: +55 11 3333-4444\n"
            "Telefone geral: +55 11 3000-0000\n"
            "E-mail: contato@example.com\n"
            "Data de abertura: 2012\n"
            "CNPJ: 12.345.678/0001-90\n"
            "Dados complementares: Atua com frotas.\n"
            "Confiança: alta\n"
            "O que verificar manualmente: Confirmar a plataforma.\n"
            "Recomendação de abordagem: Apresentar soluções para frotas.\n"
            "Fonte: https://example.com/empresa"
        )

        result = CompanyResearchIntegration._normalize_response_text(response_text)

        self.assertEqual(result.responsible_name, "Ana Silva")
        self.assertEqual(result.responsible_role, "Sócia-administradora")
        self.assertEqual(result.responsible_business_phone, "+55 11 3333-4444")
        self.assertEqual(result.company_phone, "+55 11 3000-0000")
        self.assertEqual(result.public_business_email, "contato@example.com")
        self.assertEqual(result.opening_date, "2012")
        self.assertEqual(result.cnpj, "12.345.678/0001-90")
        self.assertEqual(result.notes, ["Atua com frotas."])
        self.assertEqual(result.confidence, "alta")
        self.assertIn("Confirmar a plataforma.", result.manual_checks)
        self.assertEqual(result.recommendation, "Apresentar soluções para frotas.")

    def test_normalizes_embedded_json_and_removes_citation_markup(self):
        nested = {
            "summary": 'Empresa de rastreamento. <cite index="5-1">Endereço confirmado</cite>',
            "cnpj": "18.800.741/0001-12",
            "platforms": ["Aplicativo próprio"],
        }
        response_text = json.dumps({
            "summary": json.dumps(nested, ensure_ascii=False),
            "cnpj": '"18.800.741/0001-12",',
        }, ensure_ascii=False)

        result = CompanyResearchIntegration._normalize_response_text(response_text)

        self.assertEqual(result.summary, "Empresa de rastreamento. Endereço confirmado")
        self.assertEqual(result.cnpj, "18.800.741/0001-12")
        self.assertEqual(result.platforms, ["Aplicativo próprio"])

    def test_extracts_research_json_embedded_in_a_field_and_recovers_truncated_json(self):
        embedded = {
            "company_name": "Rastreabem Rastreamento e Telecomunicação",
            "summary": "Empresa de rastreamento em Rondonópolis.",
            "responsible_name": "Ivani da Rosa Castelhano",
            "responsible_role": "Sócia-administradora",
        }
        response_text = json.dumps({
            "company_name": json.dumps(embedded, ensure_ascii=False),
            "summary": json.dumps(embedded, ensure_ascii=False),
        }, ensure_ascii=False)

        result = CompanyResearchIntegration._normalize_response_text(response_text)

        self.assertEqual(result.company_name, "Rastreabem Rastreamento e Telecomunicação")
        self.assertEqual(result.summary, "Empresa de rastreamento em Rondonópolis.")
        self.assertEqual(result.responsible_name, "Ivani da Rosa Castelhano")

        double_encoded = CompanyResearchIntegration._normalize_response_text(
            json.dumps(json.dumps(embedded, ensure_ascii=False), ensure_ascii=False)
        )
        self.assertEqual(double_encoded.company_name, "Rastreabem Rastreamento e Telecomunicação")
        self.assertEqual(double_encoded.responsible_name, "Ivani da Rosa Castelhano")

        truncated = (
            '{"company_name":"Empresa Exemplo","summary":"Resumo confirmado",'
            '"responsible_name":"Ana Silva","responsible_role":"Sócia-administradora",'
            '"company_size":"Microempresa'
        )
        recovered = CompanyResearchIntegration._normalize_response_text(truncated)
        self.assertEqual(recovered.company_name, "Empresa Exemplo")
        self.assertEqual(recovered.summary, "Resumo confirmado")
        self.assertEqual(recovered.responsible_name, "Ana Silva")

        invalid = CompanyResearchIntegration._normalize_response_text(
            '{"company_name":"Empresa sem fechamento'
        )
        self.assertNotIn('{"company_name"', invalid.summary)
        self.assertIn("incompleta", invalid.summary)

    def test_normalizes_nested_director_company_phone_and_curated_sources(self):
        response_text = json.dumps({
            "company_name": "A2 Rastreadores Tecnologia em Segurança Veicular Ltda",
            "location": "Tijucas/SC",
            "cnpj": "19.391.300/0001-77",
            "director": {
                "name": "Emannuelle Eccel Rachadel",
                "role": "Sócia-Administradora",
                "business_phone": None,
                "phone_context": "Não encontrado",
            },
            "company_phone": "(48) 3263-4134",
            "confidence": "média-alta",
            "sources": [{
                "title": "Consulta empresarial",
                "url": "https://example.com/company",
                "supports": ["director.name", "director.role", "cnpj"],
            }],
            "notes": ["Há outro sócio-administrador: Victor Leandro Soares."],
        }, ensure_ascii=False)

        result = CompanyResearchIntegration._normalize_response_text(response_text)

        self.assertEqual(result.responsible_name, "Emannuelle Eccel Rachadel")
        self.assertEqual(result.responsible_role, "Sócia-Administradora")
        self.assertIsNone(result.responsible_business_phone)
        self.assertEqual(result.company_phone, "(48) 3263-4134")
        self.assertEqual(result.sources[0]["supports"], [
            "director.name",
            "director.role",
            "cnpj",
        ])
        self.assertEqual(result.notes, ["Há outro sócio-administrador: Victor Leandro Soares."])

    @patch("app.api.leads.settings.ANTHROPIC_API_KEY", "test-api-key")
    @patch("app.api.leads.CompanyResearchIntegration.search_company")
    def test_two_leads_are_researched_once_and_cached(self, search_company):
        search_company.side_effect = [
            self._research_payload(empresa="Empresa um"),
            self._research_payload(empresa="Empresa dois", diretor="Bruno Souza", cargo="Diretor"),
        ]
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            session.add_all([
                Lead(id="lead-1", name="Empresa Um", address="Rua A, São Paulo"),
                Lead(id="lead-2", name="Empresa Dois", address="Rua B, Campinas"),
            ])
            session.commit()

            first = asyncio.run(research_lead("lead-1", session, self.user))
            second = asyncio.run(research_lead("lead-2", session, self.user))
            cached_first = asyncio.run(research_lead("lead-1", session, self.user))
            cached_second = asyncio.run(research_lead("lead-2", session, self.user))

            self.assertEqual(first["empresa"], "Empresa um")
            self.assertEqual(second["empresa"], "Empresa dois")
            self.assertEqual(set(first), {
                "empresa", "cnpj", "razao_social", "diretor", "cargo", "confianca_nome",
                "telefone_diretor", "confianca", "email_diretor", "diretor_planilha",
                "telefone_planilha", "observacao", "outros_telefones", "etapas_feitas",
            })
            self.assertEqual(cached_first, first)
            self.assertEqual(cached_second, second)
            self.assertEqual(search_company.call_count, 2)
            self.assertEqual(
                [(call.args[0], call.args[1]) for call in search_company.call_args_list],
                [
                    ("Empresa Um", "Rua A, São Paulo"),
                    ("Empresa Dois", "Rua B, Campinas"),
                ],
            )
        finally:
            session.close()
            engine.dispose()

    @patch("app.api.leads.settings.ANTHROPIC_API_KEY", "test-api-key")
    @patch("app.api.leads.CompanyResearchIntegration.search_company")
    def test_partial_research_is_cached_for_a_download_retry(self, search_company):
        search_company.return_value = self._research_payload(etapas_feitas=["B1"])
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            session.add(Lead(id="partial-lead", name="Empresa Exemplo"))
            session.commit()

            first = asyncio.run(research_lead("partial-lead", session, self.user))
            second = asyncio.run(research_lead("partial-lead", session, self.user))

            self.assertEqual(second, first)
            self.assertEqual(second["diretor"], "Ana Silva")
            self.assertEqual(second["etapas_feitas"], ["B1"])
            search_company.assert_called_once()
        finally:
            session.close()
            engine.dispose()

    @patch("app.api.leads.settings.ANTHROPIC_API_KEY", "test-api-key")
    @patch(
        "app.api.leads.CompanyResearchIntegration.search_company",
        return_value={
            "empresa": "Spy Car",
            "cnpj": None,
            "diretor": None,
            "cargo": None,
            "telefone_diretor": {"numero": None, "evidencia": None, "fonte": None},
            "confianca": "baixa",
            "email_diretor": None,
            "outros_telefones": [],
            "etapas_feitas": ["A1", "B1", "C1"],
        },
    )
    def test_explicit_research_bypasses_cached_response_without_person_names(self, search_company):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            session.add(Lead(
                id="lead-empty-cache",
                name="Empresa Exemplo",
                company_research_data=json.dumps({
                    "summary": "Responsável: nome com confiança alta.",
                    "responsible_name": "nome com confiança alta",
                    "shareholders": ["não identificado"],
                    "confidence": "baixa",
                    "sources": [{"title": "Busca", "url": "https://example.com"}],
                }),
                company_research_updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            ))
            session.commit()

            result = asyncio.run(research_lead("lead-empty-cache", session, self.user))

            self.assertEqual(result["empresa"], "Spy Car")
            search_company.assert_called_once_with("Empresa Exemplo", "")
        finally:
            session.close()
            engine.dispose()

    @patch("app.api.leads.settings.ANTHROPIC_API_KEY", "test-api-key")
    @patch(
        "app.api.leads.run_in_threadpool",
        side_effect=CompanyResearchError("Limite do Claude", status_code=429),
    )
    def test_lead_research_preserves_provider_rate_limit(self, run_search):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            session.add(Lead(id="lead-id", name="Empresa Exemplo"))
            session.commit()

            with self.assertRaises(HTTPException) as context:
                asyncio.run(research_lead("lead-id", session, self.user))

            self.assertEqual(context.exception.status_code, 429)
            run_search.assert_called_once()
        finally:
            session.close()
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
