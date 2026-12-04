import json
import urllib.error
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from .advisor import (
    AiError, build_ai_messages, call_ai, parse_ai_suggestions, rule_suggestions,
)


def snap(**changes):
    """A healthy mid-month summary. Each test changes only what it needs."""
    base = {
        'month': '2026-11', 'currency': 'INR', 'day': 20, 'days_in_month': 30,
        'is_current_month': True, 'is_future_month': False,
        'income_total': 7000.0, 'expense_total': 6000.0, 'surplus': 1000.0, 'savings_rate': 14.0,
        'categories': [{'name': 'Food', 'total': 6000.0, 'percent': 100.0, 'last_month': 0.0, 'estimate': 6000.0}],
        'budgets': [], 'goals': [], 'weekday': None,
    }
    base.update(changes)
    return base


def keys(result):
    return [s['key'] for s in result]


class RuleTests(SimpleTestCase):
    def test_future_month(self):
        self.assertEqual(keys(rule_suggestions(snap(is_future_month=True))), ['future'])

    def test_no_expenses_asks_for_data(self):
        self.assertEqual(keys(rule_suggestions(snap(expense_total=0.0))), ['empty'])

    def test_exceeded_budget_comes_first(self):
        budgets = [{'name': 'Food', 'budget': 1000.0, 'spent': 1200.0, 'percent': 120.0, 'projected': None}]
        result = rule_suggestions(snap(budgets=budgets))
        self.assertEqual(result[0]['key'], 'over-Food')
        self.assertEqual(result[0]['type'], 'warning')
        self.assertIn('INR 200 over', result[0]['detail'])

    def test_projected_overspend_gives_a_daily_allowance(self):
        budgets = [{'name': 'Food', 'budget': 1000.0, 'spent': 500.0, 'percent': 50.0, 'projected': 1500.0}]
        result = rule_suggestions(snap(day=10, budgets=budgets))
        pace = next(s for s in result if s['key'] == 'pace-Food')
        self.assertIn('Keep it under INR 25 a day', pace['detail'])    # 500 left over 20 days

    def test_almost_used_up_budget(self):
        budgets = [{'name': 'Food', 'budget': 1000.0, 'spent': 850.0, 'percent': 85.0, 'projected': 900.0}]
        self.assertIn('near-Food', keys(rule_suggestions(snap(budgets=budgets))))

    def test_spending_more_than_earning(self):
        result = rule_suggestions(snap(income_total=1000.0, expense_total=1500.0, surplus=-500.0, savings_rate=-50.0))
        self.assertEqual(result[0]['key'], 'overspending')
        self.assertIn('INR 500', result[0]['detail'])

    def test_low_saving_tip_waits_until_mid_month(self):
        low = dict(income_total=10000.0, expense_total=9500.0, surplus=500.0, savings_rate=5.0)
        self.assertNotIn('low-saving', keys(rule_suggestions(snap(day=10, **low))))
        self.assertIn('low-saving', keys(rule_suggestions(snap(day=20, **low))))

    def test_good_saving_rate_is_praised(self):
        result = rule_suggestions(snap(income_total=10000.0, expense_total=6000.0, surplus=4000.0, savings_rate=40.0))
        self.assertIn('good-saving', keys(result))

    def test_rising_category_is_flagged(self):
        cats = [{'name': 'Food', 'total': 900.0, 'percent': 60.0, 'last_month': 500.0, 'estimate': 900.0},
                {'name': 'Travel', 'total': 600.0, 'percent': 40.0, 'last_month': 600.0, 'estimate': 600.0}]
        result = rule_suggestions(snap(income_total=8000.0, categories=cats))
        spike = next(s for s in result if s['key'] == 'spike-Food')
        self.assertIn('80% more than last month', spike['detail'])

    def test_dominant_category_tip_names_the_saving(self):
        cats = [{'name': 'Food', 'total': 900.0, 'percent': 60.0, 'last_month': 0.0, 'estimate': 900.0},
                {'name': 'Travel', 'total': 600.0, 'percent': 40.0, 'last_month': 0.0, 'estimate': 600.0}]
        result = rule_suggestions(snap(categories=cats))
        top = next(s for s in result if s['key'] == 'top-category')
        self.assertIn('INR 90 a month', top['detail'])

    def test_no_budget_tip(self):
        self.assertIn('no-budget', keys(rule_suggestions(snap())))

    def test_goal_that_needs_more_than_the_surplus(self):
        goals = [{'name': 'Laptop', 'remaining': 30000.0, 'deadline': '2027-03-01', 'needed_per_month': 10000.0}]
        result = rule_suggestions(snap(goals=goals, surplus=4000.0))
        goal = next(s for s in result if s['key'] == 'goal-Laptop')
        self.assertEqual(goal['type'], 'goal')

    def test_goal_that_fits_the_surplus(self):
        goals = [{'name': 'Laptop', 'remaining': 30000.0, 'deadline': '2027-03-01', 'needed_per_month': 10000.0}]
        result = rule_suggestions(snap(goals=goals, surplus=15000.0))
        self.assertIn('goal-ok-Laptop', keys(result))

    def test_goal_without_deadline(self):
        goals = [{'name': 'Trip', 'remaining': 5000.0, 'deadline': None, 'needed_per_month': None}]
        self.assertIn('goal-deadline', keys(rule_suggestions(snap(goals=goals))))

    def test_weekday_pattern(self):
        result = rule_suggestions(snap(weekday={'name': 'Saturday', 'share': 42.0, 'count': 6}))
        self.assertIn('weekday', keys(result))
        self.assertNotIn('weekday', keys(rule_suggestions(snap(weekday={'name': 'Saturday', 'share': 42.0, 'count': 2}))))

    def test_steady_when_nothing_stands_out(self):
        budgets = [{'name': 'Overall', 'budget': 10000.0, 'spent': 6000.0, 'percent': 60.0, 'projected': 9000.0}]
        self.assertEqual(keys(rule_suggestions(snap(budgets=budgets))), ['steady'])

    def test_result_is_capped_and_ordered_by_importance(self):
        cats = [{'name': 'Food', 'total': 900.0, 'percent': 60.0, 'last_month': 300.0, 'estimate': 900.0},
                {'name': 'Travel', 'total': 600.0, 'percent': 40.0, 'last_month': 100.0, 'estimate': 600.0}]
        budgets = [{'name': 'Food', 'budget': 500.0, 'spent': 900.0, 'percent': 180.0, 'projected': None},
                   {'name': 'Travel', 'budget': 700.0, 'spent': 600.0, 'percent': 86.0, 'projected': 700.0}]
        goals = [{'name': 'A', 'remaining': 9000.0, 'deadline': '2027-03-01', 'needed_per_month': 3000.0},
                 {'name': 'B', 'remaining': 9000.0, 'deadline': None, 'needed_per_month': None}]
        result = rule_suggestions(snap(income_total=1500.0, expense_total=1500.0, surplus=0.0, savings_rate=0.0,
                                       categories=cats, budgets=budgets, goals=goals,
                                       weekday={'name': 'Friday', 'share': 50.0, 'count': 8}))
        self.assertLessEqual(len(result), 6)
        self.assertEqual(result[0]['type'], 'warning')


class PromptTests(SimpleTestCase):
    def test_nothing_personal_is_sent_to_the_ai(self):
        data = snap(email='anu@example.com', username='anamika', full_name='Anamika M T',
                    notes=['SECRET-LUNCH-NOTE'])
        messages = build_ai_messages(data, [{'title': 'T', 'detail': 'D'}])
        everything = json.dumps(messages)
        for secret in ('anu@example.com', 'anamika', 'Anamika M T', 'SECRET-LUNCH-NOTE'):
            self.assertNotIn(secret, everything)
        self.assertIn('"expense_total": 6000.0', messages[1]['content'])    # the real numbers are sent

    def test_prompt_asks_for_json_in_the_users_currency(self):
        messages = build_ai_messages(snap(currency='USD'), [])
        self.assertEqual(messages[0]['role'], 'system')
        self.assertIn('USD', messages[0]['content'])
        self.assertIn('JSON array', messages[0]['content'])


class ParseTests(SimpleTestCase):
    GOOD = [{'title': 'Cook more', 'detail': 'Food is your biggest spend.', 'type': 'tip'},
            {'title': 'Nice saving', 'detail': 'You kept 40% of income.', 'type': 'positive'}]

    def test_plain_json(self):
        result = parse_ai_suggestions(json.dumps(self.GOOD))
        self.assertEqual([s['key'] for s in result], ['ai-1', 'ai-2'])
        self.assertEqual(result[1]['type'], 'positive')

    def test_json_inside_a_code_block_with_chatter(self):
        text = 'Sure! Here you go:\n```json\n' + json.dumps(self.GOOD) + '\n```\nHope this helps.'
        self.assertEqual(len(parse_ai_suggestions(text)), 2)

    def test_unknown_type_becomes_a_tip_and_long_text_is_trimmed(self):
        result = parse_ai_suggestions(json.dumps([{'title': 'x' * 200, 'detail': 'y' * 900, 'type': 'banana'}]))
        self.assertEqual(result[0]['type'], 'tip')
        self.assertEqual(len(result[0]['title']), 80)
        self.assertEqual(len(result[0]['detail']), 300)

    def test_at_most_five_and_incomplete_items_are_skipped(self):
        items = [{'title': f'T{i}', 'detail': 'd'} for i in range(8)] + [{'title': '', 'detail': 'd'}]
        self.assertEqual(len(parse_ai_suggestions(json.dumps(items))), 5)
        self.assertEqual(len(parse_ai_suggestions(json.dumps([{'title': '', 'detail': 'x'}, {'title': 'ok', 'detail': 'fine'}]))), 1)

    def test_garbage_is_rejected(self):
        for text in ('', 'I cannot help with that.', '[not json]', '{"a": []}', '[1, 2, 3]'):
            with self.assertRaises(AiError):
                parse_ai_suggestions(text)

    def test_markup_is_kept_as_plain_text(self):
        result = parse_ai_suggestions(json.dumps([{'title': '<b>Hi</b>', 'detail': '<script>x</script>'}]))
        self.assertEqual(result[0]['title'], '<b>Hi</b>')      # React shows it as text, never runs it


def fake_response(payload):
    response = MagicMock()
    response.read.return_value = json.dumps(payload).encode('utf-8')
    manager = MagicMock()
    manager.__enter__.return_value = response
    manager.__exit__.return_value = False
    return manager


class CallAiTests(SimpleTestCase):
    MESSAGES = [{'role': 'user', 'content': 'hi'}]

    def test_success_returns_the_reply_text(self):
        reply = {'choices': [{'message': {'content': '[{"title": "a", "detail": "b"}]'}}]}
        with patch('finance.advisor.urllib.request.urlopen', return_value=fake_response(reply)) as opened:
            text = call_ai('gsk-SECRET', 'openai/gpt-oss-120b', self.MESSAGES, reasoning_effort='low')
        self.assertIn('"title"', text)
        request = opened.call_args[0][0]
        self.assertEqual(request.full_url, 'https://api.groq.com/openai/v1/chat/completions')
        self.assertEqual(request.get_header('Authorization'), 'Bearer gsk-SECRET')
        body = json.loads(request.data)
        self.assertEqual(body['model'], 'openai/gpt-oss-120b')
        self.assertEqual(body['reasoning_effort'], 'low')
        self.assertEqual(body['messages'], self.MESSAGES)

    def test_effort_is_only_sent_when_set(self):
        reply = {'choices': [{'message': {'content': 'ok'}}]}
        with patch('finance.advisor.urllib.request.urlopen', return_value=fake_response(reply)) as opened:
            call_ai('k', 'm', self.MESSAGES)
        self.assertNotIn('reasoning_effort', json.loads(opened.call_args[0][0].data))

    def error_for(self, error):
        with patch('finance.advisor.urllib.request.urlopen', side_effect=error):
            with self.assertRaises(AiError) as caught:
                call_ai('gsk-SECRET', 'm', self.MESSAGES)
        self.assertNotIn('gsk-SECRET', str(caught.exception))           # the key never leaks
        return str(caught.exception)

    def test_http_errors_become_friendly_messages(self):
        make = lambda code: urllib.error.HTTPError('u', code, 'x', {}, None)
        self.assertIn('API key', self.error_for(make(401)))
        self.assertIn('model was not found', self.error_for(make(404)))
        self.assertIn('free limit was reached', self.error_for(make(429)))
        self.assertIn('HTTP 500', self.error_for(make(500)))

    def test_network_problems(self):
        self.assertIn('Could not reach', self.error_for(urllib.error.URLError('no internet')))
        self.assertIn('Could not reach', self.error_for(TimeoutError()))

    def test_unexpected_answer_shape(self):
        with patch('finance.advisor.urllib.request.urlopen', return_value=fake_response({'oops': 1})):
            with self.assertRaises(AiError):
                call_ai('k', 'm', self.MESSAGES)