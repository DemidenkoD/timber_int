"""Provider integrations (normalized at the boundary).

Sub-packages (``open_meteo``, ``owm``, ``warnings``, ...) translate provider
payloads into the normalized types defined here. Domain and workflow code must
depend on the normalized contracts, never on provider wire formats.
"""
