import asyncio
import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from fastapi import HTTPException
from openpyxl import load_workbook

from app.api.leads import (
    COMPANY_RESEARCH_REQUEST_INTERVAL_SECONDS,
    _campaign_lead_to_dict,
    export_leads_excel,
)
from app.core.auth import AuthenticatedUser
from app.db.models import Campaign, Lead
from app.workers.campaign_worker import _process_single_lead


class FakeQuery:
    def __init__(self, result):
        self.result = result

    def filter(self, *_):
        return self

    def order_by(self, *_):
        return self

    def first(self):
        return self.result

    def all(self):
        return self.result


class FakeSession:
    def __init__(self, leads=None):
        self.leads = leads or [
            SimpleNamespace(
                id="lead-1",
                name="Clínica Exemplo",
                address='Rua Central, 100; "Centro", Campinas, SP',
                google_rating=4.7,
                phone="(19) 99999-0000",
            )
        ]

    def query(self, model):
        if model is Campaign:
            return FakeQuery(SimpleNamespace(id="campaign-id"))
        if model is Lead:
            return FakeQuery(self.leads)
        raise AssertionError(f"Consulta inesperada: {model}")


class CampaignWorkerTests(unittest.TestCase):
    user = AuthenticatedUser(username="test", access_level="g_system")

    def test_campaign_lead_keeps_only_basic_google_data(self):
        place_lead = SimpleNamespace(
            name="Clínica Exemplo",
            formatted_address="Rua Central, 100, Campinas, SP",
            rating=4.7,
            user_rating_count=83,
        )

        lead = _process_single_lead(place_lead, "campaign-id", "google_places")

        self.assertEqual(lead.name, "Clínica Exemplo")
        self.assertEqual(lead.address, place_lead.formatted_address)
        self.assertEqual(lead.city, "Campinas")
        self.assertEqual(lead.google_rating, 4.7)
        self.assertEqual(lead.google_reviews_count, 83)
        self.assertIsNone(lead.phone)
        self.assertIsNone(lead.website)
        self.assertEqual(lead.source_provider, "google_places")

    def test_campaign_lead_response_includes_public_phone_for_research_display(self):
        lead = SimpleNamespace(
            id="lead-id",
            name="Clínica Exemplo",
            address="Rua Central, 100, Campinas, SP",
            city="Campinas",
            google_rating=4.7,
            in_crm=False,
            phone="(19) 99999-0000",
        )

        result = _campaign_lead_to_dict(lead)

        self.assertEqual(
            set(result),
            {"id", "name", "phone", "address", "city", "google_rating", "in_crm"},
        )
        self.assertEqual(result["phone"], "(19) 99999-0000")

    @patch(
        "app.api.leads.research_lead",
        new_callable=AsyncMock,
        return_value={
            "diretor": "Ana Silva",
            "cargo": "Sócia",
            "confianca_nome": "alta",
            "diretor_planilha": "Ana Silva (Sócia)",
            "telefone_planilha": "(11) 98888-0000 [direto] / (11) 3000-0000 (central)",
            "telefone_diretor": {"numero": "(11) 98888-0000"},
            "outros_telefones": [{"numero": "(11) 3000-0000", "tipo": "central"}],
            "etapas_feitas": ["B1"],
        },
    )
    def test_campaign_excel_includes_researched_contact_data(self, research_lead_mock):
        session = FakeSession()
        response = asyncio.run(export_leads_excel("campaign-id", session, self.user))

        async def read_response():
            chunks = [chunk async for chunk in response.body_iterator]
            return b"".join(chunk for chunk in chunks if isinstance(chunk, bytes))

        workbook_bytes = asyncio.run(read_response())
        workbook = load_workbook(io.BytesIO(workbook_bytes))
        worksheet = workbook.active

        self.assertEqual(
            response.media_type,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertEqual(
            response.headers["content-disposition"],
            "attachment; filename=leads_campaign-id.xlsx",
        )
        self.assertEqual(
            [cell.value for cell in worksheet[1]],
            [
                "Nome",
                "Endereço",
                "Avaliação Google",
                "Diretor",
                "Telefone",
            ],
        )
        self.assertTrue(all(cell.font.bold for cell in worksheet[1]))
        self.assertEqual(worksheet["A1"].fill.fgColor.rgb, "0016324F")
        self.assertEqual(worksheet["A2"].value, "Clínica Exemplo")
        self.assertEqual(worksheet["B2"].value, 'Rua Central, 100; "Centro", Campinas, SP')
        self.assertEqual(worksheet["C2"].value, 4.7)
        self.assertEqual(worksheet["D2"].value, "Ana Silva (Sócia)")
        self.assertEqual(
            worksheet["E2"].value,
            "(11) 98888-0000 [direto] / (11) 3000-0000 (central) / (19) 99999-0000 [Google Maps]",
        )
        self.assertEqual(worksheet["D2"].comment.text, "Pesquisa parcial: etapas não confirmadas A1")
        self.assertEqual(worksheet.column_dimensions["B"].width, 52)
        self.assertTrue(worksheet["B2"].alignment.wrap_text)
        self.assertEqual(worksheet.freeze_panes, "A2")
        self.assertEqual(worksheet.auto_filter.ref, "A1:E2")
        research_lead_mock.assert_awaited_once_with("lead-1", session, self.user)

    @patch("app.api.leads.research_lead", new_callable=AsyncMock)
    def test_campaign_excel_without_analysis_exports_raw_lead_data(self, research_lead_mock):
        session = FakeSession([
            SimpleNamespace(
                id="lead-1",
                name="Clínica Exemplo",
                category="Odontologia",
                address="Rua Central, Campinas",
                city="Campinas",
                phone="(19) 99999-0000",
                website="https://example.com",
                google_rating=4.7,
            )
        ])
        response = asyncio.run(
            export_leads_excel("campaign-id", session, self.user, include_analysis=False)
        )

        async def read_response():
            chunks = [chunk async for chunk in response.body_iterator]
            return b"".join(chunk for chunk in chunks if isinstance(chunk, bytes))

        workbook = load_workbook(io.BytesIO(asyncio.run(read_response())))
        worksheet = workbook.active

        self.assertEqual(
            [cell.value for cell in worksheet[1]],
            ["Nome", "Categoria", "Endereço", "Cidade", "Telefone", "Site", "Avaliação Google"],
        )
        self.assertEqual(
            [cell.value for cell in worksheet[2]],
            [
                "Clínica Exemplo",
                "Odontologia",
                "Rua Central, Campinas",
                "Campinas",
                "(19) 99999-0000",
                "https://example.com",
                4.7,
            ],
        )
        research_lead_mock.assert_not_awaited()

    @patch("app.api.leads.asyncio.sleep", new_callable=AsyncMock)
    @patch("app.api.leads.research_lead", new_callable=AsyncMock)
    def test_campaign_excel_researches_leads_sequentially_with_an_interval(
        self,
        research_lead_mock,
        sleep_mock,
    ):
        research_lead_mock.side_effect = [
            {
                "diretor": "Ana",
                "cargo": "Diretor",
                "telefone_diretor": {"numero": "(11) 99999-0000"},
                "outros_telefones": [
                    {"numero": "(11) 3000-0000", "tipo": "central"},
                ],
                "etapas_feitas": ["A1", "B1"],
            },
            HTTPException(
                status_code=502,
                detail={"message": "Claude não confirmou as etapas obrigatórias A1 e B1."},
            ),
        ]
        session = FakeSession([
            SimpleNamespace(id="lead-1", name="Empresa A", address="", phone="", google_rating=None),
            SimpleNamespace(id="lead-2", name="Empresa B", address="", phone="", google_rating=None),
        ])

        response = asyncio.run(export_leads_excel("campaign-id", session, CampaignWorkerTests.user))

        self.assertEqual(
            research_lead_mock.await_args_list,
            [
                call("lead-1", session, CampaignWorkerTests.user),
                call("lead-2", session, CampaignWorkerTests.user),
            ],
        )
        sleep_mock.assert_awaited_once_with(COMPANY_RESEARCH_REQUEST_INTERVAL_SECONDS)

        async def read_response():
            chunks = [chunk async for chunk in response.body_iterator]
            return b"".join(chunk for chunk in chunks if isinstance(chunk, bytes))

        workbook = load_workbook(io.BytesIO(asyncio.run(read_response())))
        worksheet = workbook.active
        self.assertEqual(worksheet["D2"].value, "Ana (Diretor)")
        self.assertEqual(
            worksheet["E2"].value,
            "(11) 99999-0000 / (11) 3000-0000 (central)",
        )
        self.assertEqual(worksheet["A3"].value, "Empresa B")
        self.assertEqual(worksheet["D3"].comment.text, "Falha na pesquisa: Claude não confirmou as etapas obrigatórias A1 e B1.")


if __name__ == "__main__":
    unittest.main()
