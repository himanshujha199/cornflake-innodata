# Allow validates_schema(skip_on_field_errors=...) to accept a collection of field names

We have schema-level validators that only depend on a few fields. For example, a password-confirmation validator only needs `password` and `confirm` to be valid. Today `skip_on_field_errors` only takes True or False. With True, the validator is skipped whenever any field fails, even an unrelated one, so users don't see the mismatch error alongside other errors. With False, the validator also runs when `password` or `confirm` themselves failed, which can crash or give misleading errors. We'd like to pass the names of the fields the validator depends on, so it is skipped only when one of those fields has an error.

## Requirements
- `marshmallow.validates_schema` accepts `skip_on_field_errors` as either a bool or a collection of field names (e.g. a tuple, list, set or frozenset of strings). The default is still `True`.
- Bool values keep their existing behaviour: `True` skips the validator when any field-level error occurred, and `False` always runs it.
- With a collection, the validator is skipped if and only if at least one listed field has a field-level error. Errors on fields that aren't listed don't cause a skip. An empty collection never causes a skip.
- Field-level errors are the errors recorded before schema-level validation starts: errors from deserializing a field, errors raised by `@validates` field validators, and errors from `Nested` fields (any nested error counts as an error for that Nested field). Errors raised by other schema-level validators don't count.
- Listed names are schema attribute names (the names the fields are declared under). If a field has a `data_key`, its errors are looked up under that data_key. So if `password = fields.Str(data_key='pwd')` fails, a validator listing `'password'` is skipped.
- With `many=True` and `pass_collection=False` (the validator gets one item at a time) and `index_errors` on (the default), the check is done per item. The validator is skipped only for items whose listed fields have errors, and still runs for the other items. Errors those runs raise are stored under the item's index as usual.
- With `many=True` and `index_errors=False` in the schema's `class Meta`, errors aren't indexed. The check is then global: if any item has an error on a listed field, the validator is skipped for every item.
- With `many=True` and `pass_collection=True`, the validator (called once with the whole collection) is skipped if any item has an error on a listed field.
- Listed names are checked when the schema loads data (`load`/`loads`/`validate`), not when the class is defined or instantiated. A name that isn't a declared field raises `ValueError` with the message `'"<name>" field does not exist.'`. This happens even when the data has no errors. A name that is declared on the schema but left out by `only`/`exclude` is accepted, and that field never counts as having an error (same as `@validates`).
- Passing a plain string (e.g. `skip_on_field_errors='password'`) raises `marshmallow.exceptions.StringNotCollectionError` when the decorator is applied. Any other value that is neither a bool nor a non-string, non-mapping collection raises `TypeError` when the decorator is applied.

## Interface
```python
marshmallow.validates_schema(fn=None, *, pass_collection: bool = False, pass_original: bool = False, skip_on_field_errors: bool | typing.Collection[str] = True)
```

## Examples
- class S(Schema):
    password = fields.Str()
    confirm = fields.Str()
    age = fields.Int()

    @validates_schema(skip_on_field_errors=('password', 'confirm'))
    def check(self, data, **kwargs):
        if data['password'] != data['confirm']:
            raise ValidationError('Passwords do not match')

S().load({'password': 'a', 'confirm': 'b', 'age': 'x'})
# ValidationError: {'age': ['Not a valid integer.'], '_schema': ['Passwords do not match']}
S().load({'password': 1, 'confirm': 'b'})
# ValidationError: {'password': ['Not a valid string.']}  (validator skipped)

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
