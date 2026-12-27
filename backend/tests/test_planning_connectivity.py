import json
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

import httpx
from langchain_core.messages import AIMessage

from app.services import amap_rest as amap
from test_travel_agent import REQUEST, POI, PLAN, FakeModel, make_agent


def queries(*words):
    return AIMessage(content="", tool_calls=[
        {"name": "search_attractions", "args": {"keyword": word}, "id": f"call-{word}"}
        for word in words
    ])


class PlanningConnectivityTests(unittest.IsolatedAsyncioTestCase):
    async def test_outage_stops_without_reprompting(self):
        model = FakeModel([queries("公园", "博物馆")])
        search = AsyncMock(side_effect=amap.AMapServiceError("network", "连接失败", True))
        with patch("app.agents.travel_agent.search_pois", search):
            with self.assertRaisesRegex(amap.AMapServiceError, "代理"):
                await make_agent(model).run(REQUEST)
        self.assertEqual(model.calls, 1)

    async def test_partial_or_prior_success_still_produces_plan(self):
        async def search(city, keyword, limit):
            if keyword == "公园":
                raise amap.AMapServiceError("timeout", "超时", True)
            return [POI]
        for rounds in ([queries("公园", "博物馆")], [queries("博物馆"), queries("公园")]):
            model = FakeModel([*rounds, AIMessage(content=json.dumps({"changed": True, "reply": "完成", "plan": PLAN}))])
            with patch("app.agents.travel_agent.search_pois", search):
                result, _, changed, _ = await make_agent(model).run(REQUEST)
            self.assertFalse(changed)  # New trips are not revisions.
            self.assertEqual(result.days[0].attractions[0].name, POI["name"])

    async def test_only_text_search_shortens_network_retries(self):
        for path, attempts in [("place/text", 2), ("direction/walking", 3)]:
            client = AsyncMock()
            client.get.side_effect = httpx.ConnectTimeout("timeout")
            with (patch.object(amap, "get_settings", return_value=SimpleNamespace(amap_api_key="test")),
                  patch.object(amap, "_shared_client", return_value=client),
                  patch.object(amap, "_pace_poi_request", new=AsyncMock()),
                  patch.object(amap, "_pace_route_request", new=AsyncMock()),
                  patch.object(amap.asyncio, "sleep", new=AsyncMock())):
                with self.assertRaises(amap.AMapServiceError):
                    await amap._get_json(path, {})
            self.assertEqual(client.get.await_count, attempts)
