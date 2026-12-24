import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import DEFAULT, call, patch

import install


class InstallerFlowTests(TestCase):
    def test_run_server_accepts_an_existing_rentup_server(self):
        with (
            patch.object(install, "_is_port_available", return_value=False),
            patch.object(install, "_is_rentup_running", return_value=True),
            patch.object(install, "run_django_command") as run_command,
        ):
            self.assertTrue(install.run_server())

        run_command.assert_not_called()

    def test_run_server_uses_an_alternate_port_when_busy(self):
        with (
            patch.object(
                install,
                "_is_port_available",
                side_effect=(False, False, True),
            ),
            patch.object(install, "_is_rentup_running", return_value=False),
            patch.object(install, "run_django_command", return_value=True)
            as run_command,
        ):
            self.assertTrue(install.run_server())

        run_command.assert_called_once_with("runserver", "127.0.0.1:8002")

    def test_create_env_writes_private_file_and_preserves_existing_file(self):
        with TemporaryDirectory() as temp_dir:
            with (
                patch.object(install, "BASE_DIR", Path(temp_dir)),
                patch.object(install, "get_db_password", return_value="demo-pass"),
            ):
                self.assertTrue(install.create_env())
                env_path = Path(temp_dir) / ".env"
                original_content = env_path.read_text(encoding="utf-8")

                self.assertTrue(install.create_env())
                self.assertEqual(
                    env_path.read_text(encoding="utf-8"),
                    original_content,
                )
                if os.name == "posix":
                    self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)

    def test_main_migrates_seeds_and_starts_server(self):
        names = (
            "check_files",
            "check_python",
            "create_venv",
            "install_requirements",
            "create_env",
            "load_env_config",
            "check_postgres",
            "provision_postgres",
            "run_django_command",
            "create_superuser",
            "run_server",
        )
        with (
            patch.multiple(
                install,
                **{name: DEFAULT for name in names},
            ) as mocks,
            patch("builtins.input", return_value="да"),
        ):
            for name in names:
                mocks[name].return_value = True
            mocks["load_env_config"].return_value = {"POSTGRES_DB": "rentup"}

            self.assertTrue(install.main())

        self.assertEqual(
            mocks["run_django_command"].call_args_list,
            [
                call("migrate", "--noinput"),
                call("seed_demo_data"),
            ],
        )
        mocks["create_superuser"].assert_called_once_with()
        mocks["run_server"].assert_called_once_with()
