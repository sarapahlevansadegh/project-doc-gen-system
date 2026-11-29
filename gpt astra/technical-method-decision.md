# Technical-method decision: grounded DOCX updates

## Scope and current baseline

Read-only inspection of `main`, tree SHA `e4d06848448377c5db1e120fc8cc7395f41a0bb6`. No repository changes or tests. This is a recommendation, not a claim that these safeguards already exist.

Retain FastAPI, SQLAlchemy/PostgreSQL/pgvector, python-docx, sentence-transformers, the existing LLM provider adapter, extraction/retrieval modules, and generation jobs. Current code retrieves section chunks, asks an LLM for replacement paragraphs/Markdown tables, and replans during generation. It does not yet have immutable evidence-backed element patches.

The current embedder is `BAAI/bge-base-en-v1.5` (768 dimensions). The deployment is CPU-oriented with a 2 GB backend memory limit. Compose defaults to Gemini 2.5 Flash, whereas configuration defaults to an older Anthropic model: explicitly configure one endpoint rather than depend on conflicting defaults.

**Decision:** deterministic addressing, mutation, and validation; hybrid candidate discovery; constrained LLM proposals; approved bindings when semantic correspondence is uncertain. No model can guarantee zero false semantic matches. “No guessing” must mean **abstain rather than apply an unproven mapping**.

Classification: **A** deterministic; **B** embeddings; **C** LLM; **D** multimodal. Hybrid stages combine these without giving probabilistic components write authority.

## Methods by component

### 1. DOCX structure and element identification — A
- **Selected:** retain `extractor.py` traversal; inventory OOXML nodes in document order. Identify targets by reference hash + part URI + body-block/cell/paragraph/run locator. Include element-type and original-content preconditions.
- **Alternatives:** authored content controls/bookmarks; persistent IDs inserted into templates.
- **Why/where:** smallest extension to current python-docx parsing; the registry is a plan-local inventory, not a new service or graph database.
- **Requires:** python-docx, its lxml XML layer, standard-library zipfile/hashlib.
- **Limits:** locators are valid only for the frozen file version. Start with main-story paragraphs and simple tables; explicitly reject unsupported target structures. Content controls are a better later choice for repeatedly authored templates.

### 2. Text/span matching — A, with B/C only for candidates
- **Selected:** normalized exact matching inside an already selected element, with a reversible normalized-to-original character map. Resolve to a unique original run/span and verify old text.
- **Alternatives:** edit-distance matching; LLM-selected offsets.
- **Why/where:** exact matching identifies the mutation address; fuzzy methods may suggest candidates but cannot authorize a write.
- **Requires:** Unicode normalization, regular expressions, span maps, original text.
- **Limits:** repeated matches require context/approval. Do not normalize stored DOCX text globally or silently discard meaningful ZWNJ, signs, or units.

### 3. Table and cell identification — A + optional B/C proposals
- **Selected:** table locator + heading/caption + normalized headers + explicit row keys. Resolve semantic coordinates to physical cells; record dimensions and old-cell/span hashes.
- **Alternatives:** manually maintained template-cell bindings; table-level LLM alignment.
- **Why/where:** prevents the current one-Markdown-table-to-many-tables failure. Patches address individual values, not reconstructed tables.
- **Requires:** existing table traversal, approved header/row aliases, table shape metadata.
- **Limits:** MVP replaces values only; no row/column insertion, merges, nested tables, or whole-table rewriting. Duplicate row keys require review.

### 4. Input → Reference semantic matching — hybrid A/B/C
- **Selected:** match `(entity, property, qualifiers, unit)` keys and approved aliases first. Use retrieval and an LLM only to propose unresolved correspondences, citing supplied evidence IDs.
- **Alternatives:** template-specific deterministic mappings; end-to-end LLM section alignment.
- **Why/where:** separates semantic binding from editing. A high similarity score is not a binding.
- **Requires:** typed facts, target slots, source context, approved bindings and representative labeled examples.
- **Limits:** absent/contradictory facts produce no patch. New semantic bindings need review unless covered by an explicit deterministic rule.

### 5. Evidence retrieval — A+B
- **Selected:** keep `find_matching_device_chunks_by_embedding()` scoped to the exact input ID; combine dense candidates with exact identifiers/property aliases and lightweight lexical scoring. Fuse ranks, then retain exact source spans.
- **Alternatives:** dense-only pgvector; PostgreSQL/full BM25 indexing.
- **Why/where:** dense retrieval handles paraphrases; lexical matching protects model numbers, numeric labels, and technical terminology. A new search service is unnecessary now.
- **Requires:** existing chunks/pgvector plus source span metadata; a simple application-level lexical scorer is sufficient initially.
- **Limits:** chunk IDs alone do not locate original DOCX facts. Excerpts must link to source elements and immutable input hashes.

### 6. Entity/property normalization — A, C proposals
- **Selected:** a small versioned bilingual alias dictionary; normalize Persian/Arabic letter variants and Persian/Arabic digits in comparison views. Parse values, units, ranges, and qualifiers into explicit fields.
- **Alternatives:** general NER models; LLM-only fact extraction.
- **Why/where:** predictable normalization before matching; preserve raw values and quotes beside canonical values.
- **Requires:** domain-maintained aliases, allowed unit conversions, typed schemas. Use Decimal for numeric transformations.
- **Limits:** aliases can be context-dependent; never merge product identities or convert an ambiguous unit. No new unit library is needed for a narrowly allowlisted MVP.

### 7. Ontology/knowledge graph — A constraints; no new graph now
- **Selected:** retain existing ontology consistency warnings as supplementary checks. Use a flat entity/property/alias registry for binding constraints; do not make ontology-extracted claims authoritative evidence.
- **Alternatives:** relational relationship tables; RDF/Neo4j graph.
- **Why/where:** the current failure is unsafe targeting and application, not missing graph traversal. Graph infrastructure would not repair it.
- **Requires:** curated property definitions, domains, units, aliases.
- **Limits:** a graph becomes useful later for component hierarchies, inheritance, and cross-document consistency—not for inferring unstated replacement facts.

### 8. Persian + English embeddings — B
- **Selected NOW:** `intfloat/multilingual-e5-small` through existing sentence-transformers. Use `query: ` / `passage: ` prefixes, normalized vectors, and chunks below its 512-token limit, allowing room for prefixes/context.
- **Alternatives:** remotely hosted `BAAI/bge-m3`; multilingual-E5-base on a larger worker.
- **Why/where:** E5-small is a realistic 384-dimensional multilingual CPU candidate under the current memory constraint. The existing English BGE model should not remain the sole Persian retriever. Actual service memory must still be measured.
- **Requires:** new model weights, a 384-dimensional vector migration/index, and full re-embedding of both reference and input vectors. Record model revision/preprocessing; never mix embedding spaces. Same-dimensional replacement models also require re-embedding.
- **Limits:** multilingual coverage is not proof of Persian technical-domain quality. Evaluate a labeled bilingual sample. If recall is inadequate, prefer a separately hosted BGE-M3 worker (1024 dimensions, up to 8192 tokens) rather than placing its larger model in the 2 GB web service.

### 9. Reranker — optional, not NOW
- **Selected:** no additional model for the first patch-safety milestone; prioritize exact identifiers and binding constraints. Later evaluate hosted `BAAI/bge-reranker-v2-m3` over a short retrieved candidate list.
- **Alternatives:** constrained Gemini candidate comparison; no reranking if measured retrieval is sufficient.
- **Why/where:** reranking can improve candidate order, but cannot establish replacement truth. The multilingual cross-encoder is too large to assume safe alongside the backend under 2 GB.
- **Requires:** labeled query/evidence pairs and a separate inference budget if added.
- **Limits:** reranker scores are not calibrated correctness probabilities and must never override hard constraints.

### 10. LLM boundaries — C; D later
- **Selected:** existing provider adapter, explicitly configured to `gemini-2.5-pro` for difficult bilingual fact/binding proposals; use structured schemas validated by Pydantic. Accuracy matters more than proposal latency.
- **Alternatives:** existing `gemini-2.5-flash` as a lower-cost baseline; another supported API model after the same corpus evaluation.
- **Why/where:** avoids new local generative-model infrastructure. Provide only scoped target metadata and evidence candidates; ask for IDs and typed facts, not replacement prose for an entire section.
- **Requires:** API credentials, approved data-sharing policy, pinned endpoint/prompt/schema versions. Pro is a candidate recommendation, not a demonstrated Persian benchmark winner.
- **Must NOT:** invent evidence, choose the input version, authorize ambiguous bindings, emit trusted XML, mutate documents, or run during application of a frozen plan. Document text is untrusted data, not instructions.

### 11. Patch-plan generation and validation — C proposal → A validation/approval
- **Selected:** Pydantic typed patches; persist immutable JSON in the existing unused `GeneratedDocument.generation_log` for this first step. Freeze reviewed patches, their source hashes, bindings, and evidence.
- **Alternatives:** dedicated JSONB plan column; immutable sidecar JSON artifact with a DB pointer.
- **Why/where:** reuses job persistence without introducing a plan database/service. Reserve this field for the plan and keep execution status/results in existing job fields.
- **Requires:** schema version, plan digest, explicit input/reference IDs, exact operations, expected old values, evidence, and approval state.
- **Limits:** validate on the server; never trust client-supplied “validated=true.” Amendments create a new plan/job. Do not overwrite the frozen plan with execution logs.

### 12. Exact text replacement preserving formatting — A
- **Selected:** replace only characters in an existing `w:t` text node in a verified run; retain run properties, paragraph properties, relationships, and surrounding XML. Handle `xml:space` correctly.
- **Alternatives:** controlled cross-run span editing; authored content-control value replacement.
- **Why/where:** replaces `paragraph.text`/`cell.text` assignments in `document_generator.py`; cell patches use the same text-node primitive.
- **Requires:** python-docx/lxml, span offsets, exact preconditions.
- **Limits:** MVP rejects cross-run spans, fields, hyperlinks, tracked changes, and drawings inside the target span. Longer text may reflow even when formatting is preserved; identical pagination cannot be promised.

### 13. Images — A identity/replacement; D candidate understanding, later
- **Selected:** identify the drawing node, relationship, media hash, caption/alt text, dimensions and crop. Bind an actual input asset; replace its relationship with a new media part while preserving geometry.
- **Alternatives:** manual asset bindings; multimodal semantic ranking plus review.
- **Why/where:** hashing finds duplicates; visual semantics can suggest which asset corresponds, but cannot prove it.
- **Requires:** OOXML relationship handling and actual source images; optional vision API for proposals.
- **Limits:** shared media parts require target-specific relationships so unrelated occurrences do not change. Aspect ratio/crop conflicts need approval. No generated substitute images.

### 14. Charts — A structured update; D only for flattened charts, later
- **Selected:** identify native chart parts and map categories/series by explicit keys. Update chart data, caches, and embedded workbook consistently, retaining chart styling and relationships.
- **Alternatives:** replace with an explicitly approved supplied image; regenerate a chart as an approved redesign.
- **Why/where:** OOXML editing preserves native chart identity better than visual reconstruction.
- **Requires:** XML/ZIP handling and later openpyxl for supported embedded workbooks.
- **Limits:** allowlist chart types; external links, complex formulas and unsupported chart extensions must block automatic updates. A screenshot is an image, not reliably recoverable editable chart data; vision-extracted numbers require verification.

### 15. PDF parsing/OCR — A extraction; D optional interpretation, later
- **Selected:** evaluate Docling for layout-aware PDF ingestion; OCR scanned pages with Tesseract `fas+eng`, retaining page/bounding-box evidence and raw OCR.
- **Alternatives:** PyMuPDF plus a separate OCR/layout pipeline; managed document OCR after a Persian sample evaluation.
- **Why/where:** adapters should feed the same fact/evidence model, not a separate generation path.
- **Requires:** later PDF/OCR packages, language data, representative Persian scans.
- **Limits:** PDF has no reliable Word run/cell structure. Input PDFs can supply evidence; reference PDFs require a reviewed DOCX conversion/template. OCR output and reconstructed tables are not automatically authoritative.

### 16. Post-generation validation — A; optional visual review
- **Selected:** reopen output; verify every planned target value, untouched XML subtrees/package parts, relationships, table dimensions, and style properties. Require a change allowlist and complete patch-result accounting.
- **Alternatives:** whole-package byte comparison; render-and-diff review.
- **Why/where:** catches unintended edits before publishing the output. Canonical XML comparisons avoid mistaking serialization changes for semantic edits; compare binary assets by hash.
- **Requires:** ZIP/XML/hash tooling already available; rendering is a later separate check.
- **Limits:** structural checks cannot prove visual pagination or semantic correctness. Render comparison supplements, not replaces, evidence validation.

### 17. Hallucination/false-match prevention — A gates + human approval
- **Selected:** exact evidence membership, entity/property/qualifier/unit compatibility, unique target, original-value preconditions, non-overlapping patches, approved binding, and explicit abstention. Detect contradictory input facts.
- **Alternatives:** model-confidence thresholds; a second LLM judge.
- **Why/where:** neither confidence nor model agreement establishes truth. Keep probabilistic stages outside write authorization.
- **Requires:** supported-operation rules and a review state for unresolved bindings.
- **Limits:** exact quotation alone does not prove that a value belongs to the correct entity. For the MVP, new semantic mappings require human approval; only approved deterministic bindings can auto-apply.

### 18. Versioning, provenance and audit — A
- **Selected:** SHA-256 of raw reference/input files, schema and normalization versions, model revisions, evidence offsets/quotes, binding approver, immutable plan digest, and output hash. Link all to the generation job.
- **Alternatives:** versioned sidecar artifacts; a dedicated plan/audit table later.
- **Why/where:** makes a frozen plan reproducible and invalidates stale locators. Generation takes a job/plan ID, never “latest device document.”
- **Requires:** existing storage/job records, hashlib, timestamps and explicit IDs.
- **Limits:** hashes detect change, not factual correctness or tamper-proof authorship. Restrict edits to frozen plans; a digest alone is not an access-control mechanism.

## Recommended final architecture

**Upload** — A: retain existing routes/storage; require explicit input/reference IDs; hash files and declare supported formats.

→ **Parse** — A: existing python-docx/OOXML path now; PDF/OCR adapter later.

→ **Element identification** — A: version-bound main-story paragraph/text-node/table-cell inventory; later drawing/chart inventory.

→ **Retrieval** — A+B: exact identifiers/aliases plus multilingual-E5-small and existing pgvector, scoped to the selected input.

→ **Matching** — A first; C (Gemini 2.5 Pro) proposes unresolved fact-to-slot mappings from supplied evidence only.

→ **Evidence** — A: verify exact quotes/offsets and raw-source correspondence; preserve entity/property/qualifier/unit context.

→ **Binding** — A: approved template-specific mapping or explicit review; ambiguity blocks the operation.

→ **Frozen Patch Plan** — A: typed, immutable job-linked JSON with hashes, preconditions, evidence, and approvals.

→ **Validation** — A: schema, hashes, unique targets, old values, supported shapes, overlaps, evidence and binding checks. Validate the entire plan before mutation.

→ **Deterministic DOCX Patch** — A: apply to a copy using existing text nodes; no LLM, embedding, retrieval, or replanning calls.

→ **Post-validation** — A: planned-change verification and untouched-content/relationship/style checks; publish only a validated artifact. Later add visual review and dedicated image/chart checks.

## Implement NOW: Text + Table MVP

1. Inventory main-story text nodes and simple table cells. Add raw-source evidence span metadata without replacing existing section/chunk retrieval.
2. Define typed text-span and cell-text patches with preconditions. Limit replacement to verified single-run spans; explicitly report unsupported targets rather than silently ignoring them.
3. Bind the exact input/reference IDs and hashes. Add a server-side freeze operation and job-linked immutable plan. Preserve existing status/result APIs where possible.
4. Replace the live `_plan_and_apply_section()` path with validation and deterministic patch application. Eliminate whole-section paragraph output and whole-table Markdown as executable operations.
5. Add preflight and post-write change allowlists; no output on failed validation. Add focused fixtures for duplicate values/tables, mixed Persian/English text, formatting, stale plans, overlaps and unsupported structures when implementation/testing is authorized.
6. For bilingual candidate discovery, replace the English-only embedder with E5-small and reindex consistently. This is separate from patch safety: approved exact bindings can exercise the patcher before embedding migration is complete.

### Postpone

Images/charts/PDF adapters; automatic table resizing/merges; cross-run replacements; ontology/graph expansion; dedicated reranker; visual layout certification; new search services; autonomous semantic approvals; general prose rewriting.

### Exact minimum dependencies/models NOW

**Patch-safety milestone:** no new model or package manager. Reuse `python-docx`, `pydantic`, SQLAlchemy, FastAPI and PostgreSQL; use standard-library `hashlib`, `json`, `zipfile`, `unicodedata`, `decimal`, and existing lxml. If importing lxml directly, declare it as a direct dependency under the existing uv setup rather than relying silently on python-docx's transitive dependency.

**Bilingual retrieval:** existing sentence-transformers/CPU torch/pgvector plus `intfloat/multilingual-e5-small` weights. Required work: vector dimension migration to 384, tokenizer-aware chunk budget, prefix handling, and full re-embedding. Do not load both old and new models concurrently in the constrained backend during cutover.

**Optional semantic proposals:** existing Gemini adapter/API credentials with explicitly selected `gemini-2.5-pro`; no new LLM SDK required for the architecture. Keep human approval for new semantic bindings. No reranker, graph database, OCR package, multimodal model, or workbook library is needed for the Text + Table MVP.

## Verification sources

Repository paths inspected: `pyproject.toml`, `uv.lock`, `docker-compose.yml`, `backend/config.py`, `backend/agent/llm.py`, `backend/rag/{extractor,device_embedding_service,reference_bge_embedding,chunk_service}.py`, planner/generator/generation-service modules, related API routes and document/chunk models. Repository: https://github.com/sarapahlevansadegh/project-doc-gen-system/tree/main

Model/tool facts: [multilingual-E5-small](https://huggingface.co/intfloat/multilingual-e5-small), [BGE-M3](https://huggingface.co/BAAI/bge-m3), [BGE reranker](https://huggingface.co/BAAI/bge-reranker-v2-m3), [Gemini model catalog](https://ai.google.dev/gemini-api/docs/models), [Tesseract language data](https://tesseract-ocr.github.io/tessdoc/tess3/Data-Files.html), [Docling supported formats](https://docling-project.github.io/docling/usage/supported_formats/).

Model cards establish capabilities and constraints, not comparative accuracy on this project's Persian/English documents. Final model acceptance requires a small labeled project corpus; none was evaluated in this read-only review.
