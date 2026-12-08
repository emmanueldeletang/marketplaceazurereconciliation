"""Minimal stand-in for Flask, used ONLY by the offline tests when Flask is
not installed. It runs the real view functions and renders the real Jinja2
templates, so routes, templates and state are exercised end to end."""
import re
import sys
import types
from urllib.parse import urlencode

import jinja2

_ctx = {"app": None, "session": {}, "flashes": []}


class _Req:
    def __init__(self):
        self.args, self.form, self.method, self.referrer, self._json = {}, {}, "GET", None, None

    def get_json(self, force=False):
        return self._json


request = _Req()
session = _ctx["session"]


class Response:
    def __init__(self, body, status=200, location=None):
        self.body, self.status, self.location = body, status, location


class Flask:
    def __init__(self, name):
        import os
        root = os.path.dirname(os.path.abspath(sys.modules[name].__file__)) if name in sys.modules and hasattr(sys.modules[name], "__file__") else os.getcwd()
        self.config, self.extensions, self.rules, self.cps = {}, {}, {}, []
        self.env = jinja2.Environment(loader=jinja2.FileSystemLoader(os.path.join(root, "templates")), autoescape=True)
        self.env.globals.update(url_for=url_for, get_flashed_messages=get_flashed_messages)
        self.env.filters["tojson"] = lambda v, indent=None: __import__("json").dumps(v, indent=indent, ensure_ascii=False, default=str)
        _ctx["app"] = self

    def route(self, rule, methods=("GET",)):
        def deco(f):
            self.rules[f.__name__] = (rule, f, set(methods))
            return f
        return deco

    def get(self, rule):
        return self.route(rule, ("GET",))

    def post(self, rule):
        return self.route(rule, ("POST",))

    def context_processor(self, f):
        self.cps.append(f)
        return f

    # test client -------------------------------------------------------------
    def call(self, method, path, form=None, args=None, json=None):
        path_only = path.split("?")[0]
        for name, (rule, f, methods) in self.rules.items():
            rx = "^" + re.sub(r"<(?:\w+:)?(\w+)>", r"(?P<\1>[^/]+)", rule) + "$"
            m = re.match(rx, path_only)
            if m and method in methods:
                request.method, request.form, request.args, request._json = method, form or {}, args or {}, json
                out = f(**m.groupdict())
                return out if isinstance(out, Response) else Response(out)
        raise KeyError(f"{method} {path}")


def url_for(endpoint, **kw):
    if endpoint == "static":
        return "/static/" + kw["filename"]
    rule = _ctx["app"].rules[endpoint][0]
    for k in list(kw):
        if f"<{k}>" in rule:
            rule = rule.replace(f"<{k}>", str(kw.pop(k)))
    kw = {k: v for k, v in kw.items() if v not in (None, "")}
    return rule + ("?" + urlencode(kw) if kw else "")


def render_template(name, **ctx):
    app = _ctx["app"]
    for cp in app.cps:
        ctx = {**cp(), **ctx}
    return app.env.get_template(name).render(**ctx)


def redirect(loc):
    return Response("", 302, loc)


def flash(msg, cat="message"):
    _ctx["flashes"].append((cat, msg))


def get_flashed_messages(with_categories=False):
    out, _ctx["flashes"][:] = list(_ctx["flashes"]), []
    return out if with_categories else [m for _, m in out]


def jsonify(obj):
    return Response(__import__("json").dumps(obj, default=str))


def install():
    mod = types.ModuleType("flask")
    for n in ("Flask", "request", "session", "url_for", "render_template", "redirect", "flash", "get_flashed_messages", "jsonify"):
        setattr(mod, n, globals()[n])
    sys.modules["flask"] = mod
