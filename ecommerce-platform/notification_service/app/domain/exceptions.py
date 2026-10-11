class DomainError(Exception):
    http_status: int = 400


class TemplateRenderError(DomainError):
    http_status = 422

    def __init__(self, missing_field: str):
        super().__init__(f"Cannot render notification: missing field '{missing_field}'")


class EmailDeliveryError(DomainError):
    http_status = 502

    def __init__(self, reason: str):
        super().__init__(f"Email delivery failed: {reason}")
