# Alternative input keys for fields (load_aliases)

We renamed `userName` to `username` in our API, but older clients will keep sending the old key for a while. We need a way to tell a field "also accept these other input keys when loading". Output keys must not change, and the new and old keys must not both be sent at once.

## Requirements
- Every field accepts a new keyword argument `load_aliases` (default: empty tuple), a collection of strings. The field's primary input key is its `data_key` if set, otherwise its name in the schema. The aliases are other input keys accepted only during deserialization (load/loads/validate).
- If `load_aliases` is a string (str or bytes) instead of a collection of strings, constructing the field raises `marshmallow.exceptions.StringNotCollectionError`.
- On load, if the primary key is in the input, it is used as before. If it is absent, the field's value comes from the first alias present in the input (aliases are checked in declared order). The loaded value is stored under the field's attribute/name as usual. The alias key is not copied into the output.
- If two or more of the field's keys (the primary key and/or any aliases) are present in the same input mapping, no value is loaded for that field (and its load_default is not applied). A ValidationError is recorded under the field's primary key with the message 'Conflicting keys: {keys}.' Here {keys} is the present keys joined with ', ', in this order: primary key first (if present), then the present aliases in declared order. Example: errors == {'username': ['Conflicting keys: username, userName.']}. Other fields still load normally, and their values appear in the error's valid_data. The message comes from the field's error message key 'alias_conflict', so it can be overridden with `error_messages={'alias_conflict': ...}`, which is formatted with `keys`.
- Aliases count as known keys when checking for unknown fields. With unknown=RAISE, an alias key is not reported as 'Unknown field.'. With unknown=INCLUDE, it is not copied into the result as an extra key.
- Errors from deserializing or validating a field (type errors, or errors raised as ValidationError by `validate=` validators) are recorded under the input key that was actually used. For example, if the value came from alias 'userName' and is invalid, the error is under 'userName'. When the primary key is used, errors stay under the primary key as before.
- Aliases have no effect on serialization (dump/dumps). Output uses only the primary key, and an object attribute named like an alias is not read for dumping.
- When a schema is instantiated, a ValueError is raised if any load field's alias equals a key of any load field: that field's own primary key, another load field's primary key (data_key or name), or an alias of another load field (or the same alias listed twice). The error message contains the text 'load_aliases'. Fields excluded from loading (dump_only=True) are not part of this check.
- With partial loading (partial=True or a collection of field names), a field supplied through an alias counts as present: its value is loaded and validated normally (errors under the alias key). A field with none of its keys present is skipped as before.

## Interface
```python
marshmallow.fields.Field(*, load_default=missing, dump_default=missing, data_key=None, attribute=None, validate=None, pre_load=None, post_load=None, required=False, allow_none=None, load_only=False, dump_only=False, error_messages=None, metadata=None, load_aliases: Sequence[str] | AbstractSet[str] = ())  # also accepted by every Field subclass, e.g. fields.Str(data_key='username', load_aliases=('userName',))
```
```python
Field.default_error_messages gains key 'alias_conflict': 'Conflicting keys: {keys}.'
```

## Examples
- class S(Schema):
    name = fields.Str(data_key='username', load_aliases=('userName',))
S().load({'userName': 'bob'})  # {'name': 'bob'}
- S().load({'username': 'a', 'userName': 'b'})  # ValidationError {'username': ['Conflicting keys: username, userName.']}
- S().dump({'name': 'bob'})  # {'username': 'bob'}

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
