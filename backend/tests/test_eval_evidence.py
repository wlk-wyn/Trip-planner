"""Evaluation identity and share summaries must not fabricate provenance or leak raw data."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from datetime import date, timedelta

from eval.observation_context import capture_context, finish_context, source_digest
from eval.share_evidence import PUBLIC_CASES, summarize, main


def public_row():
    case=json.loads(PUBLIC_CASES.read_text(encoding='utf-8'))[1]
    request={key:case[key] for key in ('city','start_date','transportation','accommodation','preferences','party_size','room_count','budget_mode')}
    request.update(travel_days=case['days'],free_text_input=case['free_text'],
                   end_date=(date.fromisoformat(case['start_date'])+timedelta(days=case['days']-1)).isoformat())
    return {'id':case['id'],'status':'completed','seconds':12.95,'model_calls':3,
            'prompt_tokens':None,'completion_tokens':0,'schedule_passed':True,'reference_checks_passed':False,
            'case_request':request,'case_expect':case['expect'],
            'plan_snapshot':{'private':'do-not-export'},'issues':['do-not-export'],
            'provider_events':{'amap_poi_http_attempts':5,'private_counter_do-not-export':1}}


class ContextTests(unittest.TestCase):
    def test_source_digest_ignores_env_runtime_data_and_line_endings_but_detects_code(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'backend/app').mkdir(parents=True)
            (root/'backend/eval/results').mkdir(parents=True)
            source=root/'backend/app/main.py'
            source.write_bytes(b'x=1\n')
            first=source_digest(root)
            source.write_bytes(b'x=1\r\n')
            (root/'.env').write_text('PRIVATE_KEY=do-not-export')
            (root/'backend/eval/results/private.json').write_text('do-not-export')
            self.assertEqual(source_digest(root),first)
            source.write_bytes(b'x=2\n')
            self.assertNotEqual(source_digest(root)['sha256'],first['sha256'])

    def test_context_keeps_missing_git_unknown_and_flags_changes_during_run(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'backend/app').mkdir(parents=True)
            source=root/'backend/app/main.py';source.write_text('x=1')
            cases=root/'cases.json';cases.write_text('[]')
            with patch('eval.observation_context._git',return_value=None),patch.dict(os.environ,{'LLM_API_KEY':'private-key','LLM_BASE_URL':'https://private.invalid','LLM_MODEL_ID':'private-model'}):
                context=capture_context(cases,root=root)
            serialized=json.dumps(context)
            self.assertNotIn('private-key',serialized);self.assertNotIn('private.invalid',serialized)
            self.assertEqual(context['model_environment_value'],'private-model')  # private reports only
            self.assertIsNone(context['git_revision']);self.assertIsNone(context['source_dirty'])
            self.assertIsNone(context['source_matches_at_finish'])
            source.write_text('x=2')
            finish_context(context,root=root)
            self.assertFalse(context['source_matches_at_finish'])
            self.assertIsNotNone(context['finished_at'])


class ShareTests(unittest.TestCase):
    def test_meal_repair_exports_only_numeric_reason_counters(self):
        row=public_row()
        row['provider_events'].update(meal_repair_search_contexts=1,meal_repair_reason_hours=1,
                                      meal_repair_accepted=1,private_restaurant='do-not-export')
        observation=self.export(row)['sources'][0]['observations'][0]
        self.assertEqual(observation['provider_events']['meal_repair_reason_hours'],1)
        self.assertEqual(observation['provider_events']['meal_repair_accepted'],1)
        self.assertNotIn('do-not-export',json.dumps(observation))
    def test_prefetch_numeric_event_is_shared_without_unknown_events(self):
        row = public_row()
        row['provider_events'].update(agent_prefetch_batches=1, private_prefetch_text='do-not-export')
        result = self.export(row)
        observation = result['sources'][0]['observations'][0]
        self.assertEqual(observation['planning_events'], {'agent_prefetch_batches': 1})
        self.assertNotIn('do-not-export', json.dumps(result))

    def test_metadata_join_counter_is_public_but_query_text_is_not(self):
        row = public_row()
        row['provider_events'].update(amap_metadata_shared_joins=7, private_address='do-not-export')
        observation = self.export(row)['sources'][0]['observations'][0]
        self.assertEqual(observation['provider_events'], {'amap_poi_http_attempts': 5, 'amap_metadata_shared_joins': 7})
        self.assertNotIn('do-not-export', json.dumps(observation))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.source=Path(self.temp.name)/'private-client@example.org.json'

    def export(self,row=None,context=None,**kwargs):
        self.source.write_text(json.dumps({'rows':[row or public_row()],'observation_context':context,
                                          'configured_limits':{'route_qps':1,'planning_max_running':2,'private':'do-not-export'}}),encoding='utf-8')
        return summarize([self.source],**kwargs)

    def test_only_public_numeric_evidence_survives_and_missing_usage_stays_unknown(self):
        result=self.export()
        value=json.dumps(result)
        self.assertNotIn('do-not-export',value)
        self.assertNotIn('private-client',value)
        observation=result['sources'][0]['observations'][0]
        self.assertIsNone(observation['context'])  # historical context is not backfilled
        self.assertIsNone(observation['measurements']['prompt_tokens'])
        self.assertEqual(observation['measurements']['completion_tokens'],0)
        self.assertFalse(observation['checks']['reference_checks_passed'])
        self.assertTrue(observation['checks']['schedule_passed'])
        self.assertEqual(observation['provider_events'],{'amap_poi_http_attempts':5})
        self.assertEqual(result['sources'][0]['configured_limits']['route_qps'],1)
        self.assertIsNone(result['sources'][0]['configured_limits']['poi_qps'])

    def test_private_context_fields_and_custom_model_names_are_dropped(self):
        context={'schema_version':1,'git_revision':'a'*40,'source_dirty':True,'backend_source':{'sha256':'b'*64},
                 'model_environment_value':'do-not-export','endpoint':'do-not-export','credentials':'do-not-export',
                 'dependencies':{'openai':'2.38.0','unknown-package':'do-not-export'},
                 'runtime':{'python':'3.12.3','system':'Windows','user':'do-not-export'}}
        result=self.export(context=context)
        self.assertNotIn('do-not-export',json.dumps(result))
        public=result['sources'][0]['observations'][0]['context']
        self.assertEqual(public['git_revision'],'a'*40)
        self.assertFalse(public['model_identity_included'])

    def test_private_requests_cannot_borrow_a_public_case_id(self):
        for change in ({'free_text_input':'do-not-export'},{'reference_content':'do-not-export'},{'city':'private-city'}):
            row=public_row();row['case_request'].update(change)
            with self.subTest(change=tuple(change)),self.assertRaises(ValueError):self.export(row)

    def test_invalid_counts_booleans_and_nonfinite_values_are_rejected(self):
        for key,value in [('model_calls',True),('model_calls',1.5),('seconds',float('nan')),('seconds',float('inf')),('prompt_tokens','do-not-export')]:
            row=public_row();row[key]=value
            with self.subTest(key=key,value=str(value)),self.assertRaises(ValueError):self.export(row)

    def test_known_incomplete_usage_is_marked_and_duplicate_sources_are_rejected(self):
        result=self.export(incomplete_usage_sources=[self.source])
        self.assertEqual(result['sources'][0]['observations'][0]['usage_coverage'],'known_incomplete')
        with self.assertRaisesRegex(ValueError,'Duplicate'):summarize([self.source,self.source])

    def test_verified_route_fraction_is_preserved_and_invalid_fractions_are_rejected(self):
        row=public_row();row['routes']='4/6'
        result=self.export(row)
        self.assertEqual(result['sources'][0]['observations'][0]['routes'],{'verified':4,'total':6})
        for value in ('do-not-export','7/6',4):
            row['routes']=value
            with self.assertRaises(ValueError):self.export(row)

    def test_cli_does_not_overwrite_reviewed_evidence(self):
        self.export()
        output=Path(self.temp.name)/'reviewed.json';output.write_text('existing')
        with patch('sys.argv',['share_evidence','--source',str(self.source),'--output',str(output)]),self.assertRaises(FileExistsError):main()
        self.assertEqual(output.read_text(),'existing')


class DriverContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_driver_context_can_be_verified_offline_and_keeps_partial_failure(self):
        from eval import load_eval
        from app.services import planning_runs as jobs
        for fail in (False,True):
            with self.subTest(fail=fail),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);(root/'eval').mkdir()
                worker=AsyncMock(side_effect=RuntimeError('synthetic interruption')) if fail else AsyncMock(return_value=public_row())
                settings=SimpleNamespace(planning_max_running=2,amap_route_qps=1,amap_poi_qps=3,amap_metadata_qps=1)
                with patch.object(load_eval,'ROOT',root),patch.object(load_eval,'run_one',worker),patch.object(jobs,'get_settings',return_value=settings),patch.dict(os.environ,{'LLM_MODEL_ID':'synthetic-model'}):
                    if fail:
                        with self.assertRaises(RuntimeError):await load_eval.run(1,['demo-hz-parks-1d'],PUBLIC_CASES)
                    else:await load_eval.run(1,['demo-hz-parks-1d'],PUBLIC_CASES)
                report=json.loads(next((root/'eval/results').glob('load-*.json')).read_text(encoding='utf-8'))
                self.assertEqual(report['batch_completed'],not fail)
                self.assertIsNotNone(report['observation_context']['finished_at'])
                self.assertTrue(report['observation_context']['source_matches_at_finish'])
                self.assertEqual(worker.await_count,1)
