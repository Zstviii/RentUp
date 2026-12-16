# Отчёт о проверке RentUp

Дата проверки — 16 декабря 2026 года.

## Среда

- Python 3.14
- Django 6.1.4
- PostgreSQL 18
- psycopg 3.3.10

## Результаты

- `python manage.py showmigrations` показала применёнными миграции приложений `clients`, `contracts`, `fleet` и `returns`, а также стандартные миграции Django.
- `python manage.py makemigrations --check --dry-run` сообщила `No changes detected`.
- `python manage.py check` завершилась сообщением `System check identified no issues`.
- `python manage.py test` обнаружила и успешно выполнила 28 тестов. Результат — `OK`. Временная тестовая база создана и удалена после прогона.
- `python manage.py shell < demo_scenarios.py` завершилась успешно на PostgreSQL. Первый сценарий сохранил услуги и начисления с итогом 5 100.00. Второй закрыл договор, установил автомобилю статус `maintenance` и отклонил новую аренду без создания лишнего договора.

## Дополнительно

В ER-диаграмме исправлен маркер внешнего уникального ключа для совместимости с Mermaid.
