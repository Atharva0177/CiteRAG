"""One-off generator for the T05 e2e viewer fixture PDF (committed binary +
this script for reproducibility). Two pages, 300x400 pt user space:

- page 1: portrait, no rotation.
- page 2: /Rotate 90 (renders landscape 400x300 display space, matching how
  PyMuPDF renders and how pdf.js getViewport reports dimensions).

Each page draws filled rectangle(s) at known display-space positions so
overlay geometry assertions have visible ground truth (page 1 carries two,
for multi-block-per-page citations).
"""

import pymupdf

OUT = "sample-page.pdf"

doc = pymupdf.open()

# Page 1: portrait 300x400. Two rectangles in display-space points
# (top-left origin, as PyMuPDF draws) so multi-block-per-page citations
# have visible ground truth for both overlays.
page1 = doc.new_page(width=300, height=400)
page1.draw_rect(pymupdf.Rect(60, 100, 240, 180), color=(0.8, 0.2, 0.2), fill=(0.9, 0.6, 0.6))
page1.draw_rect(pymupdf.Rect(60, 220, 240, 300), color=(0.2, 0.6, 0.2), fill=(0.6, 0.9, 0.6))
page1.insert_text((60, 80), "Page one - portrait", fontsize=12)

# Page 2: same user-space size, rotated 90 degrees for display. After
# rotation the display space is 400 wide x 300 tall. The rectangle is
# specified in the page's pre-rotation coordinate system; PyMuPDF's
# get_pixmap (and pdf.js) render it rotated, so the stored display-space
# box for the e2e assertions is computed from the rotated render.
page2 = doc.new_page(width=300, height=400)
page2.draw_rect(pymupdf.Rect(60, 100, 240, 180), color=(0.2, 0.2, 0.8), fill=(0.6, 0.6, 0.9))
page2.insert_text((60, 80), "Page two - rotated", fontsize=12)
page2.set_rotation(90)

doc.save(OUT)
doc.close()

# Verify what the rendered display space actually looks like, exactly the way
# the parse pipeline sees it (D-F04: get_pixmap applies /Rotate).
check = pymupdf.open(OUT)
for index, page in enumerate(check):
    pix = page.get_pixmap(dpi=72)
    print(f"page {index + 1}: render {pix.width}x{pix.height} px @72dpi, rotation={page.rotation}")
check.close()
print(f"wrote {OUT}")