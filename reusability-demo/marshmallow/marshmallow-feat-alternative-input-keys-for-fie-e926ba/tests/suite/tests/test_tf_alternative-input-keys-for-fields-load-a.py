import pytest

from marshmallow import INCLUDE, RAISE, Schema, ValidationError, fields
from marshmallow.exceptions import StringNotCollectionError


class UserSchema(Schema):
    name = fields.Str(data_key="username", load_aliases=("userName", "user_name"))
    age = fields.Int()


def test_primary_key_used():
    assert UserSchema().load({"username": "bob"}) == {"name": "bob"}


def test_alias_used_when_primary_absent():
    assert UserSchema().load({"userName": "bob", "age": 3}) == {"name": "bob", "age": 3}


def test_second_alias_used():
    assert UserSchema().load({"user_name": "bob"}) == {"name": "bob"}


def test_alias_without_data_key():
    class S(Schema):
        username = fields.Str(load_aliases=("userName",))

    assert S().load({"userName": "x"}) == {"username": "x"}


def test_conflict_primary_and_alias():
    with pytest.raises(ValidationError) as exc:
        UserSchema().load({"username": "a", "userName": "b", "age": 1})
    assert exc.value.messages == {
        "username": ["Conflicting keys: username, userName."]
    }
    assert exc.value.valid_data == {"age": 1}


def test_conflict_two_aliases_ordered():
    with pytest.raises(ValidationError) as exc:
        UserSchema().load({"user_name": "b", "userName": "a"})
    assert exc.value.messages == {
        "username": ["Conflicting keys: userName, user_name."]
    }


def test_conflict_custom_message():
    class S(Schema):
        name = fields.Str(
            load_aliases=("nm",),
            error_messages={"alias_conflict": "Dup {keys}!"},
        )

    with pytest.raises(ValidationError) as exc:
        S().load({"name": "a", "nm": "b"})
    assert exc.value.messages == {"name": ["Dup name, nm!"]}


def test_alias_not_unknown_raise():
    assert UserSchema(unknown=RAISE).load({"userName": "x"}) == {"name": "x"}


def test_alias_not_included_with_include():
    result = UserSchema(unknown=INCLUDE).load({"userName": "x", "extra": 1})
    assert result == {"name": "x", "extra": 1}


def test_error_under_used_key():
    with pytest.raises(ValidationError) as exc:
        UserSchema().load({"userName": 42})
    assert exc.value.messages == {"userName": ["Not a valid string."]}


def test_validator_error_under_used_key():
    def must_be_ok(value):
        if value != "ok":
            raise ValidationError("bad value")

    class S(Schema):
        name = fields.Str(load_aliases=("nm",), validate=must_be_ok)

    with pytest.raises(ValidationError) as exc:
        S().load({"nm": "bad"})
    assert exc.value.messages == {"nm": ["bad value"]}


def test_dump_unaffected():
    schema = UserSchema()
    assert schema.dump({"name": "bob"}) == {"username": "bob"}
    assert schema.dump({"userName": "bob"}) == {}


def test_string_aliases_raise():
    with pytest.raises(StringNotCollectionError):
        fields.Str(load_aliases="userName")


def test_alias_collides_with_other_field_name():
    class S(Schema):
        a = fields.Str(load_aliases=("b",))
        b = fields.Str()

    with pytest.raises(ValueError, match="load_aliases"):
        S()


def test_alias_collides_with_other_alias_and_data_key():
    class S1(Schema):
        a = fields.Str(load_aliases=("x",))
        b = fields.Str(load_aliases=("x",))

    class S2(Schema):
        a = fields.Str(load_aliases=("k",))
        b = fields.Str(data_key="k")

    with pytest.raises(ValueError, match="load_aliases"):
        S1()
    with pytest.raises(ValueError, match="load_aliases"):
        S2()


def test_dump_only_field_not_in_collision_check():
    class S(Schema):
        a = fields.Str(load_aliases=("b",))
        b = fields.Str(dump_only=True)

    assert S().load({"b": "v"}) == {"a": "v"}


def test_partial_alias_counts_as_present():
    class S(Schema):
        name = fields.Str(required=True, load_aliases=("nm",))
        other = fields.Int(required=True)

    assert S().load({"nm": "v"}, partial=True) == {"name": "v"}
    assert S().load({"nm": "v"}, partial=("name", "other")) == {"name": "v"}
    with pytest.raises(ValidationError) as exc:
        S().load({"nm": 5}, partial=True)
    assert exc.value.messages == {"nm": ["Not a valid string."]}
