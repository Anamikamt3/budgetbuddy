"""Smart suggestions.

1. rule_suggestions(): fixed rules that turn a month's numbers into tips (free, instant, no AI).
2. The AI coach: the same numbers are sent to Grok (xAI), which writes personalised advice.

Nothing in this file touches the database, so it is easy to test."""
import json
import re
import urllib.error
import urllib.request

# Groq by default. Any OpenAI-style service works if you change AI_API_URL and AI_MODEL.
DEFAULT_AI_URL = 'https://api.groq.com/openai/v1/chat/completions'
ALLOWED_TYPES = ('warning', 'tip', 'positive', 'goal')
MAX_RULE_SUGGESTIONS = 6


class AiError(Exception):
    """Something went wrong with the AI service. The message is safe to show to the user."""


def money(amount, currency):
    return f'{currency} {amount:,.0f}'


# ====================================================================== rules
def rule_suggestions(snap):
    """snap is the monthly summary built in suggestions.py. Returns a list of
    {'key', 'type', 'title', 'detail'}, most important first."""
    cur = snap['currency']
    items = []

    def add(priority, kind, key, title, detail):
        items.append((priority, {'key': key, 'type': kind, 'title': title, 'detail': detail}))

    if snap['is_future_month']:
        return [{'key': 'future', 'type': 'tip', 'title': 'This month has not started yet',
                 'detail': 'Choose the current month or an earlier one to see suggestions.'}]
    if snap['expense_total'] <= 0:
        return [{'key': 'empty', 'type': 'tip', 'title': 'Add your expenses to unlock suggestions',
                 'detail': 'Once you record a few expenses, BudgetBuddy can spot trends and suggest ways to save.'}]

    day, days_in_month = snap['day'], snap['days_in_month']
    current = snap['is_current_month']
    days_left = days_in_month - day if current else 0

    # ---- budgets
    for b in snap['budgets']:
        overall = b['name'] == 'Overall'
        subject = 'Your overall budget' if overall else f"Your {b['name']} budget"
        if b['percent'] >= 100:
            detail = (f"You have spent {money(b['spent'], cur)} against a limit of {money(b['budget'], cur)}, "
                      f"which is {money(b['spent'] - b['budget'], cur)} over.")
            if current:
                detail += ' Pause non-essential spending here for the rest of the month.'
            add(1, 'warning', f"over-{b['name']}", f'{subject} is exceeded', detail)
        elif current and b['projected'] and b['projected'] > b['budget'] * 1.05 and days_left > 0:
            allowance = (b['budget'] - b['spent']) / days_left
            add(2, 'warning', f"pace-{b['name']}", f'{subject} is on track to run out early',
                f"At the current pace you will spend about {money(b['projected'], cur)} by month end, "
                f"against a budget of {money(b['budget'], cur)}. Keep it under {money(allowance, cur)} a day "
                f"for the remaining {days_left} days to stay within budget.")
        elif b['percent'] >= 80:
            add(3, 'warning', f"near-{b['name']}", f'{subject} is almost used up',
                f"You have used {b['percent']:.0f}% of it ({money(b['spent'], cur)} of {money(b['budget'], cur)}).")

    # ---- saving rate
    rate = snap['savings_rate']
    if rate is not None:
        if rate < 0:
            add(1, 'warning', 'overspending', 'You are spending more than you earn',
                f"Expenses are {money(-snap['surplus'], cur)} higher than income this month. "
                'Review your largest categories first.')
        elif rate < 10 and (not current or day >= 15):
            add(4, 'tip', 'low-saving', 'Try to save a little more',
                f'You kept {rate:.0f}% of your income. A common goal is to save about 20%.')
        elif rate >= 20 and (not current or day >= 10):
            add(7, 'positive', 'good-saving', 'Great savings rate',
                f'You have kept {rate:.0f}% of your income so far. Keep it up!')

    # ---- categories
    cats = snap['categories']
    base = max(snap['income_total'], snap['expense_total'], 1)
    for c in cats:
        last = c['last_month']
        if last > 0 and c['estimate'] >= last * 1.3 and (c['estimate'] - last) >= 0.03 * base:
            rise = (c['estimate'] / last - 1) * 100
            add(4, 'warning', f"spike-{c['name']}", f"{c['name']} spending is rising",
                f"{c['name']} is on track for {money(c['estimate'], cur)}, about {rise:.0f}% more "
                f"than last month ({money(last, cur)}).")
    if cats and len(cats) > 1 and cats[0]['percent'] >= 40:
        top = cats[0]
        add(5, 'tip', 'top-category', f"{top['name']} takes {top['percent']:.0f}% of your spending",
            f"Big categories are the easiest place to save. Trimming {top['name']} by 10% would free up "
            f"about {money(top['estimate'] * 0.10, cur)} a month.")
    if not snap['budgets'] and cats:
        add(4, 'tip', 'no-budget', 'Set a monthly budget',
            f"You are spending but have no budget yet. Start with your biggest category, {cats[0]['name']}.")

    # ---- goals
    surplus = max(snap['surplus'], 0)
    goals = [g for g in snap['goals'] if g['remaining'] > 0]
    for g in [g for g in goals if g['needed_per_month'] is not None][:2]:
        needed = g['needed_per_month']
        if needed > surplus:
            add(3, 'goal', f"goal-{g['name']}", f"'{g['name']}' needs a bigger monthly saving",
                f"To finish by {g['deadline']} you need to save about {money(needed, cur)} a month. "
                f"This month you have {money(surplus, cur)} left after spending.")
        else:
            add(6, 'positive', f"goal-ok-{g['name']}", f"You can reach '{g['name']}' on time",
                f"Saving about {money(needed, cur)} a month finishes it by {g['deadline']}, "
                "and this month's surplus covers that.")
    without_deadline = next((g for g in goals if g['deadline'] is None), None)
    if without_deadline:
        add(6, 'tip', 'goal-deadline', f"Give '{without_deadline['name']}' a deadline",
            'Goals with a date are easier to reach, and BudgetBuddy can then tell you how much to save each month.')

    # ---- weekday pattern
    wd = snap['weekday']
    if wd and wd['count'] >= 5 and wd['share'] >= 30:
        add(6, 'tip', 'weekday', f"Most of your spending is on {wd['name']}s",
            f"{wd['share']:.0f}% of your spending happens on {wd['name']}s. Plan a small daily limit for that day.")

    # ---- good news
    overall = next((b for b in snap['budgets'] if b['name'] == 'Overall'), None)
    if overall and current and overall['percent'] < 80 and overall['percent'] < day / days_in_month * 100 - 10:
        add(7, 'positive', 'on-track', 'You are well within your budget',
            f"You have used {overall['percent']:.0f}% of your overall budget with "
            f"{day / days_in_month * 100:.0f}% of the month gone.")

    items.sort(key=lambda pair: pair[0])
    result = [entry for _, entry in items][:MAX_RULE_SUGGESTIONS]
    return result or [{'key': 'steady', 'type': 'positive', 'title': 'Everything looks steady',
                       'detail': 'No problems found. Keep recording your spending to get sharper suggestions.'}]


# ====================================================================== AI coach (Grok)
AI_SYSTEM = (
    'You are a friendly, practical budgeting coach for a student. '
    'Use ONLY the numbers in the data you are given and never invent amounts. '
    "Give 3 to 5 specific, actionable suggestions that fit this student's situation. "
    'Do not give investment, tax or legal advice. All amounts are in {currency}. '
    'Reply with ONLY a JSON array and no other text. Each item must look like '
    '{{"title": "under 8 words", "detail": "1 or 2 sentences, under 45 words", '
    '"type": "warning or tip or positive or goal"}}.'
)

# Only these numbers are ever sent to the AI. No name, email, username or expense notes.
SAFE_KEYS = ('month', 'currency', 'day', 'days_in_month', 'is_current_month', 'income_total',
             'expense_total', 'savings_rate', 'categories', 'budgets', 'goals', 'weekday')


def build_ai_messages(snap, findings):
    data = {key: snap[key] for key in SAFE_KEYS}
    notes = [{'title': f['title'], 'detail': f['detail']} for f in findings]
    user = ("Here is the student's budget summary for the month as JSON:\n"
            f"{json.dumps(data, default=str)}\n\n"
            "Simple findings already detected by rules:\n"
            f"{json.dumps(notes)}\n\n"
            'Write the suggestions now.')
    return [{'role': 'system', 'content': AI_SYSTEM.format(currency=snap['currency'])},
            {'role': 'user', 'content': user}]


def call_ai(api_key, model, messages, url=DEFAULT_AI_URL, timeout=40, reasoning_effort=''):
    """Sends the messages to the AI service and returns the reply text. Raises AiError with a
    message that is safe to show to the user (it never contains the API key)."""
    body = {'model': model, 'messages': messages, 'temperature': 0.4, 'stream': False}
    if reasoning_effort:
        body['reasoning_effort'] = reasoning_effort
    request = urllib.request.Request(
        url, data=json.dumps(body).encode('utf-8'), method='POST',
        headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {api_key}',
                 'User-Agent': 'BudgetBuddy/1.0'})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise AiError('The AI service rejected the API key. Check AI_API_KEY on the server.') from None
        if error.code == 404:
            raise AiError('The AI model was not found. Check AI_MODEL and AI_API_URL on the server.') from None
        if error.code == 429:
            raise AiError('The AI service is busy or its free limit was reached. Please try again in a minute.') from None
        raise AiError(f'The AI service returned an error (HTTP {error.code}).') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AiError('Could not reach the AI service. Please try again.') from None
    except ValueError:
        raise AiError('The AI service sent an unreadable answer.') from None
    try:
        return payload['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        raise AiError('The AI service sent an unexpected answer.') from None

def parse_ai_suggestions(text):
    """Turns the AI's reply into clean suggestion dicts, or raises AiError."""
    cleaned = re.sub(r'^```(?:json)?|```$', '', (text or '').strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find('['), cleaned.rfind(']')
    if start == -1 or end <= start:
        raise AiError('The AI answer could not be read. Please try again.')
    try:
        items = json.loads(cleaned[start:end + 1])
    except ValueError:
        raise AiError('The AI answer could not be read. Please try again.') from None
    result = []
    for item in items[:5] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        title = str(item.get('title', '')).strip()[:80]
        detail = str(item.get('detail', '')).strip()[:300]
        if not title or not detail:
            continue
        kind = item.get('type') if item.get('type') in ALLOWED_TYPES else 'tip'
        result.append({'key': f'ai-{len(result) + 1}', 'type': kind, 'title': title, 'detail': detail})
    if not result:
        raise AiError('The AI did not return any suggestions. Please try again.')
    return result