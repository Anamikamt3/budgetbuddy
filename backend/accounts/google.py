import re

from django.conf import settings
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token


def verify_google_token(credential):
    """Asks Google's public keys whether this sign-in token is real.
    Checks the signature, the expiry and that it was made for OUR app (the client ID).
    Returns the token's details (email, name, ...) or raises an error."""
    if not settings.GOOGLE_CLIENT_ID:
        raise ValueError('Google sign-in is not set up on this server.')
    return id_token.verify_oauth2_token(
        credential, google_requests.Request(), settings.GOOGLE_CLIENT_ID,
        clock_skew_in_seconds=10,
    )


def unique_username(email, is_taken):
    """anamika@gmail.com -> 'anamika', or 'anamika1', 'anamika2' ... if that is taken."""
    base = re.sub(r'[^A-Za-z0-9_.+-]', '', email.split('@')[0])[:30] or 'user'
    candidate, number = base, 1
    while is_taken(candidate):
        candidate = f'{base}{number}'
        number += 1
    return candidate