from django.apps import AppConfig


class StoresConfig(AppConfig):
	default_auto_field = 'django.db.models.BigAutoField'
	name = 'stores'
	verbose_name = 'Stores'

	def ready(self):
		import stores.signals