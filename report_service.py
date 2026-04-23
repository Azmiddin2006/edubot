"""
ReportService — generates monthly Excel reports using openpyxl.
"""
from __future__ import annotations

import io
from datetime import date
from typing import Sequence

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Group, PaymentStatus
from database.repositories import AttendanceRepository, GroupRepository, PaymentRepository


HEADER_FILL = PatternFill("solid", fgColor="2F5496")
HEADER_FONT = Font(bold=True, color="FFFFFF")
EVEN_FILL = PatternFill("solid", fgColor="DCE6F1")
CENTER = Alignment(horizontal="center", vertical="center")


def _apply_header(ws, row: int, headers: list[str]) -> None:
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER


class ReportService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._att_repo = AttendanceRepository(session)
        self._group_repo = GroupRepository(session)
        self._pay_repo = PaymentRepository(session)

    async def generate_monthly_report(self, year: int, month: int) -> bytes:
        """
        Build an xlsx workbook with one sheet per group.
        Returns the workbook as bytes for direct sending via Telegram.
        """
        wb = openpyxl.Workbook()
        wb.remove(wb.active)  # remove default sheet

        groups: Sequence[Group] = await self._group_repo.list_active()

        for group in groups:
            ws = wb.create_sheet(title=group.name[:31])  # Excel sheet name limit
            await self._fill_group_sheet(ws, group, year, month)

        buffer = io.BytesIO()
        wb.save(buffer)
        return buffer.getvalue()

    async def _fill_group_sheet(self, ws, group: Group, year: int, month: int) -> None:
        # Title
        month_name = date(year, month, 1).strftime("%B %Y")
        ws.merge_cells("A1:I1")
        title_cell = ws["A1"]
        title_cell.value = f"Davomatchilik hisoboti — {group.name} — {month_name}"
        title_cell.font = Font(bold=True, size=13)
        title_cell.alignment = CENTER

        headers = [
            "№",
            "Ism Familiya",
            "Guruh",
            "Jami darslar",
            "Keldi",
            "Kelmadi",
            "Kech qoldi",
            "Uzrli",
            "Davom (%)",
            "To'lov holati",
        ]
        _apply_header(ws, 2, headers)

        rows = await self._att_repo.monthly_summary(group.id, year, month)

        for idx, row in enumerate(rows, start=1):
            student, total, present, absent, late, excused = row
            pct = round((present / total * 100) if total else 0, 1)

            # Payment status for this student
            payments = await self._pay_repo.list_for_student(student.id)
            month_payments = [
                p for p in payments
                if p.due_date.month == month and p.due_date.year == year
            ]
            if not month_payments:
                pay_label = "—"
            elif all(p.status == PaymentStatus.paid for p in month_payments):
                pay_label = "✅ To'langan"
            elif any(p.status == PaymentStatus.overdue for p in month_payments):
                pay_label = "🔴 Muddati o'tgan"
            else:
                pay_label = "⏳ Kutilmoqda"

            data = [
                idx,
                student.full_name,
                group.name,
                total,
                present,
                absent,
                late,
                excused,
                f"{pct}%",
                pay_label,
            ]
            excel_row = idx + 2
            fill = EVEN_FILL if idx % 2 == 0 else None
            for col, value in enumerate(data, start=1):
                cell = ws.cell(row=excel_row, column=col, value=value)
                cell.alignment = CENTER
                if fill:
                    cell.fill = fill

        # Column widths
        col_widths = [5, 28, 18, 12, 10, 10, 12, 10, 12, 20]
        for i, width in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = width

        # Freeze header rows
        ws.freeze_panes = "A3"
