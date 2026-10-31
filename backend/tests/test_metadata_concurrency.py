"""Identical map metadata requests share work, not mutable data or cancellation."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from app.services import amap_rest as amap


REGION = {'districts': [{'name': '杭州市', 'adcode': '330100', 'level': 'city'}]}
ADDRESS = {'geocodes': [{'location': '120.15,30.24', 'level': '门牌号', 'city': '杭州市', 'adcode': '330100'}]}


async def joined(count):
    async with asyncio.timeout(2):
        while sum(entry.waiters for entry in amap._metadata_queries.values()) != count:
            await asyncio.sleep(0)


class MetadataConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Cache writes use OrderedDict eviction, so retain that interface.
        from collections import OrderedDict
        self.caches = [patch.object(amap, name, OrderedDict()) for name in ('_region_cache', '_geocode_cache')]
        for cache in self.caches:
            cache.start()

    async def asyncTearDown(self):
        tasks = list(amap._metadata_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        amap._metadata_queries.clear()
        amap._metadata_tasks.clear()
        for cache in self.caches:
            cache.stop()

    async def test_region_burst_spends_one_request_and_returns_isolated_copies(self):
        release = asyncio.Event()

        async def provider(*args):
            await release.wait()
            return REGION

        with patch.object(amap, '_get_json', side_effect=provider) as fetch:
            tasks = [asyncio.create_task(amap.resolve_region(' 杭州 ')) for _ in range(8)]
            await joined(8)
            release.set()
            results = await asyncio.gather(*tasks)
            self.assertEqual(fetch.await_count, 1)
            results[0]['adcode'] = 'changed'
            self.assertEqual(results[1]['adcode'], '330100')
            self.assertEqual((await amap.resolve_region('杭州'))['adcode'], '330100')
            self.assertEqual(fetch.await_count, 1)

    async def test_address_burst_shares_lookup_but_not_city_scope(self):
        release = asyncio.Event()

        async def provider(*args):
            await release.wait()
            return ADDRESS

        with patch.object(amap, '_get_json', side_effect=provider) as fetch:
            tasks = [asyncio.create_task(amap.geocode_address('南山路89号', '杭州')) for _ in range(4)]
            tasks.append(asyncio.create_task(amap.geocode_address('南山路89号', '其他城市')))
            await joined(5)
            release.set()
            results = await asyncio.gather(*tasks)
            self.assertEqual(fetch.await_count, 2)
            results[0]['longitude'] = 0
            self.assertEqual(results[1]['longitude'], 120.15)
            self.assertEqual((await amap.geocode_address('南山路89号', '杭州'))['longitude'], 120.15)

    async def test_one_cancelled_waiter_does_not_cancel_other_itinerary(self):
        release = asyncio.Event()

        async def provider(*args):
            await release.wait()
            return REGION

        with patch.object(amap, '_get_json', side_effect=provider) as fetch:
            first = asyncio.create_task(amap.resolve_region('杭州'))
            second = asyncio.create_task(amap.resolve_region('杭州'))
            await joined(2)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            self.assertFalse(second.done())
            release.set()
            self.assertEqual((await second)['adcode'], '330100')
            self.assertEqual(fetch.await_count, 1)

    async def test_last_waiter_leaving_cancels_abandoned_provider_work(self):
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def provider(*args):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch.object(amap, '_get_json', side_effect=provider):
            task = asyncio.create_task(amap.geocode_address('南山路89号', '杭州'))
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(cancelled.wait(), 2)
            self.assertFalse(amap._metadata_queries)
            self.assertFalse(amap._geocode_cache)

    async def test_invalid_shared_result_is_not_cached_and_can_retry(self):
        release = asyncio.Event()

        async def invalid(*args):
            await release.wait()
            return {'geocodes': [{'location': '120.15,30.24', 'level': '城市'}]}

        with patch.object(amap, '_get_json', side_effect=invalid) as fetch:
            tasks = [asyncio.create_task(amap.geocode_address('模糊地址', '杭州')) for _ in range(2)]
            await joined(2)
            release.set()
            results = await asyncio.gather(*tasks, return_exceptions=True)
            self.assertTrue(all(isinstance(result, amap.AMapServiceError) and result.code == 'coarse_address' for result in results))
            self.assertFalse(amap._geocode_cache)
            fetch.side_effect = None
            fetch.return_value = ADDRESS
            self.assertEqual((await amap.geocode_address('模糊地址', '杭州'))['longitude'], 120.15)
            self.assertEqual(fetch.await_count, 2)

    async def test_shutdown_cancels_metadata_and_numeric_regions_need_no_http(self):
        entered = asyncio.Event()

        async def provider(*args):
            entered.set()
            await asyncio.Event().wait()

        with patch.object(amap, '_get_json', side_effect=provider) as fetch, patch.object(amap, '_client', None):
            self.assertEqual((await amap.resolve_region('330100'))['adcode'], '330100')
            fetch.assert_not_awaited()
            task = asyncio.create_task(amap.resolve_region('杭州'))
            await asyncio.wait_for(entered.wait(), 2)
            await amap.close_client()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertFalse(amap._metadata_queries)
            self.assertFalse(amap._metadata_tasks)

    async def test_expired_region_cache_is_not_reused(self):
        amap._region_cache['杭州'] = (time.monotonic() - amap.POI_CACHE_TTL - 1, {'adcode': 'old'})
        with patch.object(amap, '_get_json', new=AsyncMock(return_value=REGION)) as fetch:
            self.assertEqual((await amap.resolve_region('杭州'))['adcode'], '330100')
            fetch.assert_awaited_once()
