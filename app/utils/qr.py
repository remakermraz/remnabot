from io import BytesIO


def build_qr_image(data: str) -> BytesIO:
    # TODO: добавить qrcode[pil]
    buffer = BytesIO()
    buffer.name = "subscription_qr.png"
    return buffer