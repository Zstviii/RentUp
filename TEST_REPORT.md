# Отчёт о проверке RentUp

Дата обновления — 17 декабря 2026 года.

## Среда

- Python 3.14
- Django 6.1.4
- PostgreSQL 18
- psycopg 3.3.10

## Последний успешный полный прогон

16 декабря 2026 года `python manage.py test` выполнила все 28 найденных тестов с результатом `OK`. PostgreSQL подтвердила применённые миграции приложений `clients`, `contracts`, `fleet` и `returns`, а также стандартные миграции Django. `python manage.py makemigrations --check --dry-run` сообщила `No changes detected`.

Демонстрационные сценарии завершились успешно на PostgreSQL. Первый сохранил услуги и начисления с итогом 5 100.00. Второй закрыл договор, перевёл автомобиль в `maintenance` и отклонил новую аренду без создания лишнего договора. В ER-диаграмме ранее исправили маркер внешнего уникального ключа для совместимости с Mermaid.

## Проверки КТ4

- `python manage.py check` завершилась сообщением `System check identified no issues`.
- `python manage.py makemigrations --check --dry-run` сообщила `No changes detected`. Проверка истории применённых миграций недоступна без подключения к PostgreSQL.
- `python manage.py test apps.contracts.tests.RentalCostAlgorithmTests --noinput` выполнила 11 тестов расчёта аренды. Все прошли.
- `python manage.py test --noinput` обнаружила 31 тест, но не смогла создать тестовую базу. Подключение к PostgreSQL на `127.0.0.1:5432` завершилось ошибкой `Operation not permitted`, поэтому тесты этого запуска не выполнялись.
- Проверка компиляции Python-файлов и `git diff --check` завершились успешно.

## Непроверенные после изменений операции

Новые интеграционные тесты КТ4, миграции на PostgreSQL и сохранение данных после перезапуска требуют доступного сервера PostgreSQL. Пробный запуск временного экземпляра базы также завершился ошибкой `Operation not permitted` при создании сегмента общей памяти.
