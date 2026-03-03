import os
import json
import re
import anthropic
import pdfplumber
from dataclasses import asdict
from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


def extract_pdf_text(pdf_path: str) -> str:
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"base_resume.pdf not found at: {pdf_path}")
    text = ""
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
    return text.strip()


def generate_optimized_content(job_analysis, profile: dict, base_resume_text: str, api_key: str) -> dict:
    client    = anthropic.Anthropic(api_key=api_key)
    full_name = f"{profile['name']['first']} {profile['name']['last']}"

    system_prompt = """You are an elite Resume Optimizer. Create ATS-optimized tailored resumes that get interviews.

Rules:
- Use ONLY facts from the candidate's actual experience. Never fabricate.
- Mirror the job's exact vocabulary and keywords naturally throughout.
- Quantify every achievement possible (numbers, percentages, scale).
- Use strong action verbs: Engineered, Shipped, Owned, Reduced, Drove, Built, Deployed.
- Summary: 3 sentences max. Frame candidate as perfect fit for THIS role.

Respond ONLY with valid JSON, no markdown:
{
  "summary": "3-sentence tailored professional summary",
  "skills": {
    "AI_ML": "comma-separated AI/ML tools",
    "Languages": "comma-separated languages",
    "Backend": "comma-separated backend frameworks/tools",
    "Cloud_DevOps": "comma-separated cloud/devops tools",
    "Databases": "comma-separated databases",
    "Systems": "comma-separated systems/ops skills",
    "Frontend": "comma-separated frontend skills"
  },
  "experience": [
    {
      "title": "job title",
      "company": "company name",
      "date_range": "Month YYYY - Month YYYY",
      "location": "City, ST",
      "project_context": "one-line project description",
      "bullets": ["bullet 1", "bullet 2", "bullet 3", "bullet 4", "bullet 5"]
    }
  ],
  "education": [
    {
      "degree": "full degree name",
      "field": "field of study",
      "school": "university name",
      "date_range": "Month YYYY - Month YYYY",
      "location": "City, ST"
    }
  ]
}"""

    user_prompt = f"""
JOB ANALYSIS:
{json.dumps(asdict(job_analysis), indent=2)}

CANDIDATE PROFILE:
{json.dumps(profile, indent=2)}

BASE RESUME TEXT:
{base_resume_text}

Create a fully optimized resume for {full_name} targeting the {job_analysis.title} role at {job_analysis.company}.
Weave in these ATS keywords: {', '.join(job_analysis.ats_keywords[:15])}
Respond ONLY with the JSON object."""

    print("  Calling Claude Optimizer...")
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2500,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}]
    )

    raw   = response.content[0].text
    clean = raw.strip().replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        match = re.search(r'\{.*\}', clean, re.DOTALL)
        if match:
            return json.loads(match.group())
        raise


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


def set_cell_bg(cell, hex_color):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd  = OxmlElement("w:shd")
    shd.set(qn("w:val"),   "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"),  hex_color.lstrip("#"))
    tcPr.append(shd)


def add_rule(doc, color_hex="2563eb", thickness=8):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after  = Pt(4)
    pPr    = p._p.get_or_add_pPr()
    pBdr   = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"),   "single")
    bottom.set(qn("w:sz"),    str(thickness))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color_hex.lstrip("#"))
    pBdr.append(bottom)
    pPr.append(pBdr)


def add_section_header(doc, text):
    add_rule(doc, "2563eb", 8)
    p   = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after  = Pt(2)
    run = p.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"
    r, g, b = hex_to_rgb("1a1a2e")
    run.font.color.rgb = RGBColor(r, g, b)
    rPr     = run._r.get_or_add_rPr()
    spacing = OxmlElement("w:spacing")
    spacing.set(qn("w:val"), "40")
    rPr.append(spacing)
    add_rule(doc, "2563eb", 6)


def no_borders(cell):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = OxmlElement("w:tcBorders")
    for side in ["top", "left", "bottom", "right"]:
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"),   "none")
        b.set(qn("w:sz"),    "0")
        b.set(qn("w:color"), "FFFFFF")
        tcBorders.append(b)
    tcPr.append(tcBorders)


def add_two_col(doc, left, right, left_bold=False, left_size=11, right_size=9,
                left_color="1e293b", right_color="64748b"):
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    for cell in table.rows[0].cells:
        no_borders(cell)
    tblPr = table._tbl.find(qn("w:tblPr")) or OxmlElement("w:tblPr")
    tblW  = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), "9360")
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)
    lp  = table.rows[0].cells[0].paragraphs[0]
    lp.paragraph_format.space_before = Pt(4)
    lp.paragraph_format.space_after  = Pt(2)
    lr  = lp.add_run(left)
    lr.bold = left_bold
    lr.font.size = Pt(left_size)
    lr.font.name = "Calibri"
    r, g, b = hex_to_rgb(left_color)
    lr.font.color.rgb = RGBColor(r, g, b)
    rp  = table.rows[0].cells[1].paragraphs[0]
    rp.paragraph_format.alignment    = WD_ALIGN_PARAGRAPH.RIGHT
    rp.paragraph_format.space_before = Pt(4)
    rp.paragraph_format.space_after  = Pt(2)
    rr  = rp.add_run(right)
    rr.font.size = Pt(right_size)
    rr.font.name = "Calibri"
    r2, g2, b2 = hex_to_rgb(right_color)
    rr.font.color.rgb = RGBColor(r2, g2, b2)


def build_docx(content: dict, profile: dict, output_path: str):
    doc = DocxDocument()
    for section in doc.sections:
        section.top_margin    = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin   = Inches(0.75)
        section.right_margin  = Inches(0.75)

    full_name = f"{profile['name']['first']} {profile['name']['last']}".upper()
    email     = profile.get("email", "")
    phone     = profile.get("phone", "")
    linkedin  = profile.get("links", {}).get("linkedin", "").replace("https://", "")
    github    = profile.get("links", {}).get("github", "").replace("https://", "")
    location  = profile.get("location", {}).get("address_full", "")

    # Header
    header_table = doc.add_table(rows=3, cols=1)
    header_table.style = "Table Grid"
    for i, row in enumerate(header_table.rows):
        cell = row.cells[0]
        set_cell_bg(cell, "1a1a2e")
        no_borders(cell)
        tc   = cell._tc
        tcPr = tc.get_or_add_tcPr()
        tcMar = OxmlElement("w:tcMar")
        for side, val in [("top","120"),("left","180"),("bottom","80"),("right","180")]:
            m = OxmlElement(f"w:{side}")
            m.set(qn("w:w"), val)
            m.set(qn("w:type"), "dxa")
            tcMar.append(m)
        tcPr.append(tcMar)
        p = cell.paragraphs[0]
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if i == 0:
            run = p.add_run(full_name)
            run.bold = True
            run.font.size = Pt(26)
            run.font.name = "Calibri"
            run.font.color.rgb = RGBColor(255, 255, 255)
        elif i == 1:
            run = p.add_run("Software Engineer  |  AI & Backend Systems  |  New Grad 2025")
            run.font.size = Pt(11)
            run.font.name = "Calibri"
            run.font.color.rgb = RGBColor(147, 197, 253)
        else:
            contact = f"{email}   |   {phone}   |   {location}   |   {linkedin}   |   {github}"
            run = p.add_run(contact)
            run.font.size = Pt(9)
            run.font.name = "Calibri"
            run.font.color.rgb = RGBColor(203, 213, 225)

    doc.add_paragraph()

    # Summary
    add_section_header(doc, "Professional Summary")
    p   = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after  = Pt(6)
    run = p.add_run(content.get("summary", ""))
    run.font.size = Pt(10)
    run.font.name = "Calibri"
    r, g, b = hex_to_rgb("1e293b")
    run.font.color.rgb = RGBColor(r, g, b)

    # Skills
    add_section_header(doc, "Technical Skills")
    skill_labels = {
        "AI_ML": "AI / ML",
        "Languages": "Languages",
        "Backend": "Backend",
        "Cloud_DevOps": "Cloud & DevOps",
        "Databases": "Databases",
        "Systems": "Systems",
        "Frontend": "Frontend"
    }
    for key, label in skill_labels.items():
        val = content.get("skills", {}).get(key, "")
        if not val:
            continue
        t = doc.add_table(rows=1, cols=2)
        t.style = "Table Grid"
        for cell in t.rows[0].cells:
            no_borders(cell)
        lc = t.rows[0].cells[0].paragraphs[0]
        lc.paragraph_format.space_before = Pt(2)
        lc.paragraph_format.space_after  = Pt(2)
        lr = lc.add_run(label)
        lr.bold = True
        lr.font.size = Pt(9.5)
        lr.font.name = "Calibri"
        lr.font.color.rgb = RGBColor(26, 26, 46)
        vc = t.rows[0].cells[1].paragraphs[0]
        vc.paragraph_format.space_before = Pt(2)
        vc.paragraph_format.space_after  = Pt(2)
        vr = vc.add_run(val)
        vr.font.size = Pt(9.5)
        vr.font.name = "Calibri"
        vr.font.color.rgb = RGBColor(30, 41, 59)

    # Experience
    add_section_header(doc, "Professional Experience")
    for exp in content.get("experience", []):
        add_two_col(doc,
            f"{exp.get('title','')}  .  {exp.get('company','')}",
            f"{exp.get('date_range','')}   {exp.get('location','')}",
            left_bold=True, left_size=11, right_size=9)
        ctx = exp.get("project_context", "")
        if ctx:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after  = Pt(3)
            run = p.add_run(ctx)
            run.italic = True
            run.font.size = Pt(9)
            run.font.name = "Calibri"
            run.font.color.rgb = RGBColor(100, 116, 139)
        for bt in exp.get("bullets", []):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after  = Pt(1)
            p.paragraph_format.left_indent  = Inches(0.25)
            run = p.add_run(bt)
            run.font.size = Pt(10)
            run.font.name = "Calibri"
            run.font.color.rgb = RGBColor(30, 41, 59)

    # Education
    add_section_header(doc, "Education")
    for edu in content.get("education", []):
        add_two_col(doc,
            f"{edu.get('degree','')} - {edu.get('field','')}",
            f"{edu.get('date_range','')}   {edu.get('location','')}",
            left_bold=True, left_size=11, right_size=9)
        p   = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after  = Pt(4)
        run = p.add_run(edu.get("school", ""))
        run.italic = True
        run.font.size = Pt(10)
        run.font.name = "Calibri"
        run.font.color.rgb = RGBColor(26, 26, 46)

    # Footer
    doc.add_paragraph()
    p = doc.add_paragraph()
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    relocation = profile.get("work_auth", {}).get("relocation", "Open to relocate anywhere in the US")
    run = p.add_run(
        f"Authorized to work in the US  |  No sponsorship required  |  Available immediately  |  {relocation}"
    )
    run.italic = True
    run.font.size = Pt(8.5)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(100, 116, 139)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc.save(output_path)
    print(f"  Resume saved: {output_path}")


def run_optimizer(job_analysis, data_dir: str, api_key: str) -> str:
    print("\n" + "="*60)
    print("OPTIMIZER AGENT - Building Tailored Resume")
    print("="*60)

    with open(os.path.join(data_dir, "profile.json")) as f:
        profile = json.load(f)

    pdf_path = os.path.join(data_dir, "base_resume.pdf")
    print("  Extracting text from base_resume.pdf...")
    base_resume_text = extract_pdf_text(pdf_path)
    print(f"  Extracted {len(base_resume_text)} characters")

    print(f"  Optimizing for: {job_analysis.title} @ {job_analysis.company}")
    content = generate_optimized_content(job_analysis, profile, base_resume_text, api_key)

    first         = profile["name"]["first"]
    last          = profile["name"]["last"]
    company_clean = re.sub(r'[^a-zA-Z0-9]', '', job_analysis.company)
    filename      = f"{first}_{last}_{company_clean}.docx"
    output_path   = os.path.join(data_dir, "Optimize", filename)

    print(f"  Building .docx -> {filename}")
    build_docx(content, profile, output_path)

    print(f"\n  Optimized resume: {output_path}")
    return output_path


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Planner"))
    from planner_agent import run_planner
    api_key  = os.environ.get("ANTHROPIC_API_KEY", "")
    data_dir = os.path.join(os.path.dirname(__file__), "..", "Data")
    analysis = run_planner(data_dir, api_key)
    run_optimizer(analysis, data_dir, api_key)