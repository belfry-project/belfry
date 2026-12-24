from django.apps import AppConfig


class ExternalAuthConfig(AppConfig):
    name = 'awx.external_auth'
    label = 'external_auth'
    verbose_name = 'External login (OIDC)'

    def ready(self):
        from awx.external_auth.permissions import restrict_authenticator_views
        from awx.external_auth.backend import allow_removing_last_authenticator, only_social_logins

        restrict_authenticator_views()
        only_social_logins()
        allow_removing_last_authenticator()
