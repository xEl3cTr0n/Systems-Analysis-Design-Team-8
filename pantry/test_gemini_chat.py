"""Gemini provider, recipe chat and the ingredient-mode filter.

The Gemini SDK is mocked: these tests never call Google.
"""
import json
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from . import ai, chef, gemini
from .models import ConsentRecord, Ingredient, IngredientExclusion, PantryItem

GOOD = {
    'title': 'Egg fried rice', 'est_cook_minutes': 15, 'effort_level': 'low', 'cleanup_level': 'minimal',
    'ingredients': ['eggs', 'rice'], 'instructions': ['Cook rice.', 'Fry with eggs.'],
}


def fake_response(payload, finish='STOP', chunks=(), block_reason=None):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    candidate = SimpleNamespace(
        finish_reason=SimpleNamespace(name=finish),
        grounding_metadata=SimpleNamespace(grounding_chunks=[
            SimpleNamespace(web=SimpleNamespace(uri=u, title=t, domain=None)) for t, u in chunks
        ]),
    )
    return SimpleNamespace(
        text=text, candidates=[candidate],
        prompt_feedback=SimpleNamespace(block_reason=block_reason) if block_reason else None,
    )


class GeminiPatch:
    """Patch google.genai.Client; .client is the fake client instance."""

    def __init__(self, response=None, error=None):
        self.client = mock.MagicMock()
        if error is not None:
            self.client.models.generate_content.side_effect = error
        else:
            self.client.models.generate_content.return_value = response
        self.patcher = mock.patch('google.genai.Client', return_value=self.client)

    def __enter__(self):
        self.constructor = self.patcher.start()
        return self

    def __exit__(self, *exc):
        self.patcher.stop()

    @property
    def kwargs(self):
        return self.client.models.generate_content.call_args.kwargs


@override_settings(PANTRYPAL_AI_PROVIDER='gemini', GEMINI_MODEL='gemini-3.8-flash')
class GeminiProviderTests(TestCase):
    def test_recipe_request_shape(self):
        with GeminiPatch(fake_response(GOOD)) as g:
            self.assertEqual(ai.request_recipe(['eggs', 'rice'], 20, ['rice'], excluded=['milk']), GOOD)
        options = g.constructor.call_args.kwargs['http_options']
        self.assertEqual(options.timeout, 30000)
        self.assertEqual(options.retry_options.attempts, 1)  # D3: no automatic retries
        self.assertEqual(g.kwargs['model'], 'gemini-3.8-flash')
        config = g.kwargs['config']
        self.assertEqual(config.response_mime_type, 'application/json')
        self.assertEqual(config.response_json_schema['properties']['ingredients']['items']['enum'], ['eggs', 'rice'])
        self.assertFalse(config.tools)
        self.assertIn('Never use: milk', g.kwargs['contents'])
        self.assertIn('20 minutes', g.kwargs['contents'])

    def test_extra_mode_does_not_restrict_ingredients(self):
        with GeminiPatch(fake_response(GOOD)) as g:
            ai.request_recipe(['eggs'], None, allow_extra=True)
        self.assertNotIn('enum', g.kwargs['config'].response_json_schema['properties']['ingredients']['items'])
        self.assertIn('extra ingredients', g.kwargs['config'].system_instruction)

    def test_search_mode_uses_google_search_and_returns_sources(self):
        text = 'Here you go:\n```json\n' + json.dumps({'reply': 'ok'}) + '\n```'
        chunks = [('bbcgoodfood.com', 'https://example.org/r1'), ('dup', 'https://example.org/r1'),
                  ('bad', 'javascript:alert(1)')]
        with GeminiPatch(fake_response(text, chunks=chunks)) as g:
            data, sources = gemini.generate('chat', 'hi', search=True, schema={'type': 'object'})
        self.assertEqual(data, {'reply': 'ok'})
        self.assertEqual(sources, [{'title': 'bbcgoodfood.com', 'url': 'https://example.org/r1'}])
        config = g.kwargs['config']
        self.assertIsNotNone(config.tools[0].google_search)
        self.assertIsNone(config.response_json_schema)

    def test_failures_map_to_unavailable(self):
        from google.genai import errors
        body = {'error': {'code': 0, 'message': 'x', 'status': 'X'}}
        failures = [errors.ClientError(429, body), errors.ClientError(400, body), errors.ServerError(503, body)]
        timeouts = gemini._timeout_errors()
        failures.append(timeouts[0]('slow'))
        for error in failures:
            with GeminiPatch(error=error) as g, self.assertRaises(ai.AIUnavailable), self.assertLogs('pantry.ai'):
                ai.request_recipe(['eggs'], None)
            self.assertEqual(g.client.models.generate_content.call_count, 1)

    def test_blocked_cut_off_and_unparseable_answers_are_unavailable(self):
        responses = [fake_response(GOOD, block_reason='SAFETY'), fake_response(GOOD, finish='SAFETY'),
                     fake_response(GOOD, finish='MAX_TOKENS'), fake_response('not json'), fake_response('[1, 2]')]
        for response in responses:
            with GeminiPatch(response), self.assertRaises(ai.AIUnavailable), self.assertLogs('pantry.ai'):
                ai.request_recipe(['eggs'], None)

    def test_missing_api_key_is_unavailable(self):
        with mock.patch('google.genai.Client', side_effect=ValueError('no key')), \
                self.assertRaises(ai.AIUnavailable), self.assertLogs('pantry.ai'):
            ai.request_recipe(['eggs'], None)

    def test_photo_recognition(self):
        with GeminiPatch(fake_response({'food': 'Green  apples'})) as g:
            self.assertEqual(ai.recognize_food(b'\x89PNG\r\n\x1a\n', 'image/png'), 'Green apples')
        part = g.kwargs['contents'][0]
        self.assertEqual(part.inline_data.mime_type, 'image/png')
        schema = g.kwargs['config'].response_json_schema
        self.assertEqual(schema['properties']['food']['type'], ['string', 'null'])
        self.assertIn('Return ONLY JSON', g.kwargs['contents'][1])
        for payload in ({'food': None}, {'food': 'stew'}):
            with GeminiPatch(fake_response(payload)):
                with self.assertRaises(ai.NotRecognized):
                    ai.recognize_food(b'\x89PNG\r\n\x1a\n', 'image/png')
        with GeminiPatch(fake_response('not json')):
            with self.assertRaises(ai.NotRecognized):
                ai.recognize_food(b'\x89PNG\r\n\x1a\n', 'image/png')


class ChatBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='cook', password='a-strong-passphrase-928')
        self.client.force_login(self.user)
        ConsentRecord.grant(self.user, ConsentRecord.RECIPE_GENERATION)

    def add(self, *names):
        for name in names:
            PantryItem.objects.create(user=self.user, display_name=name, ingredient=Ingredient.resolve(name))

    def send(self, message, **fields):
        data = {'message': message, 'mode': 'have', 'source': 'create', 'use_pantry': 'on', 'time': ''}
        data.update(fields)
        return self.client.post(reverse('chef'), data)

    def last(self):
        return self.client.session['chef']['messages'][-1]


@override_settings(PANTRYPAL_AI_PROVIDER='demo')
class DemoChatTests(ChatBase):
    def test_consent_first(self):
        ConsentRecord.withdraw(self.user, ConsentRecord.RECIPE_GENERATION)
        response = self.client.get(reverse('chef'))
        self.assertRedirects(response, reverse('consent', args=['recipe_generation']) + '?next=%2Fchef%2F',
                             fetch_redirect_response=False)

    def test_chat_detects_ingredients_and_answers_with_a_recipe(self):
        response = self.send('I have eggs, rice and black beans', use_pantry='')
        self.assertRedirects(response, reverse('chef') + '#latest', fetch_redirect_response=False)
        state = self.client.session['chef']
        self.assertEqual(set(state['ingredients']), {'eggs', 'rice', 'black beans'})
        reply = state['messages'][-1]
        self.assertEqual(len(reply['recipes']), 1)
        self.assertEqual(reply['recipes'][0]['extra'], [])
        page = self.client.get(reverse('chef'))
        self.assertContains(page, 'Quick')
        self.assertContains(page, 'AI-generated')
        self.assertContains(page, 'Only what I have · Create new recipes · pantry not included')

    def test_online_demo_returns_curated_recipes_with_extras_in_extra_mode(self):
        self.add('eggs', 'rice')
        self.send('what can I make?', source='online', mode='extra')
        recipes = self.last()['recipes']
        self.assertTrue(recipes)
        self.assertTrue(all(r['origin'] == 'online' for r in recipes))
        self.assertTrue(any(r['extra'] for r in recipes))
        self.send('what can I make?', source='online', mode='have')
        self.assertTrue(all(not r['extra'] for r in self.last()['recipes']))

    def test_remove_ingredient_and_clear_chat(self):
        self.send('I have eggs and rice')
        self.client.post(reverse('chef_remove_ingredient'), {'name': 'eggs'})
        self.assertEqual(self.client.session['chef']['ingredients'], ['rice'])
        self.client.post(reverse('chef_clear'))
        self.assertEqual(self.client.session['chef']['messages'], [])

    def test_invalid_input_is_not_sent(self):
        with mock.patch.object(chef, 'ask') as ask:
            self.assertEqual(self.send('   ').status_code, 400)
            self.assertContains(self.send('eggs', time='0'), 'Enter a whole number', status_code=400)
            self.assertEqual(self.send('x' * 501).status_code, 400)
        ask.assert_not_called()

    def test_provider_failure_offers_curated_fallback(self):
        self.add('eggs', 'rice', 'spinach')
        with mock.patch.object(chef, 'ask', side_effect=ai.AIUnavailable('500')):
            self.send('dinner ideas?')
        message = self.last()
        self.assertTrue(message['error'])
        self.assertEqual(message['text'], ai.RECIPE_UNAVAILABLE)
        self.assertIn('Spinach egg rice bowl', [f['title'] for f in message['fallback']])
        self.assertContains(self.client.get(reverse('chef')), 'Curated recipes you can make instead')

    def test_history_is_capped(self):
        for n in range(15):
            self.send(f'eggs please {n}')
        self.assertEqual(len(self.client.session['chef']['messages']), 20)


@override_settings(PANTRYPAL_AI_PROVIDER='gemini')
class GeminiChatTests(ChatBase):
    def reply(self, recipes, mentioned=('chicken',), reply='Try these!'):
        return {'reply': reply, 'ingredients_mentioned': list(mentioned), 'recipes': recipes}

    def recipe(self, **change):
        base = {'title': 'Chicken rice', 'est_cook_minutes': 25, 'effort_level': 'low', 'cleanup_level': 'moderate',
                'ingredients': ['chicken', 'rice', 'salt'], 'instructions': ['Cook it through.'],
                'source_name': '', 'source_url': ''}
        base.update(change)
        return base

    def test_online_mode_curates_from_the_web(self):
        self.add('rice')
        payload = self.reply([self.recipe(source_name='Budget Bytes', source_url='https://www.budgetbytes.com/x')])
        with GeminiPatch(fake_response(payload, chunks=[('budgetbytes.com', 'https://grounding.example/1')])) as g:
            self.send('I have chicken. Find me something online', source='online')
        config = g.kwargs['config']
        self.assertIsNotNone(config.tools[0].google_search)
        self.assertIn('Available ingredients: rice', g.kwargs['contents'])
        message = self.last()
        self.assertEqual(message['recipes'][0]['source_url'], 'https://www.budgetbytes.com/x')
        self.assertEqual(message['sources'][0]['url'], 'https://grounding.example/1')
        self.assertIn('chicken', self.client.session['chef']['ingredients'])
        page = self.client.get(reverse('chef'))
        self.assertContains(page, 'Found online')
        self.assertContains(page, 'Budget Bytes ↗')
        self.assertContains(page, 'Web sources used (1)')

    def test_unmentioned_ingredients_do_not_become_available(self):
        with GeminiPatch(fake_response(self.reply([self.recipe()], mentioned=['chicken', 'rice']))):
            self.send('I have chicken', use_pantry='')
        self.assertEqual(self.client.session['chef']['ingredients'], ['chicken'])
        self.assertEqual(self.last()['recipes'], [])

    def test_demo_permission_and_chat_do_not_transfer_to_gemini(self):
        with override_settings(PANTRYPAL_AI_PROVIDER='demo'):
            ConsentRecord.grant(self.user, ConsentRecord.RECIPE_GENERATION)
            self.send('I have eggs')
        with mock.patch.object(chef, 'ask') as ask:
            response = self.send('any ideas?')
            self.assertIn('/consent/', response.url)
            ask.assert_not_called()
        ConsentRecord.grant(self.user, ConsentRecord.RECIPE_GENERATION)
        self.assertEqual(self.client.get(reverse('chef')).context['messages_list'], [])

    def test_create_mode_uses_structured_output(self):
        self.add('rice')
        with GeminiPatch(fake_response(self.reply([self.recipe()]))) as g:
            self.send('I have chicken')
        self.assertEqual(g.kwargs['config'].response_json_schema, chef.CHAT_SCHEMA)
        self.assertFalse(g.kwargs['config'].tools)
        self.assertEqual(self.last()['recipes'][0]['have'], ['chicken', 'rice', 'salt'])

    def test_have_mode_drops_recipes_needing_extras(self):
        self.add('rice')
        payload = self.reply([self.recipe(ingredients=['chicken', 'rice', 'cream']), self.recipe(title='Plain')])
        with GeminiPatch(fake_response(payload)):
            self.send('I have chicken')
        message = self.last()
        self.assertEqual([r['title'] for r in message['recipes']], ['Plain'])
        self.assertIn("left out 1", message['text'])

    def test_extra_mode_lists_what_to_buy(self):
        self.add('rice')
        with GeminiPatch(fake_response(self.reply([self.recipe(ingredients=['chicken', 'rice', 'cream'])]))) as g:
            self.send('I have chicken', mode='extra')
        self.assertIn('extra ingredients', g.kwargs['contents'])
        self.assertEqual(self.last()['recipes'][0]['extra'], ['cream'])
        self.assertContains(self.client.get(reverse('chef')), 'To buy: <strong>cream</strong>')

    def test_exclusions_always_apply(self):
        self.add('rice', 'coconut milk')
        IngredientExclusion.objects.create(user=self.user, ingredient=Ingredient.resolve('milk'))
        payload = self.reply([self.recipe(ingredients=['chicken', 'rice', 'milk'])])
        with GeminiPatch(fake_response(payload)) as g:
            self.send('I have chicken', mode='extra')
        prompt = g.kwargs['contents']
        self.assertIn('never use): milk', prompt)
        self.assertNotIn('coconut milk', prompt.split('excludes')[0])  # whole-word exclusion: not offered
        self.assertEqual(self.last()['recipes'], [])
        self.assertEqual(self.last()['text'], chef.NO_FIT)

    def test_time_limit_and_unsafe_urls(self):
        payload = self.reply([self.recipe(est_cook_minutes=50), self.recipe(title='Quick', est_cook_minutes=10,
                                                                             source_url='javascript:alert(1)')],
                             mentioned=('chicken', 'rice'))
        with GeminiPatch(fake_response(payload)):
            self.send('I have chicken and rice', time='20', use_pantry='')
        recipes = self.last()['recipes']
        self.assertEqual([r['title'] for r in recipes], ['Quick'])
        self.assertEqual(recipes[0]['source_url'], '')

    def test_conversation_context_is_sent(self):
        with GeminiPatch(fake_response(self.reply([self.recipe()]))):
            self.send('I have chicken and rice')
        with GeminiPatch(fake_response(self.reply([], mentioned=()))) as g:
            self.send('make it spicier')
        self.assertIn('Conversation so far:', g.kwargs['contents'])
        self.assertIn('Student: I have chicken and rice', g.kwargs['contents'])
        self.assertIn('chicken', g.kwargs['contents'].split('Available ingredients:')[1])


@override_settings(PANTRYPAL_AI_PROVIDER='anthropic')
class AnthropicChatTests(ChatBase):
    def test_online_needs_gemini(self):
        response = self.client.get(reverse('chef'))
        self.assertNotContains(response, 'Find recipes online')
        with self.assertRaises(ai.AIUnavailable):
            chef.ask(chef.ChefRequest(message='hi', source=chef.SOURCE_ONLINE))


@override_settings(PANTRYPAL_AI_PROVIDER='demo')
class IngredientModeFilterTests(ChatBase):
    def test_home_filter_switches_between_have_and_extra(self):
        self.add('eggs', 'rice')
        have = self.client.get(reverse('home'))
        self.assertEqual(have.context['mode'], 'have')
        self.assertTrue(all(not m.missing for m in have.context['matches']))
        self.assertGreater(have.context['extra_count'], 0)
        self.assertContains(have, 'more idea')
        extra = self.client.get(reverse('home'), {'mode': 'extra'})
        missing = [m.missing for m in extra.context['matches']]
        self.assertTrue(any(missing))
        self.assertTrue(all(len(m) <= 3 for m in missing))
        self.assertEqual(missing, sorted(missing, key=len))  # fewest extras first
        self.assertContains(extra, 'To buy:')

    def test_unknown_mode_falls_back_to_have(self):
        self.assertEqual(self.client.get(reverse('home'), {'mode': 'bogus'}).context['mode'], 'have')

    def test_generate_panel_extra_mode(self):
        self.add('eggs', 'rice')
        proposal = {**GOOD, 'ingredients': ['eggs', 'rice', 'scallions']}
        with mock.patch.object(ai, 'request_recipe', return_value=proposal) as provider:
            strict = self.client.post(reverse('generate_recipe'), {'mode': 'have'})
            extra = self.client.post(reverse('generate_recipe'), {'mode': 'extra'})
        self.assertFalse(provider.call_args_list[0].kwargs['allow_extra'])
        self.assertTrue(provider.call_args_list[1].kwargs['allow_extra'])
        self.assertContains(strict, ai.RECIPE_REJECTED)
        self.assertContains(extra, 'To buy: <strong>scallions</strong>')
