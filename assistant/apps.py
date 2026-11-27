import sys
import threading

from django.apps import AppConfig


class AssistantConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'assistant'

    def ready(self):
        # Load the search model in the background when the web server starts, so the first question does not wait
        # ~10 s for it. Only for the server itself (not migrations, tests or other commands).
        argv = ' '.join(sys.argv)
        if 'runserver' in argv or 'gunicorn' in argv:
            from ai.embeddings import embed_query
            threading.Thread(target=lambda: embed_query('warm up'), daemon=True).start()
