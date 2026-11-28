from hashlib import sha256
from hmac import compare_digest
from typing import Iterable

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, TokenAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed


class IntegrationReadAuthentication(BaseAuthentication):
    """Bearer credential accepted only by explicitly opted-in read endpoints."""

    def authenticate_header(self, request):
        return 'Bearer'

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b'bearer':
            return None
        expected = settings.ELIGIUS_INTEGRATION_TOKEN_SHA256.strip().lower()
        username = settings.ELIGIUS_INTEGRATION_USERNAME.strip()
        try:
            expiry = parse_datetime(settings.ELIGIUS_INTEGRATION_EXPIRES_AT)
        except ValueError:
            expiry = None
        if (len(header) != 2 or not username or not expected or expiry is None
                or timezone.is_naive(expiry) or expiry <= timezone.now()
                or not compare_digest(sha256(header[1]).hexdigest().encode(), expected.encode())):
            raise AuthenticationFailed('Ungültiger oder abgelaufener Integrationszugang.')
        user = get_user_model().objects.filter(username=username, is_active=True).first()
        if user is None:
            raise AuthenticationFailed('Integrationskonto ist nicht verfügbar.')
        return user, self


class QueryParamTokenAuthentication(TokenAuthentication):
    """
    Token-Authentifizierung über Header – optional (Legacy) auch per Query-Param.

    Unterstützt werden:
    * ``Authorization: Token <key>`` (Standard)
    * ``X-Auth-Token: <key>`` für Umgebungen, in denen ein Proxy den
      Authorization-Header entfernt
    * ``?auth_token=<key>`` / ``?token=<key>`` **nur**, wenn
      ``ELIGIUS_ALLOW_QUERY_PARAM_TOKEN_AUTH`` aktiv ist. Tokens in URLs landen
      in Logs, Browser-History und Referer-Headern und sind daher standardmäßig
      deaktiviert.
    """

    query_param_names: Iterable[str] = ("auth_token", "token")
    header_name = "HTTP_X_AUTH_TOKEN"

    def authenticate(self, request):
        header_token = (request.META.get(self.header_name) or "").strip()
        if header_token:
            if " " in header_token:
                raise exceptions.AuthenticationFailed("Invalid token header.")
            return self.authenticate_credentials(header_token)

        if getattr(settings, "ELIGIUS_ALLOW_QUERY_PARAM_TOKEN_AUTH", False):
            for param in self.query_param_names:
                token = (request.query_params.get(param) or "").strip()
                if token:
                    return self.authenticate_credentials(token)

        # Fallback to the standard header-based authentication.
        try:
            return super().authenticate(request)
        except AuthenticationFailed:
            # Re-raise to ensure consistent error responses
            raise
