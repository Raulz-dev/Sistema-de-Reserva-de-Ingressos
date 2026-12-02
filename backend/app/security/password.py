from anyio import CapacityLimiter
from pwdlib import PasswordHash

password_work_limiter = CapacityLimiter(4)

# Generated with PasswordHash.recommended() for uniform work on unknown accounts.
DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$x1qwiEeBcuvEhi7BnldrFw"
    "$nPwwy/YGEEcDcYIckmAHQYcv0+bQjoV8PW2q4HQiySE"
)


class PasswordHasher:
    def __init__(self) -> None:
        self._password_hash = PasswordHash.recommended()

    def hash(self, password: str) -> str:
        return self._password_hash.hash(password)

    def verify(self, password: str, password_hash: str) -> bool:
        return self._password_hash.verify(password, password_hash)
