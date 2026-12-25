"""Wolf Form
"""

from abc import ABC, abstractmethod
from typing import Mapping

import deform
import colander
from fct_annotate import annotation
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from wolf.rendering.html import BoundResources
from wolf.resolvers import APIView
from wolf.rendering import html, renderer
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol
from wolf_form.csrf import MESSAGE, CSRFNode, CSRFToken, TOTPCSRF


__all__ = ["Form", "trigger", "TOTPCSRF"]


@annotation('form_button')
class trigger:
    """Form Trigger, defining form actions to use as deform buttons.
    """
    name: str
    title: str
    order: int = 0

    @classmethod
    def find(cls, component):
        """Find decorated methods ordered by `order`.
        """
        return sorted(
            tuple(super().find(component)),
            key=lambda x: (x[0]["order"], x[0]["name"])
        )


class Form(ABC, APIView):
    """Form View using the trigger decorator to define form actions.
    """
    button_name = "__trigger__"
    # Only if `TOTPCSRF` is installed: see `wolf_form.csrf`.
    csrf = True

    def __init__(self):
        self.triggers = {}
        self.buttons = []

        for ann, func in trigger.find(self):
            self.triggers[ann["name"]] = func
            self.buttons.append(
                deform.form.Button(
                    value=self.button_name,
                    name=ann["name"],
                    title=ann["title"]
                )
            )

    def find_action(self, data):
        """The action of the submitted button, or None.
        """
        for name, value in data:
            if value == self.button_name and name in self.triggers:
                return self.triggers[name]
        return None

    def is_protected(self, request: RequestProtocol) -> bool:
        return self.csrf and CSRFToken in request.services.registry

    def get_initial_data(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> Mapping:
        """Returns a mapping containing the initial form data.
        """
        return {}

    @abstractmethod
    def get_schema(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> colander.Schema:
        """Colander schema on which the form is based.

        The returned schema doesn't need to be bound. The binding of the
        schema is done in the `get_form` method.
        """

    def get_form(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> deform.form.Form:
        """Deform Form object used to render the actual form view.

        This method binds the Colander schema returned by `get_schema`
        using `request` and `context`.

        The form is populated by a deserialization of the mapping
        of the initial data fetched through `get_initial_data`.

        The necessary deform resources are then fed to the
        `NeededResources` service thanks to `include_resources`.

        The CSRF token is added to the bound schema, if `TOTPCSRF` is
        installed.
        """
        schema = self.get_schema(request, context=context).bind(
            request=request, context=context
        )
        initial_data = self.get_initial_data(request, context=context)
        if initial_data:
            appstruct = schema.deserialize(initial_data)
        if self.is_protected(request):
            # After the initial data, which have no token.
            schema.add(CSRFNode(name="csrf_token").bind(
                request=request, context=context))
        form = deform.form.Form(schema, buttons=self.buttons)
        if initial_data:
            form.set_appstruct(appstruct)
        self.include_resources(request, form)
        return form

    def include_resources(
            self,
            request: RequestProtocol,
            form: deform.form.Form) -> None:
        """Include the resources needed by the form widgets.
        """
        needed = request.get(BoundResources, default=None)
        if needed is not None:
            for rtype, resources in form.get_widget_resources().items():
                for resource in resources:
                    needed.add_resource(resource, rtype)

    @html
    @renderer
    def GET(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> str:
        """Initial rendering of the form.
        """
        form = self.get_form(request, context=context)
        return form.render()

    def render_expired(
            self,
            request: RequestProtocol,
            data,
            *, context=None
    ) -> str:
        """Display the form again, with what was typed and a fresh token.
        """
        form = self.get_form(request, context=context)
        try:
            form.validate(data)
        except deform.exception.ValidationFailure:
            pass  # The fields show their own errors.
        form.error = colander.Invalid(form.schema, MESSAGE)
        return form.render()

    @html
    @renderer
    def POST(
            self,
            request: RequestProtocol,
            *, context=None
    ) -> str | ResponseProtocol:
        """Handling of the form submission through the POST method.

        The CSRF token is checked before the action, whatever it does.
        """
        data = request.get(Data).form or []
        if (action := self.find_action(data)) is None:
            raise HTTPError(400)
        if self.is_protected(request):
            token = next(
                (value for name, value in data if name == "csrf_token"), "")
            if not request.get(CSRFToken).verify(token):
                return self.render_expired(request, data, context=context)
        try:
            return action(request, data, context=context)
        except deform.exception.ValidationFailure as e:
            return e.render()
