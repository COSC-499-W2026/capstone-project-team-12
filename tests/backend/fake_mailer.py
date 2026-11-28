"""A mailer for the send-emails job that keeps the mail instead of sending it, or raises `error`."""

from app.services.email_sender import OutgoingMail


class FakeMailer:
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[OutgoingMail] = []
        self.error = error

    def send(self, mail: OutgoingMail) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append(mail)
