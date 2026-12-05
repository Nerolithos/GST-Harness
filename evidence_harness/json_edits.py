"""Value-only edits for explicitly selected JSON artifacts."""
import json
import math


def scalar(value: object) -> bool:
    return type(value) in (str, bool, int) or (type(value) is float and math.isfinite(value))


def json_object(source: str) -> dict:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("JSON artifacts must not contain duplicate object keys")
        return result

    value = json.loads(source, object_pairs_hook=unique)
    if not isinstance(value, dict) or not any(map(scalar, value.values())):
        raise ValueError("editable JSON artifacts need an object with at least one scalar key")
    json.dumps(value, allow_nan=False)
    return value


def update_values(base: dict[str, str], proposal: dict, files: tuple[str, ...]) -> dict[str, str]:
    edits = proposal.get("updates")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 32:
        raise ValueError("expected 1–32 JSON updates")
    documents: dict[str, dict] = {}
    seen = set()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"file", "key", "value"}:
            raise ValueError("expected file, key and value in every JSON update")
        path, key, value = (edit[name] for name in ("file", "key", "value"))
        if not isinstance(path, str) or path not in files or not isinstance(key, str):
            raise ValueError("JSON update names an unauthorized file or invalid key")
        if (path, key) in seen:
            raise ValueError("duplicate JSON update")
        seen.add((path, key))
        if path not in documents:
            documents[path] = json_object(base[path])
        obj = documents[path]
        if key not in obj or not scalar(obj[key]) or not scalar(value) or type(obj[key]) is not type(value):
            raise ValueError("JSON updates can only replace existing scalar values of the same type")
        if obj[key] == value:
            continue
        obj[key] = value
    draft = base.copy()
    for path, obj in documents.items():
        if obj != json_object(base[path]):
            draft[path] = json.dumps(obj, ensure_ascii=False, allow_nan=False) + ("\n" if base[path].endswith("\n") else "")
    return draft
