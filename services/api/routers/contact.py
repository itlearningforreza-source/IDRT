"""
Contact router — public contact form (stored in DB; email delivery is a deployment concern).
"""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_session_dependency, ContactSubmission

router = APIRouter()


class ContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    email: str = Field(..., min_length=3, max_length=255)
    subject: str = Field(default="", max_length=300)
    message: str = Field(..., min_length=1, max_length=5000)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v:
            raise ValueError("Invalid email address")
        return v


@router.post("/contact", status_code=201)
async def submit_contact(body: ContactRequest, request: Request, session: AsyncSession = Depends(get_session_dependency)):
    """Accept a contact submission. No email is sent from here; messages are stored for operators."""
    session.add(ContactSubmission(
        name=body.name.strip(),
        email=body.email.strip().lower(),
        subject=body.subject.strip() or None,
        message=body.message.strip(),
    ))
    return {"status": "received", "message": "Your message has been received."}
