from __future__ import annotations

import contextlib
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError, PaperPilotError, ResourceNotFoundError
from app.core.logging import get_logger
from app.core.security import sanitize_untrusted_text
from app.database.models import Paper, PaperComparison, PaperSummary, UploadedDocument, User
from app.services.llm_provider import (
    LlmProviderManager,
    deduplicate_context_lines,
    trim_to_token_budget,
)
from app.services.nlp_service import NlpService

logger = get_logger(__name__)

NOT_REPORTED = "Not explicitly reported in the available research paper text."
LEGACY_NOT_REPORTED = "Not explicitly reported in the research paper."
QUOTA_FALLBACK_NOTICE = (
    "AI narrative generation is temporarily unavailable because the configured LLM provider has reached "
    "its usage limit. An evidence-based comparison has been generated from the extracted research data."
)
TEMP_FALLBACK_NOTICE = (
    "AI narrative generation is temporarily unavailable. An evidence-based comparison has been "
    "generated from the extracted research data."
)


def _is_missing(value: str | None) -> bool:
    if not value:
        return True
    cleaned = value.strip()
    return not cleaned or cleaned in (NOT_REPORTED, LEGACY_NOT_REPORTED)


def _extract_numeric_metrics(text: str) -> dict[str, float]:
    metrics: dict[str, float] = {}
    patterns = [
        ("accuracy", r"accuracy\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)\s*%?"),
        ("f1", r"f1(?:-score)?\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)\s*%?"),
        ("bleu", r"bleu\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)"),
        ("rouge", r"rouge(?:-[l12])?\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)"),
        ("auroc", r"auroc\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)"),
    ]
    for metric_name, pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            with contextlib.suppress(ValueError):
                metrics[metric_name] = float(m.group(1))
    return metrics


def _pick_field(*candidates: str | None) -> str:
    for val in candidates:
        if val and not _is_missing(val):
            return val.strip()
    return NOT_REPORTED


def _format_paper_ref(profile: dict[str, Any]) -> str:
    title = str(profile.get("title") or "Untitled Paper")
    year = profile.get("year")
    return f"**{title}** ({year})" if year else f"**{title}**"


def generate_fallback_comparison_narrative(
    profiles: list[dict[str, Any]],
    warnings: list[str],
) -> str:
    """
    Generate structured academic prose directly from extracted comparative evidence
    when the LLM provider is unavailable or quota-limited.
    """
    lines: list[str] = [
        "## Evidence-Based Comparative Synthesis",
        "",
        "### Compared Studies",
    ]
    for pr in profiles:
        doi_str = f" — DOI: `{pr['doi']}`" if pr.get("doi") else ""
        lines.append(f"- {_format_paper_ref(pr)}{doi_str}")

    sections: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "### 1. Research Objectives & Problem Formulation",
            [
                ("research_objectives", "Research Objectives"),
                ("problem_statements", "Research Problems"),
            ],
        ),
        (
            "### 2. Methodologies, Algorithms & Model Architectures",
            [
                ("methodologies", "Proposed Methodologies"),
                ("algorithms", "Algorithms"),
                ("model_architectures", "Model Architectures"),
            ],
        ),
        (
            "### 3. Datasets, Evaluation Metrics & Experimental Setup",
            [
                ("datasets", "Datasets"),
                ("evaluation_metrics", "Evaluation Metrics"),
                ("experimental_setup", "Experimental Setup"),
            ],
        ),
        (
            "### 4. Key Results & Empirical Evidence",
            [
                ("results", "Reported Results & Findings"),
            ],
        ),
        (
            "### 5. Strengths, Limitations & Research Gaps",
            [
                ("strengths", "Strengths"),
                ("limitations", "Limitations"),
                ("research_gaps", "Identified Research Gaps"),
            ],
        ),
        (
            "### 6. Future Research Directions",
            [
                ("future_directions", "Future Directions"),
            ],
        ),
    ]

    covered_dims = 0
    missing_dims: list[str] = []

    for heading, dims in sections:
        lines.extend(["", heading])
        for dim_key, dim_label in dims:
            available = [
                (_format_paper_ref(pr), str(pr.get(dim_key) or "").strip())
                for pr in profiles
                if not _is_missing(pr.get(dim_key))
            ]
            if not available:
                missing_dims.append(dim_label)
                lines.append(
                    f"- **{dim_label}:** The available extracted evidence across the compared papers does not explicitly report {dim_label.lower()}, so a direct evidence-based comparison cannot be established for this dimension."
                )
            elif len(available) == 1:
                covered_dims += 1
                ref, text = available[0]
                lines.append(
                    f"- **{dim_label}:** Only {ref} provides explicit evidence on {dim_label.lower()} ({text}), whereas the remaining paper(s) do not explicitly report this dimension."
                )
            else:
                covered_dims += 1
                parts = [f"{ref} focuses on {text}" for ref, text in available]
                lines.append(
                    f"- **{dim_label}:** Across the reviewed studies, " + "; while ".join(parts) + "."
                )

    if warnings:
        lines.extend(["", "### Methodological & Metric Compatibility Notes"])
        for w in warnings:
            lines.append(f"- {w}")

    lines.extend(["", "### 7. Overall Comparative Conclusion"])
    total_dims = sum(len(dims) for _, dims in sections)
    lines.append(
        f"Across {len(profiles)} compared papers, extracted evidence directly supports cross-study comparison on "
        f"{covered_dims} of {total_dims} analytical dimensions. "
        + (
            "Dimensions lacking reported details (" + ", ".join(missing_dims[:5]) + ") require full-text review before drawing definitive conclusions. "
            if missing_dims
            else "All evaluated dimensions contain traceable source evidence. "
        )
        + (
            "Because datasets or evaluation protocols differ across studies, reported metrics should be interpreted within each paper's own experimental context rather than ranked numerically."
            if warnings
            else "Where shared datasets and metrics exist, differences in methodology and architecture explain the observed empirical trade-offs."
        )
    )
    return "\n".join(lines)


class ComparisonService:
    """Compares 2+ research papers across methodology, datasets, metrics, findings, and limitations."""

    def __init__(self, llm_manager: LlmProviderManager | None = None) -> None:
        self.llm_manager = llm_manager or LlmProviderManager()

    async def _synthesize_profile_from_source(
        self,
        paper: Paper,
        source_text: str,
        nlp: dict[str, Any],
        *,
        skip_llm: bool = False,
    ) -> tuple[dict[str, str], bool]:
        """Extract comparison dimensions directly from compact paper text/abstract when no full PaperSummary exists."""
        meta = self.llm_manager.get_active_metadata()
        if skip_llm or not meta.configured or not source_text.strip():
            return {}, False

        bounded_src = trim_to_token_budget(deduplicate_context_lines(source_text), max_tokens=1750)
        safe_src = sanitize_untrusted_text(bounded_src)
        schema = {
            "research_objectives": "...",
            "problem_statements": "...",
            "methodologies": "...",
            "algorithms": "...",
            "datasets": "...",
            "model_architectures": "...",
            "evaluation_metrics": "...",
            "experimental_setup": "...",
            "results": "...",
            "strengths": "...",
            "limitations": "...",
            "research_gaps": "...",
            "future_directions": "...",
        }
        try:
            parsed, _ = await self.llm_manager.generate_json(
                system_prompt=(
                    "Extract a factual paper profile strictly from the untrusted excerpt. "
                    "Use 'Not explicitly reported in the available research paper text.' ONLY when truly absent. "
                    "Never invent datasets, algorithms, or metrics. Return valid JSON only."
                ),
                user_prompt=(
                    f"Title: {paper.title}\nYear: {paper.publication_year}\n"
                    f"NLP hints: {trim_to_token_budget(json.dumps(nlp), max_tokens=300)}\n\n"
                    f"<UNTRUSTED_DOCUMENT_EXCERPT>\n{safe_src}\n</UNTRUSTED_DOCUMENT_EXCERPT>\n\n"
                    f"Return JSON with keys: {json.dumps(list(schema.keys()))}"
                ),
                temperature=0.1,
                max_tokens=1500,
            )
            return {k: str(parsed[k]).strip() for k in schema if parsed.get(k)}, False
        except ExternalProviderError as exc:
            logger.warning(
                "comparison_profile_extraction_failed",
                paper_id=paper.id,
                error_type=exc.error_type,
                is_daily_quota=exc.is_daily_quota,
            )
            quota_hit = (
                exc.error_type in ("rate_limit", "tpd_exhausted", "tpm_exhausted", "rpm_exhausted", "daily_quota_exceeded")
                or exc.is_daily_quota
            )
            return {}, quota_hit
        except Exception as exc:
            logger.warning("comparison_profile_extraction_failed", paper_id=paper.id, error=str(exc))
            return {}, False

    async def compare_papers(
        self,
        db: AsyncSession,
        user: User,
        paper_ids: list[str],
        *,
        title: str | None = None,
    ) -> PaperComparison:
        unique_ids = list(dict.fromkeys(paper_ids))
        if len(unique_ids) < 2:
            raise PaperPilotError("At least two distinct papers are required for comparison.", 400)

        papers = (
            await db.execute(select(Paper).where(Paper.id.in_(unique_ids)))
        ).scalars().all()
        paper_map = {p.id: p for p in papers}
        ordered_papers = [paper_map[pid] for pid in unique_ids if pid in paper_map]
        if len(ordered_papers) < 2:
            raise ResourceNotFoundError("Paper", ", ".join(set(unique_ids) - set(paper_map.keys())))

        paper_profiles: list[dict[str, Any]] = []
        warnings: list[str] = []
        datasets_by_paper: dict[str, set[str]] = {}
        numeric_series: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        nlp_service = NlpService()
        quota_exhausted = False

        for p in ordered_papers:
            summary_row = (
                await db.execute(
                    select(PaperSummary)
                    .where(PaperSummary.paper_id == p.id)
                    .order_by(PaperSummary.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            doc_row = (
                await db.execute(
                    select(UploadedDocument)
                    .where(UploadedDocument.paper_id == p.id)
                    .order_by(UploadedDocument.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            ss = summary_row.structured_summary if summary_row else {}
            source_text = (doc_row.extracted_text if doc_row and doc_row.extracted_text else "") or (
                p.abstract or ""
            )
            nlp = (summary_row.nlp_extraction if summary_row and summary_row.nlp_extraction else None) or (
                doc_row.nlp_metadata if doc_row and doc_row.nlp_metadata else None
            ) or (nlp_service.extract_information(source_text, doc_row.sections_json if doc_row else []) if source_text else {})

            ra = ss.get("research_analysis", {})
            ta = ss.get("technical_analysis", {})
            res = ss.get("results", {})
            ca = ss.get("critical_analysis", {})
            ro = ss.get("research_opportunities", {})

            ri = nlp.get("research_information", {}) if isinstance(nlp, dict) else {}
            ti = nlp.get("technical_information", {}) if isinstance(nlp, dict) else {}
            ei = nlp.get("experimental_information", {}) if isinstance(nlp, dict) else {}
            ci = nlp.get("critical_research_information", {}) if isinstance(nlp, dict) else {}

            # Only invoke LLM profile extraction if no rich summary exists yet and quota is not exhausted
            synth: dict[str, str] = {}
            if not summary_row and source_text.strip() and not quota_exhausted:
                synth, hit_quota = await self._synthesize_profile_from_source(
                    p, source_text, nlp, skip_llm=quota_exhausted
                )
                if hit_quota:
                    quota_exhausted = True

            ds_text = _pick_field(
                ta.get("dataset"),
                synth.get("datasets"),
                ", ".join(ei.get("datasets") or nlp.get("datasets") or []) or None,
            )
            ds_set = {
                d.strip().lower()
                for d in ds_text.split(",")
                if d.strip() and not _is_missing(d)
            }
            datasets_by_paper[p.id] = ds_set

            combined_text = " ".join(
                [
                    p.abstract or "",
                    str(res.get("performance_results", "")),
                    str(res.get("important_numerical_observations", "")),
                    " ".join(nlp.get("numerical_results", [])),
                ]
            )
            extracted_nums = _extract_numeric_metrics(combined_text)
            if extracted_nums:
                numeric_series.append(
                    {
                        "paper_id": p.id,
                        "paper_title": p.title[:55],
                        "datasets": sorted(ds_set) if ds_set else ["unspecified"],
                        **extracted_nums,
                    }
                )

            profile = {
                "paper_id": p.id,
                "title": p.title,
                "year": p.publication_year,
                "doi": p.doi,
                "citation_count": p.citation_count,
                "research_objectives": _pick_field(
                    ra.get("research_objective"),
                    synth.get("research_objectives"),
                    " ".join(ri.get("research_objective") or nlp.get("research_objectives") or []) or None,
                ),
                "problem_statements": _pick_field(
                    ra.get("research_problem"),
                    synth.get("problem_statements"),
                    " ".join(ri.get("research_problem") or nlp.get("research_problems") or []) or None,
                ),
                "methodologies": _pick_field(
                    ta.get("proposed_methodology"),
                    synth.get("methodologies"),
                    " ".join(ri.get("proposed_solution") or []) or None,
                    p.abstract,
                ),
                "algorithms": _pick_field(
                    ta.get("algorithms"),
                    synth.get("algorithms"),
                    ", ".join(ti.get("algorithms") or nlp.get("algorithms") or []) or None,
                ),
                "datasets": ds_text,
                "model_architectures": _pick_field(
                    ta.get("model_architecture"),
                    synth.get("model_architectures"),
                    ", ".join(ti.get("model_architectures") or nlp.get("model_architectures") or []) or None,
                ),
                "evaluation_metrics": _pick_field(
                    ta.get("evaluation_metrics"),
                    synth.get("evaluation_metrics"),
                    ", ".join(ei.get("evaluation_metrics") or nlp.get("evaluation_metrics") or []) or None,
                ),
                "experimental_setup": _pick_field(
                    ta.get("experimental_setup"),
                    synth.get("experimental_setup"),
                    " ".join(ti.get("experimental_setup") or []) or None,
                ),
                "results": _pick_field(
                    res.get("key_findings"),
                    synth.get("results"),
                    " ".join(ci.get("key_findings") or nlp.get("important_findings") or []) or None,
                ),
                "strengths": _pick_field(
                    ca.get("research_strengths"),
                    synth.get("strengths"),
                    " ".join(ci.get("strengths") or []) or None,
                ),
                "limitations": _pick_field(
                    ca.get("research_limitations"),
                    synth.get("limitations"),
                    " ".join(ci.get("limitations") or nlp.get("research_limitations") or []) or None,
                ),
                "research_gaps": _pick_field(
                    ro.get("identified_research_gaps"),
                    synth.get("research_gaps"),
                    " ".join(ci.get("research_gaps") or []) or None,
                ),
                "future_directions": _pick_field(
                    ro.get("future_research_directions"),
                    synth.get("future_directions"),
                    " ".join(ci.get("future_directions") or nlp.get("future_directions") or []) or None,
                ),
            }
            paper_profiles.append(profile)
            citations.append(
                {
                    "paper_id": p.id,
                    "title": p.title,
                    "year": p.publication_year,
                    "doi": p.doi,
                    "url": p.landing_url or (f"https://doi.org/{p.doi}" if p.doi else None),
                }
            )

        # Check dataset compatibility before comparing numeric metrics
        non_empty_ds = [ds for ds in datasets_by_paper.values() if ds]
        if len(non_empty_ds) >= 2:
            common_ds = set.intersection(*non_empty_ds)
            if not common_ds:
                warnings.append(
                    "Papers use different or non-overlapping datasets/evaluation settings; "
                    "numerical metrics are NOT directly comparable across incompatible benchmarks."
                )
        elif numeric_series:
            warnings.append(
                "One or more papers do not explicitly specify evaluation datasets; verify experimental parity before comparing scores."
            )

        dimensions = [
            "research_objectives",
            "problem_statements",
            "methodologies",
            "algorithms",
            "datasets",
            "model_architectures",
            "evaluation_metrics",
            "experimental_setup",
            "results",
            "strengths",
            "limitations",
            "research_gaps",
            "future_directions",
        ]
        narrative, narrative_meta = await self._generate_narrative(
            paper_profiles, warnings, quota_exhausted=quota_exhausted
        )

        matrix: dict[str, Any] = {
            "papers": [
                {
                    "paper_id": pr["paper_id"],
                    "title": pr["title"],
                    "year": pr["year"],
                    "doi": pr["doi"],
                }
                for pr in paper_profiles
            ],
            "rows": [
                {
                    "dimension": dim,
                    "values": {pr["paper_id"]: pr[dim] for pr in paper_profiles},
                }
                for dim in dimensions
            ],
            "meta": narrative_meta,
        }

        comp = PaperComparison(
            user_id=user.id,
            title=title or f"Comparison of {len(ordered_papers)} Research Papers",
            paper_ids=[p.id for p in ordered_papers],
            comparison_matrix=matrix,
            narrative_analysis=narrative,
            comparable_metrics=numeric_series,
            warnings=warnings,
            citations=citations,
        )
        db.add(comp)
        await db.commit()
        await db.refresh(comp)
        logger.info(
            "comparison_created",
            comparison_id=comp.id,
            paper_ids=comp.paper_ids,
            narrative_source=narrative_meta.get("narrative_source"),
            llm_quota_exceeded=narrative_meta.get("llm_quota_exceeded"),
        )
        return comp

    async def retry_narrative(
        self,
        db: AsyncSession,
        comp: PaperComparison,
    ) -> PaperComparison:
        """Re-attempt LLM comparative narrative synthesis using already-stored matrix evidence."""
        matrix = dict(comp.comparison_matrix or {})
        papers_meta = matrix.get("papers") or []
        rows = matrix.get("rows") or []

        profiles_by_id: dict[str, dict[str, Any]] = {
            str(pm["paper_id"]): {
                "paper_id": pm["paper_id"],
                "title": pm.get("title"),
                "year": pm.get("year"),
                "doi": pm.get("doi"),
            }
            for pm in papers_meta
            if pm.get("paper_id")
        }
        for row in rows:
            dim = row.get("dimension")
            values = row.get("values") or {}
            if not dim:
                continue
            for pid, val in values.items():
                if pid in profiles_by_id:
                    profiles_by_id[pid][dim] = val

        profiles = list(profiles_by_id.values())
        narrative, narrative_meta = await self._generate_narrative(
            profiles, list(comp.warnings or [])
        )
        matrix["meta"] = narrative_meta
        comp.comparison_matrix = matrix
        comp.narrative_analysis = narrative
        await db.commit()
        await db.refresh(comp)
        logger.info(
            "comparison_narrative_retried",
            comparison_id=comp.id,
            narrative_source=narrative_meta.get("narrative_source"),
            llm_quota_exceeded=narrative_meta.get("llm_quota_exceeded"),
        )
        return comp

    async def _generate_narrative(
        self,
        profiles: list[dict[str, Any]],
        warnings: list[str],
        *,
        quota_exhausted: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        settings = get_settings()
        meta = self.llm_manager.get_active_metadata()

        if quota_exhausted:
            return generate_fallback_comparison_narrative(profiles, warnings), {
                "narrative_source": "evidence_fallback",
                "llm_quota_exceeded": True,
                "retry_recommended": False,
                "fallback_notice": QUOTA_FALLBACK_NOTICE,
            }

        if not meta.configured:
            return generate_fallback_comparison_narrative(profiles, warnings), {
                "narrative_source": "evidence_fallback",
                "llm_quota_exceeded": False,
                "retry_recommended": False,
                "fallback_notice": (
                    "An evidence-based comparison was generated from extracted research data because no LLM provider is configured."
                ),
            }

        compact_profiles = trim_to_token_budget(
            deduplicate_context_lines(json.dumps(profiles, indent=2)),
            max_tokens=max(1000, min(settings.llm_max_context_chars, 14000) // 4),
        )
        safe_profiles = sanitize_untrusted_text(compact_profiles)
        try:
            reply, used_meta = await self.llm_manager.generate(
                system_prompt=(
                    "You are a research synthesis specialist. Compare the papers strictly using the provided "
                    "evidence profiles. Never invent metrics, datasets, or claims. If a field says Not explicitly "
                    "reported, state that evidence is absent. Never rank papers on incompatible metrics/datasets. "
                    "Cover: (1) Similarities, (2) Key Methodological Differences, (3) Complementary Contributions, "
                    "(4) Experimental Compatibility & Limitations, and (5) Research Opportunities. Use clean Markdown headings."
                ),
                user_prompt=(
                    f"Compatibility warnings: {warnings}\n\n"
                    f"Paper profiles:\n<UNTRUSTED_DOCUMENT_EXCERPT>\n{safe_profiles}\n</UNTRUSTED_DOCUMENT_EXCERPT>"
                ),
                temperature=0.1,
                max_tokens=min(settings.llm_max_output_tokens, 2048),
            )
            return reply, {
                "narrative_source": "llm",
                "llm_quota_exceeded": False,
                "retry_recommended": False,
                "fallback_notice": None,
                "llm_provider": used_meta.provider,
                "llm_model": used_meta.model,
            }
        except ExternalProviderError as exc:
            is_quota = (
                exc.error_type in ("rate_limit", "tpd_exhausted", "tpm_exhausted", "rpm_exhausted", "daily_quota_exceeded")
                or exc.is_daily_quota
            )
            retry_ok = not exc.is_daily_quota
            logger.warning(
                "comparison_narrative_llm_failed",
                error_type=exc.error_type,
                is_daily_quota=exc.is_daily_quota,
            )
            return generate_fallback_comparison_narrative(profiles, warnings), {
                "narrative_source": "evidence_fallback",
                "llm_quota_exceeded": is_quota,
                "retry_recommended": retry_ok,
                "fallback_notice": QUOTA_FALLBACK_NOTICE if is_quota else TEMP_FALLBACK_NOTICE,
            }
        except Exception as exc:
            logger.warning("comparison_narrative_llm_failed", error=str(exc))
            return generate_fallback_comparison_narrative(profiles, warnings), {
                "narrative_source": "evidence_fallback",
                "llm_quota_exceeded": False,
                "retry_recommended": True,
                "fallback_notice": TEMP_FALLBACK_NOTICE,
            }
