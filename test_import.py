import os
import django
import traceback

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'factory_manager.settings')
django.setup()

try:
    import reports.tests.test_kpi_service
    print("Success")
except Exception as e:
    traceback.print_exc()
