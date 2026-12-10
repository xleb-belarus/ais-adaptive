"""
Сервис генерации регламентированных отчетов:
1. PDF-сертификат об окончании курса (ReportLab)
2. Excel-ведомость успеваемости студентов (openpyxl)
3. Word-аналитическая справка по функционированию АИС (python-docx)
"""

import io
import os
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT

from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from services.import_export_service import export_students_grades_data
from services.analytics_service import get_kpi_metrics, get_competency_level_analytics

# Кириллический шрифт для ReportLab.
# На Linux (Vercel) системного Arial нет, поэтому шрифт поставляется вместе с
# проектом (assets/fonts) — результат одинаков на Windows и на сервере.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_FONT_CANDIDATES = [
    (os.path.join(BASE_DIR, 'assets', 'fonts', 'DejaVuSans.ttf'),
     os.path.join(BASE_DIR, 'assets', 'fonts', 'DejaVuSans-Bold.ttf'), 'DejaVu'),
    ('C:\\Windows\\Fonts\\arial.ttf', 'C:\\Windows\\Fonts\\arialbd.ttf', 'Arial'),
    ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
     '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 'DejaVu'),
]

PDF_FONT = 'Helvetica'
PDF_FONT_BOLD = 'Helvetica-Bold'
for _regular, _bold, _name in _FONT_CANDIDATES:
    try:
        if os.path.exists(_regular) and os.path.exists(_bold):
            pdfmetrics.registerFont(TTFont(_name, _regular))
            pdfmetrics.registerFont(TTFont(_name + '-Bold', _bold))
            PDF_FONT = _name
            PDF_FONT_BOLD = _name + '-Bold'
            break
    except Exception:
        continue

def generate_pdf_certificate(student_name, course_title, completion_date=None):
    """
    Генерация официального сертификата об окончании курса в формате PDF (ландшафтный лист A4/Letter).
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )
    
    date_str = completion_date or datetime.now().strftime("%d.%m.%Y")
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'CertTitle',
        fontName=PDF_FONT_BOLD,
        fontSize=28,
        leading=34,
        alignment=1, # Center
        textColor=colors.HexColor('#1E3A8A')
    )
    subtitle_style = ParagraphStyle(
        'CertSubtitle',
        fontName=PDF_FONT,
        fontSize=14,
        leading=20,
        alignment=1,
        textColor=colors.HexColor('#4B5563')
    )
    name_style = ParagraphStyle(
        'CertName',
        fontName=PDF_FONT_BOLD,
        fontSize=24,
        leading=30,
        alignment=1,
        textColor=colors.HexColor('#0F172A')
    )
    course_style = ParagraphStyle(
        'CertCourse',
        fontName=PDF_FONT_BOLD,
        fontSize=18,
        leading=24,
        alignment=1,
        textColor=colors.HexColor('#2563EB')
    )
    footer_style = ParagraphStyle(
        'CertFooter',
        fontName=PDF_FONT,
        fontSize=11,
        leading=16,
        alignment=1,
        textColor=colors.HexColor('#64748B')
    )
    
    elements = []
    elements.append(Spacer(1, 20))
    elements.append(Paragraph("БЕЛОРУССКИЙ ГОСУДАРСТВЕННЫЙ УНИВЕРСИТЕТ ИНФОРМАТИКИ И РАДИОЭЛЕКТРОНИКИ", subtitle_style))
    elements.append(Paragraph("Кафедра информационных технологий автоматизированных систем (ИТАС)", subtitle_style))
    elements.append(Spacer(1, 25))
    elements.append(Paragraph("СЕРТИФИКАТ ОБ ОКОНЧАНИИ КУРСА", title_style))
    elements.append(Spacer(1, 15))
    elements.append(Paragraph("Настоящим удостоверяется, что слушатель", subtitle_style))
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"<u>{student_name}</u>", name_style))
    elements.append(Spacer(1, 15))
    elements.append(Paragraph("успешно освоил(а) программу адаптивного образовательного курса:", subtitle_style))
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"«{course_title}»", course_style))
    elements.append(Spacer(1, 35))
    
    sig_data = [
        [
            Paragraph(f"<b>Дата выдачи:</b> {date_str}", footer_style),
            Paragraph("<b>АИС Адаптивного обучения БГУИР</b><br/>Электронный сертификат валидирован", footer_style),
            Paragraph("<b>Консультант курса:</b><br/>к.т.н., доцент А. И. Лаппо", footer_style)
        ]
    ]
    t = Table(sig_data, colWidths=[200, 320, 200])
    t.setStyle(TableStyle([
        ('ALIGN', (0,0), (-1,-1), 'CENTER'),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
    ]))
    elements.append(t)
    
    def draw_border(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#1E3A8A'))
        canvas.setLineWidth(4)
        canvas.rect(18, 18, doc.pagesize[0] - 36, doc.pagesize[1] - 36)
        canvas.setStrokeColor(colors.HexColor('#93C5FD'))
        canvas.setLineWidth(1)
        canvas.rect(24, 24, doc.pagesize[0] - 48, doc.pagesize[1] - 48)
        canvas.restoreState()
        
    doc.build(elements, onFirstPage=draw_border)
    buffer.seek(0)
    return buffer.getvalue()

from openpyxl.utils import get_column_letter

def generate_grades_excel():
    """
    Генерация сводной ведомости успеваемости в формате Excel (.xlsx) с форматированием.
    Реализует Листинг 3.11.
    """
    rows = export_students_grades_data()
    wb = Workbook()
    ws = wb.active
    ws.title = "Ведомость успеваемости"
    
    # Шапка организации
    ws.merge_cells('A1:L1')
    ws['A1'] = "БГУИР — КАФЕДРА ИТАС — ВЕДОМОСТЬ УСПЕВАЕМОСТИ СТУДЕНТОВ"
    ws['A1'].font = Font(name='Arial', size=13, bold=True, color='1E3A8A')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    
    ws.merge_cells('A2:L2')
    ws['A2'] = f"Сформировано АИС адаптивного обучения от {datetime.now().strftime('%d.%m.%Y %H:%M')}"
    ws['A2'].font = Font(name='Arial', size=10, italic=True, color='555555')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
    
    headers = [
        "№", "ID", "ФИО Студента", "E-mail", "Группа", "Учебный курс",
        "Компетенция", "Уровень", "Статус", "Модули", "Всего", "Прогресс %"
    ]
    
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(name='Arial', size=10, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style='thin', color='DDDDDD'),
        right=Side(style='thin', color='DDDDDD'),
        top=Side(style='thin', color='DDDDDD'),
        bottom=Side(style='thin', color='DDDDDD')
    )
    
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')
        
    for r_idx, r in enumerate(rows, start=5):
        ws.cell(row=r_idx, column=1, value=r_idx - 4)
        ws.cell(row=r_idx, column=2, value=r['user_id'])
        ws.cell(row=r_idx, column=3, value=r['full_name'])
        ws.cell(row=r_idx, column=4, value=r['email'])
        ws.cell(row=r_idx, column=5, value=r['group_name'])
        ws.cell(row=r_idx, column=6, value=r['course_title'])
        ws.cell(row=r_idx, column=7, value=r['competency_name'])
        ws.cell(row=r_idx, column=8, value=r['level_name'])
        
        status_val = "Завершен" if r['enrollment_status'] == 'completed' else "В процессе"
        ws.cell(row=r_idx, column=9, value=status_val)
        ws.cell(row=r_idx, column=10, value=r['completed_modules'])
        ws.cell(row=r_idx, column=11, value=r['modules_count'])
        
        p_cell = ws.cell(row=r_idx, column=12, value=f"{r['progress_percent']}%")
        p_cell.alignment = Alignment(horizontal='right')
        
        for c in range(1, 13):
            ws.cell(row=r_idx, column=c).border = thin_border
            
    # Автоподбор ширины колонок
    for col_idx in range(1, 13):
        col_letter = get_column_letter(col_idx)
        max_len = max(len(str(ws.cell(row=r, column=col_idx).value or '')) for r in range(4, len(rows) + 5))
        ws.column_dimensions[col_letter].width = max(max_len + 4, 12)
        
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()

def generate_analytical_docx():
    """
    Генерация сводной аналитической справки в формате Word (.docx).
    """
    doc = Document()
    kpi = get_kpi_metrics()
    matrix = get_competency_level_analytics()
    
    # Заголовок документа
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title_p.add_run("АНАЛИТИЧЕСКАЯ СПРАВКА\nО ФУНКЦИОНИРОВАНИИ АИС АДАПТИВНОГО ОБУЧЕНИЯ")
    run.bold = True
    run.font.size = Pt(14)
    run.font.name = 'Arial'
    run.font.color.rgb = RGBColor(30, 58, 138)
    
    doc.add_paragraph(f"Дата формирования: {datetime.now().strftime('%d.%m.%Y %H:%M')}")
    doc.add_paragraph("Организация: Белорусский государственный университет информатики и радиоэлектроники (БГУИР)")
    doc.add_paragraph("Кафедра: Информационных технологий автоматизированных систем (ИТАС)")
    
    # 1. Основные показатели
    doc.add_heading("1. Ключевые показатели эффективности (KPI)", level=2)
    kpi_p = doc.add_paragraph()
    kpi_p.add_run(f"• Всего зарегистрировано обучающихся: {kpi['students_count']} чел.\n")
    kpi_p.add_run(f"• Активных образовательных программ (курсов): {kpi['courses_count']}\n")
    kpi_p.add_run(f"• Всего зачислений на курсы: {kpi['enrollments_count']}\n")
    kpi_p.add_run(f"• Успешно завершенных курсов: {kpi['completed_count']}\n")
    kpi_p.add_run(f"• Конверсия успешного окончания: {kpi['conversion_rate']}%\n")
    kpi_p.add_run(f"• Средний балл входного адаптивного тестирования: {kpi['avg_score_percent']}%\n")
    kpi_p.add_run(f"• Финансовый объем оформленных заказов: {kpi['total_revenue_byn']:.2f} BYN\n")
    
    # 2. Матрица компетенций
    doc.add_heading("2. Распределение по компетенциям и уровням подготовки", level=2)
    table = doc.add_table(rows=1, cols=5)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_cells = table.rows[0].cells
    hdr_titles = ["Компетенция", "Уровень", "Попыток теста", "Ср. балл %", "Зачислено"]
    for i, t in enumerate(hdr_titles):
        hdr_cells[i].text = t
        hdr_cells[i].paragraphs[0].runs[0].bold = True
        
    for row_data in matrix:
        row_cells = table.add_row().cells
        row_cells[0].text = str(row_data['competency_name'])
        row_cells[1].text = str(row_data['level_name'])
        row_cells[2].text = str(row_data['total_attempts'])
        row_cells[3].text = f"{row_data['avg_score_percent']}%"
        row_cells[4].text = str(row_data['enrolled_students'])
        
    doc.add_heading("3. Заключение аналитика", level=2)
    doc.add_paragraph(
        "Внедрение программного модуля АИС адаптивного обучения обеспечивает автоматизацию "
        "входного контроля знаний, подбора курсов и мониторинга прогресса слушателей. "
        "Использование реляционной СУБД PostgreSQL 16 с прямым доступом на чистом SQL гарантирует "
        "высокую транзакционную надежность и соблюдение требований ACID."
    )
    
    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()
