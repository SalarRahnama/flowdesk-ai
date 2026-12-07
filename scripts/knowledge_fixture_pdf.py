"""Generate small deterministic PDF corpus fixtures without browser or native tools."""


def pdf_fixture(
    pages: list[str], *, open_destination: bool = False, image_only: bool = False
) -> bytes:
    if not pages:
        raise ValueError("fixture requires at least one PDF page")
    destination = " /OpenAction [4 0 R /Fit]" if open_destination else ""
    children = " ".join(f"{i * 2 + 4} 0 R" for i in range(len(pages)))
    objects = [
        f"<< /Type /Catalog /Pages 2 0 R{destination} >>".encode(),
        f"<< /Type /Pages /Count {len(pages)} /Kids [{children}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, page in enumerate(pages):
        body = bytearray(b"BT /F1 11 Tf 36 770 Td 15 TL\n")
        for line in page.splitlines():
            literal = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            body.extend(f"({literal}) Tj T*\n".encode("ascii"))
        body.extend(b"ET\n")
        if image_only:
            body.extend(b"q 10 0 0 10 36 700 cm BI /W 1 /H 1 /BPC 8 /CS /G ID \xff\nEI Q\n")
        objects.extend(
            [
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {i * 2 + 5} 0 R >>"
                ).encode(),
                f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"endstream",
            ]
        )
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, content in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + content + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(output)
