from marshmallow import Schema, fields


class StrengthCatSchemaEc27(Schema):
    name = fields.Str(required=True)
    lives = fields.Int()


class StrengthDogSchemaEc27(Schema):
    type = fields.Str()
    name = fields.Str(required=True)


class StrengthKindSchemaEc27(Schema):
    kind = fields.Str(data_key="type")
    name = fields.Str(required=True)


def _schema(field_name="pet", **kwargs):
    kwargs.setdefault(
        "schemas", {"cat": StrengthCatSchemaEc27, "dog": StrengthDogSchemaEc27}
    )
    return Schema.from_dict({field_name: fields.Polymorphic(**kwargs)})()


def test_polymorphic_in_all():
    assert "Polymorphic" in fields.__all__


def test_load_keeps_discriminator_declared_via_data_key():
    schema = _schema(schemas={"bird": StrengthKindSchemaEc27})
    result = schema.load({"pet": {"type": "bird", "name": "Tweety"}})
    assert result == {"pet": {"kind": "bird", "name": "Tweety"}}


def test_dump_overrides_sub_schema_discriminator_value():
    schema = _schema(type_resolver=lambda obj: "dog")
    result = schema.dump({"pet": {"type": "other", "name": "Rex"}})
    assert result == {"pet": {"type": "dog", "name": "Rex"}}


def test_many_load_forwards_partial():
    schema = _schema("pets", many=True)
    result = schema.load(
        {"pets": [{"type": "cat", "lives": 3}, {"type": "dog"}]}, partial=True
    )
    assert result == {"pets": [{"lives": 3}, {"type": "dog"}]}
