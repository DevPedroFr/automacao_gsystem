import asyncio
import io
import unittest
from types import SimpleNamespace

from openpyxl import load_workbook

from app.api.leads import (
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

    def test_campaign_lead_response_includes_public_phone(self):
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

    def test_campaign_excel_exports_raw_lead_data(self):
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
        response = export_leads_excel("campaign-id", session, self.user)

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
        self.assertEqual(
            response.media_type,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertEqual(
            response.headers["content-disposition"],
            "attachment; filename=leads_campaign-id.xlsx",
        )


if __name__ == "__main__":
    unittest.main()
