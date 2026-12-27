# Research Ideas & Follow-Up Study Guide

This document collects open-source research questions spanning Anthropic's three public datasets—plus ethical guardrails for conducting original follow-up human interviews.

## Single-Dataset Deep Dives

### 1. Your thoughts on AI (Dec 2026, n = 187,098 transcripts)
1. **The "Self vs. Others" Asymmetry (Replication & Mechanism Test)**
   - Anthropic's report notes that anecdotes about respondents' *own* financial outcomes lean positive while anecdotes about *others'* outcomes lean negative.
   - *Open question:* Build an independent coding rubric (regex + LLM-as-judge or manual sample) to separate *first-hand experience*, *second-hand observation*, and *general media worry*. Does the gap persist within the same occupation/country, and does it shrink for respondents who mention concrete failures ("A time AI made something worse")?
2. **Global Safety vs. Access Trade-offs Beyond Country Averages**
   - Country-level aggregates show higher-income countries asking Anthropic for safer AI while lower-income countries prioritize access/pricing/usage limits.
   - *Open question:* Within a single country, what separates safety-first respondents from access-first respondents? Do software developers vs. students vs. small business owners diverge inside the same national economy?
3. **Cognitive Atrophy, Skill Retention & "Uneasy Use"**
   - Explore Question 5 (*"Is there anything you've decided not to use AI for, or something you do use it for that makes you uneasy?"*) alongside Question 1 (*"last thing you used AI for"*).
   - *Open question:* Which domains show the sharpest gap between *what people actively use AI for* and *what they hold back from or feel uneasy using it for*?
4. **Adaptive Interviewing Audit (Methodological Contribution)**
   - Because Anthropic Interviewer asks tailored follow-ups, different participants receive different turn depths and probes.
   - *Open question:* How does turn count, follow-up phrasing, and interview language affect tag diversity and willingness to disclose negative anecdotes? This directly informs anyone running AI-moderated qualitative research.
5. **Cross-Language Framing & Translation Artifacts**
   - Compare non-English interviews (`language != 'en'`) against English ones in turn depth, politeness, tag frequency, and "What Anthropic should do differently."

### 2. Anthropic Interviewer (Dec 2025, n = 1,250 transcripts)
6. **Cohort Mental Models: Workforce vs. Creatives vs. Scientists**
   - Compare how the three distinct professional cohorts define "collaboration," "originality," "verification burden," and "career risk."
   - *Open question:* Where do scientists and creatives share boundaries around authorship and trust that general workforce respondents do not?
7. **Longitudinal Comparison (Dec 2025 → Oct 2026)**
   - Contrast the structured Dec 2025 cohorts against software/creative/research anecdotes in the Oct 2026 *Your thoughts on AI* transcripts. (Explicitly document sampling and prompt-design differences so shifts aren't overstated.)

### 3. Anthropic Economic Index (v1.0, Dec 2026 + Labor & Robot Exposure)
8. **Automation vs. Augmentation Trajectories Across Product Surfaces**
   - Compare `claude_ai` (Apr 2024–Oct 2026), `claude_code` (Apr–Oct 2026), and `1p_api` (Apr–Oct 2026) on `collaboration_bucket_automation_pct` vs. `collaboration_bucket_augmentation_pct` and `artifact_*_pct`.
   - *Open question:* Which O\*NET task groups are shifting fastest toward directive/feedback-loop automation, and which remain iterative/learning-oriented?
9. **Digital vs. Physical Exposure Matrix (Software AI × Robotics)**
   - Join `labor_market_impacts/2026_12/job_exposure.csv` (observed digital AI exposure) with `robot_exposure/robot_exposure_occupations.csv` (physical robot exposure tiers `E0`–`E3`).
   - *Open question:* Which occupations sit in the *low-digital / low-physical* quadrant, the *high-digital / low-physical* quadrant, and the emerging *dual-exposed* quadrant?

---

## Cross-Dataset Triangulation

10. **Said vs. Done: Stated Wishes & Fears vs. Observed Task Usage**
    - Join country-level tag distributions from *Your thoughts on AI* (`country` mapped to ISO 3166-1 alpha-3 `geo_id`) with `v1.0/claude_ai.csv` (`geo_level = 'country'`) metrics such as `usage_per_capita_index`, `use_case_work_pct`, and `collaboration_bucket_automation_pct`.
    - *Open question:* Do countries with higher `usage_per_capita_index` or higher work-use share report more "unreliability" and "losing skills" complaints, or more "productivity/time-saving" stories?
11. **O\*NET Exposure vs. Lived Worker Stories**
    - Compare high-`observed_exposure` occupations in *Economic Index* against how workers in those roles talk about AI in *Your thoughts on AI* and *Anthropic Interviewer* (e.g., task delegation vs. verification fatigue).

---

## Follow-Up Human Interview Guide & Ethics

If you plan to run original follow-up interviews inspired by findings in these datasets:

1. **Strict Non-Reidentification & Non-Contact Compliance**
   - Downloading *Your thoughts on AI* requires agreeing **not to try to identify or contact anyone in the dataset**.
   - **Do NOT** search the web for quotes, cross-reference occupations/projects/papers from transcripts, or reach out to anyone who appears in the public transcripts. (This is both a dataset condition and an ethical boundary; note prior research on LLM-based re-identification risks in qualitative datasets like *Anthropic Interviewer*'s scientist subset.)
2. **Recruit Fresh Participants Around Themes, Not Transcripts**
   - Use quantitative/qualitative patterns from the datasets to design *hypotheses and discussion guides*—then recruit new, independent interviewees (e.g., via open calls, communities, LinkedIn/newsletters, or research panels) with explicit informed consent.
3. **Suggested Protocol Extensions (What Anthropic's Study Didn't Capture)**
   - **Non-users & lapsed users:** All *Your thoughts on AI* participants were active Claude users (accounts ≥ 2 weeks old). Recruiting skeptical non-users or users who switched/quit closes the largest sample bias gap.
   - **Verified workflow artifacts:** Ask participants to walk through a real, recent task step-by-step (time spent prompting, checking, fixing errors) to test "illusory productivity" vs. actual time saved.
   - **Organizational & hiring context:** Capture team size, seniority, junior hiring changes, and employer AI policies—structured fields missing from the public transcripts.
   - **Consent & de-identification:** Decide upfront whether you will publish anonymized summaries, redacted excerpts, or consented transcripts—and warn participants against sharing identifiable client/employer details before recording.
