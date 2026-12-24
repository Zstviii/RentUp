SENSITIVE_AUDIT_FIELDS = frozenset(
    {
        "document_number",
        "driving_license_number",
        "passport",
        "passport_number",
        "driver_license_number",
        "license_number",
    }
)


def is_sensitive_audit_field(field_name):
    normalized_name = str(field_name).casefold().replace("-", "_")
    return normalized_name in SENSITIVE_AUDIT_FIELDS


def redact_sensitive_values(value):
    if isinstance(value, dict):
        redacted = {}
        for key, nested_value in value.items():
            redacted[key] = (
                "[скрыто]"
                if is_sensitive_audit_field(key)
                else redact_sensitive_values(nested_value)
            )
        return redacted
    if isinstance(value, (list, tuple)):
        return [redact_sensitive_values(item) for item in value]
    return value
