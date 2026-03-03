# Resume Agent Pipeline

A 3-agent AI system that automatically fetches a job posting, tailors your resume for it, and builds a complete application package — all from a single command.

```
python Main.py
```

---

## Folder Structure

```
Code/
├── Main.py                        ← Run this to start the pipeline
├── requirements.txt               ← Python dependencies
├── README.md                      ← This file
│
├── Data/
│   ├── job_link.txt               ← Paste the job URL here
│   ├── profile.json               ← Your personal data
│   ├── base_resume.pdf            ← Your current resume
│   └── Optimize/                  ← Output folder (auto-created)
│       ├── Name_Company.docx                 ← Tailored resume
│       └── Name_Company_CoverLetter.docx     ← Cover letter + strategy
│
├── Planner/
│   └── planner_agent.py           ← Agent 1: Fetches & analyzes job
│
├── Optimizer/
│   └── optimizer_agent.py         ← Agent 2: Builds tailored resume .docx
│
└── Applier/
    └── applier_agent.py           ← Agent 3: Generates cover letter + strategy
```

---

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Set your Anthropic API key
```bash
export ANTHROPIC_API_KEY=sk-ant-your-key-here
```
Or pass it directly: `python Main.py --api-key sk-ant-...`

### 3. Add your input files to `Data/`

**`Data/job_link.txt`** — just the job posting URL on one line:
```
https://jobs.ashbyhq.com/GigaML/cb74c445-322b-47fc-804c-b0565e18ca3a/application
```

**`Data/profile.json`** — your personal info:
```json
{
  "name": { "first": "Jane", "last": "Doe", "preferred": "Jane" },
  "email": "jane@email.com",
  "phone": "+1-555-000-0000",
  "location": { "city": "Austin", "state": "TX", "country": "US" },
  "links": {
    "linkedin": "https://linkedin.com/in/janedoe",
    "github": "https://github.com/janedoe"
  },
  "work_auth": {
    "authorised_in_us": "Yes",
    "needs_sponsorship": "No",
    "relocation": "Open to relocate anywhere in the US"
  },
  "experience_summary": {
    "current_title": "Software Engineer",
    "current_company": "Acme Corp",
    "key_skills": "Python, Java, AWS, React"
  },
  "education": {
    "degree": "Masters",
    "field": "Computer Science",
    "school": "University of X",
    "graduation_year": "2025"
  }
}
```

**`Data/base_resume.pdf`** — your current resume as a PDF.

---

## Run

```bash
cd Code
python Main.py
```

### Options
```bash
# Use cached job analysis (skip re-fetching the job URL)
python Main.py --skip-planner

# Pass API key directly
python Main.py --api-key sk-ant-your-key-here
```

---

## What Each Agent Does

### 🔍 Planner Agent (`Planner/planner_agent.py`)
- Reads the job URL from `Data/job_link.txt`
- Uses Claude + **web search** to fetch the full job description
- Extracts: title, company, salary, key skills, ATS keywords, responsibilities, culture notes
- Returns a `JobAnalysis` dataclass used by the next two agents
- Caches result to `Data/job_analysis_cache.json`

### ⚡ Optimizer Agent (`Optimizer/optimizer_agent.py`)
- Reads `Data/profile.json` and extracts text from `Data/base_resume.pdf`
- Calls Claude to generate ATS-optimized resume content tailored to the job
- Builds a formatted `.docx` with navy header, skills table, experience bullets, education
- Saves to `Data/Optimize/FirstName_LastName_CompanyName.docx`

### 📤 Applier Agent (`Applier/applier_agent.py`)
- **Launches a real Chromium browser** (headless) via Playwright
- Navigates to the job application URL from `Data/job_link.txt`
- **Screenshots each page** and sends it to Claude vision for analysis
- Claude identifies every form field and returns exact values to fill
- Automatically fills: name, email, phone, LinkedIn, location, work auth, education, etc.
- **Uploads your optimized resume .docx** to the file input
- Handles multi-step forms — clicks Next/Continue through each page
- Clicks the final **Submit** button when the form is complete
- Takes screenshots of every step as proof
- Saves an `ApplicationReport.md` with outcome, fields filled, and screenshot paths
- All screenshots saved to `Data/Optimize/Name_Company_Screenshots/`

---

## Output Example

```
Data/Optimize/
├── Anuroop_Chinthireddy_Giga.docx             ← Tailored resume
└── Anuroop_Chinthireddy_Giga_CoverLetter.docx ← Cover letter + strategy
```

---

## Notes
- Requires Python 3.9+
- Planner uses Claude's web search tool — requires an active Anthropic API key
- To reuse a job analysis without re-fetching, run with `--skip-planner`
- The pipeline takes ~30–60 seconds total depending on API response times
