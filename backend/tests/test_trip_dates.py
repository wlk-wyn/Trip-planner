"""New planning dates are checked before quota use; replay remains idempotent."""
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from app.api.routes import saved_trips, trip
from app.models.schemas import TripRequest
from app.services.trip_dates import validate_new_trip_dates
from app.services.trip_repository import TripRepository
from app.services.request_gate import protect_request
from app.services import planning_runs as jobs
from test_travel_agent import REQUEST


class TripDateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.repo=TripRepository(Path(self.temp.name)/'trips.sqlite3')
        self.app=FastAPI()
        self.app.include_router(saved_trips.router,prefix='/api')
        self.app.include_router(trip.router,prefix='/api')
        self.app.dependency_overrides[saved_trips.repository]=lambda:self.repo
        self.app.dependency_overrides[protect_request]=lambda:None
        self.owner=str(uuid4())
        self.clock=patch('app.services.trip_dates.planning_today',return_value=date(2026,11,3))
        self.today=self.clock.start()

    async def asyncTearDown(self):
        self.clock.stop()
        self.temp.cleanup()

    def request(self, **updates):
        return REQUEST.model_copy(update={'start_date':'2026-11-03','end_date':'2026-11-03',**updates})

    def test_date_rules_are_strict_and_allow_today_and_leap_year(self):
        validate_new_trip_dates(self.request())
        validate_new_trip_dates(self.request(start_date='2028-02-28',end_date='2028-03-01',travel_days=3))
        for updates in ({'start_date':'2026-02-30'},{'start_date':'20261103'},
                        {'start_date':'2026-11-02'},{'end_date':'2026-11-02'},
                        {'end_date':'2026-12-03'},{'end_date':'2026-11-04'}):
            with self.subTest(updates=updates),self.assertRaises(ValueError):
                validate_new_trip_dates(self.request(**updates))
        # Request models remain usable when reading/editing historical records.
        self.assertEqual(TripRequest.model_validate(REQUEST.model_dump()).start_date,REQUEST.start_date)

    async def test_invalid_dates_never_enqueue_or_invoke_model_on_either_public_entry(self):
        with patch.object(jobs,'launch') as launch, patch.object(trip,'get_travel_agent') as agent:
            async with AsyncClient(transport=ASGITransport(app=self.app),base_url='http://test',headers={'X-Trip-Owner':self.owner}) as client:
                for updates in ({'start_date':'2026-11-02'},{'end_date':'2026-11-02'},
                                {'end_date':'2026-11-04'},{'start_date':'2026-02-30'}):
                    request=self.request(**updates).model_dump(mode='json')
                    for path,body in (('/api/trips/plan-runs',{'request':request,'request_id':str(uuid4())}),('/api/trip/plan',request)):
                        response=await client.post(path,json=body)
                        self.assertEqual(response.status_code,422,response.text)
        launch.assert_not_called()
        agent.assert_not_called()
        with self.repo.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM planning_runs').fetchone()[0],0)

    async def test_identical_request_can_reconnect_after_midnight_but_new_old_dated_request_cannot(self):
        body={'request':self.request().model_dump(mode='json'),'request_id':str(uuid4())}
        with patch.object(jobs,'launch'):
            async with AsyncClient(transport=ASGITransport(app=self.app),base_url='http://test',headers={'X-Trip-Owner':self.owner}) as client:
                first=await client.post('/api/trips/plan-runs',json=body)
                self.assertEqual(first.status_code,202,first.text)
                self.today.return_value=date(2026,11,4)
                replay=await client.post('/api/trips/plan-runs',json=body)
                self.assertEqual(replay.status_code,202,replay.text)
                self.assertEqual(first.json()['id'],replay.json()['id'])
                fresh=await client.post('/api/trips/plan-runs',json={**body,'request_id':str(uuid4())})
                self.assertEqual(fresh.status_code,422)
                other=await client.post('/api/trips/plan-runs',json=body,headers={'X-Trip-Owner':str(uuid4())})
                self.assertEqual(other.status_code,422)
        with self.repo.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM planning_runs').fetchone()[0],1)
