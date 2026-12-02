import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import GooglePlacesQuotaExceededException
from app.db.database import Base
from app.integrations.base import BaseHTTPClient
from app.integrations.google_places import GooglePlacesIntegration
from app.models.lead import LeadSearchParams
from app.services import google_places_quota


class GooglePlacesQuotaTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine)
        self.session_local_patcher = patch.object(
            google_places_quota,
            "SessionLocal",
            self.session_factory,
        )
        self.session_local_patcher.start()
        self.month_patcher = patch.object(google_places_quota, "_current_month", return_value="2026-12")
        self.month_patcher.start()
        self.limit_patcher = patch.object(google_places_quota, "MONTHLY_REQUEST_LIMIT", 5)
        self.limit_patcher.start()
        self.warning_patcher = patch.object(google_places_quota, "WARNING_THRESHOLD_PERCENT", 80)
        self.warning_patcher.start()

    def tearDown(self):
        self.warning_patcher.stop()
        self.limit_patcher.stop()
        self.month_patcher.stop()
        self.session_local_patcher.stop()
        self.engine.dispose()

    def test_quota_warns_at_threshold_and_blocks_above_monthly_limit(self):
        for _ in range(3):
            google_places_quota.reserve_google_places_request()

        with self.assertLogs("app.services.google_places_quota", level="WARNING") as logs:
            self.assertEqual(google_places_quota.reserve_google_places_request(), 4)
        self.assertIn("80%", logs.output[0])

        self.assertEqual(google_places_quota.reserve_google_places_request(), 5)
        with self.assertRaises(GooglePlacesQuotaExceededException):
            google_places_quota.reserve_google_places_request()

        db = self.session_factory()
        try:
            usage = google_places_quota.get_google_places_usage(db)
        finally:
            db.close()
        self.assertEqual(usage["requests_used"], 5)
        self.assertEqual(usage["requests_remaining"], 0)
        self.assertEqual(usage["status"], "exhausted")

    def test_google_places_request_reserves_before_sending(self):
        integration = GooglePlacesIntegration(api_key="test-key")
        request = AsyncMock(return_value={"places": []})

        async def run_request():
            with patch("app.integrations.google_places.reserve_google_places_request") as reserve, patch.object(
                BaseHTTPClient,
                "_request",
                new=request,
            ):
                await integration._request("POST", "/places:searchText", json_data={"pageSize": 1})
                reserve.assert_called_once_with()

        asyncio.run(run_request())
        request.assert_awaited_once()

    def test_exhausted_quota_does_not_fall_back_to_scraping(self):
        integration = GooglePlacesIntegration(api_key="test-key")
        exhausted = GooglePlacesQuotaExceededException(1000, "2026-12")

        async def run_search():
            with patch(
                "app.integrations.google_places.reserve_google_places_request",
                side_effect=exhausted,
            ), patch.object(
                BaseHTTPClient,
                "_request",
                new_callable=AsyncMock,
            ) as request, patch.object(
                integration,
                "_search_with_google_scraper",
                new_callable=AsyncMock,
            ) as scraper:
                with self.assertRaises(GooglePlacesQuotaExceededException):
                    await integration.search_leads(
                        LeadSearchParams(
                            keyword="dentista",
                            location="São Paulo",
                        )
                    )
                request.assert_not_awaited()
                scraper.assert_not_awaited()

        asyncio.run(run_search())


if __name__ == "__main__":
    unittest.main()
