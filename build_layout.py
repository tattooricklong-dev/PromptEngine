from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# 8.75 x 11.25 inches with bleed (Width: 630pt, Height: 810pt)
PAGE_WIDTH = 630
PAGE_HEIGHT = 810
BLEED = 9  # 0.125 inches

def draw_grid_template(c: canvas.Canvas, doc) -> None:
    c.saveState()
    c.setStrokeColorRGB(0.8, 0.8, 0.8)
    c.setLineWidth(0.5)
    # Inner safety margin box (0.625" from edge = 45pt)
    c.rect(45, 45, PAGE_WIDTH - 90, PAGE_HEIGHT - 90)
    c.restoreState()