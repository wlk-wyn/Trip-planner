"""Keep actual model input prefixes and correct evolving application hints."""
import copy
import json
import unittest
from unittest.mock import AsyncMock, patch
from langchain_core.messages import AIMessage, ToolMessage

from app.agents.travel_agent import candidate_scope_context, _evidence
from test_attraction_candidates import ROOT, CHILD
from test_travel_agent import REQUEST, make_agent, FakeModel


class ScopeContextTests(unittest.IsolatedAsyncioTestCase):
    def test_twenty_pair_update_preserves_semantics_without_resending_all_pairs(self):
        from langchain_openai.chat_models.base import _convert_message_to_dict
        advice = {'observed_parent_pairs': [{'poi_id': f'child-{i}', 'parent_poi_id': 'parent', 'explicitly_requested': False} for i in range(20)],
                  'guidance': 'Keep user constraints and verify facts.'}
        first = candidate_scope_context([], advice)
        changed = copy.deepcopy(advice)
        changed['observed_parent_pairs'][-1]['explicitly_requested'] = True
        update = candidate_scope_context([first], changed)
        payload = json.loads(update.content[update.content.index('{'):])
        current = {(p['poi_id'], p['parent_poi_id']): p for p in advice['observed_parent_pairs']}
        for pair in payload['removed_pairs']:
            current.pop((pair['poi_id'], pair['parent_poi_id']))
        for pair in payload['added_or_updated_pairs']:
            current[(pair['poi_id'], pair['parent_poi_id'])] = pair
        self.assertEqual(list(current.values()), changed['observed_parent_pairs'])
        self.assertEqual(len(payload['added_or_updated_pairs']), 1)
        wire = _convert_message_to_dict(update)
        self.assertEqual(set(wire), {'role', 'content'})
        self.assertLess(len(wire['content']), len(first.content))

    def test_changes_only_send_new_or_removed_relationships_and_preserve_original(self):
        advice = {'observed_parent_pairs': [{'poi_id': 'child-a', 'parent_poi_id': 'parent', 'explicitly_requested': False},
                                            {'poi_id': 'child-b', 'parent_poi_id': 'parent', 'explicitly_requested': False}],
                  'guidance': 'Retain explicitly requested places.'}
        original = copy.deepcopy(advice)
        first = candidate_scope_context([], advice)
        self.assertIsNone(candidate_scope_context([first], copy.deepcopy(advice)))
        changed = copy.deepcopy(advice)
        changed['observed_parent_pairs'][1]['explicitly_requested'] = True
        update = candidate_scope_context([first], changed)
        payload = json.loads(update.content[update.content.index('{'):])
        self.assertEqual(payload['added_or_updated_pairs'], [changed['observed_parent_pairs'][1]])
        self.assertEqual(payload['removed_pairs'], [])
        self.assertNotIn('guidance', payload)
        self.assertEqual(advice, original)
        changed['observed_parent_pairs'][1]['explicitly_requested'] = False
        self.assertTrue(update.additional_kwargs['scope_snapshot']['observed_parent_pairs'][1]['explicitly_requested'])

    def test_withdrawal_parent_change_and_reappearance_do_not_reuse_old_claims(self):
        advice = {'observed_parent_pairs': [{'poi_id': 'child', 'parent_poi_id': 'old', 'explicitly_requested': False}], 'guidance': 'rule'}
        first = candidate_scope_context([], advice)
        changed = copy.deepcopy(advice)
        changed['observed_parent_pairs'][0]['parent_poi_id'] = 'new'
        update = candidate_scope_context([first], changed)
        payload = json.loads(update.content[update.content.index('{'):])
        self.assertEqual(payload['removed_pairs'], [{'poi_id': 'child', 'parent_poi_id': 'old'}])
        self.assertEqual(payload['added_or_updated_pairs'][0]['parent_poi_id'], 'new')
        cleared = candidate_scope_context([first, update], None)
        self.assertIn('不沿用以前', cleared.content)
        self.assertIsNone(candidate_scope_context([first, update, cleared], None))
        self.assertIsNone(candidate_scope_context([], None))
        self.assertIn('初稿前', candidate_scope_context([first, update, cleared], advice).content)

    async def test_actual_agent_preserves_input_prefix_and_full_tool_evidence_across_extra_search(self):
        class RecordingModel(FakeModel):
            def __init__(self, responses):
                super().__init__(responses)
                self.seen = []
            async def ainvoke(self, messages):
                self.seen.append(messages)
                return await super().ainvoke(messages)

        def search(keyword, identity):
            return AIMessage(content='', tool_calls=[{'name': 'search_attractions', 'args': {'keyword': keyword}, 'id': identity}])
        final = {'changed': True, 'reply': '完成', 'plan': {'days': [{'attractions': [{'poi_id': ROOT['poi_id'], 'visit_duration': 90, 'description': '参观'}], 'meals': []}]}}
        model = RecordingModel([search('园区', 'root'), search('养心殿', 'child'), search('园区', 'extra'), AIMessage(content=json.dumps(final))])
        request = REQUEST.model_copy(update={'city': '北京', 'free_text_input': '每天最多两个主体景点'})
        from app.services.observability import usage_scope
        with patch('app.agents.travel_agent.search_pois', new=AsyncMock(side_effect=[[ROOT], [CHILD], [ROOT]])), usage_scope() as usage:
            plan, *_ = await make_agent(model).run(request)
        self.assertEqual(usage['events']['candidate_scope_pairs_shown'], 2)
        previous, latest = model.seen[2], model.seen[3]
        from langchain_openai.chat_models.base import _convert_message_to_dict
        self.assertEqual([_convert_message_to_dict(m) for m in previous],
                         [_convert_message_to_dict(m) for m in latest[:len(previous)]])
        self.assertEqual([m.model_dump(exclude={'id'}) for m in previous],
                         [m.model_dump(exclude={'id'}) for m in latest[:len(previous)]])
        hints = [m for m in latest if m.additional_kwargs.get('application_context') == 'candidate_scope_v1']
        self.assertEqual(len(hints), 1)
        self.assertEqual(sum(isinstance(m, ToolMessage) for m in latest), 3)
        self.assertIn(CHILD['poi_id'], _evidence(latest, None)['by_id']['attractions'])
        self.assertEqual(plan.days[0].attractions[0].poi_id, ROOT['poi_id'])
