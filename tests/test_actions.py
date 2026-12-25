import colander
import pytest
from webtest import TestApp
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver
from wolf_form import Form, trigger


BUTTON = ("save", "__trigger__")


class Show(Form):

    def get_schema(self, request, *, context=None):
        return colander.Schema()

    @trigger(name="save", title="Save")
    def save(self, request, data, *, context=None):
        """Display the data as the action receives them."""
        return Response.json([
            [name, value if isinstance(value, str) else value.read().decode()]
            for name, value in data
        ])

    @trigger(name="delete", title="Delete")
    def delete(self, request, data, *, context=None):
        return Response.json("deleted")


@pytest.fixture
def client():
    app = Application(resolver=RouteResolver())
    app.resolver.router.register("/")(Show)
    return TestApp(app)


def post_multipart(client, pairs):
    body = "".join(
        f'--limit\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        f"{value}\r\n"
        for name, value in pairs
    )
    # Not `content_type`: webtest would encode the body again.
    return client.post("/", f"{body}--limit--\r\n", headers={
        "Content-Type": "multipart/form-data; boundary=limit"})


@pytest.mark.parametrize("pairs", (
    # A field with the name of the button.
    [("save", "typed"), BUTTON],
    [BUTTON, ("save", "typed")],
    # Repeated names.
    [("tag", "a"), ("tag", "b"), BUTTON, ("tag", "c")],
))
def test_data_are_kept(client, pairs):
    expected = [list(pair) for pair in pairs]
    assert client.post("/", pairs).json == expected
    assert post_multipart(client, pairs).json == expected


def test_file(client):
    response = client.post("/", [BUTTON], upload_files=[
        ("save", "a.txt", b"first"), ("doc", "b.txt", b"second")])
    assert sorted(response.json) == [
        ["doc", "second"], ["save", "__trigger__"], ["save", "first"]]


def test_other_action(client):
    assert client.post("/", {"delete": "__trigger__"}).json == "deleted"


def test_no_action(client):
    client.post("/", {"other": "__trigger__"}, status=400)
    client.post("/", {"save": "typed"}, status=400)
    client.post("/", "", content_type="", status=400)
    client.post_json("/", {"save": "__trigger__"}, status=400)
