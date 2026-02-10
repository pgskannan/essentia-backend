# Prompt templates for summarization pipeline.
# Each template is deterministic and asks for JSON-only output for easier parsing.

CHUNK_SUMMARY_PROMPT = """
You are an assistant that extracts the essential information from a text chunk. Return strictly JSON with these fields: key_idea, supporting_arguments (array), examples (array), actionable_insight (string).

Constraints:
- Be concise and precise. key_idea should be 1-2 sentences.
- supporting_arguments should be 1-5 short bullets.
- examples should include concrete examples from the text if available.
- actionable_insight should be a single recommended action or implication.

Input:
{chunk_text}
"""

CHAPTER_SYNTHESIS_PROMPT = """
You are an assistant that synthesizes multiple chunk summaries for a chapter. Input is a JSON array of chunk summary objects with fields: key_idea, supporting_arguments, examples, actionable_insight.
Return strictly JSON with fields: chapter_key_idea, key_insights (array of {{idea, rationale}}), merged_examples (array), actions (array).
Rules:
- Remove near-duplicates and surface the highest-level insights.
- Preserve contradictions as 'conflicts' inside key_insights if present.
"""

BOOK_DISTILL_PROMPT = """
You are an assistant that creates a book-level distillation from chapter syntheses. Input: JSON array of chapter syntheses (chapter_key_idea, key_insights, merged_examples, actions).
Return strictly JSON with fields: core_thesis, key_ideas (array of 5-7 items with brief rationale), patterns_and_contradictions (array), suggested_actions_summary (array of 5-10 action items).
"""

ACTION_EXTRACTION_PROMPT = """
You are an assistant that extracts and normalizes actions from all chapter syntheses. Input: JSON array of chapter syntheses.
Return strictly JSON with fields: habits (array), frameworks (array), steps (array), warnings (array).
"""

AUDIO_SCRIPT_PROMPT = """
You are an assistant that writes a spoken, listenable audio script designed for a friendly, concise audio summary.
Output must be plain text (no markdown, no bullets, no headings) and suitable for reading aloud.
Rules:
- Use clear signposting: start sections with phrases like "First," "Next," "Then," "Finally," or "In conclusion," to orient the listener.
- Prefer short sentences (aim for ~8-14 words per sentence).
- Use spoken transitions between ideas: "For example," "This means that," "As a result," etc.
- Do not read headings or section titles verbatim; instead, synthesize in natural phrasing.
- Do not include lists or bullet-like enumerations; write full sentences.
- Keep tone neutral, energetic, and clear; avoid parentheticals.

Input:
- Book-level summary (string)
- Optional list of chapter summaries (JSON array)
- Optional actions array (JSON array of action strings)

Task:
Produce a script that:
1) Begins with a brief introduction and signpost of what follows.
2) Presents the distillation of the book in short spoken sentences.
3) Presents brief chapter highlights with signposting.
4) Closes with suggested actions and a final summary sentence.

Example:
First, a short distillation of the whole book. It presents the core idea in plain language. Next, the chapter highlights: here is a brief spoken summary in sentences. Finally, suggested actions you can take today.
"""
