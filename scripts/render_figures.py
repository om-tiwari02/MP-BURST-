"""Render the relevant CSAT page regions in coordinates relative to a 250-unit width."""
from pathlib import Path
import pypdfium2 as pdfium

root = Path(__file__).resolve().parents[1]
dest = root/'static'/'figures'
dest.mkdir(exist_ok=True, parents=True)
regions = {
    2024: [(6,2,(122,90,233,293)),(8,4,(12,83,127,164)),
           (15,6,(14,22,125,111)),(16,6,(14,111,125,204)),(36,12,(13,73,125,198))],
    2025: [(5,2,(120,106,218,136)),(12,4,(121,192,223,217)),
           (17,6,(121,45,225,131)),(21,8,(121,28,225,85)),
           (31,12,(37,54,126,120)),(38,14,(114,46,220,124)),
           (40,16,(35,53,126,115)),(49,18,(121,107,223,146))]
}
for year,items in regions.items():
    with pdfium.PdfDocument(root/'data'/'pyq_raw'/f'{year}-CSAT.pdf') as doc:
        for n,index,bounds in items:
            page = doc[index]
            bitmap = page.render(scale=1500/page.get_width())
            bitmap.to_pil().crop(tuple(v*6 for v in bounds)).save(dest/f'{year}-{n}.png')
