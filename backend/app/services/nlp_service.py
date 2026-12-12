from __future__ import annotations

import re
from collections import Counter
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

ALGORITHM_PATTERNS = [
    r"\b(?:AdamW?|SGD|PPO|RLHF|DPO|BM25|HNSW|FAISS|K-Means|PCA|XGBoost|LightGBM|Random Forest|SVM|Support Vector Machine|Logistic Regression|Naive Bayes|Decision Tree|Backpropagation|Gradient Descent|Monte Carlo|Kalman Filter|Fourier Transform|Runge-Kutta|LoRA|QLoRA|Beam Search|Contrastive Learning|Spectral Clustering|Q-Learning|SARSA|A\*|Dijkstra|PageRank|TF-IDF)\b",
    r"\b([A-Z][A-Za-z0-9-]{2,20}(?:Opt|Rank|Sort|Search|Solver))\b",
]
ARCHITECTURE_PATTERNS = [
    r"\b(?:Transformer|BERT|RoBERTa|DeBERTa|GPT-\d+|LLaMA|Llama-\d+|T5|ViT|ResNet(?:-\d+)?|DenseNet|VGG|UNet|U-Net|LSTM|BiLSTM|GRU|CNN|GNN|GCN|GAT|Diffusion Model|Autoencoder|VAE|GAN)\b",
    r"\b([A-Z][A-Za-z0-9-]{2,20}(?:Net|Former|GAN|VAE|Diff))\b",
]
TECHNIQUE_PATTERNS = [
    r"\b(?:RAG|Retrieval-Augmented Generation|Quantization|Pruning|Knowledge Distillation|Fine-Tuning|Transfer Learning|Self-Attention|Cross-Attention|Data Augmentation|Prompt Engineering|Chain-of-Thought|Zero-Shot|Few-Shot|Cross-Validation|Regularization|Dropout|Layer Normalization|Batch Normalization|Tokenization|Semantic Chunking)\b",
]
METRIC_PATTERNS = [
    r"\b(?:accuracy|precision|recall|F1(?:-score)?|AUROC|AUC|BLEU|ROUGE(?:-[L12])?|METEOR|BERTScore|perplexity|RMSE|MAE|MSE|SNR|PSNR|SSIM|R2|mAP|NDCG|MRR|IoU|latency|throughput|variance|error rate|convergence rate)\b",
]
TECH_PATTERNS = [
    r"\b(?:PyTorch|TensorFlow|JAX|Hugging Face|Transformers|LangChain|LangGraph|FastAPI|Qdrant|PostgreSQL|Redis|Docker|Kubernetes|CUDA|ONNX|vLLM|spaCy|Scikit-learn|NumPy|Pandas|MATLAB|SciPy|PyMuPDF|Keras|NLTK)\b",
]
# Known concrete academic datasets/benchmarks + explicit named proper-noun "<Name> dataset/corpus/benchmark"
DATASET_PATTERNS = [
    r"\b(?:ImageNet|CIFAR-10|CIFAR-100|MNIST|Fashion-MNIST|SQuAD|GLUE|SuperGLUE|MMLU|GSM8K|HumanEval|MS MARCO|BEIR|Natural Questions|HotpotQA|PubMedQA|COCO|MS-COCO|WikiText|Common Crawl|MIMIC-III|MIMIC-IV|CheXpert|UK Biobank|SST-2|MNLI|SNLI|WMT-\d+|Librispeech|Penn Treebank|Cora|CiteSeer|PubMed|Reddit|OpenWebText)\b",
    r"\b([A-Z][A-Za-z0-9_-]{2,24})\s+(?:dataset|corpus|benchmark)\b",
]
DATASET_STOPLIST = {
    "the", "a", "an", "this", "that", "these", "those", "our", "their", "your",
    "training", "test", "testing", "validation", "dev", "different", "smaller",
    "larger", "small", "large", "synthetic", "real", "public", "private",
    "custom", "raw", "sample", "sampled", "benchmark", "baseline", "existing",
    "available", "proposed", "current", "new", "original", "complete", "full",
    "partial", "labeled", "unlabeled", "annotated", "collected", "curated",
    "downloaded", "arxiv", "preprint", "following", "above", "below", "same",
    "similar", "various", "multiple", "several", "entire", "specific", "each",
    "such", "other", "another", "given", "selected", "evaluating", "evaluation",
    "input", "output", "source", "target", "single", "multi", "two", "three",
}
DATASET_SOURCE_PATTERNS = [
    r"\b(?:Kaggle|HuggingFace Datasets|UCI Machine Learning Repository|PhysioNet|OpenML|Zenodo|GitHub|OSF|Dryad|Figshare)\b",
]
EXAMPLE_EXCLUSION_RE = re.compile(
    r"\b(?:for example|e\.g\.|such as an example|suppose that|consider a toy|illustrative example|hypothetically|let us assume|imagine that)\b",
    re.IGNORECASE,
)


def _find_unique_matches(
    text: str,
    patterns: list[str],
    *,
    limit: int = 20,
    stoplist: set[str] | None = None,
    ignore_case: bool = True,
) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    flags = re.IGNORECASE if ignore_case else 0
    for idx, pat in enumerate(patterns):
        # For explicit "<ProperName> dataset" pattern (idx > 0 in DATASET_PATTERNS), enforce case-sensitivity
        pat_flags = 0 if (stoplist is not None and idx > 0) else flags
        for match in re.finditer(pat, text, flags=pat_flags):
            val = (match.group(1) if match.lastindex else match.group(0)).strip()
            low = val.lower()
            if stoplist and low in stoplist:
                continue
            if len(val) >= 2 and low not in seen:
                seen.add(low)
                found.append(val)
                if len(found) >= limit:
                    return found
    return found


def _extract_sentences_with_evidence(
    text: str,
    cues: tuple[str, ...],
    limit: int = 5,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Extract sentences matching academic cues along with inferred page numbers."""
    page_tagged_chunks = re.split(r"(\[Page \d+\])", text)
    current_page: int | None = None
    results: list[str] = []
    evidence: list[dict[str, Any]] = []
    seen: set[str] = set()

    for segment in page_tagged_chunks:
        pm = re.match(r"\[Page (\d+)\]", segment)
        if pm:
            current_page = int(pm.group(1))
            continue
        sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", segment))
        for sent in sentences:
            clean_sent = sent.strip()
            low = clean_sent.lower()
            if (
                25 <= len(clean_sent) <= 450
                and any(cue in low for cue in cues)
                and low not in seen
            ):
                seen.add(low)
                results.append(clean_sent)
                evidence.append(
                    {
                        "excerpt": clean_sent,
                        "page_number": current_page,
                        "status": "Explicitly stated",
                    }
                )
                if len(results) >= limit:
                    return results, evidence
    return results, evidence


def _extract_numerical_results(text: str, limit: int = 12) -> list[str]:
    metric_re = re.compile(
        r"\b(?:accuracy|precision|recall|f1(?:-score)?|bleu|rouge(?:-[l12])?|auc|auroc|mrr|ndcg|rmse|mae|mse|snr|psnr|ssim|map|iou|perplexity|error rate|loss|latency|throughput|score|improvement)\b",
        re.IGNORECASE,
    )
    number_re = re.compile(r"\b\d+(?:\.\d+)?%?")
    citation_or_heading_only_re = re.compile(
        r"^(?:section|table|fig(?:ure)?|equation|eq\.|appendix)\s+\d+",
        re.IGNORECASE,
    )
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    matches: list[str] = []
    seen: set[str] = set()
    for raw_sent in sentences:
        snippet = re.sub(r"\[Page \d+\]", "", raw_sent)
        snippet = re.sub(r"\s+", " ", snippet).strip()
        if not (15 <= len(snippet) <= 380):
            continue
        if EXAMPLE_EXCLUSION_RE.search(snippet) or citation_or_heading_only_re.match(snippet):
            continue
        if metric_re.search(snippet) and number_re.search(snippet):
            # Reject if the only number is a plausible year (19xx / 20xx)
            nums = number_re.findall(snippet)
            non_year_nums = [
                n for n in nums if not re.fullmatch(r"(?:19|20)\d{2}", n)
            ]
            if not non_year_nums:
                continue
            low = snippet.lower()
            if low not in seen:
                seen.add(low)
                matches.append(snippet)
                if len(matches) >= limit:
                    break
    return matches


def _extract_keywords(text: str, limit: int = 15) -> list[str]:
    stopwords = {
        "the", "and", "for", "that", "with", "this", "from", "are", "was", "were",
        "have", "has", "been", "which", "their", "using", "used", "paper", "model",
        "method", "approach", "results", "show", "based", "also", "such", "than",
        "into", "more", "between", "these", "our", "can", "each", "both", "page",
        "where", "when", "then", "thus", "hence", "given", "only", "over", "some",
    }
    clean = re.sub(r"\[Page \d+\]", " ", text)
    words = re.findall(r"\b[a-zA-Z][a-zA-Z0-9-]{3,}\b", clean.lower())
    counts = Counter(w for w in words if w not in stopwords)
    return [word for word, _ in counts.most_common(limit)]


class NlpService:
    """Extracts structured research entities and grounded signals with page-level provenance."""

    def __init__(self) -> None:
        self._nlp = None
        try:
            import spacy

            try:
                self._nlp = spacy.load("en_core_web_sm")
            except Exception:
                self._nlp = spacy.blank("en")
        except Exception:
            self._nlp = None

    def extract_information(
        self,
        text: str,
        sections: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not text or not text.strip():
            return {
                "research_objectives": [],
                "research_problems": [],
                "keywords": [],
                "algorithms": [],
                "model_architectures": [],
                "techniques": [],
                "technologies": [],
                "datasets": [],
                "dataset_sources": [],
                "evaluation_metrics": [],
                "important_findings": [],
                "numerical_results": [],
                "research_limitations": [],
                "future_directions": [],
                "research_information": {},
                "technical_information": {},
                "experimental_information": {},
                "critical_research_information": {},
                "evidence_map": {},
            }

        section_map: dict[str, str] = {}
        for sec in sections or []:
            name = sec.get("section_name", "")
            section_map[name] = (section_map.get(name, "") + "\n" + sec.get("text", "")).strip()

        intro_abs = (
            section_map.get("abstract", "")
            + "\n"
            + section_map.get("introduction", "")
            + "\n"
            + section_map.get("front_matter", "")
        ).strip() or text[:10000]
        results_text = (
            section_map.get("results", "")
            + "\n"
            + section_map.get("experiments", "")
            + "\n"
            + section_map.get("discussion", "")
        ).strip() or text
        limitations_text = (
            section_map.get("limitations", "")
            + "\n"
            + section_map.get("discussion", "")
            + "\n"
            + section_map.get("conclusion", "")
        ).strip() or text

        objectives, obj_ev = _extract_sentences_with_evidence(
            intro_abs,
            ("we propose", "our goal", "this paper", "objective", "we aim", "we introduce", "we present", "we study", "we prove", "the purpose"),
        )
        problems, prob_ev = _extract_sentences_with_evidence(
            intro_abs,
            ("challenge", "problem", "limitation", "however,", "struggle", "gap", "difficulty", "misunderstanding", "open question"),
        )
        findings, find_ev = _extract_sentences_with_evidence(
            results_text,
            ("outperform", "demonstrate", "achieve", "we find", "significant", "improve", "we show", "theorem", "corollary", "converges", "proves"),
        )
        limitations, lim_ev = _extract_sentences_with_evidence(
            limitations_text,
            ("limitation", "drawback", "constrained", "assumes", "fails to", "shortcoming", "restricted to", "only holds", "cannot"),
        )
        future, fut_ev = _extract_sentences_with_evidence(
            limitations_text,
            ("future work", "future research", "promising direction", "we plan to", "extend this", "open problem", "remains to"),
        )

        motivations, mot_ev = _extract_sentences_with_evidence(
            intro_abs,
            ("motivated by", "motivation", "crucial", "important because", "widely used", "growing need"),
            limit=3,
        )
        solutions, sol_ev = _extract_sentences_with_evidence(
            intro_abs + "\n" + section_map.get("methodology", ""),
            ("we propose", "we introduce", "proposed method", "proposed approach", "our framework", "our architecture"),
            limit=4,
        )
        contributions, contrib_ev = _extract_sentences_with_evidence(
            intro_abs,
            ("contribution", "we summarize", "our main", "novelty", "first to"),
            limit=4,
        )
        strengths, str_ev = _extract_sentences_with_evidence(
            results_text + "\n" + limitations_text,
            ("advantage", "strength", "scalable", "efficient", "robust", "generalizes"),
            limit=4,
        )
        gaps, gap_ev = _extract_sentences_with_evidence(
            intro_abs + "\n" + limitations_text,
            ("research gap", "underexplored", "little attention", "remains an open", "few studies", "lack of"),
            limit=4,
        )
        applications, app_ev = _extract_sentences_with_evidence(
            limitations_text + "\n" + intro_abs,
            ("application", "real-world", "clinical", "industrial", "deployment", "practical"),
            limit=3,
        )
        setup_sents, setup_ev = _extract_sentences_with_evidence(
            section_map.get("experiments", "") + "\n" + section_map.get("methodology", ""),
            ("hyperparameter", "learning rate", "batch size", "epochs", "hardware", "gpu", "split", "train/test"),
            limit=4,
        )
        baselines, base_ev = _extract_sentences_with_evidence(
            section_map.get("experiments", "") + "\n" + results_text,
            ("baseline", "compared against", "compared with", "state-of-the-art", "sota", "outperforms"),
            limit=4,
        )

        # Fallback to full document text if section-scoped cue search returned empty
        if not objectives:
            objectives, obj_ev = _extract_sentences_with_evidence(
                text, ("we propose", "we prove", "we show", "we introduce", "we study", "this paper")
            )
        if not findings:
            findings, find_ev = _extract_sentences_with_evidence(
                text, ("theorem", "we prove", "demonstrate", "outperform", "achieve", "result")
            )

        algorithms = _find_unique_matches(text, ALGORITHM_PATTERNS)
        architectures = _find_unique_matches(text, ARCHITECTURE_PATTERNS)
        techniques = _find_unique_matches(text, TECHNIQUE_PATTERNS)
        frameworks = _find_unique_matches(text, TECH_PATTERNS)
        datasets = _find_unique_matches(text, DATASET_PATTERNS, stoplist=DATASET_STOPLIST)
        dataset_sources = _find_unique_matches(text, DATASET_SOURCE_PATTERNS)
        metrics = _find_unique_matches(text, METRIC_PATTERNS)
        numerical = _extract_numerical_results(results_text) or _extract_numerical_results(text)
        keywords = _extract_keywords(text)
        legacy_algorithms = list(algorithms)
        seen_alg = {a.lower() for a in legacy_algorithms}
        for arch in architectures:
            if arch.lower() not in seen_alg:
                seen_alg.add(arch.lower())
                legacy_algorithms.append(arch)

        return {
            "research_objectives": objectives,
            "research_problems": problems,
            "keywords": keywords,
            "algorithms": legacy_algorithms,
            "model_architectures": architectures,
            "techniques": techniques,
            "technologies": frameworks,
            "datasets": datasets,
            "dataset_sources": dataset_sources,
            "evaluation_metrics": metrics,
            "important_findings": findings,
            "numerical_results": numerical,
            "research_limitations": limitations,
            "future_directions": future,
            "research_information": {
                "research_problem": problems,
                "research_objective": objectives,
                "research_motivation": motivations,
                "proposed_solution": solutions,
                "research_contribution": contributions,
            },
            "technical_information": {
                "algorithms": algorithms,
                "model_architectures": architectures,
                "techniques": techniques,
                "frameworks": frameworks,
                "experimental_setup": setup_sents,
            },
            "experimental_information": {
                "datasets": datasets,
                "dataset_sources": dataset_sources,
                "evaluation_metrics": metrics,
                "baselines": baselines,
                "numerical_results": numerical,
            },
            "critical_research_information": {
                "key_findings": findings,
                "strengths": strengths,
                "limitations": limitations,
                "research_gaps": gaps,
                "future_directions": future,
                "practical_applications": applications,
            },
            "evidence_map": {
                "research_objectives": obj_ev,
                "research_problems": prob_ev,
                "research_motivation": mot_ev,
                "proposed_solution": sol_ev,
                "research_contribution": contrib_ev,
                "experimental_setup": setup_ev,
                "baselines": base_ev,
                "important_findings": find_ev,
                "strengths": str_ev,
                "research_limitations": lim_ev,
                "research_gaps": gap_ev,
                "future_directions": fut_ev,
                "practical_applications": app_ev,
            },
        }
