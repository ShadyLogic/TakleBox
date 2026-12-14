"""Bounded flat-object schema subset shared by projection and execution."""

from taklebox.core.contracts import JsonMapping, JsonObject, JsonValue

MAX_SCHEMA_BYTES = 65536
MAX_ARGUMENT_BYTES = 65536


class SchemaError(ValueError):
    """Unsupported or malformed schema; never include untrusted input."""


def _bounded_size(value: JsonObject, limit: int) -> bool:
    # JsonObject canonicalizes to ASCII JSON, so length is its encoded byte size.
    return len(value.text) <= limit


def _shape(schema: JsonObject) -> tuple[JsonMapping, list[JsonValue]]:
    if not _bounded_size(schema, MAX_SCHEMA_BYTES):
        raise SchemaError("schema exceeds byte limit")
    data = schema.to_mapping()
    allowed = {"type", "properties", "required", "additionalProperties", "title", "description"}
    properties = data.get("properties")
    required = data.get("required", [])
    if (
        set(data) - allowed
        or data.get("type") != "object"
        or not isinstance(properties, dict)
        or not isinstance(required, list)
    ):
        raise SchemaError("unsupported object schema")
    # The local subset is closed even when the keyword is omitted.
    if data.get("additionalProperties", False) is not False:
        raise SchemaError("open or dynamic properties are not supported")
    for metadata in ("title", "description"):
        if metadata in data and not isinstance(data[metadata], str):
            raise SchemaError("invalid object metadata")
    seen: set[str] = set()
    for name in required:
        if not isinstance(name, str) or name not in properties or name in seen:
            raise SchemaError("invalid required property")
        seen.add(name)
    projected: JsonMapping = {}
    for name, prop in properties.items():
        if (
            not name.strip()
            or not isinstance(prop, dict)
            or set(prop) - {"type", "title", "description"}
        ):
            raise SchemaError("unsupported property schema")
        kind = prop.get("type")
        if kind not in ("string", "integer", "number", "boolean"):
            raise SchemaError("unsupported property type")
        for metadata in ("title", "description"):
            if metadata in prop and not isinstance(prop[metadata], str):
                raise SchemaError("invalid property metadata")
        definition: JsonMapping = {"type": kind}
        if "description" in prop:
            definition["description"] = prop["description"]
        projected[name] = definition
    return projected, required


def project_flat_schema(schema: JsonObject) -> JsonObject:
    """Return provider-facing shape; retain the original effective schema separately."""
    properties, required = _shape(schema)
    projected = JsonObject.from_mapping(
        {"type": "object", "properties": properties, "required": required}
    )
    if not _bounded_size(projected, MAX_SCHEMA_BYTES):
        raise SchemaError("projected schema exceeds byte limit")
    return projected


def _matches(value: JsonValue, kind: JsonValue) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def validate_arguments(arguments: JsonObject, schema: JsonObject) -> bool:
    """Fail closed independently of registry projection; no coercion or I/O."""
    if not _bounded_size(arguments, MAX_ARGUMENT_BYTES):
        return False
    try:
        properties, required = _shape(schema)
    except SchemaError:
        return False
    values = arguments.to_mapping()
    if set(values) - set(properties) or any(
        not isinstance(name, str) or name not in values for name in required
    ):
        return False
    for name, value in values.items():
        spec = properties[name]
        if not isinstance(spec, dict) or not _matches(value, spec.get("type")):
            return False
    return True
