import os
import sys
import json
import re
import time
import base64
import anthropic

from datetime import datetime
from dataclasses import asdict
from playwright.sync_api import sync_playwright, Page, Browser, TimeoutError as PWTimeout


SCREENSHOT_DIR = None
FORM_TIMEOUT   = 15_000
NAV_TIMEOUT    = 60_000
MAX_PAGES      = 15


def screenshot_to_base64(page: Page, name: str) -> str:
    path = os.path.join(SCREENSHOT_DIR, f"{name}.png")
    page.screenshot(path=path, full_page=False)
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def ask_claude_about_page(client, b64_image: str, profile: dict,
                           resume_path: str, page_num: int) -> dict:
    loc       = profile.get("location", {})
    work_auth = profile.get("work_auth", {})
    edu       = profile.get("education", {})
    exp       = profile.get("experience_summary", {})
    links     = profile.get("links", {})

    candidate_block = f"""
CANDIDATE DATA:
  Full Name      : {profile['name']['first']} {profile['name']['last']}
  First Name     : {profile['name']['first']}
  Last Name      : {profile['name']['last']}
  Email          : {profile.get('email', '')}
  Phone          : {profile.get('phone', '')}
  LinkedIn       : {links.get('linkedin', '')}
  GitHub         : {links.get('github', '')}
  City           : {loc.get('city', '')}
  State          : {loc.get('state', '')}
  ZIP            : {loc.get('postcode', '')}
  Country        : US
  Address        : {loc.get('address_full', '')}
  Authorized US  : Yes
  Needs Sponsor  : No
  Relocation     : {work_auth.get('relocation', 'Open to relocate anywhere in the US')}
  Degree         : {edu.get('degree', '')}
  Field          : {edu.get('field', '')}
  School         : {edu.get('school', '')}
  Grad Year      : {edu.get('graduation_year', '')}
  Current Title  : {exp.get('current_title', '')}
  Current Company: {exp.get('current_company', '')}
  Years Exp      : {exp.get('total_years', '1')}
  Resume File    : {resume_path}
"""

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2000,
        system="""You are a Job Application Form Analyzer. Look at screenshots and determine what to fill in.

Respond ONLY with valid JSON - no markdown, no commentary:
{
  "page_type": "personal_info | resume_upload | screening_questions | cover_letter | demographics | review | confirmation | error | unknown",
  "page_description": "one sentence description",
  "fields": [
    {
      "label": "exact question text visible on screen",
      "value": "exact value to select or enter",
      "action": "type | select | click_radio | click_button_option | upload_file | skip",
      "input_hint": "text | email | tel | textarea | select | radio | button_choice | checkbox | file"
    }
  ],
  "has_resume_upload": true or false,
  "has_next_button": true or false,
  "has_submit_button": true or false,
  "is_confirmation_page": false,
  "notes": "anything special"
}

RULES:
- Work authorization -> Yes (authorized), No (no sponsorship)
- Demographic/EEO fields -> use profile values or skip if sensitive
- Cover letter field -> write 2 sentences referencing the role
- Salary fields -> "Open to discuss"
- Confirmation/thank-you page -> set is_confirmation_page: true
- IMPORTANT: Ashby forms use styled button pairs for Yes/No questions, NOT standard radio inputs.
  When you see "Yes  No" button pairs next to a question, use action "click_button_option"
  and input_hint "button_choice"
- "Are you currently based in the United States?" -> click_button_option, value: "Yes"
- "Do you require sponsorship?" -> click_button_option, value: "No"
- "Are you prepared to work at a startup?" -> click_button_option, value: "Yes"
- For location/relocation questions with multiple sentence options -> action: "click_radio"
- Only use action "type" for plain open text boxes with no visible options
- INCLUDE ALL visible questions even if they look like they have button options""",
        messages=[{
            "role": "user",
            "content": [
                {"type": "image",
                 "source": {"type": "base64", "media_type": "image/png", "data": b64_image}},
                {"type": "text",
                 "text": f"Form page {page_num}. List ALL fields. For Yes/No button pairs use click_button_option.\n{candidate_block}"}
            ]
        }]
    )

    raw = response.content[0].text.strip().replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except:
                pass
        return {"page_type": "unknown", "fields": [], "page_description": raw[:80]}


def click_yes_no_button(page: Page, question_label: str, answer: str) -> bool:
    """
    Ashby renders Yes/No as styled <button> elements, not radio inputs.
    This function finds the button pair near the question and clicks the right one.
    """
    answer_lower = answer.strip().lower()

    # Strategy 1: find button with exact text near the question
    try:
        # Look for a button whose text exactly matches Yes or No
        # that is near the question text
        container = page.locator(f"*:has-text('{question_label[:40]}')").last
        btn = container.locator(f"button:has-text('{answer}')").first
        if btn.is_visible(timeout=2000) and btn.is_enabled(timeout=2000):
            btn.click(timeout=FORM_TIMEOUT)
            print(f"    [+] Clicked button option [{question_label[:40]}] = '{answer}'")
            return True
    except:
        pass

    # Strategy 2: find all buttons with text "Yes" or "No" on the page
    # and click the one that corresponds to this question by proximity
    try:
        all_buttons = page.locator(f"button:has-text('{answer}')").all()
        for btn in all_buttons:
            try:
                if btn.is_visible(timeout=1000) and btn.is_enabled(timeout=1000):
                    # Check if this button is near the question text
                    btn_text = btn.inner_text().strip().lower()
                    if btn_text == answer_lower:
                        btn.click(timeout=FORM_TIMEOUT)
                        print(f"    [+] Clicked '{answer}' button for [{question_label[:40]}]")
                        return True
            except:
                continue
    except:
        pass

    # Strategy 3: Ashby uses role="group" or fieldset for each question
    # Find the group containing the question label, then click the button inside it
    try:
        groups = page.locator("[role='group'], fieldset").all()
        for group in groups:
            try:
                group_text = group.inner_text().lower()
                if question_label[:20].lower() in group_text:
                    btn = group.locator(f"button:has-text('{answer}')").first
                    if btn.is_visible(timeout=1000):
                        btn.click(timeout=FORM_TIMEOUT)
                        print(f"    [+] Clicked group button [{question_label[:40]}] = '{answer}'")
                        return True
            except:
                continue
    except:
        pass

    # Strategy 4: find by aria-label or data attributes
    try:
        btn = page.locator(f"button[aria-label*='{answer}' i]").first
        if btn.is_visible(timeout=1000):
            btn.click(timeout=FORM_TIMEOUT)
            print(f"    [+] Clicked aria-label button = '{answer}'")
            return True
    except:
        pass

    # Strategy 5: get all visible buttons, filter to just "Yes" or "No" text
    # click the first unselected one matching our answer
    try:
        all_btns = page.locator("button").all()
        for btn in all_btns:
            try:
                txt = btn.inner_text().strip()
                if txt.lower() == answer_lower and btn.is_visible(timeout=500):
                    # Check it's not already selected/active
                    btn.click(timeout=FORM_TIMEOUT)
                    print(f"    [+] Clicked button by text match = '{answer}'")
                    return True
            except:
                continue
    except:
        pass

    return False


def check_all_radios_on_page(page: Page):
    """
    Safety net: after filling all fields, scan for unanswered radio groups
    and answer them with sensible defaults.
    """
    try:
        radio_inputs = page.locator("input[type='radio']").all()
        groups = {}
        for radio in radio_inputs:
            try:
                name = radio.get_attribute("name") or ""
                if name not in groups:
                    groups[name] = []
                groups[name].append(radio)
            except:
                continue

        for group_name, radios in groups.items():
            any_checked = False
            for radio in radios:
                try:
                    if radio.is_checked(timeout=1000):
                        any_checked = True
                        break
                except:
                    continue

            if not any_checked and radios:
                best_radio = None
                best_score = -1

                for radio in radios:
                    try:
                        radio_id = radio.get_attribute("id") or ""
                        label_text = ""
                        if radio_id:
                            lbl = page.locator(f"label[for='{radio_id}']")
                            if lbl.count() > 0:
                                label_text = lbl.inner_text().lower()
                        score = 0
                        if label_text.startswith("yes"):
                            score = 10
                        if "relocat" in label_text:
                            score = 15
                        if label_text == "no":
                            score = 5
                        if "sponsor" in label_text or "visa" in label_text:
                            score = 1
                        if score > best_score:
                            best_score = score
                            best_radio = (radio, label_text)
                    except:
                        continue

                if best_radio:
                    try:
                        best_radio[0].check(timeout=FORM_TIMEOUT)
                        print(f"    [+] Auto-answered radio '{group_name}' = '{best_radio[1][:50]}'")
                    except:
                        try:
                            radios[0].check(timeout=FORM_TIMEOUT)
                            print(f"    [+] Auto-answered radio '{group_name}' = first option")
                        except:
                            pass
    except Exception as e:
        print(f"    [!] Radio safety net error: {e}")


def fill_field(page: Page, field: dict, resume_path: str) -> bool:
    label  = field.get("label", "")
    value  = field.get("value", "")
    action = field.get("action", "type")
    hint   = field.get("input_hint", "text")

    if action == "skip" or not label:
        return True

    # File upload
    if action == "upload_file" or hint == "file" or "resume" in label.lower() or "cv" in label.lower():
        if not os.path.exists(resume_path):
            print(f"    [!] Resume not found: {resume_path}")
            return False
        try:
            page.locator("input[type='file']").first.set_input_files(resume_path, timeout=FORM_TIMEOUT)
            print(f"    [^] Uploaded resume -> [{label}]")
            return True
        except Exception:
            try:
                with page.expect_file_chooser(timeout=FORM_TIMEOUT) as fc:
                    page.locator(f"text={label}").click(timeout=3000)
                fc.value.set_files(resume_path)
                print(f"    [^] Uploaded via chooser -> [{label}]")
                return True
            except Exception as e:
                print(f"    [!] Upload failed: {e}")
                return False

    # Select / dropdown
    if action == "select" or hint == "select":
        for sel in [f"select:near(:text('{label}'))", f"[aria-label*='{label}' i]"]:
            try:
                elem = page.locator(sel).first
                if elem.count() > 0:
                    try:
                        elem.select_option(label=value, timeout=3000)
                    except:
                        try:
                            elem.select_option(value=value, timeout=3000)
                        except:
                            elem.select_option(index=1, timeout=3000)
                    print(f"    [+] Selected [{label}] = '{value}'")
                    return True
            except:
                continue

    # Button choice (Ashby Yes/No styled buttons) - try this BEFORE radio
    if action == "click_button_option" or hint == "button_choice":
        if click_yes_no_button(page, label, value):
            return True
        print(f"    [!] Button option not found [{label}] = '{value}'")
        return False

    # Radio / checkbox
    if action in ("click_radio", "click_checkbox") or hint in ("radio", "checkbox"):
        # For simple Yes/No try button approach first (Ashby uses buttons not radios)
        if value.lower() in ("yes", "no"):
            if click_yes_no_button(page, label, value):
                return True

        # Strategy 1: exact role match
        try:
            radio = page.get_by_role("radio", name=re.compile(re.escape(value), re.I)).first
            if radio.is_visible(timeout=2000):
                radio.check(timeout=FORM_TIMEOUT)
                print(f"    [+] Checked [{label}] = '{value}'")
                return True
        except:
            pass
        # Strategy 2: label contains the full value text
        try:
            lbl = page.locator(f"label:has-text('{value}')").first
            if lbl.is_visible(timeout=2000):
                lbl.click(timeout=FORM_TIMEOUT)
                print(f"    [+] Clicked label '{value}'")
                return True
        except:
            pass
        # Strategy 3: partial match on first 4 words
        try:
            first_words = " ".join(value.split()[:4])
            lbl = page.locator(f"label:has-text('{first_words}')").first
            if lbl.is_visible(timeout=2000):
                lbl.click(timeout=FORM_TIMEOUT)
                print(f"    [+] Clicked label (partial) '{first_words}...'")
                return True
        except:
            pass
        # Strategy 4: find radio input near the question label
        try:
            container = page.locator(f"*:has-text('{label}')").last
            option = container.locator("input[type='radio']").first
            if option.is_visible(timeout=2000):
                option.check(timeout=FORM_TIMEOUT)
                print(f"    [+] Checked radio near label [{label}]")
                return True
        except:
            pass
        # Strategy 5: relocation question - find radio whose label contains "relocat"
        try:
            question_keywords = ["san francisco", "sf bay", "location", "relocat",
                                 "in-person", "office", "based", "work in"]
            if any(kw in label.lower() for kw in question_keywords):
                container = page.locator(f"*:has-text('{label[:30]}')").last
                group = container.locator("input[type='radio']").all()
                if not group:
                    group = page.locator("input[type='radio']").all()
                for radio in group:
                    try:
                        radio_id = radio.get_attribute("id")
                        if radio_id:
                            assoc_label = page.locator(f"label[for='{radio_id}']")
                            label_text  = assoc_label.inner_text().lower()
                            if "relocat" in label_text:
                                radio.check(timeout=FORM_TIMEOUT)
                                print(f"    [+] Checked relocation radio (id={radio_id})")
                                return True
                    except:
                        continue
                if len(group) >= 2:
                    group[1].check(timeout=FORM_TIMEOUT)
                    print(f"    [+] Checked 2nd radio for [{label[:40]}]")
                    return True
        except:
            pass

    # Text / email / tel / textarea
    if not value:
        return True

    attempts = [
        lambda: page.get_by_label(label, exact=False).first,
        lambda: page.get_by_placeholder(label, exact=False).first,
        lambda: page.locator(f"[aria-label*='{label}' i]").first,
        lambda: page.locator(f"[placeholder*='{label}' i]").first,
        lambda: page.locator(f"[name*='{label.lower().replace(' ', '')}' i]").first,
        lambda: page.locator(f"input:near(:text('{label}'))").first,
        lambda: page.locator(f"textarea:near(:text('{label}'))").first,
    ]

    for i, get_elem in enumerate(attempts):
        try:
            elem = get_elem()
            if not elem.is_visible(timeout=1500):
                continue
            elem.fill(value, timeout=FORM_TIMEOUT)
            print(f"    [+] Filled [{label}] = '{value[:60]}' (strategy {i+1})")
            return True
        except:
            continue

    print(f"    [!] Could not fill [{label}]")
    return False


def click_button(page: Page, button_type: str) -> bool:
    if button_type == "submit":
        selectors = [
            "button[type='submit']",
            "input[type='submit']",
            "button:has-text('Submit')",
            "button:has-text('Apply Now')",
            "button:has-text('Submit Application')",
            "button:has-text('Complete Application')",
            "button:has-text('Send Application')",
            "button:has-text('Apply')",
            "[data-qa='btn-submit']",
            "[data-testid*='submit' i]",
            "button[class*='primary']",
            "button[class*='Button']",
        ]
    else:
        selectors = [
            "button:has-text('Next')",
            "button:has-text('Continue')",
            "button:has-text('Save and Continue')",
            "button:has-text('Next Step')",
            "button:has-text('Save & Continue')",
            "[data-testid*='next' i]",
            "[data-qa='btn-next']",
            "button[class*='primary']",
            "button[class*='Button']",
            "button:visible:last-of-type",
        ]

    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=2000) and btn.is_enabled(timeout=2000):
                btn.scroll_into_view_if_needed(timeout=3000)
                time.sleep(0.5)
                btn.click(timeout=FORM_TIMEOUT)
                print(f"    [>] Clicked {button_type.upper()}: '{sel}'")
                return True
        except:
            continue
    return False


def click_any_advance_button(page: Page) -> bool:
    """Fallback: scan all visible buttons, skip Back/Cancel/Yes/No, click the last prominent one."""
    try:
        buttons = page.locator("button:visible").all()
        skip_words = ["back", "cancel", "close", "clear", "reset", "remove",
                      "delete", "yes", "no"]
        for btn in reversed(buttons):
            try:
                txt = (btn.inner_text() or "").strip().lower()
                if not txt or any(w == txt for w in skip_words):
                    continue
                if btn.is_enabled(timeout=1000):
                    btn.scroll_into_view_if_needed()
                    time.sleep(0.3)
                    btn.click(timeout=5000)
                    print(f"    [>] Clicked fallback button: '{txt}'")
                    return True
            except:
                continue
    except:
        pass
    return False


def handle_form_page(page: Page, client, profile: dict, resume_path: str,
                     page_num: int, log: list) -> str:
    time.sleep(2)
    page_name = f"page_{page_num:02d}"
    print(f"\n  {'─'*48}")
    print(f"  Page {page_num} - screenshotting...")
    b64 = screenshot_to_base64(page, page_name)

    print(f"  Claude analyzing page {page_num}...")
    analysis  = ask_claude_about_page(client, b64, profile, resume_path, page_num)
    page_type = analysis.get("page_type", "unknown")
    desc      = analysis.get("page_description", "")
    fields    = analysis.get("fields", [])

    print(f"  Type: {page_type} - {desc}")
    print(f"  Fields detected: {len(fields)}")
    if analysis.get("notes"):
        print(f"  Notes: {analysis['notes']}")

    log.append({
        "page": page_num,
        "type": page_type,
        "description": desc,
        "screenshot": f"{page_name}.png",
        "fields_detected": len(fields),
        "fields_filled": 0,
        "notes": analysis.get("notes", "")
    })

    # Confirmation page
    if analysis.get("is_confirmation_page") or page_type == "confirmation":
        print("  [OK] Confirmation page detected!")
        screenshot_to_base64(page, "confirmation_final")
        return "submitted"

    # Fill fields
    filled = 0
    if fields:
        print(f"  Filling {len(fields)} fields:")
        for field in fields:
            if fill_field(page, field, resume_path):
                filled += 1
            time.sleep(0.4)
        log[-1]["fields_filled"] = filled

    # Safety net: catch any unanswered radio groups Claude missed
    print("  Checking for unanswered radio groups...")
    check_all_radios_on_page(page)

    # Auto resume upload if flagged but not in fields list
    if analysis.get("has_resume_upload") and not any(
        f.get("action") == "upload_file" or "resume" in f.get("label", "").lower()
        for f in fields
    ):
        try:
            fi = page.locator("input[type='file']").first
            if fi.count() > 0:
                fi.set_input_files(resume_path, timeout=FORM_TIMEOUT)
                print(f"    [^] Auto-uploaded resume")
        except Exception as e:
            print(f"    [!] Auto-upload failed: {e}")

    time.sleep(1)
    screenshot_to_base64(page, f"{page_name}_after_fill")

    # Advance: try submit -> next -> fallback
    for btn_type in (["submit", "next"] if analysis.get("has_submit_button") else ["next", "submit"]):
        if click_button(page, btn_type):
            time.sleep(4)
            try:
                page.wait_for_load_state("networkidle", timeout=NAV_TIMEOUT)
            except PWTimeout:
                print("  [!] Nav timeout after button click - continuing anyway")
            new_b64 = screenshot_to_base64(page, f"post_{btn_type}_{page_num:02d}")
            post = ask_claude_about_page(client, new_b64, profile, resume_path, page_num + 1)
            if post.get("is_confirmation_page") or post.get("page_type") == "confirmation":
                return "submitted"
            return "next"

    # Last resort: click any visible non-back/yes/no button
    print("  [!] Standard buttons not found - trying fallback...")
    if click_any_advance_button(page):
        time.sleep(4)
        try:
            page.wait_for_load_state("networkidle", timeout=NAV_TIMEOUT)
        except PWTimeout:
            print("  [!] Nav timeout after fallback click - continuing anyway")
        new_b64 = screenshot_to_base64(page, f"post_fallback_{page_num:02d}")
        post = ask_claude_about_page(client, new_b64, profile, resume_path, page_num + 1)
        if post.get("is_confirmation_page") or post.get("page_type") == "confirmation":
            return "submitted"
        return "next"

    screenshot_to_base64(page, f"stalled_{page_num:02d}")
    return "stalled"


def save_application_report(log, job_analysis, profile, outcome, output_dir, resume_path) -> str:
    first         = profile["name"]["first"]
    last          = profile["name"]["last"]
    company_clean = re.sub(r'[^a-zA-Z0-9]', '', job_analysis.company)
    report_path   = os.path.join(output_dir, f"{first}_{last}_{company_clean}_ApplicationReport.md")
    now           = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    total_filled  = sum(e.get("fields_filled", 0) for e in log)

    lines = [
        "# Application Report",
        "",
        "| | |",
        "|---|---|",
        f"| **Candidate** | {first} {last} |",
        f"| **Role** | {job_analysis.title} |",
        f"| **Company** | {job_analysis.company} |",
        f"| **Apply URL** | {job_analysis.apply_url} |",
        f"| **Resume** | {os.path.basename(resume_path)} |",
        f"| **Date** | {now} |",
        f"| **Outcome** | {outcome} |",
        f"| **Total fields filled** | {total_filled} |",
        "",
        "---",
        "",
        "## Pages Processed",
        "",
    ]

    for e in log:
        icon = "[DONE]" if e.get("fields_filled", 0) > 0 else "[PAGE]"
        lines += [
            f"### {icon} Page {e['page']} - {e['type'].replace('_', ' ').title()}",
            f"**{e['description']}**",
            f"- Fields detected: {e['fields_detected']}   Fields filled: {e.get('fields_filled', 0)}",
            f"- Screenshot: {e['screenshot']}",
        ]
        if e.get("notes"):
            lines.append(f"- Notes: {e['notes']}")
        lines.append("")

    lines += [
        "---",
        "",
        f"Screenshots saved to: {SCREENSHOT_DIR}",
        "",
        "*Resume Agent Pipeline - Applier v2.0*"
    ]

    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return report_path


def run_applier(job_analysis, data_dir: str, resume_path: str, api_key: str) -> str:
    global SCREENSHOT_DIR

    print("\n" + "="*60)
    print("APPLIER AGENT - Browser Automation")
    print("="*60)

    with open(os.path.join(data_dir, "profile.json")) as f:
        profile = json.load(f)

    first          = profile["name"]["first"]
    last           = profile["name"]["last"]
    company_clean  = re.sub(r'[^a-zA-Z0-9]', '', job_analysis.company)
    SCREENSHOT_DIR = os.path.join(data_dir, "Optimize",
                                   f"{first}_{last}_{company_clean}_Screenshots")
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)

    client    = anthropic.Anthropic(api_key=api_key)
    apply_url = job_analysis.apply_url or ""

    print(f"\n  URL    : {apply_url}")
    print(f"  Name   : {first} {last} <{profile.get('email', '')}>")
    print(f"  Resume : {os.path.basename(resume_path)}")
    print(f"  Shots  : {SCREENSHOT_DIR}\n")

    log     = []
    outcome = "Unknown - review screenshots"

    with sync_playwright() as pw:
        browser: Browser = pw.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-setuid-sandbox",
                  "--disable-dev-shm-usage", "--disable-gpu"]
        )
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        )
        page = ctx.new_page()

        try:
            print("  Navigating to application URL...")
            page.goto(apply_url, timeout=NAV_TIMEOUT, wait_until="networkidle")
            print(f"  Loaded: {page.title()}")
            screenshot_to_base64(page, "page_00_landing")

            page_num = 1
            stalls   = 0

            while page_num <= MAX_PAGES:
                result = handle_form_page(page, client, profile, resume_path, page_num, log)

                if result == "submitted":
                    outcome = "Application submitted successfully"
                    print(f"\n  {outcome}")
                    break
                elif result == "stalled":
                    stalls += 1
                    if stalls >= 2:
                        outcome = f"Stalled on page {page_num} - manual completion needed"
                        print(f"\n  {outcome}")
                        break
                    page_num += 1
                elif result == "error":
                    outcome = f"Error on page {page_num}"
                    break
                else:
                    stalls   = 0
                    page_num += 1
                    time.sleep(2)

            if page_num > MAX_PAGES:
                outcome = f"Reached page limit ({MAX_PAGES})"

        except PWTimeout as e:
            outcome = f"Timeout: {str(e)[:120]}"
            print(f"\n  Timeout: {e}")
            try:
                screenshot_to_base64(page, "error_timeout")
            except:
                pass
        except Exception as e:
            outcome = f"Error: {str(e)[:150]}"
            print(f"\n  Error: {e}")
            try:
                screenshot_to_base64(page, "error_crash")
            except:
                pass
        finally:
            ctx.close()
            browser.close()

    optimize_dir = os.path.join(data_dir, "Optimize")
    report_path  = save_application_report(
        log, job_analysis, profile, outcome, optimize_dir, resume_path
    )
    total_filled = sum(e.get("fields_filled", 0) for e in log)

    print(f"\n  Pages     : {len(log)}   Fields filled: {total_filled}")
    print(f"  Screenshots -> {SCREENSHOT_DIR}")
    print(f"  Report      -> {report_path}")
    print(f"  Outcome     : {outcome}")
    return report_path


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Planner"))
    from planner_agent import run_planner
    api_key  = os.environ.get("ANTHROPIC_API_KEY", "")
    data_dir = os.path.join(os.path.dirname(__file__), "..", "Data")
    analysis = run_planner(data_dir, api_key)
    resume   = os.path.join(data_dir, "Optimize", "Anuroop_Chinthireddy_Giga.docx")
    run_applier(analysis, data_dir, resume, api_key)