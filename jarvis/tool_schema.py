"""Turns our plain Python tool functions into the JSON schema Ollama expects.
(Gemini's SDK does this by itself; Ollama needs it spelled out.)"""
import inspect
import re
import typing

_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


def _is_list(annotation) -> bool:
    return annotation is list or typing.get_origin(annotation) is list


def as_list(value, separator=r"[,;\n]+") -> list:
    """A list argument as a real list. WHY: a model may send ONE text ("Speedtest, GitHub") where a list is meant."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in re.split(separator, value) if part.strip()]
    return [str(part) for part in value] if isinstance(value, (list, tuple)) else [str(value)]


def _schema(annotation) -> dict:
    if _is_list(annotation):
        return {"type": "array", "items": {"type": "string"}}
    return {"type": _JSON_TYPES.get(annotation, "string")}


def to_ollama_tool(fn) -> dict:
    doc = inspect.getdoc(fn) or ""
    description, _, args_section = doc.partition("Args:")
    arg_docs = dict(re.findall(r"^\s*(\w+):\s*(.+)$", args_section, re.M))
    properties, required = {}, []
    for name, param in inspect.signature(fn).parameters.items():  # follows @destructive's functools.wraps
        properties[name] = _schema(param.annotation) | ({"description": arg_docs[name]} if name in arg_docs else {})
        if param.default is param.empty:
            required.append(name)
    return {"type": "function", "function": {
        "name": fn.__name__,
        "description": " ".join(description.split()),
        "parameters": {"type": "object", "properties": properties, "required": required},
    }}


def clean_arguments(fn, arguments) -> dict:
    """Small models sometimes send "3" for an int or invent extra arguments; fix what is safe to fix."""
    params = inspect.signature(fn).parameters
    clean = {}
    for name, value in (arguments or {}).items():
        if name not in params:
            continue
        kind = params[name].annotation
        if kind in (int, float) and isinstance(value, str):
            value = kind(value)  # a ValueError here is reported back to the model as a tool error
        elif _is_list(kind):
            pass  # the tool splits a text list itself (as_list), the same for every brain
        elif kind is str and not isinstance(value, str):
            value = str(value)
        clean[name] = value
    return clean
