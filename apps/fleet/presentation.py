VEHICLE_CLASS_LABELS = {
    "comfort": "Комфорт",
    "crossover": "Кроссовер",
    "demo": "Демо",
    "economy": "Эконом",
    "suv": "Внедорожник",
}


def vehicle_class_label(vehicle_class: str) -> str:
    return VEHICLE_CLASS_LABELS.get(vehicle_class.strip().casefold(), vehicle_class)
