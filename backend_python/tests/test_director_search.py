"""
Testes da busca de diretor (Claude API simulada — nenhuma chamada real é feita).
"""
import asyncio
import base64
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.api.main import app
from app.core.auth import AuthenticatedUser, get_current_user
from app.db.database import SessionLocal, init_db
from app.db.models import DirectorSearchJob
from app.services.director_search import claude_client, service
from app.services.director_search.claude_client import ClaudeAPIError
from app.services.director_search.prompt import build_system_prompt


def _xlsx(rows, headers=("Nome", "Categoria", "Endereço", "Cidade", "Telefone", "Site", "Avaliação Google")):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Leads"
    sheet.append(list(headers))
    for row in rows:
        sheet.append(list(row))
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


LEADS_ROWS = [
    ("Alfa Rastreamento", None, "Rua A, 10 - Centro, Recife - PE", "50000-000", "(81) 3333-0000", None, "4.7"),
    ("Beta Sat | Olinda", None, "Av. B, 20 - Olinda - PE", "53000-000", None, "https://beta.com.br", "5"),
    ("Gama Track", None, "Rua C, 30 - Recife - PE", "50000-001", None, None, None),
]


def fake_dados(nome, diretor=True):
    return {
        "empresa": nome,
        "cnpj": "11.222.333/0001-44",
        "razao_social": f"{nome.upper()} LTDA",
        "diretor_planilha": f"Dono de {nome} (sócio-administrador)" if diretor else "—",
        "telefone_planilha": "(81) 99999-0000 [CNPJ]",
        "observacao": None,
    }


def make_fake_research(fail_names=(), no_name=(), fatal_names=()):
    calls = []

    async def fake(client, lead, max_searches, previous=None):
        calls.append({"nome": lead["nome"], "previous": previous, "max_searches": max_searches})
        await asyncio.sleep(0)
        if lead["nome"] in fatal_names:
            raise ClaudeAPIError("Claude API 401: invalid x-api-key", 401)
        if lead["nome"] in fail_names:
            raise ClaudeAPIError("Claude API 529: overloaded", 529)
        usage = claude_client.empty_usage()
        usage.update({"input_tokens": 40000, "output_tokens": 3000, "web_search_requests": 6, "web_fetch_requests": 1})
        return {
            "dados": fake_dados(lead["nome"], diretor=lead["nome"] not in no_name or previous is not None),
            "usage": usage,
            "cost_usd": claude_client.estimate_cost(usage),
        }

    return fake, calls


class DirectorSearchUnitTests(unittest.TestCase):
    def test_prompt_fills_limits(self):
        prompt = build_system_prompt(12, 4)
        self.assertIn("Limite: 12 buscas e 4 aberturas de página.", prompt)
        self.assertNotIn("__MAX_", prompt)

    def test_parse_panel_export(self):
        leads = service.parse_leads_xlsx(_xlsx(LEADS_ROWS))
        self.assertEqual(len(leads), 3)
        self.assertEqual(leads[0]["nome"], "Alfa Rastreamento")
        self.assertEqual(leads[0]["telefone"], "(81) 3333-0000")
        self.assertEqual(leads[0]["avaliacao"], 4.7)
        self.assertIsNone(leads[2]["avaliacao"])

    def test_parse_three_column_sheet(self):
        leads = service.parse_leads_xlsx(_xlsx([("X", "Rua X", None)], headers=("Nome", "Endereço", "Avaliação Google")))
        self.assertEqual(leads[0]["endereco"], "Rua X")

    def test_parse_rejects_missing_columns(self):
        with self.assertRaises(ValueError):
            service.parse_leads_xlsx(_xlsx([("X",)], headers=("Empresa X",)))

    def test_extract_json_and_defaults(self):
        data = claude_client.extract_json('ok {"diretor_planilha": "", "telefone_planilha": null} fim')
        data = claude_client.normalize_result(data)
        self.assertEqual(data["diretor_planilha"], "—")
        self.assertEqual(data["telefone_planilha"], "—")

    def test_usage_and_cost(self):
        usage = claude_client.add_usage(claude_client.empty_usage(), {
            "input_tokens": 1_000_000, "output_tokens": 100_000,
            "server_tool_use": {"web_search_requests": 10, "web_fetch_requests": 2},
        })
        self.assertEqual(usage["web_search_requests"], 10)
        # 1M entrada (0,10) + 100k saída (0,05) + 10 buscas (0,10)
        self.assertAlmostEqual(claude_client.estimate_cost(usage), 0.25, places=4)

    def test_user_message_has_maps_phone_and_previous(self):
        text = claude_client.build_user_message(
            {"nome": "Alfa", "endereco": "Rua A", "telefone": "(81) 3333-0000"},
            previous={"diretor_planilha": "—"},
        )
        self.assertIn("Telefone (Google Maps): (81) 3333-0000", text)
        self.assertIn("Tentativa anterior:", text)

    def test_tools_are_limited(self):
        tools = claude_client.build_tools(12)
        self.assertEqual([t["name"] for t in tools], ["web_search", "web_fetch"])
        self.assertEqual(tools[0]["max_uses"], 12)
        self.assertEqual(tools[1]["max_uses"], claude_client.MAX_FETCHES)


class ClaudeClientHttpTests(unittest.TestCase):
    """Simula a Claude API no nível HTTP para conferir payload, pause_turn e repetições."""

    def _run(self, responses):
        requests = []

        def handler(request):
            requests.append(request)
            status, body = responses.pop(0)
            return __import__("httpx").Response(status, json=body, headers={"retry-after": "0"})

        import httpx

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await claude_client.research_lead(
                    client, {"nome": "Alfa", "endereco": "Rua A, 10 - Recife - PE"}, 12
                )

        with mock.patch.object(claude_client.settings, "ANTHROPIC_API_KEY", "sk-test"), \
                mock.patch.object(claude_client.asyncio, "sleep", mock.AsyncMock()):
            result = asyncio.run(go())
        return result, requests

    def test_payload_pause_turn_and_usage(self):
        answer = json.dumps(fake_dados("Alfa"))
        result, requests = self._run([
            (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}),
            (200, {"content": [{"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "x"}}],
                   "stop_reason": "pause_turn",
                   "usage": {"input_tokens": 1000, "output_tokens": 100, "server_tool_use": {"web_search_requests": 5}}}),
            (200, {"content": [{"type": "text", "text": answer}], "stop_reason": "end_turn",
                   "usage": {"input_tokens": 2000, "output_tokens": 200, "server_tool_use": {"web_search_requests": 3}}}),
        ])
        self.assertEqual(len(requests), 3)
        sent = json.loads(requests[-1].content)
        self.assertEqual(sent["model"], "claude-haiku-5-5")
        self.assertEqual(sent["output_config"], {"effort": "high"})
        self.assertEqual([t["type"] for t in sent["tools"]], ["web_search_20250305", "web_fetch_20250910"])
        self.assertEqual(sent["messages"][-1]["role"], "assistant")  # continuação do pause_turn
        self.assertEqual(requests[-1].headers["x-api-key"], "sk-test")
        self.assertEqual(result["usage"]["web_search_requests"], 8)
        self.assertEqual(result["dados"]["diretor_planilha"], "Dono de Alfa (sócio-administrador)")

    def test_recovers_when_answer_has_no_json(self):
        answer = json.dumps(fake_dados("Alfa"))
        result, requests = self._run([
            (200, {"content": [{"type": "text", "text": "Pesquisei bastante."}], "stop_reason": "end_turn", "usage": {}}),
            (200, {"content": [{"type": "text", "text": answer}], "stop_reason": "end_turn", "usage": {}}),
        ])
        self.assertEqual(len(requests), 2)
        self.assertIn("só com o JSON", json.loads(requests[-1].content)["messages"][-1]["content"])
        self.assertEqual(result["dados"]["cnpj"], "11.222.333/0001-44")

    def test_invalid_key_is_not_retried(self):
        with self.assertRaises(ClaudeAPIError) as ctx:
            self._run([(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})])
        self.assertEqual(ctx.exception.status_code, 401)


class DirectorSearchApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser("ds-test", "g_system")
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.pop(get_current_user, None)

    def setUp(self):
        db = SessionLocal()
        db.query(DirectorSearchJob).delete()
        db.commit()
        db.close()
        self.key = mock.patch.object(claude_client.settings, "ANTHROPIC_API_KEY", "sk-test")
        self.key.start()

    def tearDown(self):
        self.key.stop()

    def _create(self, rows=LEADS_ROWS, **extra):
        payload = {
            "filename": "leads_Rastreamento_PE.xlsx",
            "file_base64": base64.b64encode(_xlsx(rows)).decode(),
            "max_searches": 12,
        }
        payload.update(extra)
        return self.client.post("/api/director-search/jobs", json=payload)

    def test_status_reports_configuration(self):
        res = self.client.get("/api/director-search/status")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["data"]["configured"])

    def test_requires_api_key(self):
        with mock.patch.object(claude_client.settings, "ANTHROPIC_API_KEY", None):
            res = self._create()
        self.assertEqual(res.status_code, 503)

    def test_full_flow_with_second_round_and_download(self):
        fake, calls = make_fake_research(no_name=("Gama Track",))
        with mock.patch.object(claude_client, "research_lead", fake):
            res = self._create()
            self.assertEqual(res.status_code, 201, res.text)
            job_id = res.json()["data"]["id"]
            job = self.client.get(f"/api/director-search/jobs/{job_id}").json()["data"]
            self.assertEqual(job["status"], "completed")
            self.assertEqual(job["processed"], 3)
            self.assertEqual(job["with_name"], 2)
            self.assertEqual(job["web_searches"], 18)
            self.assertGreater(job["cost_usd"], 0)
            self.assertEqual({c["max_searches"] for c in calls}, {12})

            res = self.client.post(f"/api/director-search/jobs/{job_id}/second-round")
            self.assertEqual(res.status_code, 200, res.text)
            job = self.client.get(f"/api/director-search/jobs/{job_id}").json()["data"]
            self.assertEqual(job["with_name"], 3)
            self.assertIsNotNone(calls[-1]["previous"])  # rodada 2 recebe a tentativa anterior
            self.assertEqual(job["web_searches"], 24)

        res = self.client.get(f"/api/director-search/jobs/{job_id}/download")
        self.assertEqual(res.status_code, 200)
        self.assertIn("leads_Rastreamento_PE_diretor_telefone.xlsx", res.headers["content-disposition"])
        workbook = load_workbook(io.BytesIO(res.content))
        self.assertEqual(workbook.sheetnames, ["Leads", "Sem nome"])
        sheet = workbook["Leads"]
        self.assertEqual([c.value for c in sheet[1]], ["Nome", "Endereço", "Avaliação Google", "Diretor", "Telefone"])
        self.assertEqual(sheet.max_row, 4)
        self.assertIn("CNPJ 11.222.333/0001-44", sheet["D2"].value)

    def test_repeated_leads_are_reused_without_cost(self):
        fake, calls = make_fake_research()
        with mock.patch.object(claude_client, "research_lead", fake):
            self._create()
            first_calls = len(calls)
            res = self._create(rows=LEADS_ROWS + [("Delta GPS", None, "Rua D, 40", None, None, None, "4")])
        self.assertEqual(len(calls) - first_calls, 1)  # só o Delta foi pesquisado
        job = res.json()["data"]
        detail = self.client.get(f"/api/director-search/jobs/{job['id']}").json()["data"]
        self.assertEqual(detail["repeated"], 3)
        workbook = load_workbook(io.BytesIO(self.client.get(f"/api/director-search/jobs/{job['id']}/download").content))
        self.assertEqual(workbook.sheetnames, ["Leads", "Sem nome", "Já pesquisados"])
        self.assertEqual(workbook["Já pesquisados"].max_row, 4)

    def test_failed_lead_can_be_resumed(self):
        fake, _ = make_fake_research(fail_names=("Beta Sat | Olinda",))
        with mock.patch.object(claude_client, "research_lead", fake):
            job_id = self._create().json()["data"]["id"]
        job = self.client.get(f"/api/director-search/jobs/{job_id}").json()["data"]
        self.assertEqual(job["failed"], 1)
        self.assertEqual(job["status"], "completed")

        fake_ok, calls = make_fake_research()
        with mock.patch.object(claude_client, "research_lead", fake_ok):
            res = self.client.post(f"/api/director-search/jobs/{job_id}/resume")
            self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual([c["nome"] for c in calls], ["Beta Sat | Olinda"])
        job = self.client.get(f"/api/director-search/jobs/{job_id}").json()["data"]
        self.assertEqual(job["failed"], 0)
        self.assertEqual(job["with_name"], 3)

    def test_invalid_key_stops_the_job(self):
        names = tuple(row[0] for row in LEADS_ROWS)
        fake, _ = make_fake_research(fatal_names=names)
        with mock.patch.object(claude_client, "research_lead", fake):
            job_id = self._create().json()["data"]["id"]
        job = self.client.get(f"/api/director-search/jobs/{job_id}").json()["data"]
        self.assertEqual(job["status"], "failed")
        self.assertIn("401", job["error_message"])

    def test_interrupted_jobs_are_marked_on_startup(self):
        db = SessionLocal()
        db.add(DirectorSearchJob(source_name="x.xlsx", status="processing", created_by="t", tenant_id="g_system"))
        db.commit()
        db.close()
        self.assertEqual(service.mark_interrupted_jobs(), 1)
        db = SessionLocal()
        self.assertEqual(db.query(DirectorSearchJob).first().status, "interrupted")
        db.close()

    def test_other_tenant_cannot_see_job(self):
        fake, _ = make_fake_research()
        with mock.patch.object(claude_client, "research_lead", fake):
            job_id = self._create().json()["data"]["id"]
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser("spy", "spy_car")
        try:
            self.assertEqual(self.client.get(f"/api/director-search/jobs/{job_id}").status_code, 404)
        finally:
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser("ds-test", "g_system")


if __name__ == "__main__":
    unittest.main()
