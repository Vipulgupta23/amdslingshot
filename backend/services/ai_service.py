"""Gemini AI service for contract analysis, comparison, and Q&A."""
import os
import json
import logging
import re
import asyncio
from typing import Dict, List, Optional, Any

import google.generativeai as genai

logger = logging.getLogger("pactpilot.ai")

_client_configured = False

MAX_RETRIES = 3
RETRY_DELAYS = [15, 30, 60]  # seconds


def _configure():
    global _client_configured
    if not _client_configured:
        api_key = os.getenv("GEMINI_API_KEY", "")
        if api_key:
            genai.configure(api_key=api_key)
            _client_configured = True
        else:
            logger.warning("GEMINI_API_KEY not set")


def _get_model():
    _configure()
    model_name = os.getenv("GEMINI_FLASH_MODEL", "gemini-3-flash-preview")
    return genai.GenerativeModel(model_name)


async def _generate_with_retry(model, prompt: str) -> str:
    """Call model.generate_content with automatic retry on 429 rate limit errors."""
    for attempt in range(MAX_RETRIES):
        try:
            response = model.generate_content(prompt)
            return response.text
        except Exception as e:
            error_str = str(e)
            if "429" in error_str and attempt < MAX_RETRIES - 1:
                delay = RETRY_DELAYS[attempt]
                logger.warning(f"Rate limited (attempt {attempt + 1}/{MAX_RETRIES}), retrying in {delay}s...")
                await asyncio.sleep(delay)
            else:
                raise
    raise RuntimeError("Max retries exceeded")


def _parse_json_response(text: str) -> Optional[Dict]:
    """Extract and parse JSON from LLM response, handling markdown code blocks."""
    # Try direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Try extracting from markdown code block
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    # Try finding JSON object/array
    for start_char, end_char in [("{", "}"), ("[", "]")]:
        start = text.find(start_char)
        end = text.rfind(end_char)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass
    return None


async def analyze_contract(full_text: str, pages: List[Dict]) -> Dict:
    """Generate comprehensive contract analysis as structured JSON."""
    model = _get_model()

    prompt = f"""You are an expert contract analyst. Analyze the following contract and return a comprehensive structured JSON analysis.

CONTRACT TEXT:
{full_text[:30000]}

Return ONLY valid JSON with this exact structure:
{{
  "summary": {{
    "title": "Brief title of the contract",
    "tldr": "A 2-3 sentence plain-language summary",
    "detailed_summary": "A comprehensive paragraph explaining the contract in plain language, covering its purpose, key terms, and implications"
  }},
  "document_facts": {{
    "contract_type": "Type of contract (e.g., Master Services Agreement, NDA, etc.)",
    "parties_involved": ["Party 1 name and role", "Party 2 name and role"],
    "effective_date": "Date or 'Not specified'",
    "termination_date": "Date or description or 'Not specified'",
    "jurisdiction": "Jurisdiction or 'Not specified'",
    "contract_duration": "Duration or 'Not specified'",
    "governing_law": "Governing law or 'Not specified'"
  }},
  "actionable_suggestions": [
    {{
      "priority": "High|Medium|Low",
      "suggestion": "Clear actionable suggestion",
      "reason": "Why this matters"
    }}
  ],
  "key_clauses": [
    {{
      "clause_title": "Name of the clause (e.g., Payment Terms, Termination, etc.)",
      "present": true,
      "summary": "Plain-language explanation of what this clause says"
    }}
  ],
  "risk_compliance_insights": [
    {{
      "risk_title": "Name of the risk",
      "severity": "High|Medium|Low",
      "description": "Plain-language explanation of the risk",
      "recommendation": "What to do about it"
    }}
  ],
  "financial_commercial_highlights": [
    {{
      "title": "Name (e.g., Payment Terms, Pricing Model, Penalty)",
      "description": "Plain-language description",
      "details": "Specific details in italics-worthy language"
    }}
  ],
  "obligations_responsibilities": {{
    "obligations": [
      {{
        "party": "Party name",
        "obligation": "Description of the obligation"
      }}
    ],
    "performance_criteria": ["Criterion 1", "Criterion 2"],
    "notice_requirements": ["Requirement 1"]
  }},
  "timeline_milestones": [
    {{
      "event": "Event name",
      "date_or_trigger": "When it happens",
      "description": "Details"
    }}
  ]
}}

Make sure to analyze ALL standard contract clauses including: Payment Terms, Termination, Liability, Intellectual Property, Confidentiality, Force Majeure, Data Protection, Indemnification, Non-compete, Dispute Resolution, and any other relevant clauses present.

For key_clauses, set "present" to false if a standard clause is missing from the contract, and explain what's missing in the summary.

Be thorough but use plain language. This analysis is for non-lawyers."""

    try:
        text = await _generate_with_retry(model, prompt)
        result = _parse_json_response(text)
        if result:
            return result
        # Retry with repair prompt
        logger.warning("Failed to parse analysis JSON, retrying with repair prompt")
        repair_prompt = f"The following text should be valid JSON but has parsing errors. Fix it and return ONLY the corrected JSON, nothing else:\n\n{text[:10000]}"
        repair_text = await _generate_with_retry(model, repair_prompt)
        result = _parse_json_response(repair_text)
        if result:
            return result
    except Exception as e:
        logger.error(f"Contract analysis failed: {e}")

    return _get_mock_analysis()


async def generate_annotations(full_text: str, pages: List[Dict]) -> List[Dict]:
    """Generate clause-by-clause annotations with highlights."""
    model = _get_model()

    prompt = f"""You are an expert contract analyst. Analyze the following contract text and generate detailed annotations.

CONTRACT TEXT:
{full_text[:30000]}

Return ONLY valid JSON — an array of annotation objects with this structure:
[
  {{
    "id": "ann_1",
    "page": 1,
    "highlight_text": "Exact text span from the contract to highlight (15-80 words, must be verbatim from the contract)",
    "type": "REMARK|RISK|SUGGESTION",
    "content": "Detailed explanation of this annotation",
    "severity": "High|Medium|Low|Info"
  }}
]

Guidelines:
- Generate 10-20 annotations covering the most important clauses
- Types: REMARK (neutral observation), RISK (potential concern), SUGGESTION (recommended action)
- highlight_text MUST be exact verbatim text from the contract
- Spread annotations across different sections/pages
- Focus on: termination, liability, payment, IP, confidentiality, data protection, indemnity, renewals
- Use plain language in content"""

    try:
        text = await _generate_with_retry(model, prompt)
        result = _parse_json_response(text)
        if isinstance(result, list):
            return result
        if isinstance(result, dict) and "annotations" in result:
            return result["annotations"]
    except Exception as e:
        logger.error(f"Annotation generation failed: {e}")

    return _get_mock_annotations()


async def answer_question(question: str, context_chunks: List[str], doc_pages: List[Dict]) -> Dict:
    """Answer a question grounded in retrieved document chunks."""
    model = _get_model()

    context = "\n\n---\n\n".join(context_chunks[:5])

    prompt = f"""You are a contract analysis assistant. Answer the following question ONLY based on the provided contract excerpts.

QUESTION: {question}

RELEVANT CONTRACT EXCERPTS:
{context}

Return ONLY valid JSON with this structure:
{{
  "answer": "Clear, plain-language answer to the question",
  "confidence": "High|Medium|Low",
  "source_references": [
    {{
      "text": "Relevant quote from the contract",
      "page": 1
    }}
  ],
  "follow_up_suggestion": "A suggested follow-up question or null"
}}

Rules:
- Answer ONLY from the provided excerpts
- If the answer is not found, say "This information is not clearly stated in the contract" and set confidence to Low
- Include direct quotes as source references
- Do NOT hallucinate any legal statutes, case law, or information not in the excerpts
- Use plain language suitable for non-lawyers"""

    try:
        text = await _generate_with_retry(model, prompt)
        result = _parse_json_response(text)
        if result:
            return result
    except Exception as e:
        logger.error(f"Q&A failed: {e}")

    return {
        "answer": "I was unable to process your question at this time. Please try again.",
        "confidence": "Low",
        "source_references": [],
        "follow_up_suggestion": None,
    }


async def generate_strategic_questions(full_text: str, analysis: Optional[Dict] = None) -> List[Dict]:
    """Generate strategic negotiation/review questions."""
    model = _get_model()

    analysis_context = ""
    if analysis:
        analysis_context = f"\nANALYSIS SUMMARY: {json.dumps(analysis.get('summary', {}), default=str)[:2000]}"

    prompt = f"""You are an expert contract negotiation advisor. Based on the following contract, generate strategic questions that someone should ask before signing.

CONTRACT TEXT:
{full_text[:20000]}
{analysis_context}

Return ONLY valid JSON — an array with this structure:
[
  {{
    "section": "Section reference (e.g., 'Section 2: Duration of Agreement')",
    "question": "The strategic question to ask",
    "guidance": "What to look for in their response",
    "priority": "High|Medium|Low"
  }}
]

Generate 8-12 questions covering:
- Payment and pricing negotiations
- Termination and exit strategies
- Liability and risk allocation
- IP ownership and usage rights
- Data protection and privacy
- Performance obligations
- Renewal and amendment terms
- Dispute resolution preferences"""

    try:
        text = await _generate_with_retry(model, prompt)
        result = _parse_json_response(text)
        if isinstance(result, list):
            return result
        if isinstance(result, dict) and "questions" in result:
            return result["questions"]
    except Exception as e:
        logger.error(f"Strategic questions generation failed: {e}")

    return _get_mock_strategic_questions()


async def compare_contracts(baseline_text: str, new_text: str, baseline_pages: List[Dict], new_pages: List[Dict]) -> Dict:
    """Compare two contracts and generate structured comparison."""
    model = _get_model()

    prompt = f"""You are an expert contract comparison analyst. Compare the following two contracts and identify all deviations.

BASELINE CONTRACT:
{baseline_text[:15000]}

NEW CONTRACT:
{new_text[:15000]}

Return ONLY valid JSON with this structure:
{{
  "executive_summary": {{
    "total_clauses_analyzed": 0,
    "deviations_identified": 0,
    "clauses_missing": 0,
    "high_risk_deviations": 0,
    "overall_risk_rating": "High|Medium|Low",
    "recommendation": "Overall recommendation summary"
  }},
  "non_compliant_articles": [
    {{
      "article_number": "Article/Section number",
      "title": "Article title",
      "risk_level": "High|Medium|Low",
      "deviation_description": "What changed",
      "suggested_clause": "Recommended language",
      "business_impact": "Impact explanation"
    }}
  ],
  "deviation_impacts": [
    {{
      "title": "Impact area",
      "description": "Detailed explanation"
    }}
  ],
  "gap_analysis": [
    {{
      "clause": "Missing or inadequate clause",
      "impact": "Business impact",
      "recommendation": "What to add"
    }}
  ],
  "red_flags": [
    {{
      "title": "Red flag item",
      "severity": "High|Medium",
      "description": "Why this is concerning"
    }}
  ],
  "final_recommendations": [
    "Recommendation 1",
    "Recommendation 2"
  ]
}}"""

    try:
        text = await _generate_with_retry(model, prompt)
        result = _parse_json_response(text)
        if result:
            return result
    except Exception as e:
        logger.error(f"Contract comparison failed: {e}")

    return _get_mock_comparison()


async def generate_comparison_annotations(baseline_text: str, new_text: str) -> List[Dict]:
    """Generate clause-by-clause comparison annotations."""
    model = _get_model()

    prompt = f"""You are an expert contract comparison analyst. Compare these two contracts clause by clause.

BASELINE CONTRACT:
{baseline_text[:15000]}

NEW CONTRACT:
{new_text[:15000]}

Return ONLY valid JSON — an array of annotation objects:
[
  {{
    "id": "cmp_1",
    "page": 1,
    "highlight_text": "Exact text span from the NEW contract to highlight (must be verbatim, 15-80 words)",
    "type": "DIFFERENCE|RISK|SUGGESTION",
    "content": "Explanation of what changed, why it matters, and business impact",
    "severity": "High|Medium|Low|Info"
  }}
]

Generate 10-20 annotations covering the most significant differences.
- DIFFERENCE: factual change between versions
- RISK: a change that introduces risk
- SUGGESTION: recommendation for the new version
Include business-impact language in all explanations."""

    try:
        text = await _generate_with_retry(model, prompt)
        result = _parse_json_response(text)
        if isinstance(result, list):
            return result
    except Exception as e:
        logger.error(f"Comparison annotations failed: {e}")

    return []


# ---------- Mock Data for Demo Mode ----------

def _get_mock_analysis() -> Dict:
    return {
        "summary": {
            "title": "Master Services Agreement",
            "tldr": "This is a Master Services Agreement between a Customer and Vendor for hosted services, covering payment terms, service levels, data protection, and termination conditions.",
            "detailed_summary": "This Master Services Agreement establishes the terms under which the Vendor will provide hosted services to the Customer. Key provisions include 60-day payment terms, a 30% fee reduction from original pricing, 100% uptime guarantee with penalties for downtime, comprehensive data protection obligations, and termination rights for both parties with varying notice periods."
        },
        "document_facts": {
            "contract_type": "Master Services Agreement",
            "parties_involved": ["Customer", "Vendor Online Limited"],
            "effective_date": "Not specified (to be filled)",
            "termination_date": "6-month initial period with 3-month renewals",
            "jurisdiction": "Not specified",
            "contract_duration": "6 months initial, renewable",
            "governing_law": "Not specified"
        },
        "actionable_suggestions": [
            {"priority": "High", "suggestion": "Clarify the 100% uptime guarantee — this is unrealistic and could expose Vendor to significant penalties", "reason": "100% availability is not achievable in practice"},
            {"priority": "High", "suggestion": "Add a data breach notification timeline", "reason": "Current terms lack specific notification deadlines"},
            {"priority": "Medium", "suggestion": "Define dispute resolution mechanism", "reason": "No arbitration or mediation clause found"}
        ],
        "key_clauses": [
            {"clause_title": "Payment Terms", "present": True, "summary": "Fees reduced by 30% from original pricing. Payment due 60 days after invoice. Customer may withhold payment if Services fail to meet standards."},
            {"clause_title": "Termination", "present": True, "summary": "Customer may terminate at any time with 7 days notice. Vendor may terminate only for Customer's material breach with 90 days notice."},
            {"clause_title": "Liability", "present": True, "summary": "Vendor's liability is unlimited for all claims. Customer's liability is capped at 10% of fees paid."},
            {"clause_title": "Intellectual Property", "present": True, "summary": "Customer retains exclusive ownership of all Customer Data and derivatives."},
            {"clause_title": "Confidentiality", "present": False, "summary": "No explicit confidentiality clause found."},
            {"clause_title": "Force Majeure", "present": False, "summary": "No explicit force majeure clause found."},
            {"clause_title": "Data Protection", "present": True, "summary": "Vendor must comply with all Data Protection Laws including GDPR at its own cost."}
        ],
        "risk_compliance_insights": [
            {"risk_title": "Unlimited Vendor Liability", "severity": "High", "description": "Vendor's liability is unlimited, which poses significant financial risk.", "recommendation": "Negotiate a reasonable liability cap."},
            {"risk_title": "Missing Confidentiality Clause", "severity": "Medium", "description": "No confidentiality obligations are defined.", "recommendation": "Add mutual confidentiality obligations."},
            {"risk_title": "Unrealistic Uptime Guarantee", "severity": "High", "description": "100% availability is not achievable and could trigger penalties.", "recommendation": "Set a realistic SLA (e.g., 99.9%)."}
        ],
        "financial_commercial_highlights": [
            {"title": "Payment Terms", "description": "Payment due 60 days after invoice receipt.", "details": "Customer may withhold payment if Services fail to meet standards; Vendor cannot suspend Services unless undisputed invoices are unpaid for 90 days after notice."},
            {"title": "Pricing Model", "description": "Fees reduced by 30% from original pricing to reflect market rates.", "details": "All taxes, including VAT, are Vendor's responsibility."},
            {"title": "Penalty", "description": "Penalty for downtime.", "details": "10% of monthly fees per hour of downtime, payable to Customer within 7 days."}
        ],
        "obligations_responsibilities": {
            "obligations": [
                {"party": "Customer", "obligation": "Provide minimal cooperation necessary for Vendor to perform Services."},
                {"party": "Vendor", "obligation": "Guarantee 100% availability of Hosted Services."},
                {"party": "Vendor", "obligation": "Correct service failures within 24 hours at no cost."},
                {"party": "Vendor", "obligation": "Comply with all Data Protection Laws and bear all compliance costs."}
            ],
            "performance_criteria": ["100% availability of Hosted Services; penalty of 10% monthly fees per hour of downtime (SLA)", "Service failures must be corrected within 24 hours (SLA)"],
            "notice_requirements": ["Customer may terminate at any time with 7 days written notice."]
        },
        "timeline_milestones": [
            {"event": "Initial Period", "date_or_trigger": "6 months from Effective Date", "description": "Initial contract duration"},
            {"event": "Renewal", "date_or_trigger": "Every 3 months after initial period", "description": "Automatic renewal with Customer consent"},
            {"event": "Payment Due", "date_or_trigger": "60 days after invoice", "description": "Invoice payment deadline"}
        ]
    }


def _get_mock_annotations() -> List[Dict]:
    return [
        {"id": "ann_1", "page": 1, "highlight_text": "This Counterproposal modifies the original Master Services Agreement submitted by Vendor.", "type": "REMARK", "content": "This clause indicates that the Counterproposal alters the Original Agreement, which is important for understanding the contractual relationship.", "severity": "Info"},
        {"id": "ann_2", "page": 1, "highlight_text": "Customer may terminate this Counterproposal at any time with 7 days written notice without cause.", "type": "RISK", "content": "The Customer's ability to terminate without cause may lead to operational instability for the Vendor.", "severity": "High"},
        {"id": "ann_3", "page": 1, "highlight_text": "Vendor may terminate only upon 90 days written notice and only for Customers material breach", "type": "SUGGESTION", "content": "Consider adding a notice period of at least 30 days to provide Vendor with more stability.", "severity": "Medium"},
        {"id": "ann_4", "page": 1, "highlight_text": "Vendor shall guarantee 100% availability of Hosted Services, with a penalty of 10% of monthly fees per hour of downtime", "type": "RISK", "content": "The 100% availability guarantee is unrealistic and may expose Vendor to significant penalties.", "severity": "High"},
        {"id": "ann_5", "page": 1, "highlight_text": "Vendor shall refund all prepaid fees for unperformed services within 14 days of termination", "type": "SUGGESTION", "content": "Introduce a provision allowing Vendor to terminate for non-payment or repeated minor breaches to protect their interests.", "severity": "Medium"}
    ]


def _get_mock_strategic_questions() -> List[Dict]:
    return [
        {"section": "Section 2: Duration of Agreement", "question": "Can the renewal period be extended from 3 months to 6 months for better planning?", "guidance": "Look for willingness to commit to longer terms, which provides stability for both parties.", "priority": "Medium"},
        {"section": "Section 4: Vendor Responsibilities", "question": "Is the 100% uptime guarantee realistic? What happens during scheduled maintenance?", "guidance": "Look for acknowledgment that 99.9% is more realistic and for maintenance window exceptions.", "priority": "High"},
        {"section": "Section 5: Payments", "question": "Can the payment terms be reduced from 60 days to 30 days?", "guidance": "Shorter payment terms improve cash flow for the vendor.", "priority": "Medium"},
        {"section": "Section 7: Liability", "question": "Can vendor liability be capped at a reasonable amount rather than being unlimited?", "guidance": "Look for willingness to set a cap, typically 12 months of fees paid.", "priority": "High"}
    ]


def _get_mock_comparison() -> Dict:
    return {
        "executive_summary": {
            "total_clauses_analyzed": 12,
            "deviations_identified": 8,
            "clauses_missing": 2,
            "high_risk_deviations": 3,
            "overall_risk_rating": "Medium",
            "recommendation": "The new contract introduces several favorable changes but also includes some high-risk deviations that should be addressed before signing."
        },
        "non_compliant_articles": [
            {"article_number": "2.1", "title": "License Grant", "risk_level": "Medium", "deviation_description": "New contract allows worldwide, transferable license vs. non-transferable in baseline.", "suggested_clause": "Consider limiting the transferability to ensure control over the use of Services.", "business_impact": "May allow unauthorized third-party access to services."},
            {"article_number": "3.1", "title": "Service Uptime", "risk_level": "High", "deviation_description": "New contract specifies 99.95% uptime vs. no specific percentage in baseline.", "suggested_clause": "Include service credits or penalty provisions for failure to meet uptime.", "business_impact": "The 99.95% requirement may impose significant operational pressure."}
        ],
        "deviation_impacts": [],
        "gap_analysis": [],
        "red_flags": [{"title": "Broad License Transfer", "severity": "High", "description": "Transferable license could allow sublicensing without consent."}],
        "final_recommendations": ["Review and negotiate the license transferability clause", "Confirm uptime SLA penalties are acceptable"]
    }
