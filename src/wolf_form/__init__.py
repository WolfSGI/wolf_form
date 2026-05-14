import deform
import colander
from abc import ABC, abstractmethod
from fct_annotate import annotation
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from wolf.rendering.resources import NeededResources
from wolf.abc.resolvers import APIView
from wolf.app.render import html, renderer


@annotation('form_trigger')
class trigger:
    name: str
    title: str
    order: int = 0

    @classmethod
    def find(self, component):
         return sorted(
             tuple(super().find(component)),
             key=lambda x: (x[0]["order"], x[0]["name"])
         )


class Form(ABC, APIView):

    button_name = "__trigger__"

    def __init__(self):
        self.triggers = {}
        self.buttons = []

        for ann, func in trigger.find(self):
            self.triggers[(ann["name"], self.button_name)] = func
            self.buttons.append(
                deform.form.Button(
                    value=self.button_name,
                    name=ann["name"],
                    title=ann["title"]
                )
            )

    def get_initial_data(self, request, *, context=None):
        return {}

    @abstractmethod
    def get_schema(self, request, *, context=None) -> colander.Schema:
        pass

    def get_form(self, request, *, context=None) -> deform.form.Form:
        schema = self.get_schema(request, context=context).bind(
            request=request, context=context
        )
        form = deform.form.Form(schema, buttons=self.buttons)
        initial_data = self.get_initial_data(request, context=context)
        if initial_data:
            appstruct = schema.deserialize(initial_data)
            form.set_appstruct(appstruct)
        self.include_resources(request, form)
        return form

    def include_resources(self, request, form):
        needed = request.get(NeededResources, default=None)
        if needed is not None:
            for rtype, resources in form.get_widget_resources().items():
                for resource in resources:
                    needed.add_resource(resource, rtype)

    @html
    @renderer
    def GET(self, request, *, context=None):
        form = self.get_form(request, context=context)
        return form.render()

    @html
    @renderer
    def POST(self, request, *, context=None):
        data = request.get(Data)
        for trigger in self.triggers:
            if trigger in data.form:
                action = self.triggers[trigger]
                try:
                    return action(request, data.form, context=context)
                except deform.exception.ValidationFailure as e:
                    return e.render()
        raise HTTPError(400)
