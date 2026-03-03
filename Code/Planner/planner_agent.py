import os
import json
import anthropic
from dataclasses import dataclass, field, asdict


@dataclass
class JobAnalysis:
    title: str = ""
    company: str = ""
    location: str = ""
    salary: str = ""
    experience_required: str = ""
    employment_type: str = ""
    key_skills: list = field(default_factory=list)
    responsibilities: list = field(default_factory=list)
    ats_keywords: list = field(default_factory=list)
    nice_to_have: list = field(default_factory=list)
    culture_notes: list = field(default_factory=list)
    apply_url: str = ""
    raw_summary: str = ""


def load_job_link(data_dir: str) -> str:
    link_path = os.path.join(data_dir, "job_link.txt")
    if not os.path.exists(link_path):
        raise FileNotFoundError(f"job_link.txt not found at: {link_path}")
    with open(link_path, "r") as f:
        return f.read().strip()


def run_planner(data_dir: str, api_key: str) -> JobAnalysis:
    print("\n" + "="*60)
    print("PLANNER AGENT - Fetching & Analyzing Job Description")
    print("="*60)

    job_url = load_job_link(data_dir)
    print(f"  Job URL: {job_url}")

    client = anthropic.Anthropic(api_key=api_key)

    system_prompt = """You are a Job Analysis Planner. Your job is to fetch and deeply analyze job postings.

Given a job URL, use web search to retrieve the full job description, then extract structured information.

You MUST respond with ONLY a valid JSON object - no markdown fences, no commentary.

The JSON must have exactly these keys:
{
  "title": "exact job title",
  "company": "company name",
  "location": "location/remote status",
  "salary": "salary range if mentioned",
  "experience_required": "years or level (e.g. New Grad, 0-2 years)",
  "employment_type": "Full-time/Part-time/Contract",
  "key_skills": ["list of top 10 required technical skills"],
  "responsibilities": ["top 6 key responsibilities as concise bullets"],
  "ats_keywords": ["20 ATS keywords to include in resume"],
  "nice_to_have": ["preferred but not required skills"],
  "culture_notes": ["3-5 notes on company culture, values, working style"],
  "apply_url": "direct application URL",
  "raw_summary": "2-3 sentence plain-English summary of the role"
}"""

    user_prompt = f"""Fetch and analyze this job posting:

URL: {job_url}

Use web search to retrieve the complete job description and all details.
Then extract all the structured information as specified.
Respond ONLY with the JSON object."""

    print("  Calling Claude with web search tool...")

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2000,
        system=system_prompt,
        tools=[{"type": "web_search_20250305", "name": "web_search"}],
        messages=[{"role": "user", "content": user_prompt}]
    )

    text_content = ""
    for block in response.content:
        if block.type == "text":
            text_content += block.text

    clean = text_content.strip().replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(clean)
    except json.JSONDecodeError:
        print("  WARNING: JSON parse failed, using partial data")
        data = {"raw_summary": text_content, "title": "Unknown Role", "company": "Unknown"}

    analysis = JobAnalysis(
        title=data.get("title", ""),
        company=data.get("company", ""),
        location=data.get("location", ""),
        salary=data.get("salary", ""),
        experience_required=data.get("experience_required", ""),
        employment_type=data.get("employment_type", ""),
        key_skills=data.get("key_skills", []),
        responsibilities=data.get("responsibilities", []),
        ats_keywords=data.get("ats_keywords", []),
        nice_to_have=data.get("nice_to_have", []),
        culture_notes=data.get("culture_notes", []),
        apply_url=data.get("apply_url", job_url),
        raw_summary=data.get("raw_summary", "")
    )

    print(f"\n  Planner complete:")
    print(f"     Role    : {analysis.title}")
    print(f"     Company : {analysis.company}")
    print(f"     Location: {analysis.location}")
    print(f"     Salary  : {analysis.salary}")
    print(f"     Keywords: {len(analysis.ats_keywords)} ATS keywords extracted")

    return analysis


if __name__ == "__main__":
    import sys
    api_key  = os.environ.get("ANTHROPIC_API_KEY", "")
    data_dir = os.path.join(os.path.dirname(__file__), "..", "Data")
    result   = run_planner(data_dir, api_key)
    print(json.dumps(asdict(result), indent=2))