# Copyright (c) Mehmet Bektas <mbektasgh@outlook.com>

"""Keep stored API keys out of the capabilities response.

A key kept in config.json, whether typed in the settings panel or written by
hand, used to travel to the browser in clear text and fill a plain input. The
capabilities handler now sends ``SECRET_MASK`` in its place, and the config
handler maps the mask posted back onto the key it stands for. The panel can
then re-save its form untouched without overwriting the key it never saw.

The mask stands for the key the server held when it built the response. For a
model property that is the stored entry when it names the posted model and
has the property, and otherwise the value the live provider model holds: the
server keeps a model's values after another model is selected, and the
settings panel can show them again before anything is stored for that model.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

SECRET_MASK = "********"

# Property ids treated as credentials even when a provider did not set
# ``secret``, so an extension that names its key ``api_key`` cannot leak it by
# omission.
ALWAYS_SECRET_PROPERTY_IDS = frozenset({"api_key"})

# Property ids that say where a provider sends its key. A mask stands for the
# key stored for the address the server held when it built the response, so a
# mask posted with a different address resolves to empty: the stored key never
# follows an edit to a new host. A typed key is kept as typed.
DESTINATION_PROPERTY_IDS = frozenset({"base_url"})


def _address(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _destination_moved(posted: Any, reference: Any) -> bool:
    """Whether a posted settings dict names a different address than the
    reference one.

    An address the post leaves out is not a change. A present value is
    compared after ``_address`` normalization, so non-string values count too.
    """
    if not isinstance(posted, dict):
        return False
    reference = reference if isinstance(reference, dict) else {}
    return any(
        prop_id in posted
        and _address(posted[prop_id]) != _address(reference.get(prop_id))
        for prop_id in DESTINATION_PROPERTY_IDS
    )


def _is_secret_property(prop: dict, secret_ids: Iterable[str] = ()) -> bool:
    return (
        bool(prop.get("secret"))
        or prop.get("id") in ALWAYS_SECRET_PROPERTY_IDS
        or prop.get("id") in secret_ids
    )


def secret_property_ids(live_properties: Iterable[Any]) -> frozenset:
    """Ids of the properties a provider model flags ``secret``.

    ``live_properties`` are the model's ``LLMProviderProperty`` objects. The
    ids in ``ALWAYS_SECRET_PROPERTY_IDS`` are secret for every provider and are
    not repeated here.
    """
    return frozenset(
        prop.id for prop in live_properties or () if getattr(prop, "secret", False)
    )


def mask_secret(value: Any) -> Any:
    """The mask for a non-empty string; anything else unchanged.

    An empty value stays empty so the panel can tell "no key" from "a key".
    """
    if isinstance(value, str) and value:
        return SECRET_MASK
    return value


def resolve_posted_secret(posted: Any, current: Any) -> Any:
    """What to store for a secret value the panel posted.

    ``current`` is the key the mask stands for. A real key is anything else.

    - The mask, or a run of nothing but asterisks (part of the mask deleted
      with the selection lost), keeps ``current``. No key is made of asterisks
      alone, and storing one would replace the key with a placeholder.
    - Text typed around the mask (``********abc``, the caret placed after the
      selection was lost) keeps the typed text and drops the mask.
    - Anything else, including ``""`` to clear the key, is stored as posted.
    """
    if not isinstance(posted, str):
        return posted
    current = current if isinstance(current, str) else ""
    if posted and set(posted) == {"*"}:
        return current
    if SECRET_MASK in posted:
        return posted.replace(SECRET_MASK, "", 1)
    return posted


def mask_settings_api_key(settings: Optional[dict]) -> Optional[dict]:
    """A copy of a Claude or ACP settings dict with its ``api_key`` masked."""
    if not isinstance(settings, dict) or not settings.get("api_key"):
        return settings
    result = dict(settings)
    result["api_key"] = mask_secret(result["api_key"])
    return result


def restore_masked_api_key(
    posted: Any, stored: Any, stored_destination: Any = None
) -> Any:
    """Swap a posted mask for the stored ``api_key``.

    ``stored`` without a key yields an empty one: a mask with nothing behind it
    must not be saved as though it were the key. So does a post that names a
    different address than ``stored_destination`` (``stored`` unless given);
    see ``_destination_moved`` for how ``base_url`` is compared. The key was
    stored for the old address. That holds when the post leaves the
    key out too, so call this on the post as it arrived, before it is merged
    onto the stored settings. Pass the stored settings with an environment
    override applied when the response showed that address.
    """
    if not isinstance(posted, dict):
        return posted
    reference = stored if stored_destination is None else stored_destination
    moved = _destination_moved(posted, reference)
    if not isinstance(posted.get("api_key"), str):
        # A post that names a new address and leaves the key out would keep
        # the stored one when it is merged onto the stored settings.
        return {**posted, "api_key": ""} if moved else posted
    stored_key = stored.get("api_key", "") if isinstance(stored, dict) else ""
    if moved:
        stored_key = ""
    resolved = resolve_posted_secret(posted["api_key"], stored_key)
    if resolved == posted["api_key"]:
        return posted
    return {**posted, "api_key": resolved}


def mask_model_properties(models: list[dict]) -> list[dict]:
    """Copies of the model dicts with each secret property's value masked.

    The ``secret`` flag is set on what is sent, so the panel renders a
    password field for a property a provider left unflagged.
    """
    masked = []
    for model in models:
        properties = model.get("properties")
        if not isinstance(properties, list):
            masked.append(model)
            continue
        masked.append(
            {
                **model,
                "properties": [
                    {**prop, "value": mask_secret(prop.get("value")), "secret": True}
                    if _is_secret_property(prop)
                    else prop
                    for prop in properties
                ],
            }
        )
    return masked


def mask_model_config(model_config: Any, secret_ids: Iterable[str] = ()) -> Any:
    """A copy of a stored model entry (``{provider, model, properties:
    [{id, value}]}``) with secret property values masked.

    The capabilities response carries this entry as well as the model list,
    and both must mask. The entry holds only ids and values, so the ids a
    provider flags ``secret`` come from its model (``secret_property_ids``).
    """
    properties = model_config.get("properties") if isinstance(model_config, dict) else None
    if not isinstance(properties, list):
        return model_config
    return {
        **model_config,
        "properties": [
            {**prop, "value": mask_secret(prop.get("value"))}
            if isinstance(prop, dict) and _is_secret_property(prop, secret_ids)
            else prop
            for prop in properties
        ],
    }


def restore_masked_model_properties(
    posted: Any, stored: Any, live_properties: Iterable[Any] = ()
) -> Any:
    """Swap posted property masks for the values they stand for.

    A property's value comes from ``stored`` when that entry names the posted
    model and has the property, and otherwise from ``live_properties``, the
    posted model's ``LLMProviderProperty`` objects. A model the config does
    not name holds a value only in memory, and the entry for the model that is
    selected can lack a property the panel has not yet sent. A mask with no
    value behind it becomes empty, and so does one posted with a different
    ``base_url`` than that source holds (same rules as ``_destination_moved``).
    """
    if not isinstance(posted, dict) or not isinstance(posted.get("properties"), list):
        return posted
    live_properties = list(live_properties or ())
    secret_ids = secret_property_ids(live_properties)
    live_values = {prop.id: prop.value for prop in live_properties}
    same_model = (
        isinstance(stored, dict)
        and stored.get("provider") == posted.get("provider")
        and stored.get("model") == posted.get("model")
    )
    stored_values = {}
    if same_model and isinstance(stored.get("properties"), list):
        stored_values = {
            prop.get("id"): prop.get("value", "")
            for prop in stored["properties"]
            if isinstance(prop, dict)
        }
    def source_value(prop_id: Any) -> Any:
        return stored_values[prop_id] if prop_id in stored_values else live_values.get(prop_id, "")

    moved = any(
        isinstance(prop, dict)
        and prop.get("id") in DESTINATION_PROPERTY_IDS
        and _address(prop.get("value")) != _address(source_value(prop["id"]))
        for prop in posted["properties"]
    )
    properties = []
    for prop in posted["properties"]:
        if isinstance(prop, dict) and isinstance(prop.get("value"), str):
            if _is_secret_property(prop, secret_ids) or prop["value"] == SECRET_MASK:
                prop_id = prop.get("id")
                current = "" if moved else source_value(prop_id)
                resolved = resolve_posted_secret(prop["value"], current)
                if resolved != prop["value"]:
                    prop = {**prop, "value": resolved}
        properties.append(prop)
    if moved:
        # The live provider is only updated for the ids a post names, so a
        # secret the post leaves out would reach the new address from memory.
        posted_ids = {p.get("id") for p in properties if isinstance(p, dict)}
        known_ids = set(live_values) | set(stored_values)
        for prop_id in sorted(
            (secret_ids | ALWAYS_SECRET_PROPERTY_IDS) & known_ids - posted_ids
        ):
            properties.append({"id": prop_id, "value": ""})
    return {**posted, "properties": properties}

