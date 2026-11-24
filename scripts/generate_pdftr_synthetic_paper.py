#!/usr/bin/env python3
"""Generate deterministic, nonconfidential scientific-English PDFTR test papers.

No actual people, publications, experiments, uploaded documents, or image assets.
Generated PDF is a test fixture, NOT a real academic paper or citation source.
"""
import argparse
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONT_FILE=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
BOLD_FILE=Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')


def draw_paragraph(pdf, content, x, top, width, *, size=9.5, leading=14):
    for line in simpleSplit(content, 'Science', size, width):
        pdf.drawString(x, top, line)
        top -= leading
    return top


def make_pdf(out: Path, pages: int):
    pdfmetrics.registerFont(TTFont('Science', str(FONT_FILE)))
    pdfmetrics.registerFont(TTFont('ScienceBold', str(BOLD_FILE)))
    out.parent.mkdir(parents=True, exist_ok=True)
    pdf=Canvas(str(out), pagesize=A4, pageCompression=1, invariant=1)
    pdf.setTitle('Synthetic Magnetic Resonance WPT Translation Validation')
    pdf.setAuthor('PDFTR deterministic QA fixture')
    width,height=A4
    for page in range(1,pages+1):
        coupling=0.11 + page * 0.006
        efficiency=69 + page * 1.3
        frequency=13.56
        left=52
        y=height-57
        pdf.setFont('ScienceBold',13)
        pdf.drawString(left,y, 'Magnetic Resonance Power Transfer: Synthetic Research Note')
        y-=26
        pdf.setFont('Science',9)
        pdf.drawString(left,y, f'Page {page} / {pages}   |   Controlled technical translation fixture   |   Revision 2026-11-24')
        y-=28
        pdf.setFont('ScienceBold',11)
        pdf.drawString(left,y,'Abstract and experimental setup')
        y-=22
        pdf.setFont('Science',9.5)
        paras=[
          f'This document is synthetic and does not report actual experimental measurements. We consider magnetic resonance wireless power transfer (MR-WPT) at {frequency:.2f} MHz using two aligned resonant coils and a controlled impedance network. The objective is to evaluate English-to-Japanese translation of technical terminology without changing physical units.',
          f'For test scenario {page}, the measured coupling coefficient k = {coupling:.3f} is a simulated input parameter, not a result measured in a laboratory. An increase in coil separation reduces the magnetic coupling and changes the apparent transmission efficiency. Symbols k, η, E, H, and V should remain distinguishable in the Japanese output.',
          f'The sample oscillator excites a narrowband circuit with an equivalent resonant frequency of {frequency:.2f} MHz. We distinguish magnetic field strength H from electric field strength E and define transmission efficiency η = P_receiver / P_transmitter. All powers are referenced to explicit terminals, and each power ratio is dimensionless. Numerical formatting must not introduce a new physical assumption.',
          f'For the present analysis, simulated efficiency is {efficiency:.1f} percent and a modeled load resistance is {5+page} Ω. A parametric sweep of the measured coupling coefficient is used only to create unique text strings for page-specific cache and API-call accounting. The frequency response is sampled over a narrow interval around the resonance, while the phase relation is inspected separately.',
        ]
        for paragraph in paras:
            y=draw_paragraph(pdf,paragraph,left,y,width-2*left)
            y-=13
        pdf.setFont('ScienceBold',10)
        pdf.drawString(left,y,'Table 1. Synthetic parameter sweep (illustrative values only)')
        y-=18
        pdf.setFont('Science',9)
        pdf.setStrokeColor(colors.grey)
        pdf.line(left,y+5,width-left,y+5)
        pdf.drawString(left+5,y-8,'Variable')
        pdf.drawString(left+235,y-8,'Value')
        pdf.drawString(left+360,y-8,'Units')
        y-=27
        for label, val, unit in [
            ('Excitation frequency',f'{frequency:.2f}','MHz'),
            ('Measured coupling coefficient',f'{coupling:.3f}','dimensionless'),
            ('Simulated transmission efficiency',f'{efficiency:.1f}','%'),
            ('Modeled load resistance',f'{5+page:d}','Ω'),
        ]:
            pdf.drawString(left+5,y,label)
            pdf.drawString(left+235,y,val)
            pdf.drawString(left+360,y,unit)
            y-=18
        pdf.line(left,y+8,width-left,y+8)
        y-=19
        pdf.setFont('ScienceBold',10)
        pdf.drawString(left,y,'Equations and interpretation')
        y-=20
        pdf.setFont('Science',9.5)
        pdf.drawString(left,y,'η = P_receiver / P_transmitter,    f_0 = 13.56 MHz,    k = M / √(L_1 L_2)')
        y-=25
        rest=(f'The notation above is synthetic and is included to detect formula corruption, altered subscripts, '
              f'accidental unit conversion, and untranslated English fragments. The {page}th page has distinct '
              f'values so a restarted job can be checked for repeated provider requests instead of assuming '
              f'that a translation cache is automatically persistent.')
        pdf.setFont('Science',9.5)
        y=draw_paragraph(pdf,rest,left,y,width-2*left)
        if y<70: raise RuntimeError(f'Page {page} text overflow: y={y}')
        pdf.setFont('Science',8)
        pdf.setFillColor(colors.grey)
        pdf.drawString(left,41,'PDFTR QA only — synthetic, not a real study or an academic reference')
        pdf.setFillColor(colors.black)
        pdf.showPage()
    pdf.save()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pages',type=int,default=10)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.pages<1 or args.pages>25: parser.error('--pages must be between 1 and 25')
    make_pdf(args.output,args.pages)


if __name__=='__main__':main()
