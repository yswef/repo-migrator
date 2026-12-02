# Developer: Yusuf Al-Hamzi (email not supplied)
"""Isolated status boundary for the PHP Mother Panel API.

Route names and app_id were supplied, but the production base URL, exact JSON
schemas and secure token-provider contract remain missing. This module performs
no network I/O and must remain disabled until those details are reviewed.
"""


def integration_status():
    return {
        "configured": False,
        "enabled": False,
        "state": "awaiting_owner_specification",
        "message": "PHP dashboard integration is isolated and inactive; no endpoint, database, or authentication scheme has been assumed.",
        "required_specification": ["API endpoints and payloads", "authentication", "synchronization rules", "conflict policy", "data/privacy requirements"],
    }


def validate_configuration(_configuration):
    """Reject setup until a reviewed contract exists; never accept guessed settings."""
    raise NotImplementedError("Mother Panel configuration requires the production URL, exact JSON contract, and secure token-provider specification.")


# End developer signature: Yusuf Al-Hamzi (email not supplied)
