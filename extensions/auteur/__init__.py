"""Auteur: director-first performance capture -> stylized film, inside Blender."""
from . import body, face, handtone, lights, moves, performance, shots, stepping, style, ui

_modules = (performance, face, body, lights, moves, shots, stepping, style, handtone, ui)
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
