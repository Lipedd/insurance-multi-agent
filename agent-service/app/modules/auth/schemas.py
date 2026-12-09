import re
from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=6, max_length=128)


class RegisterRequest(LoginRequest):
    username: str = Field(min_length=2, max_length=80, pattern=r"^[\w\-]+$")
    email: str = Field(max_length=160)

    @field_validator("email")
    @classmethod
    def email_format(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("邮箱格式不正确")
        return value
