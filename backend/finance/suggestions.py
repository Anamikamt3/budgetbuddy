from datetime import date, timedelta

from django.db.models import Count, Sum
from django.db.models.functions import ExtractWeekDay

from .advisor import rule_suggestions
from .models import Budget, Expense, Income, SavingsGoal
from .utils import month_bounds

WEEKDAYS = {1: 'Sunday', 2: 'Monday', 3: 'Tuesday', 4: 'Wednesday', 5: 'Thursday', 6: 'Friday', 7: 'Saturday'}


def build_snapshot(user, month, today=None):
    """Adds up one month of the user's money into a plain dictionary (only numbers and
    category or goal names). The rules and the AI both work from this."""
    today = today or date.today()
    start, end = month_bounds(month)
    days_in_month = (end - start).days
    is_current = start <= today < end
    is_future = start > today
    day = today.day if is_current else days_in_month
    prev_start = (start - timedelta(days=1)).replace(day=1)

    expenses = Expense.objects.filter(user=user, date__gte=start, date__lt=end)
    income_total = float(Income.objects.filter(user=user, date__gte=start, date__lt=end)
                         .aggregate(t=Sum('amount'))['t'] or 0)
    expense_total = float(expenses.aggregate(t=Sum('amount'))['t'] or 0)

    def estimate(total):
        """What a total will probably reach by the end of the month."""
        return total / day * days_in_month if is_current and day >= 3 else total

    last_month = {
        (row['category__name'] or 'Uncategorised'): float(row['t'])
        for row in Expense.objects.filter(user=user, date__gte=prev_start, date__lt=start)
        .values('category__name').annotate(t=Sum('amount'))
    }

    categories, spent_by_id = [], {}
    rows = expenses.values('category_id', 'category__name').annotate(t=Sum('amount')).order_by('-t')
    for row in rows:
        total = float(row['t'])
        name = row['category__name'] or 'Uncategorised'
        spent_by_id[row['category_id']] = total
        categories.append({
            'name': name, 'total': total,
            'percent': total / expense_total * 100 if expense_total else 0.0,
            'last_month': last_month.get(name, 0.0), 'estimate': estimate(total),
        })

    budgets = []
    for b in Budget.objects.filter(user=user, month=start).select_related('category'):
        limit = float(b.amount)
        spent = expense_total if b.category_id is None else spent_by_id.get(b.category_id, 0.0)
        budgets.append({
            'name': 'Overall' if b.category_id is None else b.category.name,
            'budget': limit, 'spent': spent,
            'percent': spent / limit * 100 if limit else 0.0,
            'projected': estimate(spent) if is_current and day >= 3 else None,
        })

    goals = []
    for g in SavingsGoal.objects.filter(user=user, is_completed=False).order_by('deadline')[:5]:
        needed = None
        if g.deadline and g.deadline > today:
            months_left = max((g.deadline - today).days / 30, 1.0)
            needed = float(g.target_amount - g.saved_amount) / months_left
        goals.append({
            'name': g.name, 'target': float(g.target_amount), 'saved': float(g.saved_amount),
            'remaining': float(g.target_amount - g.saved_amount),
            'deadline': g.deadline.isoformat() if g.deadline else None,
            'needed_per_month': needed,
        })

    weekday = None
    if expense_total > 0:
        top = (expenses.annotate(wd=ExtractWeekDay('date')).values('wd')
               .annotate(t=Sum('amount'), n=Count('id')).order_by('-t').first())
        if top:
            weekday = {'name': WEEKDAYS.get(top['wd'], 'a weekday'),
                       'share': float(top['t']) / expense_total * 100, 'count': top['n']}

    profile = getattr(user, 'profile', None)
    return {
        'month': month, 'currency': profile.currency if profile else 'INR',
        'day': day, 'days_in_month': days_in_month,
        'is_current_month': is_current, 'is_future_month': is_future,
        'income_total': income_total, 'expense_total': expense_total,
        'surplus': income_total - expense_total,
        'savings_rate': round((income_total - expense_total) / income_total * 100, 1) if income_total else None,
        'categories': categories, 'budgets': budgets, 'goals': goals, 'weekday': weekday,
    }


def generate_suggestions(user, month, today=None):
    """Returns (snapshot, list of rule-based suggestions)."""
    snapshot = build_snapshot(user, month, today)
    return snapshot, rule_suggestions(snapshot)