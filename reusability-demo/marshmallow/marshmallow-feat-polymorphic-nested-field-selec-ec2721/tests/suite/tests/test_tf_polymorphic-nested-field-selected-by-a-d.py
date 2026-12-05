import pytest

from marshmallow import EXCLUDE, Schema, ValidationError, fields


class PolyCatSchema(Schema):
    name = fields.Str(required=True)
    lives = fields.Int()


class PolyDogSchema(Schema):
    type = fields.Str()
    name = fields.Str(required=True)
    good = fields.Bool()


class Cat:
    def __init__(self, name, lives, type_="cat"):
        self.type = type_
        self.name = name
        self.lives = lives


class Dog:
    def __init__(self, name, good):
        self.name = name
        self.good = good


def make_schema(field_name="pet", **kwargs):
    kwargs.setdefault("schemas", {"cat": PolyCatSchema, "dog": "PolyDogSchema"})
    return Schema.from_dict({field_name: fields.Polymorphic(**kwargs)})()


def test_load_strips_undeclared_discriminator():
    result = make_schema().load({"pet": {"type": "cat", "name": "Tom", "lives": 9}})
    assert result == {"pet": {"name": "Tom", "lives": 9}}


def test_load_keeps_declared_discriminator_and_registry_name():
    result = make_schema().load({"pet": {"type": "dog", "name": "Rex", "good": "yes"}})
    assert result == {"pet": {"type": "dog", "name": "Rex", "good": True}}


def test_missing_discriminator():
    with pytest.raises(ValidationError) as excinfo:
        make_schema().load({"pet": {"name": "Tom"}})
    assert excinfo.value.messages == {
        "pet": ["Missing data for required field 'type'."]
    }


def test_unknown_discriminator_lists_choices():
    with pytest.raises(ValidationError) as excinfo:
        make_schema().load({"pet": {"type": "fish", "name": "Nemo"}})
    assert excinfo.value.messages == {
        "pet": ["Invalid value for 'type'. Must be one of: cat, dog."]
    }


def test_non_mapping_input():
    with pytest.raises(ValidationError) as excinfo:
        make_schema().load({"pet": "cat"})
    assert excinfo.value.messages == {"pet": ["Invalid type."]}


def test_sub_schema_errors_propagate_with_valid_data():
    with pytest.raises(ValidationError) as excinfo:
        make_schema().load({"pet": {"type": "cat", "lives": 9}})
    assert excinfo.value.messages == {
        "pet": {"name": ["Missing data for required field."]}
    }
    assert excinfo.value.valid_data == {"pet": {"lives": 9}}


def test_many_load():
    schema = make_schema("pets", many=True)
    result = schema.load(
        {
            "pets": [
                {"type": "cat", "name": "Tom"},
                {"type": "dog", "name": "Rex"},
            ]
        }
    )
    assert result == {"pets": [{"name": "Tom"}, {"type": "dog", "name": "Rex"}]}


def test_many_per_index_errors():
    schema = make_schema("pets", many=True)
    with pytest.raises(ValidationError) as excinfo:
        schema.load(
            {
                "pets": [
                    {"type": "cat", "name": "Tom"},
                    {"name": "x"},
                    {"type": "fish"},
                    {"type": "dog"},
                    42,
                ]
            }
        )
    assert excinfo.value.messages == {
        "pets": {
            1: ["Missing data for required field 'type'."],
            2: ["Invalid value for 'type'. Must be one of: cat, dog."],
            3: {"name": ["Missing data for required field."]},
            4: ["Invalid type."],
        }
    }
    assert excinfo.value.valid_data == {"pets": [{"name": "Tom"}, {"type": "dog"}]}


def test_many_requires_collection():
    schema = make_schema("pets", many=True)
    with pytest.raises(ValidationError) as excinfo:
        schema.load({"pets": {"type": "cat", "name": "Tom"}})
    assert excinfo.value.messages == {"pets": ["Invalid type."]}


def test_partial_is_forwarded():
    schema = make_schema()
    assert schema.load({"pet": {"type": "cat", "lives": 3}}, partial=True) == {
        "pet": {"lives": 3}
    }
    with pytest.raises(ValidationError):
        schema.load({"pet": {"type": "cat", "lives": 3}})


def test_unknown_is_forwarded():
    data = {"pet": {"type": "cat", "name": "Tom", "extra": 1}}
    with pytest.raises(ValidationError) as excinfo:
        make_schema().load(data)
    assert excinfo.value.messages == {"pet": {"extra": ["Unknown field."]}}
    assert make_schema(unknown=EXCLUDE).load(data) == {"pet": {"name": "Tom"}}


def test_custom_type_field():
    schema = make_schema(type_field="kind", schemas={"cat": PolyCatSchema})
    assert schema.load({"pet": {"kind": "cat", "name": "Tom"}}) == {
        "pet": {"name": "Tom"}
    }
    assert schema.dump({"pet": {"kind": "cat", "name": "Tom", "lives": 1}}) == {
        "pet": {"name": "Tom", "lives": 1, "kind": "cat"}
    }
    with pytest.raises(ValidationError) as excinfo:
        schema.load({"pet": {"type": "cat", "name": "Tom"}})
    assert excinfo.value.messages == {
        "pet": ["Missing data for required field 'kind'."]
    }


def test_dump_by_type_attribute_and_key():
    schema = make_schema()
    assert schema.dump({"pet": Cat("Tom", 9)}) == {
        "pet": {"name": "Tom", "lives": 9, "type": "cat"}
    }
    assert schema.dump({"pet": {"type": "dog", "name": "Rex", "good": True}}) == {
        "pet": {"type": "dog", "name": "Rex", "good": True}
    }


def test_dump_with_type_resolver():
    def resolver(obj):
        return "dog" if isinstance(obj, Dog) else "cat"

    schema = make_schema("pets", many=True, type_resolver=resolver)
    result = schema.dump({"pets": [Dog("Rex", True), Cat("Tom", 9, type_="ignored")]})
    assert result == {
        "pets": [
            {"name": "Rex", "good": True, "type": "dog"},
            {"name": "Tom", "lives": 9, "type": "cat"},
        ]
    }


def test_dump_many():
    schema = make_schema("pets", many=True)
    result = schema.dump(
        {"pets": [Cat("Tom", 9), {"type": "dog", "name": "Rex", "good": False}]}
    )
    assert result == {
        "pets": [
            {"name": "Tom", "lives": 9, "type": "cat"},
            {"type": "dog", "name": "Rex", "good": False},
        ]
    }


def test_dump_unresolvable_raises_value_error():
    schema = make_schema()
    with pytest.raises(ValueError):  # noqa: PT011
        schema.dump({"pet": Dog("Rex", True)})
    with pytest.raises(ValueError):  # noqa: PT011
        schema.dump({"pet": {"type": "fish", "name": "Nemo"}})


def test_schema_instance_options_respected():
    schema = make_schema(schemas={"cat": PolyCatSchema(only=("name",))})
    assert schema.dump({"pet": Cat("Tom", 9)}) == {
        "pet": {"name": "Tom", "type": "cat"}
    }
    assert schema.load({"pet": {"type": "cat", "name": "Tom"}}) == {
        "pet": {"name": "Tom"}
    }


def test_none_handling():
    schema = make_schema(allow_none=True)
    assert schema.load({"pet": None}) == {"pet": None}
    assert schema.dump({"pet": None}) == {"pet": None}


def test_constructor_validation():
    with pytest.raises(ValueError):  # noqa: PT011
        fields.Polymorphic()
    with pytest.raises(ValueError):  # noqa: PT011
        fields.Polymorphic(schemas={})
    with pytest.raises(ValueError):  # noqa: PT011
        fields.Polymorphic(schemas={"cat": PolyCatSchema}, type_resolver="nope")
