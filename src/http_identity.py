"""How the app identifies itself to the public data services it calls.

An honest, generic client name: no email or other contact details (the
owner's rule is that nothing personal goes into requests), and not a
borrowed browser string. If a service asks for contact details, ask the
owner before adding any.
"""

USER_AGENT = "TexasLandCheck/1.0"
