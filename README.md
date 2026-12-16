# RentUp

RentUp — учебный веб-сервис для аренды автомобилей. Приложение хранит клиентов, автопарк, тарифы, договоры, выбранные дополнительные услуги, выдачи, возвраты и историю операций.

## Технологии

- Python 3.14
- Django 6.1
- PostgreSQL
- psycopg 3
- Django test runner, `pytest` и `pytest-django`

## Структура проекта

```text
RentUp/
├── apps/
│   ├── clients/       # Клиенты и проверка документов
│   ├── fleet/         # Автомобили, тарифы и автопарк
│   ├── contracts/     # Договоры, услуги и расчёт стоимости
│   └── returns/       # Выдачи, возвраты и история договора
├── config/            # Настройки Django, URL и WSGI
├── demo_scenarios.py  # Демонстрация основных сценариев
├── manage.py
├── requirements.txt
└── TEST_REPORT.md
```

## Требования

- Python 3.14
- PostgreSQL 18 или совместимая версия

Подключись к PostgreSQL с административной ролью и создай пользователя приложения и базу данных:

```bash
createuser --username=postgres --pwprompt rentup
createdb --username=postgres --owner=rentup rentup
psql --username=postgres --dbname=postgres -c "ALTER ROLE rentup CREATEDB;"
```

Право `CREATEDB` нужно Django, чтобы создавать отдельную тестовую базу при запуске `python manage.py test`.

Миграции устанавливают расширение PostgreSQL `btree_gist` для защиты от пересечения подтверждённых периодов. Если роль приложения не может устанавливать расширения, администратор базы должен выполнить в базе `rentup` команду `CREATE EXTENSION IF NOT EXISTS btree_gist`.

## Установка и запуск

Создай и активируй виртуальное окружение, затем установи зависимости:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

В Windows виртуальное окружение активируется командой `.venv\Scripts\activate`.

Перед запуском задай параметры подключения к PostgreSQL и локальный ключ Django в текущем терминале:

```bash
export POSTGRES_DB=rentup
export POSTGRES_USER=rentup
export POSTGRES_PASSWORD='укажи пароль роли PostgreSQL'
export POSTGRES_HOST=127.0.0.1
export POSTGRES_PORT=5432
export DJANGO_SECRET_KEY='укажи локальный секретный ключ Django'
```

Примени миграции и запусти сервер:

```bash
python manage.py migrate
python manage.py runserver
```

Главная страница открывается по адресу `http://127.0.0.1:8000/`, административная панель — `http://127.0.0.1:8000/admin/`.

## Проверки

Запусти Django-проверку и автоматические тесты:

```bash
python manage.py check
python manage.py test
```

Результаты последнего прогона записаны в [TEST_REPORT.md](TEST_REPORT.md).

## Демонстрационные сценарии

После настройки PostgreSQL запусти:

```bash
python manage.py shell < demo_scenarios.py
```

Сценарий показывает оформление аренды с дополнительными услугами, выдачу и возврат автомобиля, сохранение начислений и отказ в новой аренде автомобиля, отправленного на обслуживание.
