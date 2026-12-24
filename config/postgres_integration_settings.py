import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.settings import *


if os.environ.get("RENTUP_RUN_POSTGRES_INTEGRATION_TESTS") != "1":
    raise ImproperlyConfigured(
        "Set RENTUP_RUN_POSTGRES_INTEGRATION_TESTS=1 to enable PostgreSQL integration tests."
    )

required_variables = (
    "RENTUP_TEST_POSTGRES_DB",
    "RENTUP_TEST_POSTGRES_USER",
    "RENTUP_TEST_POSTGRES_PASSWORD",
    "RENTUP_TEST_POSTGRES_HOST",
    "RENTUP_TEST_POSTGRES_PORT",
    "RENTUP_TEST_BACKUP_DIR",
)
missing_variables = [
    name for name in required_variables if not os.environ.get(name)
]
if missing_variables:
    raise ImproperlyConfigured(
        "Missing PostgreSQL integration settings: "
        + ", ".join(missing_variables)
    )

test_database = os.environ["RENTUP_TEST_POSTGRES_DB"]
test_user = os.environ["RENTUP_TEST_POSTGRES_USER"]
production_database = os.environ.get("POSTGRES_DB", "rentup")
production_user = os.environ.get("POSTGRES_USER", "rentup")
if not re.fullmatch(r"[A-Za-z0-9_]+_test", test_database):
    raise ImproperlyConfigured(
        "RENTUP_TEST_POSTGRES_DB must be a dedicated database name ending in _test."
    )
if test_database == production_database:
    raise ImproperlyConfigured(
        "The PostgreSQL integration database must not be the configured application database."
    )
if test_user == production_user:
    raise ImproperlyConfigured(
        "PostgreSQL integration tests require a separate test role."
    )

backup_directory = Path(os.environ["RENTUP_TEST_BACKUP_DIR"]).expanduser().resolve()
if backup_directory == BASE_DIR.resolve() or BASE_DIR.resolve() in backup_directory.parents:
    raise ImproperlyConfigured(
        "RENTUP_TEST_BACKUP_DIR must be outside the project directory."
    )

test_options = {}
if os.environ.get("RENTUP_TEST_POSTGRES_SSLMODE"):
    test_options["sslmode"] = os.environ["RENTUP_TEST_POSTGRES_SSLMODE"]
if os.environ.get("RENTUP_TEST_POSTGRES_CONNECT_TIMEOUT"):
    test_options["connect_timeout"] = os.environ[
        "RENTUP_TEST_POSTGRES_CONNECT_TIMEOUT"
    ]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": test_database,
        "USER": test_user,
        "PASSWORD": os.environ["RENTUP_TEST_POSTGRES_PASSWORD"],
        "HOST": os.environ["RENTUP_TEST_POSTGRES_HOST"],
        "PORT": os.environ["RENTUP_TEST_POSTGRES_PORT"],
        "OPTIONS": test_options,
        "TEST": {"NAME": f"test_{test_database}"},
    }
}
RENTUP_BACKUP_DIR = str(backup_directory)
RENTUP_POSTGRES_INTEGRATION_ENABLED = True
RENTUP_TEST_POSTGRES_DB_NAME = test_database
