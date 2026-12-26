from django.apps import AppConfig


class ExternalAuthConfig(AppConfig):
    name = 'awx.external_auth'
    label = 'external_auth'
    verbose_name = 'External login (OIDC)'

    def ready(self):
        from awx.external_auth.permissions import restrict_authenticator_views
        from awx.external_auth.backend import allow_removing_last_authenticator, keep_unreadable_secrets, only_social_logins

        from awx.external_auth import audit

        audit.connect()
        restrict_authenticator_views()
        only_social_logins()
        keep_unreadable_secrets()
        allow_removing_last_authenticator()
