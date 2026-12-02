# Developer: Yusuf Al-Hamzi (email not supplied)
"""Secure GitHub token storage using the operating-system credential vault."""
SERVICE_NAME = "RepoMigrator.GitHub"
ACCOUNT_NAME = "github-token"


def _backend():
    try:
        import keyring
        backend = keyring.get_keyring()
        # Never fall back to plaintext or an insecure null backend.
        name = (backend.__class__.__module__ + "." + backend.__class__.__name__).lower()
        if "fail" in name or "null" in name:
            raise RuntimeError("No secure credential vault is available on this device.")
        return keyring
    except ImportError as exc:
        raise RuntimeError("Secure credential storage is unavailable. Reinstall the application.") from exc


def save_token(token):
    if not token or not str(token).strip():
        raise ValueError("GitHub token is empty.")
    _backend().set_password(SERVICE_NAME, ACCOUNT_NAME, str(token).strip())


def load_token():
    return _backend().get_password(SERVICE_NAME, ACCOUNT_NAME)


def delete_token():
    kr = _backend()
    try:
        kr.delete_password(SERVICE_NAME, ACCOUNT_NAME)
    except kr.errors.PasswordDeleteError:
        pass
# End developer signature: Yusuf Al-Hamzi (email not supplied)
