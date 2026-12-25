"""Protect the forms against cross-site request forgery.

Install it on the application, after the `HTTPSession` middleware that it
needs, and all its forms are protected::

    app = Application(
        resolver=RouteResolver(),
        middlewares=[HTTPSession(...)]
    )
    app.use(TOTPCSRF(secret="..."))

A form that doesn't need it says so with `csrf = False`.

The token is checked by `form.validate(data)`: an action that doesn't validate
its data is not protected.
"""

import time
from dataclasses import dataclass, field
from html import escape
from hmac import compare_digest, digest

import colander
import deform
from http_session import Session
from wolf.app.pluggability import Installable


MESSAGE = "This form has expired, please submit it again."


class CSRFToken:
    """The token of a HTTP session. It changes with time, and with the id of
    the HTTP session: when a user logs in or out.
    """

    def __init__(self, session: Session, secret: str, time_limit: int):
        self.session = session
        self.secret = secret
        self.time_limit = time_limit

    def _new(self, period: int) -> str:
        # The id is read each time: the view can change it.
        message = f"{self.session.sid}:{period}"
        return digest(self.secret.encode(), message.encode(), "sha256").hex()

    def _period(self) -> int:
        return int(time.time() // self.time_limit)

    def get(self) -> str:
        if not self.session:
            # An empty HTTP session is not kept: its id would be another one
            # when the form is submitted.
            self.session.save()
        return self._new(self._period())

    def verify(self, token: str) -> bool:
        """Accept the token of the current period, and the previous one."""
        period = self._period()
        return any(
            compare_digest(token.encode(), self._new(accepted).encode())
            for accepted in (period, period - 1)
        )


@dataclass(kw_only=True)
class TOTPCSRF(Installable):
    """Give its `CSRFToken` to each request.

    A token is accepted for at least `time_limit` seconds, and at most twice
    as long.
    """
    # It must not end up in a log.
    secret: str = field(repr=False)
    time_limit: int = 3600

    def install(self, application):
        application.services.register_factory(
            CSRFToken,
            lambda svcs_container: CSRFToken(
                svcs_container.get(Session), self.secret, self.time_limit)
        )


@colander.deferred
def deferred_csrf_value(node, kw):
    return kw["request"].get(CSRFToken).get()


@colander.deferred
def deferred_csrf_validator(node, kw):
    csrf = kw["request"].get(CSRFToken)

    def csrf_validate(node, value):
        if not csrf.verify(value):
            raise colander.Invalid(node, MESSAGE)

    return csrf_validate


class CSRFWidget(deform.widget.HiddenWidget):
    """Always render a fresh token, even when the form is displayed again
    after an error: the one that was submitted may have expired.
    """

    def serialize(self, field, cstruct, **kw):
        token = field.schema.bindings["request"].get(CSRFToken).get()
        html = super().serialize(field, token, **kw)
        if field.error:
            # deform doesn't show the errors of the hidden fields.
            html = f'<p class="text-danger">{escape(field.errormsg)}</p>{html}'
        return html


class CSRFNode(colander.SchemaNode):
    schema_type = colander.String
    widget = CSRFWidget()
    default = deferred_csrf_value
    validator = deferred_csrf_validator
    missing_msg = MESSAGE

    def deserialize(self, cstruct=colander.null):
        super().deserialize(cstruct)
        # Checked, and of no use for the action.
        return colander.drop
