"""PDF statement for a ledger (כרטסת) collection task.

A management-company letter on A4: the title beside the logo, the recipient (the
building's address) and billing month, a table of the document's
items (each line's amount to pay, VAT included) closed by their total, marked
"כולל מע״מ" when the VAT of every line is known, and a closing block with the
company's contact details and its signature stamp. The total closes the
table, in the same columns and type as the lines; the closing block sits at the foot of the last page, and on a
long document both move to the next page together with the last lines. No before-VAT / VAT breakdown is printed. The caller computes all amounts
(services/vat.py). Pure rendering — no database access; the caller decides which
items go in (see the statement endpoint).
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from backend.services.pdf_hebrew import register_hebrew_font, rtl

logger = logging.getLogger(__name__)

HEBREW_MONTHS = (
    "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
    "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
)

COMPANY_NAME = 'ראיה ניהול נכסים בע"מ'
TITLE = "פירוט חיובים חודשי"
SUBTITLE = "ריכוז הוצאות וחיובים עבור הבניין"
CONTACT_SENTENCE = "לכל שאלה או בירור בנושא הגביה"

_ASSETS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
LOGO_PATH = os.path.join(_ASSETS_DIR, "company_logo.png")
STAMP_PATH = os.path.join(_ASSETS_DIR, "company_stamp.png")

# The logo's near-black and greys.
_INK = "#0A0F11"
_TEXT = "#1F2937"
_MUTED = "#6B7280"
_RULE = "#E5E7EB"


@dataclass(frozen=True)
class StatementLine:
    subject: str
    amount: Decimal


def format_month(month: date) -> str:
    return f"{HEBREW_MONTHS[month.month - 1]} {month.year}"


def format_ils(amount: Decimal) -> str:
    # Left-to-right number with the shekel sign, as shown in the app.
    return f"₪{amount:,.2f}"


def _wrap_rtl(text: str, font: str, size: float, width: float) -> str:
    """Paragraph markup for right-to-left text that may need several lines.
    Lines are broken in reading order first and each one is reordered on its own;
    reordering the whole text before wrapping would put the last words on top."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    lines: list[str] = []
    current = ""
    for word in str(text).split():
        candidate = f"{current} {word}" if current else word
        if current and stringWidth(candidate, font, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    return "<br/>".join(escape(rtl(line)) for line in lines)


def _image(source: str | bytes | None, *, max_width: float, max_height: float):
    """The image (a file path or its content) scaled into the box with its
    proportions kept, or None when it is missing or unreadable: the statement is
    still produced without it."""
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image

    if source is None:
        return None
    if isinstance(source, str) and not os.path.exists(source):
        logger.warning("Statement image not found: %s", source)
        return None
    opened = (lambda: BytesIO(source)) if isinstance(source, bytes) else (lambda: source)
    try:
        width, height = ImageReader(opened()).getSize()
    except Exception:
        logger.warning("Statement image could not be read", exc_info=True)
        return None
    scale = min(max_width / width, max_height / height)
    return Image(opened(), width=width * scale, height=height * scale, mask="auto")


def _page_canvas(font: str, running_head: str, side: float):
    """A canvas that, on documents of more than one page, numbers every page and
    heads the continuation pages. The page count is known only when saving."""
    from reportlab.lib import colors
    from reportlab.pdfgen.canvas import Canvas

    class PageCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages: list[dict] = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            count = len(self._pages)
            for number, state in enumerate(self._pages, start=1):
                self.__dict__.update(state)
                if count > 1:
                    self._decorate(number, count)
                super().showPage()
            super().save()

        def _decorate(self, number: int, count: int):
            width, height = self._pagesize
            self.setFont(font, 8.5)
            self.setFillColor(colors.HexColor(_MUTED))
            self.drawCentredString(width / 2, side / 2, rtl(f"עמוד {number} מתוך {count}"))
            if number > 1:
                self.drawRightString(width - side, height - side * 0.7, rtl(running_head))
                self.drawString(side, height - side * 0.7, rtl(COMPANY_NAME))

    return PageCanvas


def render_statement_pdf(*, billing_month: date, project: str, lines: list[StatementLine], total: Decimal,
                         net_total: Decimal | None = None, vat_total: Decimal | None = None,
                         address: str | None = None, company_phone: str = "",
                         stamp_source: str | bytes | None = STAMP_PATH,
                         logo_source: str | bytes | None = LOGO_PATH) -> bytes:
    """``lines[].amount`` and ``total`` are amounts to pay. ``net_total``/``vat_total``
    are given only when every line's VAT is known; they are not printed, they only
    mark the total as "כולל מע״מ". ``address`` is the building's address and
    ``company_phone`` the contact number, left out when empty. ``project`` is
    printed only in place of a missing address. ``stamp_source`` is the company
    stamp (a file path or the image content); None leaves the signing line empty.
    ``logo_source`` is the logo in the same forms."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font = register_hebrew_font()
    color = colors.HexColor

    def style(name, size, align, text_color=_TEXT, leading=None):
        return ParagraphStyle(name, fontName=font, fontSize=size, alignment=align,
                              textColor=color(text_color), leading=leading or size * 1.4)

    title = style("title", 23, TA_RIGHT, _INK, leading=28)
    subtitle = style("subtitle", 11, TA_RIGHT, _MUTED)
    label = style("label", 9, TA_RIGHT, _MUTED, leading=13)
    value = style("value", 11.5, TA_RIGHT, _INK, leading=16)
    cell = style("cell", 10, TA_RIGHT, leading=14.5)
    amount = style("amount", 10, TA_RIGHT, _INK, leading=14.5)
    head = style("head", 9, TA_RIGHT, _MUTED)
    index = style("index", 9, TA_RIGHT, _MUTED, leading=14.5)
    contact_note = style("contactNote", 9.5, TA_RIGHT, _MUTED, leading=15)
    contact_name = style("contactName", 11, TA_RIGHT, _INK, leading=18)
    signature = style("signature", 9.5, TA_RIGHT, _MUTED)
    centred = style("centred", 10, TA_CENTER, _MUTED)

    # One margin on all four sides. The frame adds 6pt of padding of its own.
    side = 22 * mm
    width = A4[0] - 2 * side

    def text(content, paragraph_style, box_width):
        return Paragraph(_wrap_rtl(content, font, paragraph_style.fontSize, box_width - 1), paragraph_style)

    def grid(data, widths, *extra, **kwargs):
        """A layout table with no padding, so its text sits exactly on the margins."""
        table = Table(data, colWidths=widths, **kwargs)
        table.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), *extra,
        ]))
        return table

    closing_bottom: list[float] = []

    class Probe(Flowable):
        """Zero-height marker under the closing block: records where it was drawn."""

        def wrap(self, available_width, available_height):
            return 0, 0

        def draw(self):
            closing_bottom.append(self.canv.absolutePosition(0, 0)[1])

    def compose(row_padding, section_gap, closing_gap):
        # Letterhead: the title on the right, the logo on the left, centred on each other.
        logo = _image(logo_source, max_width=24 * mm, max_height=32 * mm)
        if logo is not None:
            logo.hAlign = "LEFT"
        logo_column = 30 * mm
        heading = [text(TITLE, title, width - logo_column), Spacer(1, 1.5 * mm),
                   text(SUBTITLE, subtitle, width - logo_column)]
        letterhead = grid([[logo if logo is not None else "", heading]], [logo_column, width - logo_column],
                          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"))

        # Billing details between two hairlines; columns right to left: recipient, month.
        gutter = 6 * mm
        month_width = width * 0.3
        to_width = width - month_width

        def field(name, column, *values):
            inner = column - gutter
            return [text(name, label, inner), Spacer(1, 1 * mm), *(text(v, value, inner) for v in values)]

        # The building is identified by its address; by the project's name when it has none.
        details = grid(
            [[field("חודש גבייה", month_width, format_month(billing_month)),
              field("לכבוד", to_width + gutter, address or project)]],
            [month_width, to_width],
            ("LEFTPADDING", (1, 0), (-1, 0), gutter),
            ("LINEABOVE", (0, 0), (-1, 0), 0.6, color(_RULE)),
            ("LINEBELOW", (0, 0), (-1, 0), 0.6, color(_RULE)),
            ("TOPPADDING", (0, 0), (-1, -1), 4 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5 * mm),
        )

        elements = [letterhead, Spacer(1, section_gap), details, Spacer(1, section_gap + 2 * mm)]

        # Item table. reportlab lays columns out left to right, so the visual
        # right-to-left order is amount | subject | #. The amount column is as wide as
        # its widest figure: amounts line up on the decimal point and reach the margin.
        figures = [stringWidth(format_ils(line.amount), font, amount.fontSize) for line in lines]
        figures += [stringWidth(format_ils(total), font, amount.fontSize),
                    stringWidth(rtl("סכום לתשלום"), font, head.fontSize)]
        amount_width = max(figures) + 2
        index_width = 11 * mm
        subject_width = width - amount_width - index_width

        rows = [[Paragraph(rtl("סכום לתשלום"), head), Paragraph(rtl("פירוט החיוב"), head),
                 Paragraph(rtl("מס'"), index)]]
        for i, line in enumerate(lines, start=1):
            rows.append([Paragraph(format_ils(line.amount), amount),
                         text(line.subject, cell, subject_width - 8 * mm), Paragraph(str(i), index)])
        if not lines:
            rows.append([Paragraph(rtl("אין פריטים במסמך"), centred), "", ""])
        total_row = len(rows)
        vat_known = net_total is not None and vat_total is not None and bool(lines)
        total_caption = 'סה"כ לתשלום (כולל מע"מ)' if vat_known else 'סה"כ'
        rows.append([Paragraph(format_ils(total), amount), Paragraph(rtl(total_caption), cell), ""])

        # Closing block: contact details on the right, signature and stamp on the left.
        stamp = _image(stamp_source, max_width=34 * mm, max_height=27 * mm)
        sign_width, word_width = 42 * mm, 15 * mm
        sign = grid([[stamp if stamp is not None else "", Paragraph(rtl("חתימה:"), signature)]],
                    [sign_width, word_width], ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                    ("ALIGN", (0, 0), (0, 0), "CENTER"), ("LINEBELOW", (0, 0), (0, 0), 0.6, color(_MUTED)),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4), rowHeights=[28 * mm], hAlign="LEFT")
        contact_width = width - sign_width - word_width - 10 * mm
        contact = [text(CONTACT_SENTENCE, contact_note, contact_width), Spacer(1, 1.5 * mm),]
                #    text(COMPANY_NAME, contact_name, contact_width)
        phone = company_phone.strip()
        if phone:
            # The caption and the number are separate cells, so bidi never reorders the number.
            caption = "ניתן לפנות בטלפון:"
            caption_width = stringWidth(rtl(caption), font, contact_note.fontSize) + 2
            number_width = stringWidth(phone, font, contact_note.fontSize) + 6
            contact.append(grid([["", Paragraph(escape(phone), contact_note), Paragraph(rtl(caption), contact_note)]],
                                [contact_width - number_width - caption_width, number_width, caption_width]))
        closing = grid([[sign, "", contact]], [sign_width + word_width, 10 * mm, contact_width],
                       ("VALIGN", (0, 0), (-1, -1), "BOTTOM"))
        # A row of the table, so that it can be held together with the total.
        rows.append([[closing, Probe()], "", ""])

        commands = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("LEFTPADDING", (1, 0), (1, -2), 4 * mm),
            ("TOPPADDING", (0, 0), (-1, -1), row_padding),
            ("BOTTOMPADDING", (0, 0), (-1, -1), row_padding + 1),
            ("TOPPADDING", (0, 0), (-1, 0), 0),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, color(_INK)),
            ("LINEBELOW", (0, 1), (-1, total_row - 2), 0.4, color(_RULE)),
            ("LINEBELOW", (0, total_row - 1), (-1, total_row - 1), 0.8, color(_INK)),
                        ("SPAN", (0, -1), (-1, -1)),
            ("TOPPADDING", (0, -1), (-1, -1), closing_gap),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 0),
            # The total and the closing block never start a page without the last three lines.
            ("NOSPLIT", (0, max(1, total_row - 3)), (-1, -1)),
        ]
        if not lines:
            commands.append(("SPAN", (0, 1), (-1, 1)))
        table = Table(rows, colWidths=[amount_width, subject_width, index_width], repeatRows=1)
        table.setStyle(TableStyle(commands))
        elements.append(table)
        return elements

    running_head = f"{TITLE} · {format_month(billing_month)}"

    def build(row_padding, section_gap, closing_gap):
        closing_bottom.clear()
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=side - 6, rightMargin=side - 6,
                                topMargin=side - 6, bottomMargin=side - 6, title="Collection statement")
        doc.build(compose(row_padding, section_gap, closing_gap),
                  canvasmaker=_page_canvas(font, running_head, side))
        return buffer.getvalue(), doc.page

    # Spacing follows the amount of content: the airiest layout that still holds
    # the document on one page, and comfortable rows when it needs several anyway.
    for spacing in ((5, 9 * mm, 12 * mm), (4, 7 * mm, 9 * mm), (3, 5 * mm, 7 * mm)):
        content, pages = build(*spacing)
        if pages == 1:
            break
    else:
        spacing = (4, 7 * mm, 9 * mm)
        content, pages = build(*spacing)

    # The space left under the closing block is moved above it, so it ends on
    # the bottom margin of the last page.
    row_padding, section_gap, closing_gap = spacing
    free = closing_bottom[-1] - side - 0.5
    return build(row_padding, section_gap, closing_gap + free)[0] if free > 0 else content
