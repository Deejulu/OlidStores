import os, sys
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()
from django.core.management.commands import runserver
runserver.Command.check_migrations = lambda self: None
sys.argv = ['manage.py', 'runserver', '0.0.0.0:8000', '--noreload']
from django.core.management import execute_from_command_line
execute_from_command_line(sys.argv)
