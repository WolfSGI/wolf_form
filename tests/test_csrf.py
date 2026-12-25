import time
import colander
import pytest
from http_session import Session
from http_session.meta import Store
from webtest import TestApp
from wolf.app import Application
from wolf.app.middlewares import HTTPSession
from wolf.app.response import Response
from wolf.rendering.ui import UI
from wolf.resolvers.routing import RouteResolver
from wolf_form import Form, TOTPCSRF, trigger


class MemoryStore(Store):
    def __init__(self):
        self.sessions = {}

    def get(self, sid):
        return self.sessions.get(sid)

    def set(self, sid, session):
        self.sessions[sid] = dict(session)

    def delete(self, sid):
        self.sessions.pop(sid, None)

    clear = delete


class Schema(colander.Schema):
    name = colander.SchemaNode(colander.String())


# The same one for all the requests: it must stay as it is.
schema = Schema()


class Hello(Form):

    def get_initial_data(self, request, *, context=None):
        return {"name": "Bob"}

    def get_schema(self, request, *, context=None):
        return schema

    @trigger(name="save", title="Save")
    def save(self, request, data, *, context=None):
        appstruct = self.get_form(request, context=context).validate(data)
        return Response.json(appstruct)

    @trigger(name="delete", title="Delete")
    def delete(self, request, data, *, context=None):
        return Response.json("deleted")


class Open(Hello):
    csrf = False


def login(request):
    session = request.get(Session)
    session.sid = "another-id"
    session["user"] = "bob"
    return Response(200)


def layout(request, *, view, context, name, content):
    return f"<html><body>{content}</body></html>"


def create_app(*components):
    app = Application(
        resolver=RouteResolver(),
        middlewares=[HTTPSession(
            store=MemoryStore(), secret="secret", salt="salt", secure=False,
            TTL=24 * 3600)]
    )
    ui = UI()
    ui.layouts.register(...)(layout)
    app.use(ui, *components)
    app.resolver.router.register("/")(Hello)
    app.resolver.router.register("/open")(Open)
    app.resolver.router.register("/login")(login)
    return app


@pytest.fixture
def app():
    return create_app(TOTPCSRF(secret="any text"))


@pytest.fixture
def client(app):
    return TestApp(app)


EXPIRED = "This form has expired, please submit it again."


def test_accepted(client):
    form = client.get("/").form
    assert form["name"].value == "Bob"
    # The action doesn't receive the token.
    assert form.submit("save").json == {"name": "Bob"}
    assert [node.name for node in schema] == ["name"]


def test_missing(client):
    client.get("/")
    response = client.post("/", {"save": "__trigger__", "name": "Bob"})
    # Displayed again with what was typed, and a valid token.
    response.mustcontain(EXPIRED)
    assert response.form.submit("save").json == {"name": "Bob"}


def test_multipart(client):
    token = client.get("/").form["csrf_token"].value
    data = {"save": "__trigger__", "name": "Bob"}
    files = [("doc", "a.txt", b"text")]
    client.post("/", data, upload_files=files).mustcontain(EXPIRED)
    data["csrf_token"] = token
    response = client.post("/", data, upload_files=files)
    assert response.json == {"name": "Bob"}


@pytest.mark.parametrize("alter", (
    lambda token: ("1" if token[0] == "0" else "0") + token[1:],
    lambda token: token[:-1],
    lambda token: "é" * 8,
))
def test_altered(client, alter):
    form = client.get("/").form
    form["csrf_token"] = alter(form["csrf_token"].value)
    response = form.submit("save")
    response.mustcontain(EXPIRED)
    assert response.form.submit("save").json == {"name": "Bob"}


def test_expired(client, monkeypatch):
    now = time.time()
    clock = [now]
    monkeypatch.setattr("time.time", lambda: clock[0])
    form = client.get("/").form

    clock[0] = now + 3600
    form.submit("save").mustcontain('"Bob"', no=EXPIRED)

    # The HTTP session is still the same one.
    clock[0] = now + 2 * 3600
    form.submit("save").mustcontain(EXPIRED)


def test_another_http_session(app, client):
    token = TestApp(app).get("/").form["csrf_token"].value
    form = client.get("/").form
    assert form["csrf_token"].value != token
    form["csrf_token"] = token
    form.submit("save").mustcontain(EXPIRED)


def test_action_without_validation(app, client):
    form = client.get("/").form
    assert form.submit("delete").json == "deleted"

    foreign = TestApp(app).get("/").form["csrf_token"].value
    for token in ({}, {"csrf_token": foreign}):
        response = client.post(
            "/", {"delete": "__trigger__", "name": "Alice", **token})
        response.mustcontain(EXPIRED, no="deleted")
        assert response.form["name"].value == "Alice"
        assert response.form.submit("delete").json == "deleted"


def test_action_without_validation_nor_csrf(client):
    client.post("/open", {"delete": "__trigger__"}).mustcontain("deleted")


def test_no_cookie(app, client):
    form = client.get("/").form
    client.reset()
    form.submit("save").mustcontain(EXPIRED)


def test_changes_at_login(client):
    form = client.get("/").form
    client.get("/login")
    form.submit("save").mustcontain(EXPIRED)
    assert client.get("/").form.submit("save").json == {"name": "Bob"}


def test_form_without_csrf(client):
    form = client.get("/open").form
    assert "csrf_token" not in form.fields
    assert form.submit("save").json == {"name": "Bob"}


def test_not_installed():
    form = TestApp(create_app()).get("/").form
    assert "csrf_token" not in form.fields
    assert form.submit("save").json == {"name": "Bob"}


def test_secret_is_not_displayed():
    assert "text" not in repr(TOTPCSRF(secret="any text"))
