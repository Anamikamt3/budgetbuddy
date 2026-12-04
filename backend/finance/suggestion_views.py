from datetime import date

from django.conf import settings
from django.core.cache import cache
from rest_framework.response import Response
from rest_framework.views import APIView

from .advisor import AiError, build_ai_messages, call_ai, parse_ai_suggestions
from .premium import is_premium, require_premium
from .suggestions import generate_suggestions


def _month_from(value):
    return value or date.today().strftime('%Y-%m')


class SuggestionsView(APIView):
    """Rule-based suggestions for a month. Free for every user."""

    def get(self, request):
        month = _month_from(request.query_params.get('month'))
        _, suggestions = generate_suggestions(request.user, month)
        return Response({
            'month': month,
            'suggestions': suggestions,
            'ai': {
                'configured': bool(settings.AI_API_KEY),
                'allowed': is_premium(request.user),
                'daily_limit': settings.AI_DAILY_LIMIT,
            },
        })


class AiSuggestionsView(APIView):
    """The AI coach. Premium only, started by a button click, and limited per day."""

    def post(self, request):
        require_premium(request.user, 'The AI coach')
        if not settings.AI_API_KEY:
            return Response({'detail': 'The AI coach is not set up on this server.'}, status=503)

        month = _month_from(request.data.get('month'))
        limit = settings.AI_DAILY_LIMIT
        counter = f'ai-advice:{request.user.id}:{date.today().isoformat()}'
        used = cache.get(counter, 0)
        if used >= limit:
            return Response({'detail': f'You have used all {limit} AI requests for today. Try again tomorrow.'},
                            status=429)

        snapshot, findings = generate_suggestions(request.user, month)
        if snapshot['expense_total'] <= 0:
            return Response({'detail': 'Add some expenses for this month first, so the AI has something to work with.'},
                            status=400)
        try:
            text = call_ai(settings.AI_API_KEY, settings.AI_MODEL,
                           build_ai_messages(snapshot, findings),
                           url=settings.AI_API_URL,
                           timeout=settings.AI_TIMEOUT,
                           reasoning_effort=settings.AI_REASONING_EFFORT)
            suggestions = parse_ai_suggestions(text)
        except AiError as error:
            return Response({'detail': str(error)}, status=502)

        cache.set(counter, used + 1, 60 * 60 * 24)
        return Response({'month': month, 'suggestions': suggestions, 'source': 'ai',
                         'remaining': limit - used - 1})