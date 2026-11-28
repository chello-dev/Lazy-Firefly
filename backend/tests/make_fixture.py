"""Generate a synthetic German online-banking screenshot for smoke tests (no real data)."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent / "fixtures" / "screenshots" / "synthetic_desktop.png"
ROWS = [
    ("26.11.2026", "REWE Markt GmbH", "Kartenzahlung girocard REWE SAGT DANKE 4711", "-23,47 €"),
    ("25.11.2026", "ACME Software GmbH", "Gehalt November 2026", "3.250,00 €"),
    ("24.11.2026", "Stadtwerke München", "Abschlag Strom Kd-Nr 123456", "-89,00 €"),
    ("24.11.2026", "Amazon EU S.a.r.l.", "302-1234567-1234567 AMZN Mktp DE", "-49,99 €"),
    ("22.11.2026", "Max Mustermann", "Pizza Freitag", "15,50 €"),
]


def main() -> None:
    img = Image.new("RGB", (1400, 620), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
    small = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 18)
    d.text((40, 30), "Musterbank  ·  Girokonto  ·  DE89 3704 0044 0532 0130 00", fill="black", font=font)
    d.text((40, 70), "Kontostand: 4.812,33 €", fill="black", font=font)
    d.text((40, 130), "Datum", fill="gray", font=small)
    d.text((220, 130), "Empfänger / Verwendungszweck", fill="gray", font=small)
    d.text((1180, 130), "Betrag", fill="gray", font=small)
    y = 170
    for day, name, purpose, amount in ROWS:
        d.line((40, y - 10, 1360, y - 10), fill="#ddd")
        d.text((40, y), day, fill="black", font=font)
        d.text((220, y), name, fill="black", font=font)
        d.text((220, y + 32), purpose, fill="#555", font=small)
        colour = "#b00" if amount.startswith("-") else "#070"
        d.text((1180, y), amount, fill=colour, font=font)
        y += 85
    img.save(OUT)
    print(OUT)




PHONE_OUT = OUT.with_name("synthetic_phone.png")
PHONE = [
    ("Heute", [("Lidl sagt Danke", "Kartenzahlung", "−12,89 €")]),
    ("Gestern", [("Deutsche Bahn", "Fahrkarte", "−34,90 €"), ("Erika Musterfrau", "Miete Anteil", "+450,00 €")]),
    ("Mo., 23. Nov.", [("Netflix", "Lastschrift", "−13,99 €")]),
]


def phone() -> None:
    img = Image.new("RGB", (590, 1100), "white")
    d = ImageDraw.Draw(img)
    big = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 24)
    small = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 18)
    d.text((24, 12), "9:41", fill="black", font=small)
    d.text((24, 60), "Girokonto", fill="black", font=big)
    d.text((24, 96), "1.204,10 €", fill="black", font=big)
    y = 170
    for header, rows in PHONE:
        d.text((24, y), header, fill="gray", font=small)
        y += 40
        for name, sub, amount in rows:
            d.text((24, y), name, fill="black", font=big)
            d.text((24, y + 32), sub, fill="gray", font=small)
            d.text((420, y), amount, fill="black", font=big)
            y += 90
    img.save(PHONE_OUT)
    print(PHONE_OUT)


SWISS_OUT = OUT.with_name("synthetic_swiss.png")
SWISS = [
    ("27.11.2026", "Migros Zürich HB", "Debitkarte 27.11.2026 12:14", "-84.35"),
    ("26.11.2026", "SBB CFF FFS", "Halbtax Abo", "-190.–"),
    ("25.11.2026", "Muster AG", "Lohn November", "7'850.00"),
    ("24.11.2026", "Swisscom (Schweiz) AG", "eBill Rechnung 11/2026", "-1'049.90"),
    ("23.11.2026", "TWINT Anna Beispiel", "Znacht", "45.50"),
]


def swiss() -> None:
    img = Image.new("RGB", (1400, 600), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
    small = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 18)
    d.text((40, 30), "Beispielbank  ·  Privatkonto CHF  ·  CH93 0076 2011 6238 5295 7", fill="black", font=font)
    d.text((40, 70), "Saldo: CHF 12'480.15", fill="black", font=font)
    d.text((40, 130), "Datum", fill="gray", font=small)
    d.text((220, 130), "Buchungstext", fill="gray", font=small)
    d.text((1150, 130), "Betrag CHF", fill="gray", font=small)
    y = 170
    for day, name, purpose, amount in SWISS:
        d.text((40, y), day, fill="black", font=font)
        d.text((220, y), name, fill="black", font=font)
        d.text((220, y + 32), purpose, fill="#555", font=small)
        d.text((1150, y), amount, fill="black", font=font)
        y += 80
    img.save(SWISS_OUT)
    print(SWISS_OUT)




STATEMENT_OUT = OUT.with_name("synthetic_statement.pdf")
STATEMENT_PAGES = [
    [
        ("03.11.2026", "03.11.2026", "Coop Pronto Zürich", "Debitkarte", "-12.40", "8'235.20"),
        ("05.11.2026", "05.11.2026", "Muster AG", "Lohn Oktober", "7'850.00", "16'085.20"),
        ("07.11.2026", "06.11.2026", "Zürcher Kantonalbank Hypothek", "Zins Q4", "-1'234.50", "14'850.70"),
    ],
    [
        ("12.11.2026", "12.11.2026", "SBB CFF FFS", "GA Abo Monatsrate", "-50.–", "14'800.70"),
        ("18.11.2026", "18.11.2026", "Galaxus.ch", "Bestellung 99812", "-219.00", "14'581.70"),
    ],
]


def statement() -> None:
    """Two-page e-statement with a text layer, printed to PDF by headless Chromium."""
    import glob
    import subprocess
    import tempfile

    def rows(page):
        return "".join(
            f"<tr><td>{b}</td><td>{v}</td><td>{n}<br><small>{p}</small></td><td class=r>{a}</td><td class=r>{s}</td></tr>"
            for b, v, n, p, a, s in page
        )

    html = f"""<!doctype html><meta charset=utf-8><style>
      body {{ font: 11pt Helvetica, sans-serif; margin: 20mm; }} table {{ width: 100%; border-collapse: collapse; }}
      th, td {{ text-align: left; padding: 4px 6px; border-bottom: 1px solid #ccc; vertical-align: top; }}
      .r {{ text-align: right; }} small {{ color: #555; }} .page {{ page-break-after: always; }}
      footer {{ margin-top: 20px; font-size: 9pt; color: #666; }}</style>
    <div class=page>
      <h2>Beispielbank AG – Kontoauszug November 2026</h2>
      <p>Privatkonto CHF · IBAN CH93 0076 2011 6238 5295 7</p>
      <table><tr><th>Buchung</th><th>Valuta</th><th>Text</th><th class=r>Betrag CHF</th><th class=r>Saldo CHF</th></tr>
      <tr><td>01.11.2026</td><td></td><td>Saldovortrag</td><td></td><td class=r>8'247.60</td></tr>
      {rows(STATEMENT_PAGES[0])}
      <tr><td></td><td></td><td>Übertrag</td><td></td><td class=r>14'850.70</td></tr></table>
      <footer>Seite 1 von 2</footer>
    </div>
    <div>
      <h3>Kontoauszug November 2026 (Fortsetzung)</h3>
      <table><tr><th>Buchung</th><th>Valuta</th><th>Text</th><th class=r>Betrag CHF</th><th class=r>Saldo CHF</th></tr>
      <tr><td></td><td></td><td>Übertrag</td><td></td><td class=r>14'850.70</td></tr>
      {rows(STATEMENT_PAGES[1])}
      <tr><td>30.11.2026</td><td></td><td>Schlusssaldo</td><td></td><td class=r>14'581.70</td></tr></table>
      <footer>Seite 2 von 2</footer>
    </div>"""
    chrome = glob.glob(str(Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
    if not chrome:
        print("skip statement: headless Chromium not found")
        return
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
    subprocess.run(
        [chrome[0], "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={STATEMENT_OUT}", f"file://{f.name}"],
        check=True, capture_output=True,
    )
    print(STATEMENT_OUT)


if __name__ == "__main__":
    main()
    phone()
    swiss()
    statement()
