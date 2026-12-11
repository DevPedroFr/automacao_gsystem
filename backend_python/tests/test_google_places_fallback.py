import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.integrations.google_places import GooglePlacesIntegration
from app.models.lead import LeadResult, LeadSearchParams
from app.services.lead_service import LeadService


class GooglePlacesFallbackTests(unittest.TestCase):
    def test_default_search_limit_is_30(self):
        params = LeadSearchParams(keyword="rastreador", location="São Paulo")

        self.assertEqual(params.max_results, 30)

    def test_search_limit_cannot_exceed_30(self):
        with self.assertRaises(ValueError):
            LeadSearchParams(keyword="rastreador", location="São Paulo", max_results=31)

    def test_lead_service_caps_provider_results_at_requested_limit(self):
        class FakeProvider:
            async def search_leads(self, params):
                return [
                    LeadResult(place_id=f"place-{index}", name=f"Empresa {index}")
                    for index in range(40)
                ]

        results = asyncio.run(
            LeadService(provider=FakeProvider()).find_leads(
                keyword="rastreador",
                location="São Paulo",
            )
        )

        self.assertEqual(len(results), 30)

    def test_search_leads_paginates_google_results_up_to_30(self):
        integration = GooglePlacesIntegration(api_key="fake-key")

        def place(index):
            return {
                "id": f"place-{index}",
                "displayName": {"text": f"Empresa {index}"},
                "formattedAddress": f"Rua {index}, São Paulo",
            }

        pages = [
            {"places": [place(index) for index in range(1, 21)], "nextPageToken": "page-2"},
            {"places": [place(index) for index in range(21, 41)], "nextPageToken": "page-3"},
            {"places": [place(index) for index in range(41, 61)]},
        ]
        request = AsyncMock(side_effect=pages)

        with patch.object(integration, "_request", new=request):
            results = asyncio.run(integration.search_leads(
                LeadSearchParams(keyword="rastreador", location="São Paulo"),
            ))

        self.assertEqual(len(results), 30)
        self.assertEqual([result.name for result in results[:2]], ["Empresa 1", "Empresa 2"])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(
            [call.kwargs["json_data"]["pageSize"] for call in request.call_args_list],
            [20, 10],
        )
        self.assertNotIn("pageToken", request.call_args_list[0].kwargs["json_data"])
        self.assertEqual(request.call_args_list[1].kwargs["json_data"]["pageToken"], "page-2")
        self.assertIn("nextPageToken", request.call_args_list[0].kwargs["headers"]["X-Goog-FieldMask"])

    def test_search_leads_stops_at_requested_result_count_mid_page(self):
        integration = GooglePlacesIntegration(api_key="fake-key")
        first_page = {
            "places": [
                {"id": f"place-{index}", "displayName": {"text": f"Empresa {index}"}}
                for index in range(1, 21)
            ],
            "nextPageToken": "page-2",
        }
        second_page = {
            "places": [
                {"id": f"place-{index}", "displayName": {"text": f"Empresa {index}"}}
                for index in range(21, 41)
            ],
            "nextPageToken": "page-3",
        }
        request = AsyncMock(side_effect=[first_page, second_page])

        with patch.object(integration, "_request", new=request):
            results = asyncio.run(integration.search_leads(
                LeadSearchParams(keyword="rastreador", location="São Paulo", max_results=25),
            ))

        self.assertEqual(len(results), 25)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].kwargs["json_data"]["pageSize"], 5)

    def test_search_leads_falls_back_to_scraper_when_api_fails(self):
        integration = GooglePlacesIntegration(api_key="fake-key")
        params = LeadSearchParams(keyword="dentista", location="São Paulo", max_results=3)
        fallback_result = [
            LeadResult(
                place_id="scraped-1",
                name="Dentista Exemplo",
                formatted_address="Rua Exemplo, 123, São Paulo",
                website_uri="https://dentistaexemplo.com.br",
            )
        ]

        with patch.object(
            integration,
            "_request",
            new=AsyncMock(side_effect=Exception("api unavailable")),
        ), patch.object(
            integration,
            "_search_with_google_scraper",
            new=AsyncMock(return_value=fallback_result),
        ):
            result = asyncio.run(integration.search_leads(params))

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].name, "Dentista Exemplo")
        self.assertEqual(result[0].website_uri, "https://dentistaexemplo.com.br")

    def test_search_leads_returns_empty_when_no_results_found(self):
        integration = GooglePlacesIntegration(api_key="fake-key")
        params = LeadSearchParams(keyword="clinica odontológica", location="Mogi das Cruzes", max_results=1)

        with patch.object(
            integration,
            "_request",
            new=AsyncMock(side_effect=Exception("api unavailable")),
        ), patch.object(
            integration,
            "_search_with_google_scraper",
            new=AsyncMock(return_value=[]),
        ):
            result = asyncio.run(integration.search_leads(params))

        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
