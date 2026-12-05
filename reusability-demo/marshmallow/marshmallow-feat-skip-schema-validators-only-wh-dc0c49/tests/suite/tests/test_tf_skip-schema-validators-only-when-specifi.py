import pytest

from marshmallow import Schema, ValidationError, fields, validates, validates_schema
from marshmallow.exceptions import StringNotCollectionError


def make_schema(skip, *, index_errors=True, pass_collection=False, data_key=None):
    class Meta:
        pass

    Meta.index_errors = index_errors

    class S(Schema):
        password = fields.Str(data_key=data_key)
        confirm = fields.Str()
        age = fields.Int()

        @validates_schema(skip_on_field_errors=skip, pass_collection=pass_collection)
        def check(self, data, **kwargs):
            raise ValidationError("ran")

    S.Meta = Meta
    S.opts.index_errors = index_errors
    return S


def load_errors(schema, data, **kwargs):
    with pytest.raises(ValidationError) as excinfo:
        schema.load(data, **kwargs)
    return excinfo.value.messages


def test_collection_runs_when_unrelated_field_fails():
    S = make_schema(("password", "confirm"))
    errors = load_errors(S(), {"password": "a", "confirm": "b", "age": "x"})
    assert set(errors) == {"age", "_schema"}
    assert errors["_schema"] == ["ran"]


def test_collection_skips_when_listed_field_fails():
    S = make_schema(("password", "confirm"))
    errors = load_errors(S(), {"password": 1, "confirm": "b", "age": 3})
    assert set(errors) == {"password"}


def test_list_and_set_accepted():
    for skip in (["confirm"], {"confirm"}, frozenset({"confirm"})):
        S = make_schema(skip)
        errors = load_errors(S(), {"password": "a", "confirm": 2})
        assert set(errors) == {"confirm"}
        errors = load_errors(S(), {"password": 1, "confirm": "b"})
        assert set(errors) == {"password", "_schema"}


def test_bool_semantics_unchanged():
    S_true = make_schema(True)
    errors = load_errors(S_true(), {"password": "a", "confirm": "b", "age": "x"})
    assert set(errors) == {"age"}
    S_false = make_schema(False)
    errors = load_errors(S_false(), {"password": 1, "confirm": "b"})
    assert set(errors) == {"password", "_schema"}


def test_empty_collection_never_skips():
    S = make_schema(())
    errors = load_errors(S(), {"password": 1, "confirm": 2, "age": "x"})
    assert set(errors) == {"password", "confirm", "age", "_schema"}


def test_data_key_mapping():
    S = make_schema(("password",), data_key="pwd")
    errors = load_errors(S(), {"pwd": 1, "confirm": "b"})
    assert set(errors) == {"pwd"}
    S2 = make_schema(("confirm",), data_key="pwd")
    errors = load_errors(S2(), {"pwd": 1, "confirm": "b"})
    assert set(errors) == {"pwd", "_schema"}


def test_many_per_item_skip_with_index_errors():
    S = make_schema(("password",))
    data = [
        {"password": 1, "confirm": "a"},
        {"password": "a", "confirm": "a", "age": "x"},
        {"password": "a", "confirm": "a"},
    ]
    errors = load_errors(S(many=True), data)
    assert set(errors[0]) == {"password"}
    assert set(errors[1]) == {"age", "_schema"}
    assert errors[2] == {"_schema": ["ran"]}


def test_many_without_index_errors_skips_globally():
    calls = []

    class S(Schema):
        class Meta:
            index_errors = False

        password = fields.Str()
        age = fields.Int()

        @validates_schema(skip_on_field_errors=("password",))
        def check(self, data, **kwargs):
            calls.append(data)

    data = [{"password": 1}, {"password": "a"}]
    errors = load_errors(S(many=True), data)
    assert calls == []
    assert set(errors) == {"password"}

    calls.clear()
    errors = load_errors(S(many=True), [{"password": "a", "age": "x"}, {"password": "b"}])
    assert len(calls) == 2
    assert set(errors) == {"age"}


def test_many_pass_collection_skips_if_any_item_failed():
    calls = []

    class S(Schema):
        password = fields.Str()
        age = fields.Int()

        @validates_schema(pass_collection=True, skip_on_field_errors=("password",))
        def check(self, data, **kwargs):
            calls.append(data)

    load_errors(S(many=True), [{"password": "a"}, {"password": 1}])
    assert calls == []
    load_errors(S(many=True), [{"password": "a"}, {"password": "b", "age": "x"}])
    assert len(calls) == 1


def test_unknown_field_raises_value_error_on_load():
    class S(Schema):
        password = fields.Str()

        @validates_schema(skip_on_field_errors=("nope",))
        def check(self, data, **kwargs):
            pass

    schema = S()  # no error at definition / instantiation
    with pytest.raises(ValueError, match='"nope" field does not exist.'):
        schema.load({"password": "a"})
    with pytest.raises(ValueError):
        schema.validate({"password": "a"})


def test_declared_but_excluded_field_accepted():
    calls = []

    class S(Schema):
        password = fields.Str()
        confirm = fields.Str()

        @validates_schema(skip_on_field_errors=("confirm",))
        def check(self, data, **kwargs):
            calls.append(data)

    assert S(only=("password",)).load({"password": "a"}) == {"password": "a"}
    assert calls == [{"password": "a"}]


def test_plain_string_raises_at_decoration():
    with pytest.raises(StringNotCollectionError):

        class S(Schema):
            password = fields.Str()

            @validates_schema(skip_on_field_errors="password")
            def check(self, data, **kwargs):
                pass


def test_nested_errors_count():
    class Inner(Schema):
        x = fields.Int()

    class S(Schema):
        inner = fields.Nested(Inner)
        other = fields.Str()

        @validates_schema(skip_on_field_errors=("inner",))
        def check(self, data, **kwargs):
            raise ValidationError("ran")

    errors = load_errors(S(), {"inner": {"x": "bad"}, "other": "a"})
    assert set(errors) == {"inner"}
    errors = load_errors(S(), {"inner": {"x": 1}, "other": 5})
    assert set(errors) == {"other", "_schema"}


def test_field_validator_errors_count():
    class S(Schema):
        password = fields.Str()
        age = fields.Int()

        @validates("password")
        def check_password(self, value, **kwargs):
            if len(value) < 3:
                raise ValidationError("too short")

        @validates_schema(skip_on_field_errors=("password",))
        def check(self, data, **kwargs):
            raise ValidationError("ran")

    errors = load_errors(S(), {"password": "ab"})
    assert errors == {"password": ["too short"]}
    errors = load_errors(S(), {"password": "abcd", "age": "x"})
    assert set(errors) == {"age", "_schema"}


def test_runs_with_no_errors_and_returns_data():
    calls = []

    class S(Schema):
        password = fields.Str()
        confirm = fields.Str()

        @validates_schema(skip_on_field_errors=("password", "confirm"))
        def check(self, data, **kwargs):
            calls.append(data)

    assert S().load({"password": "a", "confirm": "a"}) == {
        "password": "a",
        "confirm": "a",
    }
    assert len(calls) == 1


def test_validate_method_respects_collection():
    S = make_schema(("password",))
    assert set(S().validate({"password": 1})) == {"password"}
    assert set(S().validate({"password": "a", "age": "x"})) == {"age", "_schema"}


def test_errors_from_other_schema_validators_do_not_cause_skip():
    calls = []

    class S(Schema):
        password = fields.Str()

        @validates_schema(pass_collection=True, skip_on_field_errors=False)
        def first(self, data, **kwargs):
            raise ValidationError("bad", "password")

        @validates_schema(skip_on_field_errors=("password",))
        def second(self, data, **kwargs):
            calls.append(data)

    errors = load_errors(S(), {"password": "a"})
    assert errors == {"password": ["bad"]}
    assert len(calls) == 1
