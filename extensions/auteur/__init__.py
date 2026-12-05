"""Auteur: director-first performance capture -> stylized film, inside Blender."""
from . import body, ditherlink, face, handtone, lights, performance, shots, stepping, style, ui

_modules = (performance, face, body, lights, shots, stepping, style, handtone, ditherlink, ui)
_registered = False


def register():
    global _registered
    if _registered:
        unregister()
    for m in _modules:
        m.register()
    _registered = True


def unregister():
    global _registered
    for m in reversed(_modules):
        m.unregister()
    _registered = False
