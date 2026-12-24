from django.apps import AppConfig

class CoreConfig(AppConfig):
    name = 'edm.core'
    label = 'core'
    def ready(self):
        from django.contrib.auth.signals import user_logged_in
        from .role_pilot import stamp_login
        user_logged_in.connect(stamp_login,dispatch_uid='edm.stamp_post_generation')
