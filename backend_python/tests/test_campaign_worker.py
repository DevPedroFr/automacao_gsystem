import asyncio
import io
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.leads import (
    _campaign_lead_to_dict,
    export_leads_excel,
)
from app.core.auth import AuthenticatedUser
from app.db.database import Base
from app.db.models import Campaign, Lead
from app.workers.campaign_worker import _process_single_lead, process_campaign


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

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_campaign_lead_keeps_only_basic_google_data(self):
        place_lead = SimpleNamespace(
            place_id="ChIJ123",
            name="Clínica Exemplo",
            formatted_address="Rua Central, 100, Campinas, SP",
            rating=4.7,
            user_rating_count=83,
        )

        lead = _process_single_lead(place_lead, "campaign-id", "google_places")

        self.assertEqual(lead.name, "Clínica Exemplo")
        self.assertEqual(lead.place_id, "ChIJ123")
        self.assertEqual(lead.address, place_lead.formatted_address)
        self.assertEqual(lead.city, "Campinas")
        self.assertEqual(lead.google_rating, 4.7)
        self.assertEqual(lead.google_reviews_count, 83)
        self.assertIsNone(lead.phone)
        self.assertIsNone(lead.website)
        self.assertEqual(lead.source_provider, "google_places")

    def test_new_campaign_skips_companies_already_found_at_same_location(self):
        self.session.add_all([
            Campaign(
                id="old-campaign",
                niche="dentistas",
                location="São Paulo, SP",
                tenant_id="g_system",
                status="completed",
            ),
            Campaign(
                id="new-campaign",
                niche="clínicas",
                location="sao paulo sp",
                tenant_id="g_system",
                status="processing",
            ),
            Lead(
                id="old-lead",
                campaign_id="old-campaign",
                tenant_id="g_system",
                place_id="ChIJ-existing",
                name="Clínica Antiga",
                address="Rua Central, 100, São Paulo, SP",
            ),
            Lead(
                id="legacy-lead",
                campaign_id="old-campaign",
                tenant_id="g_system",
                name="Consultório Exemplo",
                address="Av. Paulista, 200, São Paulo, SP",
            ),
        ])
        self.session.commit()

        class FakeLeadService:
            async def find_leads(self, keyword, location):
                return [
                    SimpleNamespace(
                        place_id="ChIJ-existing",
                        name="Clínica com nome atualizado",
                        formatted_address="Outro endereço",
                        rating=4.5,
                        user_rating_count=12,
                    ),
                    SimpleNamespace(
                        place_id="mock-1",
                        name="Consultorio Exemplo",
                        formatted_address="Av Paulista 200 Sao Paulo SP",
                        rating=4.2,
                        user_rating_count=8,
                    ),
                    SimpleNamespace(
                        place_id="ChIJ-new",
                        name="Nova Clínica",
                        formatted_address="Rua Nova, 300, São Paulo, SP",
                        rating=4.8,
                        user_rating_count=20,
                    ),
                ]

        with patch("app.workers.campaign_worker.LeadService", return_value=FakeLeadService()):
            asyncio.run(process_campaign(
                "new-campaign",
                "clínicas",
                "sao paulo sp",
                self.session,
            ))

        new_campaign_leads = (
            self.session.query(Lead)
            .filter(Lead.campaign_id == "new-campaign")
            .all()
        )
        self.assertEqual([lead.name for lead in new_campaign_leads], ["Nova Clínica"])
        self.assertEqual(new_campaign_leads[0].place_id, "ChIJ-new")

    def test_new_campaign_skips_place_id_collected_at_another_location(self):
        self.session.add_all([
            Campaign(
                id="old-campaign",
                niche="dentistas",
                location="Campinas, SP",
                tenant_id="g_system",
                status="completed",
            ),
            Campaign(
                id="new-campaign",
                niche="dentistas",
                location="São Paulo, SP",
                tenant_id="g_system",
                status="processing",
            ),
            Lead(
                id="old-lead",
                campaign_id="old-campaign",
                tenant_id="g_system",
                place_id="ChIJ-already-collected",
                name="Empresa antiga",
                address="Rua Central, Campinas, SP",
            ),
        ])
        self.session.commit()

        class FakeLeadService:
            async def find_leads(self, keyword, location):
                return [
                    SimpleNamespace(
                        place_id="ChIJ-already-collected",
                        name="Empresa com nome atualizado",
                        formatted_address="Av. Paulista, São Paulo, SP",
                        rating=4.5,
                        user_rating_count=12,
                    )
                ]

        with patch("app.workers.campaign_worker.LeadService", return_value=FakeLeadService()):
            asyncio.run(process_campaign(
                "new-campaign",
                "dentistas",
                "São Paulo, SP",
                self.session,
            ))

        self.assertEqual(
            self.session.query(Lead)
            .filter(Lead.campaign_id == "new-campaign")
            .count(),
            0,
        )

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
