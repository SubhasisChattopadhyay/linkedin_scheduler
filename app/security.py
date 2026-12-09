from cryptography.fernet import Fernet, InvalidToken
from app.config import settings

def _fernet() -> Fernet:
    if not settings.fernet_key:
        raise RuntimeError("FERNET_KEY is missing. Generate one and set it in .env.")
    try:
        return Fernet(settings.fernet_key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError("FERNET_KEY is invalid. Generate a valid Fernet key.") from exc

def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")

def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("Stored token cannot be decrypted. Check FERNET_KEY.") from exc
