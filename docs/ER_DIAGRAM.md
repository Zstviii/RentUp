# ER-диаграмма RentUp

Диаграмма отражает текущие Django-модели и связи, создаваемые миграциями проекта.
Данные клиента хранятся в аккаунте и его профиле; отдельной таблицы клиентов нет.

```mermaid
erDiagram
    AUTH_USER ||--o{ RENTAL_CONTRACT : customer
    AUTH_USER o|--o{ RENTAL_CONTRACT : created_by
    TARIFF ||--o{ VEHICLE : assigned_to
    VEHICLE ||--o{ RENTAL_CONTRACT : reserved_for
    TARIFF ||--o{ RENTAL_CONTRACT : price_snapshot
    RENTAL_CONTRACT ||--o| RENTAL_ISSUE : has_issue
    RENTAL_CONTRACT ||--o| RENTAL_RETURN : has_return
    RENTAL_CONTRACT ||--o{ CONTRACT_SERVICE : includes
    ADDITIONAL_SERVICE ||--o{ CONTRACT_SERVICE : selected_as
    RENTAL_CONTRACT ||--o{ CONTRACT_CHARGE : has_charge
    CONTRACT_SERVICE o|--o{ CONTRACT_CHARGE : charged_as
    RENTAL_CONTRACT ||--o{ CONTRACT_EVENT : records
    AUTH_USER o|--o{ AUDIT_ENTRY : performs
    AUTH_USER ||--|| USER_PROFILE : has_profile
    AUTH_USER ||--o{ NOTIFICATION : receives

    AUTH_USER {
        bigint id PK
        varchar username UK
        varchar password_hash
        varchar first_name
        varchar last_name
        varchar email
    }

    TARIFF {
        bigint id PK
        varchar name
        varchar vehicle_class
        decimal daily_rate
        decimal hourly_rate
        decimal late_fee_per_hour
        decimal fuel_fee_per_percent
        boolean is_active
    }

    VEHICLE {
        bigint id PK
        varchar registration_number UK
        varchar vin UK
        varchar make
        varchar model
        varchar vehicle_class
        bigint tariff_id FK
        integer mileage
        decimal fuel_level
        varchar status
    }

    RENTAL_CONTRACT {
        bigint id PK
        bigint customer_id FK
        bigint vehicle_id FK
        bigint tariff_id FK
        timestamptz starts_at
        timestamptz ends_at
        varchar status
        decimal deposit
        decimal discount_amount
        decimal estimated_amount
        bigint created_by_id FK
    }

    USER_PROFILE {
        bigint id PK
        bigint user_id FK, UK
        varchar role
        varchar verification_status
        varchar phone
        varchar document_type
        varchar document_number
        varchar driving_license_number
        date driving_license_valid_from
        date driving_license_expires_on
        timestamptz created_at
        timestamptz last_activity_at
    }

    ADDITIONAL_SERVICE {
        bigint id PK
        varchar name UK
        varchar billing_type
        decimal price
        boolean is_active
    }

    CONTRACT_SERVICE {
        bigint id PK
        bigint contract_id FK
        bigint service_id FK
        varchar service_name
        decimal quantity
        decimal unit_price
        decimal total_amount
    }

    CONTRACT_CHARGE {
        bigint id PK
        bigint contract_id FK
        bigint contract_service_id FK
        varchar charge_type
        decimal quantity
        decimal unit_price
        decimal amount
    }

    RENTAL_ISSUE {
        bigint id PK
        bigint contract_id FK, UK
        timestamptz issued_at
        integer mileage_at_issue
        decimal fuel_level_at_issue
    }

    RENTAL_RETURN {
        bigint id PK
        bigint contract_id FK, UK
        timestamptz returned_at
        integer mileage_at_return
        decimal fuel_level_at_return
        decimal final_amount
    }

    CONTRACT_EVENT {
        bigint id PK
        bigint contract_id FK
        varchar event_type
        text description
        timestamptz created_at
    }

    AUDIT_ENTRY {
        bigint id PK
        timestamptz created_at
        varchar action
        varchar object_type
        varchar object_id
        varchar object_label
        varchar result
        text message
        bigint actor_id FK
        json previous_values
        json new_values
    }

    NOTIFICATION {
        bigint id PK
        bigint user_id FK
        bigint contract_id FK
        varchar event_type
        varchar title
        text message
        timestamptz created_at
        boolean is_read
        timestamptz read_at
    }

```

В базе также действуют ограничения на уникальность логина без учёта регистра, документов клиента без учёта регистра, VIN и государственного номера, допустимые статусы автомобиля и договора, диапазон уровня топлива, положительную длительность договора и отсутствие пересечений подтверждённых и действующих аренд одного автомобиля. Связи истории защищены от удаления. Записи журнала действий хранят исполнителя, когда операция выполнена авторизованным пользователем.
