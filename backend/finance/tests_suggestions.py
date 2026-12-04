import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings

from .advisor import AiError
from .models import Budget, Expense
from .tests import BaseTest

GOOD_REPLY = json.dumps([
    {'title': 'Cook at home more', 'detail': 'Food is your biggest category.', 'type': 'tip'},
    {'title': 'Nice progress', 'detail': 'You are within budget.', 'type': 'positive'},
])


class SuggestionsApiTests(BaseTest):
    def setUp(self):
        super().setUp()
        cache.clear()

    def test_empty_account_is_asked_for_data(self):
        response = self.client.get('/api/finance/suggestions/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['suggestions'][0]['key'], 'empty')

    def test_login_is_required(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/finance/suggestions/').status_code, 401)

    def test_an_exceeded_budget_is_flagged(self):
        Budget.objects.create(user=self.user, category=self.food,
                              month=self.today.replace(day=1), amount=Decimal('1000'))
        self.add_expense('1200')
        response = self.client.get(f'/api/finance/suggestions/?month={self.this_month}')
        first = response.data['suggestions'][0]
        self.assertEqual(first['type'], 'warning')
        self.assertIn('exceeded', first['title'])

    def test_only_my_data_is_used(self):
        Expense.objects.create(user=self.other, category=self.food, amount=Decimal('9999'), date=self.today)
        response = self.client.get(f'/api/finance/suggestions/?month={self.this_month}')
        self.assertEqual(response.data['suggestions'][0]['key'], 'empty')

    def test_the_response_says_whether_the_ai_is_available(self):
        with override_settings(AI_API_KEY='gsk_key'):
            free = self.client.get('/api/finance/suggestions/').data['ai']
            self.make_premium()
            premium = self.client.get('/api/finance/suggestions/').data['ai']
        self.assertTrue(free['configured'])
        self.assertFalse(free['allowed'])
        self.assertTrue(premium['allowed'])


@override_settings(AI_API_KEY='gsk_key', AI_MODEL='llama-test', AI_API_URL='https://example.invalid/v1/chat/completions', AI_DAILY_LIMIT=2, AI_TIMEOUT=5, AI_REASONING_EFFORT='')
class AiCoachTests(BaseTest):
    def setUp(self):
        super().setUp()
        cache.clear()
        Expense.objects.create(user=self.user, category=self.food, amount=Decimal('300'),
                               date=self.today, description='SECRET-LUNCH-NOTE')

    def ask(self):
        return self.client.post('/api/finance/suggestions/ai/', {'month': self.this_month}, format='json')

    def test_free_users_cannot_use_the_ai_coach(self):
        with patch('finance.suggestion_views.call_ai') as grok:
            response = self.ask()
        self.assertEqual(response.status_code, 403)
        grok.assert_not_called()

    def test_premium_user_gets_ai_suggestions(self):
        self.make_premium()
        with patch('finance.suggestion_views.call_ai', return_value=GOOD_REPLY) as grok:
            response = self.ask()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['source'], 'ai')
        self.assertEqual(len(response.data['suggestions']), 2)
        self.assertEqual(response.data['remaining'], 1)
        self.assertEqual(grok.call_args[0][1], 'llama-test')           # the model comes from settings

    def test_personal_details_never_reach_the_ai(self):
        self.make_premium()
        with patch('finance.suggestion_views.call_ai', return_value=GOOD_REPLY) as grok:
            self.ask()
        sent = json.dumps(grok.call_args[0][2])
        for secret in ('anu@example.com', 'SECRET-LUNCH-NOTE', 'anu"'):
            self.assertNotIn(secret, sent)
        self.assertIn('Food', sent)                                   # category totals are sent

    def test_the_daily_limit_is_enforced(self):
        self.make_premium()
        with patch('finance.suggestion_views.call_ai', return_value=GOOD_REPLY):
            self.assertEqual(self.ask().status_code, 200)
            self.assertEqual(self.ask().status_code, 200)
            third = self.ask()
        self.assertEqual(third.status_code, 429)

    def test_a_failed_ai_call_is_reported_and_not_counted(self):
        self.make_premium()
        with patch('finance.suggestion_views.call_ai', side_effect=AiError('The AI service is busy or its free limit was reached. Please try again in a minute.')):
            response = self.ask()
        self.assertEqual(response.status_code, 502)
        self.assertIn('busy', response.data['detail'])
        with patch('finance.suggestion_views.call_ai', return_value=GOOD_REPLY):
            self.assertEqual(self.ask().data['remaining'], 1)         # the failure did not use a request

    def test_unreadable_ai_answers_are_rejected(self):
        self.make_premium()
        with patch('finance.suggestion_views.call_ai', return_value='Sorry, I cannot do that.'):
            self.assertEqual(self.ask().status_code, 502)

    @override_settings(AI_API_KEY='')
    def test_without_a_key_the_coach_is_switched_off(self):
        self.make_premium()
        self.assertEqual(self.ask().status_code, 503)

    def test_no_expenses_means_nothing_to_analyse(self):
        self.make_premium()
        Expense.objects.all().delete()
        with patch('finance.suggestion_views.call_ai') as grok:
            self.assertEqual(self.ask().status_code, 400)
        grok.assert_not_called()