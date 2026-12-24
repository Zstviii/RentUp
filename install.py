import getpass
import os
import secrets
import socket
import subprocess
import sys
import venv
from pathlib import Path
from urllib.request import urlopen

BASE_DIR = Path(__file__).resolve().parent
FILES = ["manage.py", "requirements.txt", "config/settings.py"]
MIN_PY = (3, 14)
ADMIN_USER = "postgres"

def check_files():
    """
    Проверяет наличие обязательных файлов проекта.

    Возвращает True при успехе, иначе False.
    """
    for file in FILES:
        if not (BASE_DIR / file).is_file():
            print(f"Ошибка: отсутствует файл\n\t\t{file}")
            return False
    return True

def check_python():
    """
    Проверяет минимальную версию Python.

    Возвращает True при успехе, иначе False.
    """
    if sys.version_info[:2] < MIN_PY:
        print("Ошибка: минимальная версия Python 3.14")
        return False
    return True

def get_python_path():
    """
    Возвращает путь к Python виртуального окружения.

    Возвращает Path или False.
    """
    if sys.platform in ("darwin", "linux"):
        python_path = BASE_DIR / ".venv" / "bin" / "python"
    elif sys.platform.startswith("win"):
        python_path = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    else:
        return False

    return python_path if python_path.is_file() else False

def check_venv():
    """
    Проверяет наличие и корректность виртуального окружения.

    Возвращает True при успехе, иначе False.
    """
    return (
        (BASE_DIR / ".venv").is_dir()
        and (BASE_DIR / ".venv" / "pyvenv.cfg").is_file()
        and bool(get_python_path())
    )

def create_venv():
    """
    Создаёт виртуальное окружение проекта.

    Возвращает True при успехе, иначе False.
    """
    try:
        if not check_venv():
            venv.create(BASE_DIR / ".venv", with_pip=True)

        return check_venv()
    except (OSError, ValueError) as error:
        print(f"Ошибка создания виртуального окружения: {error}")
        return False

def get_db_password():
    """
    Запрашивает пароль пользователя PostgreSQL rentup.

    Возвращает пароль или False.
    """
    for _ in range(3):
        password = getpass.getpass("Пароль PostgreSQL для rentup: ")

        if password:
            return password

        print("Ошибка: введена пустая строка")

    return False

def create_env():
    """
    Создаёт файл .env с настройками Django и PostgreSQL.

    Существующий файл не перезаписывает.
    Возвращает True при успехе, иначе False.
    """
    env_path = BASE_DIR / ".env"

    if env_path.is_file():
        return True

    try:
        django_secret_key = secrets.token_urlsafe(50)
        postgres_db = "rentup"
        postgres_user = "rentup"
        postgres_password = get_db_password()
        postgres_host = "127.0.0.1"
        postgres_port = 5432

        if not postgres_password:
            return False

        postgres_password = postgres_password.replace("\\", "\\\\")
        postgres_password = postgres_password.replace('"', '\\"')
        postgres_password = postgres_password.replace("\n", "\\n")
        postgres_password = postgres_password.replace("\r", "\\r")

        content = (
            f"DJANGO_SECRET_KEY={django_secret_key}\n"
            f"POSTGRES_DB={postgres_db}\n"
            f"POSTGRES_USER={postgres_user}\n"
            f'POSTGRES_PASSWORD="{postgres_password}"\n'
            f"POSTGRES_HOST={postgres_host}\n"
            f"POSTGRES_PORT={postgres_port}\n"
        )

        fd = os.open(
            env_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as env_file:
            env_file.write(content)

        return True

    except OSError as error:
        print(f"Ошибка записи файла .env: {error}")
        return False

def install_requirements():
    """
    Устанавливает зависимости из requirements.txt.

    Возвращает True при успехе, иначе False.
    """
    python_path = get_python_path()

    if not python_path:
        return False

    try:
        subprocess.run(
            [
                str(python_path),
                "-m",
                "pip",
                "install",
                "-r",
                str(BASE_DIR / "requirements.txt")
            ],
            check=True
        )
        return True

    except (subprocess.CalledProcessError, OSError):
        return False

def load_env_config():
    """
    Читает настройки из .env и проверяет обязательные переменные.

    Возвращает словарь настроек или False.
    """
    try:
        from dotenv import dotenv_values

        config = dotenv_values(
            BASE_DIR / ".env",
            interpolate=False
        )

        required = [
            "DJANGO_SECRET_KEY",
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
            "POSTGRES_HOST",
            "POSTGRES_PORT"
        ]

        missing = [key for key in required if not config.get(key)]
        if missing:
            print(
                "Ошибка: в .env отсутствуют или пусты обязательные параметры: "
                + ", ".join(missing)
            )
            return False

        return config

    except ImportError:
        print("Ошибка: python-dotenv не установлен")
        return False
    except OSError:
        print("Ошибка: не удалось прочитать файл .env")
        return False


def check_postgres(config):
    """
    Проверяет подключение приложения к БД и доступность нужного расширения.

    Возвращает True при готовой базе, иначе False.
    """
    try:
        import psycopg

        with psycopg.connect(
            dbname=config["POSTGRES_DB"],
            user=config["POSTGRES_USER"],
            password=config["POSTGRES_PASSWORD"],
            host=config["POSTGRES_HOST"],
            port=config["POSTGRES_PORT"],
            connect_timeout=5,
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'"
                    ")"
                )
                if not cursor.fetchone()[0]:
                    print(
                        "Ошибка: в базе не установлено расширение btree_gist"
                    )
                    return False

        return True

    except ImportError:
        print("Ошибка: psycopg не установлен")
        return False
    except psycopg.OperationalError:
        print(
            "Не удалось подключиться к PostgreSQL с настройками из .env. "
            "Проверьте, что сервер запущен и параметры подключения верны."
        )
        return False
    except psycopg.Error as error:
        print(f"Ошибка проверки PostgreSQL: {error}")
        return False


def provision_postgres(config):
    """
    Создаёт роль и базу данных PostgreSQL при их отсутствии.

    Использует администратора postgres.
    Возвращает True при успехе, иначе False.
    """
    try:
        import psycopg
        from psycopg import sql

        for _ in range(3):
            admin_password = getpass.getpass(
                "Пароль администратора PostgreSQL: "
            )

            try:
                with psycopg.connect(
                    dbname="postgres",
                    user=ADMIN_USER,
                    password=admin_password,
                    host=config["POSTGRES_HOST"],
                    port=config["POSTGRES_PORT"],
                    connect_timeout=5,
                    autocommit=True
                ) as connection:

                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT rolcanlogin FROM pg_roles WHERE rolname = %s",
                            (config["POSTGRES_USER"],)
                        )

                        role = cursor.fetchone()

                        role_name = sql.Identifier(
                            config["POSTGRES_USER"]
                        )
                        role_password = sql.Literal(
                            config["POSTGRES_PASSWORD"]
                        )

                        if role is None:
                            cursor.execute(
                                sql.SQL(
                                    "CREATE ROLE {} WITH LOGIN "
                                    "NOSUPERUSER NOCREATEDB "
                                    "NOCREATEROLE NOREPLICATION "
                                    "PASSWORD {}"
                                ).format(role_name, role_password)
                            )
                        elif not role[0]:
                            print(
                                "Ошибка: роль приложения существует, "
                                "но для неё не разрешён вход."
                            )
                            return False

                        cursor.execute(
                            "SELECT 1 FROM pg_database WHERE datname = %s",
                            (config["POSTGRES_DB"],)
                        )

                        database_exists = cursor.fetchone() is not None

                        database_name = sql.Identifier(
                            config["POSTGRES_DB"]
                        )

                        if not database_exists:
                            cursor.execute(
                                sql.SQL(
                                    "CREATE DATABASE {} OWNER {}"
                                ).format(
                                    database_name,
                                    role_name
                                )
                            )

                        cursor.execute(
                            sql.SQL(
                                "GRANT CONNECT ON DATABASE {} TO {}"
                            ).format(database_name, role_name)
                        )

                with psycopg.connect(
                    dbname=config["POSTGRES_DB"],
                    user=ADMIN_USER,
                    password=admin_password,
                    host=config["POSTGRES_HOST"],
                    port=config["POSTGRES_PORT"],
                    connect_timeout=5,
                    autocommit=True
                ) as connection:

                    with connection.cursor() as cursor:
                        cursor.execute(
                            sql.SQL(
                                "GRANT USAGE, CREATE ON SCHEMA public TO {}"
                            ).format(role_name)
                        )
                        cursor.execute(
                            "CREATE EXTENSION IF NOT EXISTS btree_gist"
                        )

                if not check_postgres(config):
                    print(
                        "Ошибка: база доступна администратору, но не "
                        "приложению. Для уже существующей роли установщик "
                        "не меняет пароль; проверьте POSTGRES_PASSWORD."
                    )
                    return False

                return True

            except psycopg.OperationalError:
                print(
                    "Ошибка: не удалось подключиться к PostgreSQL. "
                    "Проверьте пароль администратора и доступность сервера."
                )
            except psycopg.Error as error:
                print(f"Ошибка настройки PostgreSQL: {error}")
                return False

        return False

    except ImportError:
        print("Ошибка: psycopg не установлен")
        return False

def run_django_command(*args):
    """
    Выполняет команду Django через Python виртуального окружения.

    Возвращает True при успехе, иначе False.
    """
    python_path = get_python_path()

    if not python_path:
        return False

    try:
        subprocess.run(
            [
                str(python_path),
                str(BASE_DIR / "manage.py"),
                *args
            ],
            cwd=BASE_DIR,
            check=True
        )
        return True

    except (subprocess.CalledProcessError, OSError):
        return False

def create_superuser():
    """
    Предлагает создать администратора Django.

    Возвращает True при успехе или отказе, иначе False.
    """
    answer = input("Создать суперпользователя Django? [y/N]: ")

    if answer.lower() not in ("y", "yes", "д", "да"):
        return True

    return run_django_command("createsuperuser")

def run_server():
    """
    Запускает локальный сервер Django или принимает уже работающий RentUp.

    Возвращает True при успешном запуске.
    """
    host = "127.0.0.1"
    preferred_port = 8000

    if not _is_port_available(host, preferred_port):
        if _is_rentup_running(host, preferred_port):
            print(f"RentUp уже запущен: http://{host}:{preferred_port}/")
            return True

        port = next(
            (
                candidate
                for candidate in range(preferred_port + 1, preferred_port + 100)
                if _is_port_available(host, candidate)
            ),
            None,
        )
        if port is None:
            print("Ошибка: нет свободного порта для запуска сервера")
            return False

        print(
            f"Порт {preferred_port} занят; запускаю сервер на "
            f"http://{host}:{port}/"
        )
    else:
        port = preferred_port

    return run_django_command("runserver", f"{host}:{port}")


def _is_port_available(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket:
        try:
            server_socket.bind((host, port))
            return True
        except OSError:
            return False


def _is_rentup_running(host, port):
    try:
        with urlopen(
            f"http://{host}:{port}/accounts/login/",
            timeout=2,
        ) as response:
            return (
                response.status == 200
                and "<title>Вход — RentUp</title>".encode("utf-8")
                in response.read(4096)
            )
    except OSError:
        return False

def main():
    """
    Выполняет установку и первоначальную настройку проекта RentUp.

    Возвращает True при успехе, иначе False.
    """
    if not (check_files() and check_python()):
        return False

    if not create_venv():
        print("Ошибка: не удалось создать виртуальное окружение")
        return False

    if not install_requirements():
        print("Ошибка: не удалось установить зависимости")
        return False

    if not create_env():
        print("Ошибка: не удалось создать .env")
        return False

    config = load_env_config()

    if not config:
        print("Ошибка: некорректный файл .env")
        return False

    if not check_postgres(config) and not provision_postgres(config):
        return False

    if not run_django_command("migrate", "--noinput"):
        print("Ошибка: не удалось выполнить миграции")
        return False

    query_seed_demo = input(
        "Заполнять ли демо-данные? (да/нет): "
    ).strip().lower()

    if query_seed_demo == "да":
        if not run_django_command("seed_demo_data"):
            print("Ошибка: не удалось создать демо-данные")
            return False
    elif query_seed_demo != "нет":
        print("Ошибка: введите «да» или «нет»")
        return False

    if not create_superuser():
        print("Ошибка: не удалось создать суперпользователя")
        return False

    return run_server()


if __name__ == "__main__":
    if not main():
        sys.exit(1)
